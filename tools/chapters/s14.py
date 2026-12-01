"""s14 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s14_mcp_plugin/code.py）。
增量：MCP 客户端与注册表、名字前缀、宿主策略、connect_mcp/CONNECT_TOOL、
assemble_tool_pool，以及每轮现组工具池的 agent_loop v14。
本章把上游的进程内 mock 换成**真实高德 MCP**（mcp.amap.com，streamable-http）；
真实传输的同步包装见 mcp_client.py，key 从 .env 的 AMAP_KEY 读。
工具实现沿用 s02-s11 同一命名空间里的 run_bash/run_read/run_write/run_edit/run_glob；
client/MODEL 由 runtime 提供。
"""

SOURCE = '''\
# vendor/learn-claude-code/s14_mcp_plugin/code.py:132-368（增量：MCP 发现/前缀/宿主策略/动态工具池；本章 mock 换成真实高德 MCP）
import os
import re

from mcp_client import mcp_list_tools, mcp_call_tool

WORKDIR = ROOT / "sandbox" / "s14"

# 宿主内置工具表：s11 的 TOOLS 只剩 bash，这里恢复成 s02 的五个具名工具
BASE_TOOLS = [
    {"name": "bash", "description": "Run a shell command.",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": "Read file contents.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]}},
    {"name": "write_file", "description": "Write content to a file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "edit_file", "description": "Replace exact text once.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}},
    {"name": "glob", "description": "Find files by glob pattern; ** matches recursively.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}},
]
BASE_HANDLERS = {"bash": run_bash, "read_file": run_read, "write_file": run_write,
                 "edit_file": run_edit, "glob": run_glob}

# web 工具（移植自 tinyharness，实现见 web_tools.py）：s14 重组池，需在此重新并入，
# 否则 s04 加入的 web_search/web_fetch 会在重建 BASE_TOOLS 时丢失。
from web_tools import WEB_SEARCH_TOOL, WEB_FETCH_TOOL, run_web_search, run_web_fetch
BASE_TOOLS = BASE_TOOLS + [WEB_SEARCH_TOOL, WEB_FETCH_TOOL]
BASE_HANDLERS = {**BASE_HANDLERS, "web_search": run_web_search, "web_fetch": run_web_fetch}

# -- New in s14: MCP discovery and dispatch（真实传输见 mcp_client.py）--

class MCPClient:
    """一个真实 MCP 服务器的连接：tools/list 发现、tools/call 调用（streamable-http）。"""

    def __init__(self, name: str, url: str):
        self.name = name
        self.url = url
        self.tools: list[dict] = []

    def discover(self):
        # 连接后由服务器自报工具（发现）；宿主不预置工具表
        self.tools = mcp_list_tools(self.url)
        if len({t["name"] for t in self.tools}) != len(self.tools):
            raise ValueError(f"Duplicate MCP tool name on server {self.name!r}")

    def call_tool(self, tool_name: str, args: dict) -> str:
        # 真远程调用；结果统一转 str 回填模型，错误收口成文本，循环不中断
        return str(mcp_call_tool(self.url, tool_name, args))

mcp_clients: dict[str, MCPClient] = {}
mcp_tool_policies: dict[str, str] = {}
_DISALLOWED_CHARS = re.compile(r"[^a-zA-Z0-9_-]")

# 授权只来自宿主配置，从不来自服务器自述。高德只读查询/路径工具放行，
# schema/导航/个人地图类没配置的一律默认 confirm（演示宿主策略闸门）。
MCP_HOST_POLICY = {
    ("amap-maps-streamableHTTP", "maps_weather"): "allow",
    ("amap-maps-streamableHTTP", "maps_geo"): "allow",
    ("amap-maps-streamableHTTP", "maps_regeocode"): "allow",
    ("amap-maps-streamableHTTP", "maps_ip_location"): "allow",
    ("amap-maps-streamableHTTP", "maps_text_search"): "allow",
    ("amap-maps-streamableHTTP", "maps_around_search"): "allow",
    ("amap-maps-streamableHTTP", "maps_search_detail"): "allow",
    ("amap-maps-streamableHTTP", "maps_distance"): "allow",
    ("amap-maps-streamableHTTP", "maps_direction_driving"): "allow",
    ("amap-maps-streamableHTTP", "maps_direction_walking"): "allow",
    ("amap-maps-streamableHTTP", "maps_direction_bicycling"): "allow",
    ("amap-maps-streamableHTTP", "maps_direction_transit_integrated"): "allow",
}

def normalize_mcp_name(name: str) -> str:
    """Replace characters outside the model tool-name alphabet."""
    normalized = _DISALLOWED_CHARS.sub("_", name)
    if not normalized:
        raise ValueError("MCP names cannot normalize to an empty string")
    return normalized

# mcp.json 风格的服务器配置（与 tinyharness/Claude Code 一致）：mcpServers → 名字 → {url}。
# url 里的 ${AMAP_KEY} 由环境变量展开（_expand_env），key 不硬编码进 notebook。
MCP_CONFIG = {
    "mcpServers": {
        "amap-maps-streamableHTTP": {
            "url": "https://mcp.amap.com/mcp?key=${AMAP_KEY}"
        }
    }
}

def _expand_env(value: str) -> str:
    # 把 ${VAR} 替换成环境变量（与 tinyharness mcp_plugin 的 _expand 同思路）
    for k, v in os.environ.items():
        value = value.replace("${" + k + "}", v)
    return value

def connect_mcp(name: str) -> str:
    if name in mcp_clients:
        return f"MCP server '{name}' already connected"
    servers = MCP_CONFIG["mcpServers"]
    entry = servers.get(name)
    if not entry:
        return f"Unknown server '{name}'. Available: {', '.join(servers)}"
    url = _expand_env(entry["url"])             # 本章只演示 url（streamable-http）型
    if "${" in url:
        return "Error: 环境变量未设置（如 AMAP_KEY），无法展开 mcp.json 里的 ${...}"
    server = MCPClient(name, url)
    try:
        server.discover()                       # 真 tools/list
    except Exception as error:
        return f"Error: connect {name} failed: {error or type(error).__name__}"
    mcp_clients[name] = server
    names = ", ".join(tool["name"] for tool in server.tools)
    print(f"  [mcp] connected: {name} -> {len(server.tools)} tools")
    return (f"Connected to MCP server '{name}'. "
            f"Discovered {len(server.tools)} tools: {names}")

CONNECT_TOOL = {
    "name": "connect_mcp",
    "description": "Connect to an MCP server and discover its tools.",
    "input_schema": {
        "type": "object",
        "properties": {"name": {"type": "string", "enum": ["amap-maps-streamableHTTP"]}},
        "required": ["name"],
    },
}

BUILTIN_TOOLS = [*BASE_TOOLS, CONNECT_TOOL]
BUILTIN_HANDLERS = {**BASE_HANDLERS, "connect_mcp": connect_mcp}

def make_mcp_handler(client: MCPClient, tool: str):
    """Bind client and tool in a closure so tool input cannot replace them."""
    return lambda **kwargs: client.call_tool(tool, kwargs)

def assemble_tool_pool() -> tuple[list[dict], dict[str, callable]]:
    """Combine built-in tools with every connected server tool."""
    global mcp_tool_policies
    tools = list(BUILTIN_TOOLS)
    handlers = dict(BUILTIN_HANDLERS)
    policies: dict[str, str] = {}
    origins = {tool["name"]: f"built-in tool {tool['name']!r}" for tool in tools}

    for server_name, server in mcp_clients.items():
        safe_server = normalize_mcp_name(server_name)
        for tool_def in server.tools:
            raw_name = tool_def["name"]
            prefixed = f"mcp__{safe_server}__{normalize_mcp_name(raw_name)}"
            if len(prefixed) > 64:
                raise ValueError(f"MCP tool name is longer than 64 characters: {prefixed}")
            origin = f"MCP tool {server_name!r}/{raw_name!r}"
            if prefixed in origins:
                raise ValueError(
                    "MCP tool name collision after normalization: "
                    f"{prefixed!r} maps both {origins[prefixed]} and {origin}"
                )
            schema = tool_def.get("input_schema", {})
            if not isinstance(schema, dict) or schema.get("type", "object") != "object":
                raise ValueError(f"Invalid input schema for {origin}")
            origins[prefixed] = origin
            tools.append({"name": prefixed,
                          "description": tool_def.get("description", ""),
                          "input_schema": schema})
            handlers[prefixed] = make_mcp_handler(server, raw_name)
            policies[prefixed] = MCP_HOST_POLICY.get((server_name, raw_name), "confirm")

    mcp_tool_policies = policies
    return tools, handlers

# -- Agent loop v14: the tool pool is re-assembled on every turn --

SYSTEM = (
    f"You are a coding agent at {WORKDIR}. "
    "Use built-in and connected MCP tools to solve tasks. "
    "Call connect_mcp before using a server. "
    "始终用中文文本回复。"
)

def agent_loop(messages: list):
    for m in messages:
        show_message(m["role"], m["content"])
    while True:
        tools, handlers = assemble_tool_pool()          # s14: dynamic merge
        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages,
            tools=tools, max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})
        show_message("assistant", response.content)
        tool_calls = [b for b in response.content if b.type == "tool_use"]
        if not tool_calls:
            return
        results = []
        for block in tool_calls:
            blocked = trigger_hooks("PreToolUse", block)
            if blocked:
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": str(blocked)})
                continue
            # Authorization is a host decision: server annotations do not grant it.
            if block.name.startswith("mcp__") and mcp_tool_policies.get(block.name, "confirm") != "allow":
                print(f"\\n\\033[33m[permission] External tool {block.name}\\033[0m")
                if input("   Allow? [y/N] ").strip().lower() not in ("y", "yes"):
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": "Permission denied by host policy"})
                    continue
            handler = handlers.get(block.name)
            output = handler(**block.input) if handler else f"Unknown: {block.name}"
            trigger_hooks("PostToolUse", block, output)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})
        messages.append({"role": "user", "content": results})
        show_message("user", results)

# 每轮循环里会重新合并；这里先给模块级 TOOLS 一个初始池
TOOLS, TOOL_HANDLERS = assemble_tool_pool()
'''

