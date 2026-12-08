"""公募基金检索、净值分析和季报持仓。"""

import logging
import math
import re
from datetime import datetime, timedelta, timezone
from unicodedata import normalize

import akshare as ak
import pandas as pd

from ..analytics import calculate_nav_metrics, classify_fund_type, detect_share_class, normalize_fund_code
from ..cache import TTLCache
from ..config import DISCLAIMER, get_settings

_LOG = logging.getLogger(__name__)
_CACHE = TTLCache(ttl=get_settings().cache_ttl)
_CHINA_TZ = timezone(timedelta(hours=8))
_CODE = ("基金代码", "代码", "fund_code", "code")
_NAME = ("基金简称", "基金名称", "基金全称", "名称", "fund_name", "name")
_DATE = ("净值日期", "日期", "净值时间", "date")
_UNIT_NAV = ("单位净值", "最新净值", "净值", "unit_nav", "nav")
_ACC_NAV = ("累计净值", "累计单位净值", "accumulated_nav", "cumulative_nav", "nav")
_YIELD = ("7日年化收益率", "七日年化收益率", "7日年化", "七日年化", "seven_day_yield_pct")
_RETURNS = {
    "1w": ("近1周", "近一周", "近1星期"),
    "1m": ("近1月", "近1个月", "近一月"),
    "3m": ("近3月", "近3个月", "近三月"),
    "6m": ("近6月", "近6个月", "近六月"),
    "1y": ("近1年", "近一年"),
    "3y": ("近3年", "近三年"),
    "ytd": ("今年来", "今年以来", "年初至今"),
}
_INFO = {
    "fund_name": _NAME,
    "fund_type": ("基金类型", "基金类别", "类型", "fund_type"),
    "fund_manager": ("基金经理", "基金经理人", "基金经理姓名", "fund_manager"),
    "fund_company": ("基金公司", "基金管理人", "管理人", "基金管理公司", "fund_company"),
    "inception_date": ("成立时间", "成立日期", "成立日", "成立日期/规模", "inception_date"),
    "fund_size": ("最新规模", "净资产规模", "规模", "资产规模", "fund_size"),
    "tracking_target": ("跟踪标的", "跟踪指数", "tracking_target"),
}


def _fetch(endpoint: str, **params: str) -> pd.DataFrame:
    def load() -> pd.DataFrame:
        frame = getattr(ak, endpoint)(**params)
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("期望 AkShare 返回 DataFrame")
        return frame

    try:
        return _CACHE.get_or_set((endpoint, tuple(sorted(params.items()))), load)
    except Exception as exc:
        _LOG.warning("AkShare %s 请求失败（%s）", endpoint, type(exc).__name__)
        return pd.DataFrame()


def _key(value: object) -> str:
    return normalize("NFKC", str(value)).strip().casefold()


def _rows(frame: pd.DataFrame) -> list[dict]:
    return frame.rename(columns=_key).to_dict("records")


def _pick(row: dict, *aliases: str) -> str | None:
    for alias in aliases:
        value = row.get(_key(alias))
        if not pd.api.types.is_scalar(value) or pd.isna(value):
            continue
        value = str(value).strip()
        if value.casefold() not in {"", "-", "--", "—", "暂无", "暂无数据", "nan", "none", "n/a", "<na>"}:
            return value
    return None


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        result = float(normalize("NFKC", value).replace(",", "").rstrip("%"))
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def _date(value: str | None) -> str | None:
    if value:
        value = re.split(r"\s+/\s+", value, maxsplit=1)[0]
        value = value.replace("年", "-").replace("月", "-").replace("日", "")
    parsed = pd.to_datetime(value, errors="coerce")
    return parsed.date().isoformat() if pd.notna(parsed) else None


def _fund_code(row: dict) -> str | None:
    value = _pick(row, *_CODE)
    if value and re.fullmatch(r"[0-9]{1,6}(?:\.0+)?", value):
        return value.split(".")[0].zfill(6)
    return None


def _rank_rows() -> list[dict]:
    return _rows(_fetch("fund_open_fund_rank_em", symbol="全部"))


def _name_rows() -> list[dict]:
    return _rows(_fetch("fund_name_em"))


