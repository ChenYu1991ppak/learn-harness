"""s13 机制格关键逻辑注释：PAIRS = [(锚点整行, 注释), …]，由框架注入。

重点：两层锁（线程 RLock + fcntl 文件锁）保证认领/完成的读-改-写原子；
临时文件 + 原子替换落盘；覆盖 s10 同名函数（run_* 包装晚绑定拿到加锁版）；
MessageBus 文件信箱——消息经磁盘投递，不进模型上下文。
"""

PAIRS = [
    # -- 任务库：原子落盘 + 全局重绑 --
    ('        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")\n',
     "        # 临时文件名带 pid + 线程 id：并发写同一任务时各自的临时文件互不覆盖\n"),
    ("        os.replace(tmp, path)\n",
     "        # rename 是原子操作：读者要么看到旧 JSON 要么看到新 JSON，永远没有半截文件\n"),
    ("TASKS = LockedTaskStore(TASKS_DIR)    # 任务库整体搬到本单元沙箱\n",
     "# 重绑全局名 TASKS：s10 的 load_task/list_tasks 调用时按名取全局（晚绑定），\n"
     "# 不改一行代码就全部换用原子写版本\n"),

    # -- 两层锁 --
    ("task_lock = threading.RLock()\n",
     "# 两层锁之一：进程内线程锁。与下面的 fcntl 文件锁配合，固定「先线程后文件」的加锁顺序\n"),
    ("_task_store_state = threading.local()\n",
     "# 线程本地存嵌套深度和文件句柄：每个线程独立记自己的重入层数\n"),
    ("        if depth == 0:\n",
     "        # 只有最外层才开文件加 flock：flock 不可重入，同线程再开句柄加锁会自死锁\n"),
    ("            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)\n",
     "            # 两层锁之二：内核级排他文件锁，跨进程（多个解释器）也串行；\n"
     "            # 持锁进程崩溃时内核自动释放，不会留死锁\n"),
    ("            if _task_store_state.depth == 0:\n",
     "            # 对称地，只有最外层退出才解锁关句柄；内层退出只减深度\n"),

    # -- 覆盖 s10：认领/完成 --
    ('def claim_task(task_id: str, owner: str = "agent") -> str:\n',
     "# 覆盖 s10 的同名函数：s10 的 run_* 工具包装调用时按全局名取函数（晚绑定），\n"
     "# 因此工具入口不变，实际执行的已是这个加锁原子版\n"),
    ("        assignment = teammate_assignments.get(owner)\n",
     "        # 一人一任务闸门：owner 手上还有未完成的任务就拒绝新认领\n"),
    ('        task.owner, task.status = owner, "in_progress"\n',
     "        # 检查 pending 与写入 owner 都在同一把锁内：读-改-写不可分割，\n"
     "        # 两个认领者不可能同时通过检查、双双认领成功\n"),
    ('        teammate_assignments[owner] = {"task_id": task.id, "cwd": WORKDIR}\n',
     "        # 认领即绑定：登记 assignment 并固定 owner 的文件系统 cwd\n"),
    ("        if task.owner != owner:\n",
     "        # 所有权校验：只有认领者本人能完成，防止别人代交任务\n"),
    ("        ready_before = {c.id for c in list_tasks() if c.id in waiting and can_start(c.id)}\n",
     "        # 完成前先快照「已就绪」集合，供完成后做差集\n"),
    ("        unblocked = [c.subject for c in list_tasks()\n",
     "        # 差集 = 之前被阻塞、本次完成后才就绪的下游——只报告新解锁的任务\n"),
    ("        teammate_assignments.pop(owner, None)\n",
     "        # 释放 assignment，owner 才能认领下一个任务\n"),

    # -- MessageBus：文件信箱 --
    ('VALID_AGENT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")\n',
     "# 收件人名白名单：agent 名直接拼进信箱文件名，先校验防路径穿越（../ 等）\n"),
    ('            with self._path(to_agent).open("a", encoding="utf-8") as handle:\n',
     '            # 追加一行 JSON（jsonl 信箱）：消息经磁盘投递给队友，\n'
     '            # 不进入任何一方模型的上下文——队友间通信与模型对话解耦\n'),
    ("            inbox.unlink()\n",
     "            # 破坏性读取：读完整箱即删，每条消息只被消费一次\n"),
]