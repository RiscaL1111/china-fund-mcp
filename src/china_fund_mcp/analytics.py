"""基金代码、分类与历史净值计算。"""

import re
from typing import Any
from unicodedata import normalize

import numpy as np
import pandas as pd

RISK_FREE_RATE = 0.02
TRADING_DAYS = 252


def normalize_fund_code(code: str) -> str:
    if isinstance(code, str):
        code = normalize("NFKC", code).strip()
        if re.fullmatch(r"[0-9]{6}", code):
            return code
    raise ValueError("基金代码须为 6 位数字，请保留前导零，例如 000001。")


def detect_share_class(name: str) -> str:
    name = normalize("NFKC", name).strip().upper()
    match = re.search(
        r"(?<![A-Z])([ACEI])\s*(?:类)?\s*\)?\s*(?:\(?\s*(?:人民币|美元|港币|港元)\s*\)?)?$", name
    )
    tips = {
        "A": "A 类：通常收取申购费，较适合中长期持有，具体费率以基金公告为准。",
        "C": "C 类：通常免申购费并按日计提销售服务费，较适合中短期持有。",
        "E": "E 类：常为特定销售渠道份额，费率以招募说明书为准。",
        "I": "I 类：可能设有投资者资格或申购门槛，费率以招募说明书为准。",
    }
    return tips[match[1]] if match else "未标注：请查阅招募说明书确认份额类别及费率。"


def classify_fund_type(fund_type: str, fund_name: str) -> dict[str, Any]:
    fund_type = normalize("NFKC", fund_type).upper()
    text = f"{fund_type} {normalize('NFKC', fund_name).upper()}"
    feeder = "联接" in text or "连接" in text
    equity_theme = bool(re.search(r"(?:黄金|白银|原油|商品)(?:产业|矿业|行业|股票)|产业股票", text))
    rules = (
        ("fof", r"FOF|基金中基金", True, "主要持有其他基金份额，需查阅子基金配置。"),
        ("money_market", r"货币型|货币市场|货币", True, "主要持有现金、存款、回购及短期债券等货币市场工具。"),
        ("commodity_gold", r"黄金|上海金|白银|商品|原油|期货", True,
         "底层资产可能涉及黄金现货合约（如上海金）、商品期货或相关基金，具体以跟踪标的为准。"),
        ("index_etf_feeder", r"联接|连接", True, "主要持有目标 ETF 份额，需查阅目标 ETF 的指数及成分资产。"),
        ("qdii", r"QDII|合格境内机构投资者", False, "投资境外资产，持仓可能包含股票、债券或基金份额，并有汇率风险。"),
        ("bond", r"债券|纯债|短债|中短债|信用债|利率债|可转债|转债|政金债", True,
         "底层以债券组合为主，偏债或可转债策略的具体股票敞口以公告为准。"),
        ("index_etf_feeder", r"ETF|指数|被动", False, "跟踪指定指数，成分资产与跟踪方式以产品文件为准。"),
        ("hybrid", r"混合|灵活配置|偏股|偏债", False, "可配置股票、债券等资产，实际配置随策略和报告期变化。"),
        ("equity_active", r"股票", False, "主动权益策略主要直接投资股票，需查阅股票组合和行业分布。"),
    )
    for category, pattern, indirect, note in rules:
        if category == "commodity_gold" and equity_theme:
            continue
        if re.search(pattern, text):
            if category == "commodity_gold" and feeder:
                note += " 联接份额主要持有目标 ETF。"
            if "QDII" in text and category in {"commodity_gold", "index_etf_feeder", "fof"}:
                note += " 境外投资还涉及汇率风险。"
            return {"category": category, "is_non_direct_equity": indirect, "underlying_assets_note": note}
    return {
        "category": "other",
        "is_non_direct_equity": None,
        "underlying_assets_note": "请查阅招募说明书及定期报告确认底层资产和投资方式。",
    }


def _date(value: pd.Timestamp) -> str:
    return value.date().isoformat()


