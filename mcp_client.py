"""真实 MCP 客户端（脚手架，非 harness 原理）：streamable-http 传输的同步包装。

s14 用它连真实高德 MCP（mcp.amap.com/mcp?key=…）。mcp SDK 是 async 的，本仓库
agent_loop/handler 是同步的，故在线程里跑 asyncio.run 桥接。每次调用现连现断
（connect→initialize→list/call→close），无持久会话，简单稳健；演示级调用量足够。

协议要点（mcp 2.x）：streamable_http_client(url) 产出 (read, write) 两路流；
ClientSession.initialize() 握手后 list_tools()/call_tool()；Tool 用 snake_case
的 input_schema；call_tool 结果 content 为 TextContent 列表，isError 标记失败。
"""

from __future__ import annotations

import asyncio
import concurrent.futures

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def _run_sync(coro):
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(lambda: asyncio.run(coro)).result()


async def _list_tools(url: str) -> list[dict]:
    async with streamable_http_client(url) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            resp = await session.list_tools()
            return [{"name": t.name, "description": t.description or "",
                     "input_schema": t.input_schema or {}} for t in resp.tools]


async def _call_tool(url: str, name: str, args: dict) -> str:
    async with streamable_http_client(url) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            resp = await session.call_tool(name, args)
            text = "\n".join(getattr(c, "text", "") for c in resp.content)
            if getattr(resp, "isError", False):
                return f"MCP error: {text or 'tool call failed'}"
            return text or "(no output)"


def mcp_list_tools(url: str) -> list[dict]:
    """tools/list：发现服务器自报的工具（name/description/input_schema）。失败抛出。"""
    return _run_sync(_list_tools(url))


def mcp_call_tool(url: str, name: str, args: dict) -> str:
    """tools/call：真远程调用，结果转文本；异常收口成 MCP error 文本，循环不中断。"""
    try:
        return _run_sync(_call_tool(url, name, args))
    except Exception as error:
        return f"MCP error: {error or type(error).__name__}"
