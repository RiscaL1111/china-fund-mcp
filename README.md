# 中国公募基金 MCP Server

基于 FastMCP 和 AkShare 的中国公募基金多维数据分析 MCP Server，提供基金检索、净值与风险分析、季度持仓穿透及财经快讯。默认使用公开数据源，免 API Key，开箱即用。

## 核心特性

- **服务端排序与截取**。按基金代码或名称关键词检索，由服务端按指定收益区间排序，并返回所需条数。
- **多维风险指标**。结合最新净值、历史净值分位和阶段收益，查看最大回撤、年化波动率与夏普比率。
- **重仓股穿透与底层资产解读**。查询最新可用季报，为可匹配的 A 股重仓补充行情和估值，为黄金、债券、ETF 联接等基金解释主要底层资产。
- **国内外财经快讯**。按关键词和地区范围获取财经新闻，可选用 Tavily 或博查补充搜索结果。
- **内置专业分析师合规 Prompt**。为单只基金分析和多只基金比较提供统一框架，引导模型区分披露事实、推断和风险情景。

## 工具清单

| 工具 | 核心参数 | 用途 |
| --- | --- | --- |
| `search_fund` | `keyword`（六位基金代码或名称关键词），`sort_by`（默认 `1y`），`order`（`asc` 或 `desc`，默认 `desc`），`limit`（1–50，默认 10） | 检索基金并按区间收益排序。多个空格分隔的关键词须同时匹配。 |
| `get_fund_position` | `fund_code`（六位基金代码） | 查询基金资料、最新净值、历史分位、阶段收益和风险指标。 |
| `get_fund_holdings` | `fund_code`（六位基金代码） | 查询最新可用季报的重仓明细、报告季度及底层资产说明。 |
| `get_financial_news` | `query`（新闻关键词），`limit`（1–30，默认 10），`scope`（`all`、`domestic` 或 `global`，默认 `all`） | 查询国内外财经快讯，返回新闻来源和链接。 |

`sort_by` 支持 `1w`、`1m`、`3m`、`6m`、`1y`、`3y` 和 `ytd`，分别对应近一周、近一月、近三月、近六月、近一年、近三年和今年以来。

## 内置 Prompt

| Prompt | 可选参数 | 用途 |
| --- | --- | --- |
| `fund_analysis_guide` | `fund_query`（基金代码或名称） | 按六步框架分析单只基金，涵盖策略、净值与风险、底层资产、财经新闻和份额费率。 |
| `fund_comparison_guide` | `fund_codes`（待比较的基金代码列表，以文本传入） | 按统一的截止日、区间和净值口径对比多只基金的收益、风险、持仓和费率。 |

## 快速开始

### 使用 uvx

安装 uv 后，在仓库根目录运行。 [uv 工具使用指南](https://docs.astral.sh/uv/guides/tools/)

```sh
uvx --from . china-fund-mcp
```

若所用的 Python 包索引已提供 `china-fund-mcp`，可直接运行 `uvx china-fund-mcp`。

### 从源码安装

使用 Python 3.10 或以上版本，在仓库根目录运行。

```sh
pip install -e .
china-fund-mcp
```

### 命令行参数

| 参数 | 说明 | 默认值 |
| --- | --- | --- |
| `--transport` | 可选 `stdio`、`streamable-http` 或 `sse`。 | `stdio` |
| `--host` | HTTP 监听地址，适用于 Streamable HTTP 和 SSE。 | `127.0.0.1` |
| `--port` | HTTP 监听端口，取值为 1–65535。 | `8000` |

在云端启动 Streamable HTTP 服务时，可监听所有网络接口。

```sh
china-fund-mcp --transport streamable-http --host 0.0.0.0 --port 8000
```

Streamable HTTP 的默认端点为 `/mcp`，SSE 的默认端点为 `/sse`。 [FastMCP 默认配置](https://github.com/modelcontextprotocol/python-sdk/blob/v1.30.0/src/mcp/server/fastmcp/server.py#L161-L166)

## MCP 客户端接入配置

### 本地 stdio

在使用 `mcpServers` 的客户端中，将 `/path/to/china-fund-mcp` 替换为本地仓库的绝对路径。

```json
{
  "mcpServers": {
    "china-fund-mcp": {
      "command": "uvx",
      "args": ["--from", "/path/to/china-fund-mcp", "china-fund-mcp"]
    }
  }
}
```

### 远程 Streamable HTTP

以下为 VS Code 配置示例。将 `url` 替换为部署后的 MCP 端点，或使用魔搭 MCP 广场服务详情页提供的连接地址。若托管服务要求认证，请使用详情页提供的认证配置。 [VS Code MCP 配置参考](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) · [魔搭 MCP 广场文档](https://modelscope.cn/docs/mcp/intro)

```json
{
  "servers": {
    "china-fund-mcp": {
      "type": "http",
      "url": "https://mcp.example.com/mcp"
    }
  }
}
```

## 可选环境变量

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `CACHE_TTL_SECONDS` | `600` | 基金与新闻数据的缓存有效期，单位为秒。 |
| `HTTP_TIMEOUT_SECONDS` | `15` | Tavily 和博查补充新闻搜索的 HTTP 请求超时，单位为秒。 |
| `TAVILY_API_KEY` | 未设置 | 配置后启用 Tavily 补充新闻搜索。 |
| `BOCHA_API_KEY` | 未设置 | 配置后启用博查补充新闻搜索。 |

## 免责声明

基金资料、净值、持仓和财经新闻来自公开渠道。季报持仓反映报告期末的资产配置，披露存在滞后性。历史业绩不代表未来表现。

以上内容仅供参考，不构成投资建议。
