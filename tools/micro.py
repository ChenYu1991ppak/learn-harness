"""受控微例：用 stub 模型驱动 vendored 上游循环，抓下真实 messages 的逐轮内容。

图只负责揭露内部机制，所以轮数、工具序列、消息内容都要精确可控；
模型回复是写死的，但 messages 由上游 agent_loop 真实产生。
真跑格仍负责对比效果，两者不要求同源。
"""
import json
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import runtime  # noqa: E402


def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


def _tool(i, name, **inp):
    return types.SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=inp)


def _text(t):
    return types.SimpleNamespace(type="text", text=t)


def snapshot(msgs):
    """把上游真实的 messages 压成可显示的紧凑结构。"""
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, str):
            out.append({"role": m["role"], "kind": "text", "text": c})
            continue
        for b in c:
            if isinstance(b, dict):
                out.append({"role": m["role"], "kind": b.get("type", "?"),
                            "text": str(b.get("content", ""))[:400]})
            else:
                t = getattr(b, "type", "?")
                if t == "tool_use":
                    out.append({"role": m["role"], "kind": "tool_use",
                                "name": getattr(b, "name", ""),
                                "text": json.dumps(getattr(b, "input", {}), ensure_ascii=False)[:200]})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": getattr(b, "text", "")[:400]})
    return out


def run(tag, replies, prompt, workdir_files=None):
    """replies: 每次模型调用返回的 blocks 列表（最后一次通常是纯文本）。"""
    mod = runtime.load(tag)
    sb = ROOT / "sandbox" / tag
    for name, body in (workdir_files or {}).items():
        (sb / name).write_text(body)
    seen, state = [], {"i": 0}

    def create(*a, **kw):
        msgs = kw.get("messages") or []
        seen.append(snapshot(msgs))
        i = state["i"]
        state["i"] += 1
        return _resp(replies[i] if i < len(replies) else [_text("done")])

    real_client = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    msgs = [{"role": "user", "content": prompt}]
    old = pathlib.Path.cwd()
    import os
    os.chdir(sb)
    try:
        mod.agent_loop(msgs)
    finally:
        os.chdir(old)
        mod.client = real_client
    return {"tag": tag, "prompt": prompt, "seen": seen, "final": snapshot(msgs)}


S01 = dict(
    tag="s01",
    prompt="看看目录里有什么，读一下 app.py，跑一下测试，然后告诉我结果。",
    workdir_files={"app.py": "def add(a, b):\n    return a + b\n",
                   "test_app.py": "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"},
    replies=[
        [_tool(1, "bash", command="ls")],
        [_tool(2, "bash", command="cat app.py")],
        [_tool(3, "bash", command="python3 -m pytest -q")],
        [_text("目录里有 app.py 和 test_app.py；add(a,b) 返回 a+b；测试 1 passed。")],
    ],
)


def main():
    out = {}
    for spec in (S01,):
        r = run(spec["tag"], spec["replies"], spec["prompt"], spec.get("workdir_files"))
        out[spec["tag"]] = r
        print(f"{spec['tag']}: {len(r['seen'])} 次模型调用, 最终 {len(r['final'])} 条消息")
    p = ROOT / "prerun" / "micro.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("written", p)


if __name__ == "__main__":
    main()