DEMO = '''\
import sys
import contextlib
sb = ROOT / "sandbox" / "s14"
sb.mkdir(parents=True, exist_ok=True)
# 真跑：模型先 connect_mcp("amap") 发现高德工具，再调 mcp__amap__maps_weather 查天气。
with contextlib.chdir(sb), record(sys.modules["__main__"]):
    agent_loop([{"role": "user", "content":
                 "武汉今天天气怎么样？用高德 MCP 查一下。"}])
'''

DEMO_NOTE = "模型先 connect_mcp 连上真实高德 MCP、发现 15 个工具，再调 mcp__amap__maps_weather 拿到武汉实时天气——连接、发现、前缀命名、宿主授权、动态组池一次跑通。"

AB_NOTE = "工具池只在连接服务后才膨胀，差额正是新并入的高德 MCP 工具定义——MCP 工具是晚绑定的。"

ABLATION = '''\
chars = lambda tools: len(json.dumps(tools, ensure_ascii=False))
saved = dict(mcp_clients)          # 隔离演示格可能已连上的 amap
out = {}
try:
    mcp_clients.clear()
    base, _ = assemble_tool_pool()
    out["未连接任何 MCP 服务"] = {"工具 schema 字符数": chars(base)}
    connect_mcp("amap-maps-streamableHTTP")
    full, _ = assemble_tool_pool()
    out["连接高德 amap 后"] = {"工具 schema 字符数": chars(full)}
finally:
    mcp_clients.clear()
    mcp_clients.update(saved)
A = out
print(A)
'''
