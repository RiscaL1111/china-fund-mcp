from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from china_fund_mcp.config import DISCLAIMER
from china_fund_mcp.providers import fund_provider as funds
from china_fund_mcp.providers import news_provider as news


@pytest.fixture(autouse=True)
def isolate_sources(monkeypatch):
    monkeypatch.setattr(funds, "ak", SimpleNamespace())
    monkeypatch.setattr(news, "ak", SimpleNamespace())
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("BOCHA_API_KEY", raising=False)
    funds._CACHE.clear()
    news._CACHE.clear()
    yield
    funds._CACHE.clear()
    news._CACHE.clear()


def stub(monkeypatch, provider, endpoint, fetch):
    monkeypatch.setattr(provider.ak, endpoint, fetch, raising=False)


def fail(**kwargs):
    raise RuntimeError("upstream unavailable")


def fund_info(name, kind):
    pairs = {
        "基金名称": name, "基金类型": kind, "基金经理": "张三",
        "基金公司": "测试基金", "成立时间": "2020-01-01", "最新规模": "10亿元",
    }
    return pd.DataFrame({"item": list(pairs), "value": list(pairs.values())})


def test_search_and_cache(monkeypatch):
    calls = []

    def ranking(symbol):
        calls.append(symbol)
        return pd.DataFrame({
            "基金代码": ["000001", "000002", "000003", "000004"],
            "基金简称": ["测试ETF A", "测试ETF C", "测试ETF I", "无关债券"],
            "近1年": ["2%", "10%", "--", "100%"],
            "近3月": [8, 3, None, 90],
        })

    stub(monkeypatch, funds, "fund_open_fund_rank_em", ranking)
    desc = funds.search_fund("测试 etf", limit=2)
    assert desc["query"] == {"keyword": "测试 etf", "sort_by": "1y", "order": "desc", "limit": 2}
    assert desc["total_matched"] == 3 and desc["returned_count"] == 2
    assert [item["fund_code"] for item in desc["items"]] == ["000002", "000001"]
    assert desc["items"][0]["return_1y"] == 10
    assert desc["items"][0]["share_class"].startswith("C 类")
    assert desc["items"][0].keys() >= {
        "date", "nav", "daily_growth_pct", "return_1w", "return_1m",
        "return_3m", "return_6m", "return_3y", "return_ytd",
    }
    assert "近一年收益率降序" in desc["usage_tip"] and "6 位基金代码" in desc["usage_tip"]
    asc = funds.search_fund("测试", sort_by="3m", order="asc")
    assert [item["fund_code"] for item in asc["items"]] == ["000002", "000001", "000003"]
    assert funds.search_fund("０００００１")["returned_count"] == 1
    assert calls == ["全部"]


@pytest.mark.parametrize("kwargs", [{"limit": 0}, {"limit": 51}, {"sort_by": "5y"}, {"order": "up"}])
def test_search_validation(kwargs):
    with pytest.raises(ValueError):
        funds.search_fund("测试", **kwargs)


def test_search_fallback(monkeypatch):
    stub(monkeypatch, funds, "fund_open_fund_rank_em", fail)
    stub(monkeypatch, funds, "fund_name_em", lambda: pd.DataFrame({
        "基金代码": ["000001"], "基金简称": ["测试基金"],
    }))
    result = funds.search_fund("000001")
    assert result["items"][0]["return_1y"] is None
    assert "名录" in result["data_source"]


def test_fund_position(monkeypatch):
    stub(monkeypatch, funds, "fund_individual_basic_info_xq", lambda symbol: fund_info("测试混合A", "混合型"))

    def history(symbol, indicator):
        nav = "累计净值" if indicator == "累计净值走势" else "单位净值"
        return pd.DataFrame({"净值日期": ["2023-01-01", "2024-01-01"], nav: [1, 1.3 if nav == "累计净值" else 1.2]})

    stub(monkeypatch, funds, "fund_open_fund_info_em", history)
    result = funds.get_fund_position("000001")
    assert result["fund_name"] == "测试混合A"
    assert result["latest_unit_nav"] == 1.2
    assert result["latest_nav"] == 1.3
    assert result["period_returns_pct"]["1y"] == pytest.approx(30)
    assert result["nav_basis"] == "累计净值"
    assert result["disclaimer"] == DISCLAIMER