def search_fund(keyword: str, sort_by: str = "1y", order: str = "desc", limit: int = 10) -> dict:
    if not isinstance(keyword, str):
        raise ValueError("keyword 须为字符串")
    keyword = keyword.strip()
    if not keyword:
        raise ValueError("keyword 不能为空")
    if not isinstance(sort_by, str) or sort_by not in _RETURNS:
        raise ValueError("sort_by 必须为 1w/1m/3m/6m/1y/3y/ytd")
    if order not in ("desc", "asc"):
        raise ValueError("order 必须为 desc 或 asc")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit 必须为 1 到 50 的整数")

    rows = [row for row in _rank_rows() if _fund_code(row) and _pick(row, *_NAME)]
    source = "东方财富开放式基金排行"
    if not rows:
        rows = _name_rows()
        source = "东方财富基金名录，收益与净值字段可能缺失" if rows else "基金数据暂不可用"

    words = _key(keyword).split()
    matches = {}
    for row in rows:
        code, name = _fund_code(row), _pick(row, *_NAME)
        if not code or not name or code in matches:
            continue
        if not all(word in code or word in _key(name) for word in words):
            continue
        matches[code] = {
            "fund_code": code,
            "fund_name": name,
            "date": _date(_pick(row, *_DATE)),
            "nav": _number(_pick(row, *_UNIT_NAV)),
            "daily_growth_pct": _number(_pick(row, "日增长率", "日涨幅", "daily_growth_pct")),
            "share_class": detect_share_class(name),
            **{
                f"return_{period}": _number(_pick(row, *aliases, f"return_{period}"))
                for period, aliases in _RETURNS.items()
            },
        }

    field = f"return_{sort_by}"
    with_returns = [item for item in matches.values() if item[field] is not None]
    with_returns.sort(key=lambda item: item[field], reverse=order == "desc")
    items = (with_returns + [item for item in matches.values() if item[field] is None])[:limit]
    return {
        "query": {"keyword": keyword, "sort_by": sort_by, "order": order, "limit": limit},
        "total_matched": len(matches),
        "returned_count": len(items),
        "items": items,
        "data_source": source,
        "usage_tip": (
            "当前默认按近一年收益率降序展示结果；您可自定义时间范围"
            "（sort_by 支持 1w/1m/3m/6m/1y/3y/ytd）、返回数量（limit）"
            "和升降序排序（order 支持 desc/asc），且推荐使用 6 位基金代码进行精确查询。"
        ),
        "disclaimer": DISCLAIMER,
    }


def _basic_info(code: str, *, include_details: bool = True) -> dict:
    rows = _rows(_fetch("fund_individual_basic_info_xq", symbol=code))
    info = {field: None for field in _INFO}

    def merge(row: dict) -> None:
        for field, aliases in _INFO.items():
            if info[field] is None:
                info[field] = _pick(row, *aliases)

    if rows:
        merge(rows[0])
        pairs = {}
        for row in rows:
            label = _pick(row, "item", "项目", "指标", "名称")
            if label:
                pairs[_key(label)] = _pick(row, "value", "值", "内容")
        merge(pairs)
    required = ("fund_name", "fund_type", "fund_manager", "fund_company", "inception_date", "fund_size")
    if not include_details:
        required = ("fund_name", "fund_type")
    if any(info[field] is None for field in required):
        merge(next((row for row in _name_rows() if _fund_code(row) == code), {}))
    if any(info[field] is None for field in required):
        merge(next((row for row in _rank_rows() if _fund_code(row) == code), {}))
    if any(info[field] is None for field in required):
        rows = _rows(_fetch("fund_overview_em", symbol=code))
        if rows:
            merge(rows[0])
    info["inception_date"] = _date(info["inception_date"])
    return info


def _history(frame: pd.DataFrame, fields: tuple, *, positive: bool = True) -> pd.DataFrame:
    records = [
        {"date": _pick(row, *_DATE), "nav": _number(_pick(row, *fields))}
        for row in _rows(frame)
    ]
    history = pd.DataFrame(records, columns=["date", "nav"])
    history["date"] = pd.to_datetime(history["date"], format="mixed", errors="coerce", utc=True)
    history["nav"] = pd.to_numeric(history["nav"], errors="coerce")
    history = history.dropna()
    if positive:
        history = history.loc[history["nav"] > 0]
    return history.drop_duplicates("date", keep="last").sort_values("date")


def _latest(history: pd.DataFrame) -> tuple[float | None, str | None]:
    if history.empty:
        return None, None
    row = history.iloc[-1]
    return float(row["nav"]), row["date"].date().isoformat()


