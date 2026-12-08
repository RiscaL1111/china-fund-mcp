# 中国公募基金 MCP Server 开发日志（DEV_LOG）

本文档记录 `E:\MCP`（`china-fund-mcp`）每次迭代的架构决策、改动详情、验收测试结果、Git 备份点与后续计划，严格遵循 `GEMINI.md` 双 Agent 协作规范。

---

## v0.1.0 — MVP 核心功能与魔搭托管基础版（2026-12-08）

### 1. 基线与协作状态
- **初始基线 Commit**：`bfd8199`（tag: `v0.0.0-baseline`，纳入 `GEMINI.md` 与 `.agents/plugins/codex-bridge`）
- **Codex MCP 工具验证**：已通过 `codex-bridge_codex-bridge` 的 `codex` 工具完成只读健康检查（返回 `CODEX_READY`），全部代码编写由 Codex 在 `E:\MCP` 边界内完成，由 Antigravity 完成架构设计、代码审查、依赖配置与测试验收。

### 2. 本轮改动详情
- **工程打包与跨平台配置**：
  - 新增 `pyproject.toml`（`hatchling` 构建，`china-fund-mcp` CLI 入口，兼容 Python `>=3.10`，支持 PyPI 发布与 `uvx china-fund-mcp` 启动；明确锁定 `mcp>=1.8.0,<2.0.0` 避免 pip 解析 v2 回溯污染）。
  - 新增 `.gitignore` 与完整中文文档 `README.md`（含本地 `stdio`、魔搭社区 MCP 广场 `streamable-http` 部署与环境变量说明）。
- **核心架构与工具实现（`src/china_fund_mcp/`）**：
  - `config.py` / `cache.py`：统一 `stderr` 日志与线程安全内存 `TTLCache`（避免污染 MCP `stdio` 标准输出）。
  - `analytics.py`：纯计算引擎，实现 6 位基金代码校验（含全角与前导零）、A/C/E/I 份额费率提示、基金大类识别、近 1/3/5 年历史分位点、最大回撤（含峰谷日期）、阶段收益率（1w/1m/3m/6m/1y/3y/ytd）、年化波动率与简化夏普比率。
  - `providers/fund_provider.py`：
    - `search_fund`：在代码层完成关键词多词匹配、多周期排序（默认近 1 年降序）与截取，并附带自定义参数与 6 位代码精确查询提示。
    - `get_fund_position`：整合基金基本信息（多接口降级补齐）、最新净值与多维风险指标，并兼容货币基金七日年化收益率特征。
    - `get_fund_holdings`：自动回溯最新季报前十大重仓股，支持 A 股行情快照补全与限流优雅降级；针对黄金/商品/ETF联接/债券等非股票直投基金提供底层资产说明与债券持仓补充；强制标注季报披露滞后性。
  - `providers/news_provider.py`：`get_financial_news` 默认使用免 Key 公开财经源（东财个股/全球财经、财联社电报）进行关键词过滤、URL/标题去重与时间倒序截取，并可选支持 `TAVILY_API_KEY` / `BOCHA_API_KEY` 增强源。
  - `prompts.py`：内置 `fund_analysis_guide`（六步专业金融分析框架）与 `fund_comparison_guide`，植入严格合规约束（禁用非法荐股表述，强制附带“以上内容仅供参考，不构成投资建议。”）。
  - `server.py` / `__main__.py`：基于 `FastMCP` 注册 4 工具 + 2 Prompt，内置 `_ProtocolStdout` 保护 `stdio` 二进制协议流，命令行支持 `--transport stdio|streamable-http|sse --host --port`。
- **单元测试套件（`tests/`）**：
  - `tests/test_analytics.py`、`tests/test_providers.py`、`tests/test_server.py`，共 46 个测试用例。

### 3. 测试与验收结果
- **单元测试**：`E:\MCP\.venv\Scripts\pytest.exe -v` → **46 passed in 0.91s**（零失败、零警告）。
- **MCP 协议联调（stdio）**：通过 `mcp.client.stdio` 启动 `china-fund-mcp.exe --transport stdio`，真实完成 `initialize`、`list_tools`（4 个工具）、`list_prompts`（2 个 Prompt）与 `get_prompt("fund_analysis_guide")` 握手验证，合规免责声明完整且无 stdout 污染。
- **真实联网 AkShare 端到端探活**：
  - `search_fund("黄金", limit=3)`：命中 33 只基金，按近 1 年收益率降序返回前 3 只，提示语完整。
  - `get_fund_position("000216")`：正常返回华安黄金ETF联接A 最新净值、近 1 年分位点、最大回撤与阶段收益率。
  - `get_fund_holdings("000216")`：正确识别 `commodity_gold`，优雅说明黄金现货合约与目标 ETF 底层资产。
  - `get_fund_holdings("110011")`：正确返回易方达优质精选混合（QDII）A `2026Q3` 前 10 大重仓股；东财全市场行情触发 `Push2RateLimitError` 时优雅降级保留重仓明细。
  - `get_financial_news("黄金", limit=3)`：免 Key 公开源全部正常拉取并筛选去重返回 3 条相关国内外黄金财经新闻。

### 4. 发现的可优化点与下一步计划
1. **分类细节优化**：实测 `000216` 数据源返回类型为 `"商品型-非QDII"`，当前正则匹配 `"QDII"` 时未排除 `"非QDII"` 前缀，导致多出一条汇率风险提示；下一轮迭代中可优化正则 `(?<!非)QDII`。
2. **重仓股行情限流优化**：`stock_zh_a_spot_em` 偶发 `Push2RateLimitError`，且 QDII 基金重仓含港股/美股（如 `00883`）；后续可增加轻量单股/多股行情补充源（支持 A 股与港股）以提升重仓股行情命中率。
3. **环境变量兼容与打包验证**：可在 `config.py` 中同时兼容 `CHINA_FUND_MCP_CACHE_TTL` / `CACHE_TTL_SECONDS`，并执行 `python -m build` 验证 sdist/wheel 打包及 `streamable-http` 端点端到端探活，准备上传 PyPI 与魔搭社区 MCP 广场。

---

## v0.1.1 — 公开文档润色（2026-12-08）

### 1. 本轮改动详情
- **重写 `README.md`**（由 Codex 完成、Antigravity 审查）：移除内部开发备注与口吻，重写为面向 GitHub 开源社区与魔搭 MCP 广场用户的专业项目文档，完整覆盖核心特性、4 个工具参数清单、2 个内置 Prompt、快速开始（`uvx` / 源码安装 / CLI 参数）、本地 `stdio` 与远程 `streamable-http` 客户端配置、4 个有效环境变量及免责声明。

### 2. 验收结果
- 对照 `pyproject.toml`、`config.py`、`server.py` 核验所有参数、默认值与环境变量名称均一致，两段 JSON 配置均合法，且仅修改 `README.md`，无越界改动。