def _coverage(series: pd.Series, cutoff: pd.Timestamp, end: pd.Timestamp, complete: bool) -> dict[str, Any]:
    return {
        "start_date": _date(series.index[0]),
        "end_date": _date(end),
        "span_days": (end - series.index[0]).days,
        "requested_start_date": _date(cutoff),
        "is_full_period": complete,
        "sample_count": len(series),
    }


def _max_drawdown(series: pd.Series) -> dict[str, Any]:
    drawdowns = series / series.cummax() - 1
    trough = drawdowns.idxmin()
    peak = series.loc[:trough].idxmax()
    return {
        "drawdown_pct": float(drawdowns.loc[trough] * 100),
        "peak_date": _date(peak),
        "trough_date": _date(trough),
    }


def calculate_nav_metrics(
    df: pd.DataFrame, date_col: str = "date", nav_col: str = "nav"
) -> dict[str, Any]:
    """以最新有效日期为基准计算指标，百分比字段使用百分数。"""
    if date_col not in df or nav_col not in df:
        raise ValueError("历史净值缺少日期列或净值列。")
    dates = pd.to_datetime(df[date_col].astype(str), format="mixed", errors="coerce", utc=True)
    nav = pd.to_numeric(df[nav_col], errors="coerce")
    clean = pd.DataFrame({"date": dates.dt.tz_convert(None).dt.normalize(), "nav": nav}).dropna()
    clean = clean.loc[np.isfinite(clean["nav"]) & (clean["nav"] > 0)]
    if clean.empty:
        raise ValueError("历史净值中没有有效的正净值记录。")
    series = clean.drop_duplicates("date", keep="last").set_index("date")["nav"].sort_index()
    start, end = series.index[[0, -1]]
    latest = float(series.iloc[-1])
    offsets = {
        "1w": pd.DateOffset(weeks=1), "1m": pd.DateOffset(months=1),
        "3m": pd.DateOffset(months=3), "6m": pd.DateOffset(months=6),
        "1y": pd.DateOffset(years=1), "3y": pd.DateOffset(years=3),
    }
    cutoffs = {period: end - offset for period, offset in offsets.items()}
    cutoffs["ytd"] = end.replace(month=1, day=1) - pd.Timedelta(days=1)
    returns = {}
    for period, cutoff in cutoffs.items():
        baseline = series.loc[:cutoff]
        returns[period] = float((latest / baseline.iloc[-1] - 1) * 100) if not baseline.empty else None

    percentiles = {}
    drawdowns = {"since_inception": {**_max_drawdown(series), "start_date": _date(start), "end_date": _date(end)}}
    volatility = {}
    sharpe = {}
    for years in (1, 3, 5):
        period = f"{years}y"
        cutoff = end - pd.DateOffset(years=years)
        window = series.loc[cutoff:]
        coverage = _coverage(window, cutoff, end, start <= cutoff)
        high = float(window.max())
        percentiles[period] = {
            **coverage,
            "percentile_pct": float(window.le(latest).mean() * 100),
            "min_nav": float(window.min()),
            "max_nav": high,
            "drawdown_from_high_pct": (latest / high - 1) * 100,
        }
        if years == 5:
            continue
        drawdowns[period] = {**coverage, **_max_drawdown(window)}
        daily = window.pct_change().dropna()
        annual_std = float(daily.std(ddof=1) * np.sqrt(TRADING_DAYS)) if len(daily) >= 2 else None
        volatility[period] = annual_std * 100 if annual_std is not None else None
        sharpe[period] = (
            float((daily.mean() * TRADING_DAYS - RISK_FREE_RATE) / annual_std)
            if annual_std and not np.isclose(annual_std, 0.0)
            else None
        )
    return {
        "latest_nav": latest,
        "latest_nav_date": _date(end),
        "sample_start_date": _date(start),
        "sample_end_date": _date(end),
        "nav_percentiles": percentiles,
        "period_returns_pct": returns,
        "max_drawdowns": drawdowns,
        "annualized_volatility_pct": volatility,
        "sharpe_ratios": sharpe,
        "risk_free_rate_pct": RISK_FREE_RATE * 100,
    }
