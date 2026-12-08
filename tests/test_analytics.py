from math import sqrt
from statistics import mean, stdev

import pandas as pd
import pytest

from china_fund_mcp.analytics import (
    calculate_nav_metrics,
    classify_fund_type,
    detect_share_class,
    normalize_fund_code,
)


@pytest.mark.parametrize("code", ["000001", "　０００００１　"])
def test_normalize_fund_code_preserves_leading_zeros(code):
    assert normalize_fund_code(code) == "000001"


@pytest.mark.parametrize("code", ["00001", "0000001", "00A001", ""])
def test_normalize_fund_code_rejects_invalid_codes(code):
    with pytest.raises(ValueError, match="6 位数字"):
        normalize_fund_code(code)


@pytest.mark.parametrize(
    ("name", "expected_prefix"),
    [
        ("示例基金A", "A 类："),
        ("示例基金（Ｃ类）", "C 类："),
        ("示例基金E类", "E 类："),
        ("示例基金（I）", "I 类："),
        ("示例基金ETF", "未标注："),
    ],
)
def test_detect_share_class(name, expected_prefix):
    assert detect_share_class(name).startswith(expected_prefix)


@pytest.mark.parametrize(
    ("fund_type", "name", "category", "non_direct_equity", "asset"),
    [
        ("指数型", "黄金ETF联接A", "commodity_gold", True, "目标 ETF"),
        ("债券型", "示例纯债A", "bond", True, "债券组合"),
        ("货币型", "示例货币A", "money_market", True, "存款"),
        ("股票型", "示例宽基ETF", "index_etf_feeder", False, "指定指数"),
        ("股票型", "示例主动股票A", "equity_active", False, "直接投资股票"),
    ],
)
def test_classify_fund_type(fund_type, name, category, non_direct_equity, asset):
    result = classify_fund_type(fund_type, name)

    assert result["category"] == category
    assert result["is_non_direct_equity"] is non_direct_equity
    assert asset in result["underlying_assets_note"]


@pytest.fixture
def nav_history():
    return pd.DataFrame(
        [
            ("2020-01-10", 0.8),
            ("2022-01-10", 2.0),
            ("2023-01-10", 1.0),
            ("2024-01-10", 1.25),
            ("2024-07-10", 1.24),
            ("2024-10-10", 1.21),
            ("2024-12-10", 1.15),
            ("2024-12-31", 1.2),
            ("2025-01-02", 1.1),
            ("2025-01-08", 1.5),
            ("2025-01-09", 1.2),
            ("2025-01-10", 1.32),
        ],
        columns=["date", "nav"],
    )


def test_calculate_nav_metrics(nav_history):
    result = calculate_nav_metrics(nav_history)

    assert result["latest_nav_date"] == "2025-01-10"
    assert result["latest_nav"] == pytest.approx(1.32)
    for period, at_or_below, total in [("1y", 8, 9), ("3y", 9, 11), ("5y", 10, 12)]:
        window = result["nav_percentiles"][period]
        assert window["is_full_period"] is True
        assert window["sample_count"] == total
        assert window["percentile_pct"] == pytest.approx(100 * at_or_below / total)

    baselines = {
        "1w": 1.1, "1m": 1.15, "3m": 1.21, "6m": 1.24, "1y": 1.25, "3y": 2.0, "ytd": 1.2,
    }
    expected_returns = {period: (1.32 / nav - 1) * 100 for period, nav in baselines.items()}
    assert result["period_returns_pct"] == pytest.approx(expected_returns)

    for period in ("3y", "since_inception"):
        drawdown = result["max_drawdowns"][period]
        assert drawdown["drawdown_pct"] == pytest.approx(-50.0)
        assert drawdown["peak_date"] == "2022-01-10"
        assert drawdown["trough_date"] == "2023-01-10"

    drawdown_1y = result["max_drawdowns"]["1y"]
    assert drawdown_1y["drawdown_pct"] == pytest.approx(-20.0)
    assert drawdown_1y["peak_date"] == "2025-01-08"
    assert drawdown_1y["trough_date"] == "2025-01-09"

    changes_1y = [-1 / 125, -3 / 124, -6 / 121, 5 / 115, -1 / 12, 4 / 11, -0.2, 0.1]
    for period, changes in [("1y", changes_1y), ("3y", [-0.5, 0.25, *changes_1y])]:
        annual_volatility = stdev(changes) * sqrt(252)
        assert result["annualized_volatility_pct"][period] == pytest.approx(annual_volatility * 100)
        assert result["sharpe_ratios"][period] == pytest.approx(
            (mean(changes) * 252 - 0.02) / annual_volatility
        )


def test_calculate_nav_metrics_with_incomplete_history(nav_history):
    result = calculate_nav_metrics(nav_history.tail(9))

    assert result["nav_percentiles"]["1y"]["is_full_period"] is True
    for period in ("3y", "5y"):
        window = result["nav_percentiles"][period]
        assert window["is_full_period"] is False
        assert window["sample_count"] == 9
        assert window["start_date"] == "2024-01-10"
        assert window["percentile_pct"] == pytest.approx(800 / 9)

    assert result["max_drawdowns"]["3y"]["is_full_period"] is False
    assert result["period_returns_pct"]["3y"] is None