def test_position_fills_metadata(monkeypatch):
    stub(monkeypatch, funds, "fund_individual_basic_info_xq", fail)
    stub(monkeypatch, funds, "fund_name_em", lambda: pd.DataFrame(
        [{"基金代码": "000001", "基金简称": "测试股票", "基金类型": "股票型"}]
    ))
    stub(monkeypatch, funds, "fund_open_fund_rank_em", lambda symbol: pd.DataFrame(
        [{"基金代码": "000001", "基金经理": "张三", "单位净值": 1.2, "日期": "2024-01-01"}]
    ))
    stub(monkeypatch, funds, "fund_overview_em", lambda symbol: pd.DataFrame(
        [{"基金管理人": "测试公司", "成立日期/规模": "2020年01月01日 / 1亿份", "净资产规模": "2亿元"}]
    ))
    result = funds.get_fund_position("000001")
    assert result["latest_unit_nav"] == 1.2
    assert result["inception_date"] == "2020-01-01"
    assert result["fund_manager"] == "张三" and result["fund_size"] == "2亿元"


@pytest.mark.parametrize("endpoint", ["fund_money_yield_hist_em", "fund_money_fund_info_em", "indicator"])
def test_money_market_compatibility(monkeypatch, endpoint):
    stub(monkeypatch, funds, "fund_individual_basic_info_xq", lambda symbol: fund_info("测试货币C", "货币型"))
    rates = pd.DataFrame({"净值日期": ["2024-01-01", "2024-01-03"], "7日年化收益率": [1.2, "1.6%"]})
    if endpoint == "indicator":
        def fetch(symbol, indicator):
            return rates if indicator == "七日年化收益率" else pd.DataFrame()

        stub(monkeypatch, funds, "fund_open_fund_info_em", fetch)
    else:
        stub(monkeypatch, funds, endpoint, lambda symbol: rates)
        stub(monkeypatch, funds, "fund_open_fund_info_em", fail)
    result = funds.get_fund_position("000001")
    assert result["seven_day_yield_pct"] == 1.6
    assert result["seven_day_yield_date"] == "2024-01-03"
    assert result["nav_percentiles"] == {}
    assert "固定面值" in result["data_note"]


@pytest.mark.parametrize("has_market", [True, False])
def test_latest_stock_holdings_and_market_fallback(monkeypatch, has_market):
    stub(monkeypatch, funds, "fund_individual_basic_info_xq", lambda symbol: fund_info("测试股票A", "股票型"))
    years = []

    def report(symbol, date):
        years.append(date)
        if len(years) == 1:
            return pd.DataFrame()
        rows = [
            {"股票代码": f"{600000 + index}", "股票名称": f"股票{index}", "占净值比例": index,
             "持股数": 12, "持仓市值": 100, "季度": f"{date}年3季度股票投资明细"}
            for index in range(1, 12)
        ]
        rows.append({"股票代码": "600099", "股票名称": "旧持仓", "季度": f"{date}年2季度", "占净值比例": 99})
        return pd.DataFrame(rows)

    stub(monkeypatch, funds, "fund_portfolio_hold_em", report)
    if has_market:
        stub(monkeypatch, funds, "stock_zh_a_spot_em", lambda: pd.DataFrame(
            [{"代码": "600011", "最新价": 12, "涨跌幅": "1%", "市盈率-动态": 10, "市净率": 2}]
        ))
    else:
        stub(monkeypatch, funds, "stock_zh_a_spot_em", fail)
    result = funds.get_fund_holdings("000001")
    assert result["report_quarter"] == years[-1] + "Q3"
    assert len(result["stock_holdings"]) == 10
    assert result["stock_holdings"][0]["stock_code"] == "600011"
    if has_market:
        assert result["stock_holdings"][0]["market_data"]["pe"] == 10
    else:
        assert result["stock_holdings"][0]["market_data"] is None
        assert "暂不可用" in result["market_data_note"]
    assert "15 个工作日" in result["disclosure_lag_notice"]
    assert "不代表当前实时持仓" in result["disclosure_lag_notice"]
    assert result["disclaimer"] == DISCLAIMER


