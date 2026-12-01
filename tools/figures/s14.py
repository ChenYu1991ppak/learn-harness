"""s14 机制动图插件：MCP 连接后才发现工具 —— 一步一动。

7 页发现管线：未连接池(真实6名) → connect 握手 → discover 自报 tools/list
→ 逐个工具规范化+前缀 → assemble 并入(真实8名, 6→8) → 权限留在宿主。
左图高亮全部落在上游 mcp-architecture.svg 真实图元；右栏逐步累积真实工具名，
计数行 = 最近一次真实 assemble_tool_pool() 的池大小（晚绑定：discover≠并入）。

微例口径同 m04：透明包住 factory / MCPClient.register 捕获握手与 tools/list
的真实时刻，上游源码一字不动；离线、确定性、不调真实外部服务。
"""

# 语义节点 → 上游原图真实标签子串（几何归属见 README 自检）：
#   b/d → TOOL DISPATCH 整盒；c/p → agent 侧独立条；s → docs server 条；
#   l → tools/list 箭头线；n → 底部命名规则长条。
NODE_TEXT = {
    "b": "bash · read · write · edit · glob",
    "c": "connect_mcp → discover → 注册工具",
    "s": "docs server: search · get_version",
    "l": "tools/list",
    "n": "工具命名: mcp__{server}__{tool}",
    "p": "assemble_tool_pool 组装 builtin + mcp",
    "d": "TOOL DISPATCH（动态工具池）",
}

PANEL_TITLE = "工具池 · 发现管线"
ROW_LABEL = "步"
COUNT_LABEL = "工具池实际大小"


def micro(mod, sb):
    """受控微例：真实调用发现管线，透明观察握手与 tools/list 两个时刻。"""
    saved_clients = dict(mod.mcp_clients)
    mod.mcp_clients.clear()
    handshake, discovered = [], []
    real_factory = mod.MOCK_SERVERS["docs"]
    real_register = mod.MCPClient.register

    def factory_obs():
        server = real_factory()
        # 握手时刻：server 实例建成（随后 connect_mcp 把它注册进 mcp_clients）
        handshake.append({"name": server.name, "cls": type(server).__name__})
        return server

    def register_obs(self, tool_defs, handlers):
        # tools/list 时刻：server 自报的真实工具定义（register 的实参）
        discovered.append({"server": self.name,
                           "tools": [{"name": t["name"],
                                      "description": t.get("description", "")}
                                     for t in tool_defs]})
        return real_register(self, tool_defs, handlers)

    mod.MOCK_SERVERS["docs"] = factory_obs
    mod.MCPClient.register = register_obs
    try:
        before, _ = mod.assemble_tool_pool()
        before_names = [t["name"] for t in before]
        connect_msg = mod.connect_mcp("docs")
        registered = "docs" in mod.mcp_clients
        # 逐个工具真实规范化（assemble 内部对每个工具做的同一调用）
        raw_names = [t["name"] for t in discovered[0]["tools"]]
        norm = [{"raw": n, "safe": mod.normalize_mcp_name(n)} for n in raw_names]
        after, _ = mod.assemble_tool_pool()
        after_names = [t["name"] for t in after]
        mcp_names = [n for n in after_names if n.startswith("mcp__")]
        # assemble 按 server.tools 原序并入 → 位置配对；后缀断言防错位
        assert len(mcp_names) == len(norm)
        for item, prefixed in zip(norm, mcp_names):
            assert prefixed.endswith("__" + item["safe"]), (prefixed, item)
            item["prefixed"] = prefixed
        policies = dict(mod.mcp_tool_policies)
        host_docs = {f"{s}/{t}": v for (s, t), v in mod.MCP_HOST_POLICY.items()
                     if s == "docs"}
    finally:
        mod.MOCK_SERVERS["docs"] = real_factory
        mod.MCPClient.register = real_register
        mod.mcp_clients.clear()
        mod.mcp_clients.update(saved_clients)
    return {
        "before_names": before_names, "before_n": len(before_names),
        "handshake": handshake[0], "registered": registered,
        "connect_msg": connect_msg,
        "discovered": discovered[0]["tools"],
        "norm": norm,
        "after_names": after_names, "after_n": len(after_names),
        "policies": policies, "host_docs": host_docs,
    }


def frames(unit, data):
    """7 页一步一动；右栏只在变更页追加，计数 = 最近一次真实 assemble 的池大小。"""
    d = data
    n0, n1 = d["before_n"], d["after_n"]
    rows = []
    fr = []

    def emit(active, title, note, count):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    # 1 未连接工具池（真实 6 个名字）
    rows.append(("tool", " · ".join(d["before_names"])))
    emit(["b"], "未连接 · 内置工具池",
         f"模型只看到内置 {n0} 个工具，没有任何 MCP 工具", n0)

    # 2 connect_mcp 握手（真实实例 + 注册表）
    hs = d["handshake"]
    rows.append(("tool", f"connect_mcp('docs') → mcp_clients['docs'] ← {hs['cls']}('{hs['name']}')"))
    rows.append(("detail", "握手建立 · server 实例已注册，尚未并入工具池"))
    emit(["c"], "connect_mcp · 握手",
         "docs client 建立并注册进 mcp_clients（进程内模拟 server）", n0)

    # 3 discover：server 自报 tools/list（真实定义）
    raws = " · ".join(t["name"] for t in d["discovered"])
    rows.append(("tool", f"tools/list 自报 → {raws}"))
    rows.append(("detail", " · ".join(f'{t["name"]}: {t["description"]}'
                                      for t in d["discovered"])))
    emit(["s", "l"], "discover · server 自报工具",
         f"server 自报 {len(d['discovered'])} 个工具定义（含 inputSchema）· 尚未入池", n0)

    # 4/5 逐个工具：规范化 + 前缀（真实 normalize 调用 + 真实并入名）
    for i, item in enumerate(d["norm"]):
        rows.append(("tool", f'{item["raw"]} → normalize → {item["safe"]} → {item["prefixed"]}'))
        if i == 0:
            rows.append(("detail", "前缀 mcp__{server}__{tool} · 防跨 server 撞名"))
        emit(["n"], f'规范化 · {item["raw"]}',
             f'normalize_mcp_name 替换非法字符，assemble 加前缀 → {item["prefixed"]}', n0)

    # 6 assemble 并入（真实 8 个名字，6→8）
    rows.append(("tool", f"assemble_tool_pool → {n0} → {n1}"))
    rows.append(("detail", "并入 " + " · ".join(item["prefixed"] for item in d["norm"])))
    rows.append(("detail", "每轮循环重新组装 · handler 闭包绑定 call_tool(原始名)"))
    emit(["p", "b"], "assemble · 并入工具池",
         f"内置 {n0} + MCP {len(d['norm'])} = {n1} · 下一轮模型才看得到新工具", n1)

    # 7 权限留在宿主（真实策略查表结果）
    pol = " · ".join(f"{k}={v}" for k, v in d["policies"].items())
    rows.append(("tool", pol))
    rows.append(("detail", "MCP_HOST_POLICY 宿主查表 · 未配置默认 confirm · 授权不来自 server annotations"))
    emit(["d"], "权限留在宿主",
         "dispatch 前查 mcp_tool_policies：docs 两工具 allow，其余默认 confirm", n1)
    return fr