def get_fund_position(fund_code: str) -> dict:
    code = normalize_fund_code(fund_code)
    info = _basic_info(code)
    classification = classify_fund_type(info["fund_type"] or "", info["fund_name"] or "")
    money_market = classification["category"] == "money_market"
    endpoint = "fund_open_fund_info_em"
    accumulated = pd.DataFrame()
    if not money_market:
        accumulated = _history(_fetch(endpoint, symbol=code, indicator="累计净值走势"), _ACC_NAV)
    unit = _history(_fetch(endpoint, symbol=code, indicator="单位净值走势"), _UNIT_NAV)
    unit_nav, unit_date = _latest(unit)
    if unit_nav is None:
        rank = next((row for row in _rank_rows() if _fund_code(row) == code), {})
        unit_nav = _number(_pick(rank, *_UNIT_NAV))
        unit_date = _date(_pick(rank, *_DATE)) if unit_nav is not None else None

    basis = "累计净值" if not accumulated.empty else "单位净值"
    history = unit if accumulated.empty else accumulated
    metrics = {
        "latest_nav": None, "latest_nav_date": None,
        "sample_start_date": None, "sample_end_date": None,
        "nav_percentiles": {}, "period_returns_pct": {}, "max_drawdowns": {},
        "annualized_volatility_pct": {}, "sharpe_ratios": {}, "risk_free_rate_pct": None,
    }
    seven_day_yield, yield_date = None, None
    if money_market or history.empty:
        money_endpoint = (
            "fund_money_yield_hist_em" if hasattr(ak, "fund_money_yield_hist_em") else "fund_money_fund_info_em"
        )
        rates = _history(_fetch(money_endpoint, symbol=code), _YIELD, positive=False)
        if rates.empty:
            rates = _history(
                _fetch(endpoint, symbol=code, indicator="七日年化收益率"), _YIELD, positive=False
            )
        seven_day_yield, yield_date = _latest(rates)
    if money_market or seven_day_yield is not None:
        basis = None
        note = "货币基金单位净值通常维持在固定面值（常见为 1 元），收益通常通过万份收益和七日年化收益率披露。净值历史指标不适用。"
        if seven_day_yield is None:
            note += " 暂未获取到七日年化收益率。"
    elif history.empty:
        basis = None
        note = "暂未获取到有效历史净值，无法计算历史指标。"
    else:
        metrics = calculate_nav_metrics(history)
        note = f"历史指标基于{basis}计算，百分比字段以百分数表示。各窗口显示实际样本，缺少期初参照的收益留空。"
        if basis == "单位净值":
            note += " 累计净值暂不可用，现金分红或拆分可能影响单位净值计算结果。"
        else:
            note += " 累计净值指标为历史近似值，未按红利再投资复权。"
    if unit_nav is None:
        note += " 暂未获取到最新单位净值。"

    return {
        "fund_code": code,
        **info,
        "basic_info": {"fund_code": code, **info},
        "classification": classify_fund_type("货币型", info["fund_name"] or "")
        if seven_day_yield is not None else classification,
        "share_class": detect_share_class(info["fund_name"] or ""),
        "latest_unit_nav": unit_nav,
        "latest_unit_nav_date": unit_date,
        "nav_basis": basis,
        **metrics,
        "seven_day_yield_pct": seven_day_yield,
        "seven_day_yield_date": yield_date,
        "data_note": note,
        "disclaimer": DISCLAIMER,
    }


def _quarter(label: str | None, year: int) -> tuple[int, int] | None:
    if not label:
        return None
    label = _key(label)
    year_match = re.search(r"(?<!\d)(20\d{2})(?!\d)", label)
    year = int(year_match[1]) if year_match else year
    quarter = re.search(r"q\s*([1-4])|([1-4一二三四])\s*(?:季度|季报)", label)
    if quarter:
        return year, "1234一二三四".index(quarter[1] or quarter[2]) % 4 + 1
    date = re.search(r"20\d{2}[-/.](\d{1,2})[-/.]\d{1,2}", label)
    if date and 1 <= int(date[1]) <= 12:
        return year, (int(date[1]) - 1) // 3 + 1
    if "半年" in label or "中报" in label:
        return year, 2
    if "年度报告" in label or "年报" in label:
        return year, 4
    return None


