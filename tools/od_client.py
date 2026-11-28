"""Minimal OpenDesign MCP client (Streamable HTTP + Bearer).

桥接由 systemd 的 open-design-companion.service 管；重连前删掉 /tmp/od_sid.txt。
"""
import json
import pathlib
import re
import urllib.request

TOK = [l.split("=", 1)[1].strip().strip("\"'")
       for l in pathlib.Path("/app/open-design-mcp/.env").read_text().splitlines()
       if l.startswith("MCP_AUTH_TOKEN")][0]
URL = "http://127.0.0.1:3335/mcp"
SID_FILE = pathlib.Path("/tmp/od_sid.txt")


def _post(payload, sid=None):
    h = {"Authorization": f"Bearer {TOK}", "Content-Type": "application/json",
         "Accept": "application/json, text/event-stream"}
    if sid:
        h["mcp-session-id"] = sid
    r = urllib.request.urlopen(
        urllib.request.Request(URL, data=json.dumps(payload).encode(), headers=h),
        timeout=300)
    return r.headers.get("mcp-session-id"), r.read().decode()


def _parse(body):
    m = re.search(r"data: (.*)", body)
    return json.loads(m.group(1) if m else body)


def session():
    if SID_FILE.exists():
        return SID_FILE.read_text().strip()
    sid, _ = _post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "learn-harness", "version": "1"}}})
    _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
    SID_FILE.write_text(sid or "")
    return sid


def call(name, args=None, rid=9):
    sid = session()
    _, body = _post({"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                     "params": {"name": name, "arguments": args or {}}}, sid)
    d = _parse(body)
    if "error" in d:
        raise RuntimeError(d["error"])
    c = d.get("result", {}).get("content", [])
    return "".join(x.get("text", "") for x in c)


def tools():
    sid = session()
    _, body = _post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, sid)
    return _parse(body).get("result", {}).get("tools", [])


if __name__ == "__main__":
    import sys
    print(call(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}))
