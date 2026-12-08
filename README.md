# 中国公募基金 MCP Server

基于 FastMCP 和 AkShare 的中国公募基金多维数据分析服务，覆盖基金检索、净值风险、季度持仓和财经新闻。默认使用公开数据源，免 API Key 即可使用。

## 工具与 Prompt

| 工具 | 用途 |
| --- | --- |
| `search_fund` | 按六位代码或名称关键词检索基金，支持对结果排序。 |
| `get_fund_position` | 查询基金资料、最新净值、历史分位、阶段收益、最大回撤、年化波动率及夏普比率。 |
| `get_fund_holdings` | 查询最近可用季报的重仓股及底层资产说明。 |
| `get_financial_news` | 按关键词查询国内或全球财经新闻。 |

| 内置 Prompt | 用途 |
| --- | --- |
| `fund_analysis_guide` | 按六步框架分析单只基金，涵盖策略、净值风险、持仓、新闻和份额费率。 |
| `fund_comparison_guide` | 按统一口径比较多只基金的收益、风险、持仓及费率。 |

## 安装与运行

包发布到所用 Python 包索引后，可以用 `uvx` 直接启动。

```sh
uvx china-fund-mcp
```

从源码运行时，在仓库根目录用 Python 3.10 或以上版本安装。

```sh
pip install -e .
china-fund-mcp
```

项目使用 MCP Python SDK 1.x。`--transport` 可选 `stdio`（默认）、`streamable-http` 或 `sse`。HTTP 模式通过 `--host` 和 `--port` 设置监听地址和端口，默认 `127.0.0.1:8000`。Streamable HTTP 的默认路径为 `/mcp`，SSE 的默认路径为 `/sse`。 [FastMCP 默认配置](https://github.com/modelcontextprotocol/python-sdk/blob/v1.30.0/src/mcp/server/fastmcp/server.py#L161-L166)

## MCP 客户端配置

本地 stdio 配置示例，适用于使用 `mcpServers` 的客户端。若从源码安装，可将 `command` 改为安装环境中的 `china-fund-mcp` 可执行文件路径，并将 `args` 改为 `[]`。

```json
{
  "mcpServers": {
    "china-fund-mcp": {
      "command": "uvx",
      "args": ["china-fund-mcp"]
    }
  }
}
```

发布到魔搭社区时，可用以下命令启动云端服务，并在魔搭 MCP 广场提交可访问的 `/mcp` 地址。连接时使用服务详情页给出的地址和认证配置。 [ModelScope MCP 广场](https://modelscope.cn/mcp) · [魔搭 MCP 文档](https://modelscope.cn/docs/mcp/intro)

```sh
china-fund-mcp --transport streamable-http --host 0.0.0.0 --port 9000
```

以下是连接魔搭托管服务的 VS Code 配置示例。将示例 URL 替换为服务详情页提供的实际地址。若在本机运行上述 HTTP 命令，则填写 `http://127.0.0.1:9000/mcp`。 [VS Code MCP 配置参考](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)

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

| 当前版本读取的变量 | 用途 |
| --- | --- |
| `CACHE_TTL_SECONDS` | 数据缓存有效期，默认 600 秒。 |
| `HTTP_TIMEOUT_SECONDS` | 新闻增强搜索的 HTTP 超时，默认 15 秒。 |
| `TAVILY_API_KEY` | 启用 Tavily 作为补充新闻来源。 |
| `BOCHA_API_KEY` | 启用博查作为补充新闻来源。 |

`CHINA_FUND_MCP_CACHE_TTL` 和 `CHINA_FUND_MCP_HTTP_TIMEOUT` 在当前版本中尚未接入。请分别使用 `CACHE_TTL_SECONDS` 和 `HTTP_TIMEOUT_SECONDS`。

## 合规与免责声明

服务提供公开数据和指标解读。持仓以基金定期报告为准，历史业绩不代表未来表现。

以上内容仅供参考，不构成投资建议。