def _latest_holdings(code: str, *, bond: bool = False) -> tuple[list[dict], str | None]:
    endpoint = "fund_portfolio_bond_hold_em" if bond else "fund_portfolio_hold_em"
    asset = "债券" if bond else "股票"
    prefix = "bond" if bond else "stock"
    current_year = datetime.now(_CHINA_TZ).year
    for year in range(current_year, current_year - 3, -1):
        groups = {}
        for row in _rows(_fetch(endpoint, symbol=code, date=str(year))):
            asset_code = _pick(row, f"{asset}代码", "证券代码", "代码", f"{prefix}_code")
            name = _pick(row, f"{asset}名称", "证券名称", "名称", f"{prefix}_name")
            quarter = _quarter(_pick(row, "季度", "报告季度", "报告期", "截止日期", "report_quarter"), year)
            if not asset_code or not quarter:
                continue
            if not bond and re.fullmatch(r"[0-9]{6}\.0+", asset_code):
                asset_code = asset_code.split(".")[0]
            label = f"{quarter[0]}Q{quarter[1]}"
            weight = _number(_pick(row, "占净值比例", "占净值比例(%)", "占基金净值比", "weight_pct"))
            item = {
                f"{prefix}_code": asset_code,
                f"{prefix}_name": name,
                "weight_pct": weight,
                "market_value_10k_cny": _number(_pick(row, "持仓市值", "持仓市值(万元)", "市值")),
                "report_quarter": label,
            }
            if not bond:
                item["shares_10k"] = _number(_pick(row, "持股数", "持股数(万股)", "持股数量"))
                item["market_data"] = None
            rank = _number(_pick(row, "序号", "排名", "rank"))
            groups.setdefault(quarter, []).append((item, rank))
        if groups:
            latest = groups[max(groups)]
            latest.sort(key=lambda entry: (
                entry[0]["weight_pct"] is None,
                -(entry[0]["weight_pct"] or 0),
                entry[1] if entry[1] is not None else math.inf,
            ))
            items = [item for item, _ in latest[:10]]
            return items, items[0]["report_quarter"]
    return [], None


def _enrich_market(items: list[dict]) -> str:
    if not items:
        return "暂无股票重仓明细可补充行情。"
    quotes = {}
    for row in _rows(_fetch("stock_zh_a_spot_em")):
        code = _fund_code(row)
        if code:
            quote = {
                "price": _number(_pick(row, "最新价", "现价", "price")),
                "change_pct": _number(_pick(row, "涨跌幅", "涨跌幅(%)", "change_pct")),
                "pe": _number(_pick(row, "市盈率-动态", "市盈率(动态)", "动态市盈率", "市盈率")),
                "pb": _number(_pick(row, "市净率", "pb")),
            }
            if any(value is not None for value in quote.values()):
                quotes[code] = quote
    if not quotes:
        return "A 股行情暂不可用，已保留季报披露的股票重仓明细。"
    matched = 0
    for item in items:
        code = re.sub(r"\.(?:SH|SZ|BJ)$", "", item["stock_code"], flags=re.IGNORECASE)
        item["market_data"] = quotes.get(code)
        matched += item["market_data"] is not None
    return f"已匹配 {matched}/{len(items)} 只股票的东方财富 A 股行情快照，未匹配的行情留空。"


def get_fund_holdings(fund_code: str) -> dict:
    code = normalize_fund_code(fund_code)
    info = _basic_info(code, include_details=False)
    classification = classify_fund_type(info["fund_type"] or "", info["fund_name"] or "")
    stocks, stock_quarter = _latest_holdings(code)
    bonds, bond_quarter = [], None
    if not stocks and classification["category"] in {
        "bond", "money_market", "fof", "commodity_gold", "index_etf_feeder"
    } and classification["is_non_direct_equity"]:
        bonds, bond_quarter = _latest_holdings(code, bond=True)
    note = classification["underlying_assets_note"]
    if not stocks:
        note = "在回溯范围内暂未取得股票重仓记录。 " + note
    if info["tracking_target"]:
        note += f" 数据源列示的跟踪标的为 {info['tracking_target']}。"
    return {
        "fund_code": code,
        **info,
        **classification,
        "classification": classification,
        "report_quarter": stock_quarter or bond_quarter,
        "bond_report_quarter": bond_quarter,
        "stock_holdings": stocks,
        "bond_holdings": bonds,
        "holdings_note": note,
        "market_data_note": _enrich_market(stocks),
        "disclosure_lag_notice": (
            "公募基金重仓股数据来自定期季度报告（通常在季度结束后 15 个工作日内披露），"
            "存在一定滞后性，不代表当前实时持仓。"
        ),
        "disclaimer": DISCLAIMER,
    }
