"""s12 定时任务机制格：关键逻辑注释（PAIRS 由框架按整行锚点注入）。"""

PAIRS = [
    ("DURABLE_PATH = WORKDIR / \".scheduled_tasks.json\"\n",
     "# durable 任务的落盘文件：重启后凭它恢复定时表\n"),

    ("@dataclass\n",
     "# CronJob 两个关键字段：pending_delivery=「已触发未交付」（支撑崩溃补交付），\n"
     "# last_fired=上次触发的分钟标记（支撑同一分钟防重复）\n"),

    ("cron_lock = threading.RLock()\n",
     "# 可重入锁：schedule_job 持锁期间又调 save_durable_jobs（内部再拿同一把锁），普通 Lock 会自己死锁\n"),

    ("def _cron_field_matches(field: str, value: int) -> bool:\n",
     "# 单字段五种语法：*（全配）、*/n（取模）、逗号列表（递归拆项）、a-b 区间、精确值\n"),

    ("    weekday_matches = _cron_field_matches(weekday, (moment.weekday() + 1) % 7)\n",
     "    # 坐标系转换：Python weekday() 周一=0，cron 周日=0，(+1)%7 对齐\n"),

    ("    return day_matches or weekday_matches\n",
     "    # 日与周都受限时取 OR（标准 cron 的特例）；上面的分支处理一方为 * 时只看另一方\n"),

    ("def validate_cron(cron_expr: str) -> str | None:\n",
     "# 先校验再入表：返回 None=通过，否则错误文本直接作为工具结果回给模型去修\n"),

    ("def save_durable_jobs():\n",
     "# 只落盘 durable 任务，每次变更全量重写快照\n"),

    ("        tmp = DURABLE_PATH.with_name(f\"{DURABLE_PATH.name}.{os.getpid()}.tmp\")\n",
     "        # 先写临时文件再 os.replace 原子替换——崩溃不会留下半截 JSON；pid 后缀防多进程互踩\n"),

    ("def load_durable_jobs():\n",
     "# 恢复时逐条重新校验（坏数据跳过）；pending_delivery 的任务补回队列——\n"
     "# 触发过但没交付的重启后仍会送达\n"),

    ("def schedule_job(cron: str, prompt: str, recurring: bool = True,\n",
     "# 校验通过才建任务入表；durable 当场落盘，不等下次触发\n"),

    ("def cancel_job(job_id: str) -> str:\n",
     "# 取消要清两处：定时表 + 已入队未交付的队列，否则「取消了还会再触发一次」\n"),

    ("        cron_queue[:] = [queued for queued in cron_queue if queued.id != job_id]\n",
     "        # 切片赋值原地替换队列内容：外部持有的 cron_queue 引用不变，看到的也是清理后的队列\n"),

    ("def poll_due_jobs(moment: datetime):\n",
     "# 定时线程侧：到点只做「标记+入队+落盘」，不执行 prompt——注入对话是主循环的事\n"),

    ("            if job.pending_delivery or job.last_fired == minute_marker:\n",
     "            # 防重复：未交付的不再触发；last_fired 分钟标记保证同一分钟只触发一次\n"),

    ("def consume_cron_queue() -> list[CronJob]:\n",
     "# 主循环侧：持锁取快照并清空队列（取走即消费），注入动作在锁外做，缩短持锁时间\n"),

    ("def acknowledge_cron_jobs(jobs: list[CronJob]):\n",
     "# 交付确认：recurring 清 pending 等下一周期；one-shot 直接从表里删除（只跑一次）\n"),

    ("            current = scheduled_jobs.get(delivered.id)\n",
     "            # 按 id 重查而非复用交付时的对象：期间任务可能已被取消，取消的不再复活\n"),

    ("TOOL_HANDLERS.update({\"schedule_cron\": run_schedule_cron, \"list_crons\": run_list_crons,\n",
     "# 原地 update 共享分发表：execute_tool 用的正是同一个 dict，新 handler 立即生效\n"
     "# （对照 s11 的早绑定陷阱：重定义函数名不生效，改 dict 本身才生效）；上面 TOOLS.extend 让模型看得见\n"),

    ("        for job in consume_cron_queue():\n",
     "        # 到点 prompt 以 user 消息注入（[Scheduled] 前缀标明来源）：用户不必重述，模型当作新请求处理\n"),
]