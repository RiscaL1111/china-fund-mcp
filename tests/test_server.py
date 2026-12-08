import asyncio

import pytest

from china_fund_mcp.config import DISCLAIMER
from china_fund_mcp.prompts import fund_analysis_guide, fund_comparison_guide
from china_fund_mcp.server import _run_tool, mcp, parse_args


def test_parse_args_defaults():
    assert vars(parse_args([])) == {"transport": "stdio", "host": "127.0.0.1", "port": 8000}


def test_parse_args_streamable_http():
    args = parse_args(["--transport", "streamable-http", "--host", "0.0.0.0", "--port", "9000"])

    assert vars(args) == {"transport": "streamable-http", "host": "0.0.0.0", "port": 9000}


@pytest.mark.parametrize("port", ["0", "65536", "invalid"])
def test_parse_args_rejects_invalid_ports(port, capsys):
    with pytest.raises(SystemExit) as exc:
        parse_args(["--port", port])

    assert exc.value.code == 2
    assert "1 至 65535" in capsys.readouterr().err


def test_mcp_registers_tools_and_prompts():
    assert {tool.name for tool in asyncio.run(mcp.list_tools())} == {
        "search_fund",
        "get_fund_position",
        "get_fund_holdings",
        "get_financial_news",
    }
    assert {prompt.name for prompt in asyncio.run(mcp.list_prompts())} == {
        "fund_analysis_guide",
        "fund_comparison_guide",
    }


@pytest.mark.parametrize("guide", [fund_analysis_guide, fund_comparison_guide])
def test_fund_guide_includes_compliance_rules_and_disclaimer(guide):
    prompt = guide()
    prohibition = next(line for line in prompt.splitlines() if line.startswith("不得使用"))

    for term in ("保本", "必涨", "稳赚", "强烈推荐买入", "满仓抄底"):
        assert f"“{term}”" in prohibition
    assert prompt.endswith(DISCLAIMER)


@pytest.mark.parametrize(
    ("exception_type", "error", "hint"),
    [
        (ValueError, "参数校验失败", "无效基金代码"),
        (RuntimeError, "数据处理暂不可用", "请核对查询参数并稍后重试。"),
    ],
)
def test_run_tool_returns_structured_error(exception_type, error, hint):
    def failing_provider(message):
        raise exception_type(message)

    result = asyncio.run(_run_tool(failing_provider, "无效基金代码"))

    assert result == {"error": error, "hint": hint, "disclaimer": DISCLAIMER}
