"""注册 MCP 工具、提示词及命令行入口。"""

import argparse
import asyncio
import logging
import sys
from collections.abc import Callable, Sequence
from contextlib import redirect_stdout
from inspect import signature
from typing import Any, BinaryIO, TextIO

from mcp.server.fastmcp import FastMCP

from . import prompts
from .config import DISCLAIMER, setup_logging

# 部分数据源的依赖可能在导入时输出诊断信息。
with redirect_stdout(sys.stderr):
    from .providers import fund_provider, news_provider

_LOG = logging.getLogger(__name__)
mcp = FastMCP("china-fund-mcp")


async def _run_tool(
    provider: Callable[..., dict[str, Any]], *args: Any
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(provider, *args)
    except ValueError as exc:
        return {"error": "参数校验失败", "hint": str(exc), "disclaimer": DISCLAIMER}
    except Exception as exc:
        _LOG.error("%s 执行失败（%s）", provider.__name__, type(exc).__name__)
        return {
            "error": "数据处理暂不可用",
            "hint": "请核对查询参数并稍后重试。",
            "disclaimer": DISCLAIMER,
        }


@mcp.tool()
async def search_fund(keyword: str, sort_by: str = "1y", order: str = "desc", limit: int = 10) -> dict[str, Any]:
    """按基金代码或简称查询排名。多个空格分隔的关键词须同时匹配。"""
    return await _run_tool(fund_provider.search_fund, keyword, sort_by, order, limit)


@mcp.tool()
async def get_fund_position(fund_code: str) -> dict[str, Any]:
    """按六位代码获取基金资料、最新净值、历史分位及风险指标。"""
    return await _run_tool(fund_provider.get_fund_position, fund_code)


@mcp.tool()
async def get_fund_holdings(fund_code: str) -> dict[str, Any]:
    """按六位代码获取最近可用季报的重仓股与底层资产说明。"""
    return await _run_tool(fund_provider.get_fund_holdings, fund_code)


@mcp.tool()
async def get_financial_news(query: str, limit: int = 10, scope: str = "all") -> dict[str, Any]:
    """按关键词查询国内或全球财经新闻。"""
    return await _run_tool(news_provider.get_financial_news, query, limit, scope)


mcp.prompt()(prompts.fund_analysis_guide)
mcp.prompt()(prompts.fund_comparison_guide)


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port 须为 1 至 65535 的整数") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port 须为 1 至 65535 的整数")
    return port


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="中国公募基金多维数据分析 MCP 服务")
    parser.add_argument("--transport", default="stdio", choices=("stdio", "streamable-http", "sse"))
    parser.add_argument("--host", default="127.0.0.1", help="HTTP 监听地址")
    parser.add_argument("--port", default=8000, type=_port, help="HTTP 监听端口")
    return parser.parse_args(argv)


class _ProtocolStdout:
    """保留 SDK 使用的二进制协议流，将普通 Python 文本输出送往 stderr。"""

    def __init__(self, stdout: TextIO) -> None:
        self.buffer: BinaryIO = stdout.buffer

    def __getattr__(self, name: str) -> Any:
        return getattr(sys.stderr, name)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    setup_logging()
    if args.transport == "stdio":
        with redirect_stdout(_ProtocolStdout(sys.stdout)):
            mcp.run(transport="stdio")
        return
    if args.transport == "streamable-http" and not hasattr(mcp, "streamable_http_app"):
        raise SystemExit("Streamable HTTP 需要 MCP Python SDK 1.8.0 或以上版本。")

    if "host" in signature(mcp.run).parameters:
        mcp.run(transport=args.transport, host=args.host, port=args.port)
        return
    mcp.settings.host = args.host
    mcp.settings.port = args.port
    # SDK v1 在构造时按 loopback 地址配置规则。云端显式绑定时沿用 SDK 的公开监听默认值。
    if args.host not in {"127.0.0.1", "localhost", "::1"} and hasattr(mcp.settings, "transport_security"):
        mcp.settings.transport_security = None
    mcp.run(transport=args.transport)