@pytest.mark.parametrize(
    ("kind", "name", "expected"),
    [("商品型", "黄金ETF联接", "黄金"), ("指数型", "某宽基ETF联接", "目标 ETF"), ("债券型", "某纯债", "债券")],
)
def test_non_equity_holdings(monkeypatch, kind, name, expected):
    stub(monkeypatch, funds, "fund_individual_basic_info_xq", lambda symbol: fund_info(name, kind))
    stub(monkeypatch, funds, "fund_portfolio_hold_em", lambda **kwargs: pd.DataFrame())
    stub(monkeypatch, funds, "fund_portfolio_bond_hold_em", lambda symbol, date: pd.DataFrame([
        {"债券代码": "123456", "债券名称": "测试债", "占净值比例": 9, "季度": f"{date}年1季度债券投资明细"}
    ]) if kind == "债券型" else pd.DataFrame())
    result = funds.get_fund_holdings("000001")
    assert result["stock_holdings"] == []
    assert result["classification"]["is_non_direct_equity"]
    assert expected in result["holdings_note"]
    if kind == "债券型":
        assert result["bond_holdings"][0]["bond_code"] == "123456"


def mock_public_news(monkeypatch):
    stub(monkeypatch, news, "stock_news_em", lambda symbol: pd.DataFrame([
        {"新闻标题": "A股黄金上涨", "新闻内容": "现货带动", "发布时间": "2024-01-01 09:00",
         "新闻链接": "https://example.test/a?utm_source=public"},
        {"新闻标题": "A股科技走高", "发布时间": "2024-01-01 10:00"},
    ]))
    stub(monkeypatch, news, "stock_info_global_cls", lambda: pd.DataFrame([
        {"标题": "美联储观察", "内容": "黄金现货与利率", "发布日期": "2024-01-01", "发布时间": "11:00:00"},
        {"标题": "A股黄金上涨", "内容": "现货带动", "发布日期": "2024-01-01", "发布时间": "08:30:00"},
    ]))
    stub(monkeypatch, news, "stock_news_global_em", lambda: pd.DataFrame([
        {"标题": "A股黄金上涨", "摘要": "现货带动", "发布时间": "2024-01-01 08:00",
         "链接": "https://example.test/a"},
    ]))


def test_public_news_filter_dedup_and_scope(monkeypatch):
    mock_public_news(monkeypatch)
    result = news.get_financial_news("黄金 现货")
    assert [item["title"] for item in result["items"]] == ["美联储观察", "A股黄金上涨"]
    assert result["items"][0]["published_at"] == "2024-01-01T03:00:00+00:00"
    assert result["disclaimer"] == DISCLAIMER
    assert news.get_financial_news("黄金", limit=1, scope="global")["returned_count"] == 1
    domestic = news.get_financial_news("黄金", scope="domestic")
    assert [item["region"] for item in domestic["items"]] == ["domestic"]
    assert "Tavily（未配置，使用公开源）" in result["sources_used"]


def test_news_optional_key_failure_and_success(monkeypatch):
    mock_public_news(monkeypatch)
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-test")
    monkeypatch.setenv("BOCHA_API_KEY", "bocha-test")
    monkeypatch.setenv("HTTP_TIMEOUT_SECONDS", "8.5")

    def post(url, *, headers, json, timeout):
        assert timeout == 8.5
        request = httpx.Request("POST", url)
        if "tavily" in url:
            assert headers["Authorization"] == "Bearer tavily-test"
            raise httpx.ConnectError("offline", request=request)
        assert headers["Authorization"] == "Bearer bocha-test"
        assert json["query"] == "黄金 财经新闻"
        return httpx.Response(200, request=request, json={"code": 200, "data": {"webPages": {"value": [
            {"name": "中国黄金市场动态", "datePublished": "2024-01-02T00:00:00Z", "url": "https://example.test/b"}
        ]}}})

    monkeypatch.setattr(news.httpx, "post", post)
    result = news.get_financial_news("黄金")
    assert result["items"][0]["title"] == "中国黄金市场动态"
    assert result["returned_count"] == 3
    assert "Tavily（请求失败，保留公开源）" in result["sources_used"]
    assert "Bocha" in result["sources_used"]
