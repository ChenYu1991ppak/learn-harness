"""s16 机制格关键逻辑注释：整行锚点注入，代码逐字保留。"""

PAIRS = [
    ('STORE = Path.cwd() / ".runtime"        # snapshots + journals live here\n',
     '# 本格 STORE 遮蔽 runtime 的同名导出（from runtime import *）：本格函数用 cwd/.runtime；\n'
     '# runtime.record 用自己模块里的 STORE，不受影响\n'),
    ('MISS = object()                        # journal cache miss sentinel\n',
     '# 用唯一对象做未命中哨兵而非 None：缓存值可能合法地就是 None，is not MISS 才能区分两者\n'),
    ('        basis = f"{kind}|{label}|{prompt}|{json.dumps(schema, sort_keys=True)}"\n',
     '        # sort_keys 让 schema 的序列化顺序稳定：语义相同的输入必须得到相同的 key，续跑才命中\n'),
    ('class MockAgentRunner:\n',
     '# 零 API 的桩：输出由 _stable_hash(prompt) 推导，同样输入永远同样结果——\n'
     '# 演示与单测不花钱，且结果可复现\n'),
    ('RUNNER_FACTORY = MockAgentRunner\n',
     '# 存的是类本身而非实例：WorkflowTool.call 里 RUNNER_FACTORY() 现实例化，\n'
     '# 换真实 runner 只需改这一个名字\n'),
    ('        store = STORE if store is None else store\n',
     "        # 默认库在调用时按名字查（晚绑定）：演示格重绑 globals()['STORE'] 在这里生效；\n"
     '        # 也可用 store 参数注入临时目录\n'),
    ('            for line in self.path.read_text(encoding="utf-8").splitlines():\n',
     '            # 续跑：逐行回放 jsonl 建起 key→value 的内存缓存，之后命中 key 的 agent() 直接返回\n'),
    ('            self._f = self.path.open("a", encoding="utf-8")\n',
     '            # 续跑用追加模式：旧记录保留、新记录续写，与全新运行的 w 截断形成对照\n'),
    ('        self._f.flush()\n',
     '        # 每条写完立即 flush：进程中断时已完成的步骤已在磁盘上——续跑能依赖的正是这一点\n'),
    ('        if cached is not MISS:\n',
     '        # 命中即返回：不调 runner、不累计 usage——所以全缓存续跑的 agent 执行数为 0\n'),
    ('        run = await asyncio.to_thread(self.runner.run, prompt, schema, label)\n',
     '        # 同步 runner 丢进线程池：不阻塞事件循环，async 编排才能并发 await 多个 agent\n'),
    ('        self.journal.record(key, run.value)\n',
     '        # 执行成功才记录：失败的调用不留痕，续跑时会重新执行\n'),
    ('            if args != snapshot.get("args", {}):\n',
     '            # args 必须与原运行一致：journal key 由 prompt 推导，换了输入会让缓存全部失效而静默重跑\n'),
    ('        finally:\n',
     '        # 无论成败都关闭 journal 并落快照：失败的运行也能从断点续跑\n'),
    ('        (STORE / f"{run_id}.json").write_text(\n',
     '        # 快照持久化 args+status+usage：续跑时双重校验（name+args）的依据\n'),
    ('WORKFLOWS = {SAMPLE_META["name"]: (SAMPLE_META, sample_workflow)}\n',
     '# 注册表在宿主代码里：模型只能经工具按名字选工作流，不能提交任意脚本\n'),
    ('    return json.dumps(run_async(lambda: run_workflow(**tool_input)), default=str)\n',
     '    # lambda 把协程的创建推迟进 run_async 的事件循环：同步 handler 就此桥接 async 运行时\n'),
]
