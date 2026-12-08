"""检索公开财经快讯，并可通过搜索 API 补充结果。"""

import re
from datetime import timedelta, timezone
from html import unescape
from unicodedata import normalize
from urllib.parse import parse_qsl, urlencode, urlsplit

import akshare as ak
import httpx
import pandas as pd

from ..cache import TTLCache
from ..config import DISCLAIMER, get_settings

_CACHE = TTLCache(ttl=get_settings().cache_ttl)
_CHINA_TZ = timezone(timedelta(hours=8))
_STOCK_CODE = re.compile(r"(?<![0-9])[0-9]{6}(?![0-9])")
_AK_ALIASES = {
    "stock_info_global_cls": "stock_news_global_cls",
    "stock_info_global_em": "stock_news_global_em",
}
_SEARCH_CONTEXT = {"all": "财经新闻", "domestic": "中国财经新闻", "global": "全球财经新闻"}
_DOMESTIC = re.compile(r"中国|国内|沪深|上证|深证|北交所|证监会|人民币|A\s*股|\b(?:China|Chinese|PBOC)\b", re.I)
_GLOBAL = re.compile(
    r"全球|国际|海外|港股|美股|美债|美联储|美国|欧洲|欧央行|日本|纳斯达克|道琼斯|"
    r"\b(?:global|overseas|Fed|ECB|Nasdaq|Europe|Japan|Wall Street)\b", re.I
)


def _text(row: dict, *fields: str) -> str:
    for field in fields:
        value = row.get(field)
        if pd.api.types.is_scalar(value) and pd.notna(value):
            value = unescape(re.sub(r"</?[a-zA-Z][^<>]*>", "", str(value))).strip()
            if value.casefold() not in {"", "-", "--", "nan", "none", "null"}:
                return value
    return ""


def _match_text(value: str) -> str:
    return " ".join(normalize("NFKC", value).casefold().split())


def _region(row: dict, title: str, summary: str, default: str) -> str:
    explicit = _match_text(_text(row, "region", "地区"))
    if explicit in {"domestic", "中国", "国内", "cn"}:
        return "domestic"
    if explicit in {"global", "国际", "海外", "全球"}:
        return "global"
    for text in (title, summary):
        if _GLOBAL.search(text):
            return "global"
        if _DOMESTIC.search(text):
            return "domestic"
    return default


def _published_at(value: str, default_tz: timezone) -> str | None:
    # 缺少日期的快讯无法可靠排序，避免解析器补入当天日期。
    if not re.search(r"[0-9]{4}", value):
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.tz_localize(default_tz)
    return parsed.tz_convert(timezone.utc).isoformat(timespec="seconds")


def _ak_items(endpoint: str, source: str, region: str, **params: str) -> list[dict]:
    def load() -> list[dict]:
        try:
            frame = getattr(ak, endpoint)(**params)
        except Exception:
            alternate = getattr(ak, _AK_ALIASES.get(endpoint, ""), None)
            if alternate is None:
                raise
            frame = alternate(**params)
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("期望 AkShare 返回 DataFrame")

        items = []
        for row in frame.to_dict("records"):
            summary = _text(row, "新闻内容", "摘要", "内容", "summary", "content")
            title = _text(row, "新闻标题", "标题", "title")
            if not title and not summary:
                continue
            date = _text(row, "发布日期", "日期")
            time = _text(row, "发布时间", "时间", "published_at")
            published = f"{date} {time}".strip() if date and not re.search(r"[0-9]{4}", time) else time
            items.append({
                "title": title or summary[:80],
                "summary": summary,
                "published_at": _published_at(published, _CHINA_TZ),
                "source": _text(row, "文章来源", "来源") or source,
                "url": _text(row, "新闻链接", "链接", "url") or None,
                "region": _region(row, title, summary, region),
            })
        return items

    return _CACHE.get_or_set((endpoint, tuple(sorted(params.items()))), load)


def _search_items(name: str, key: str, query: str, limit: int, timeout: float) -> list[dict]:
    if name == "Tavily":
        url = "https://api.tavily.com/search"
        payload = {
            "query": query, "topic": "news", "max_results": min(20, max(10, limit)),
            "include_published_date": True,
        }
    else:
        url = "https://api.bocha.cn/v1/web-search"
        payload = {"query": query, "summary": True, "count": max(10, limit)}

    response = httpx.post(url, headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    if name == "Tavily":
        rows = data["results"]
    else:
        if str(data.get("code", 200)) != "200":
            raise ValueError("Bocha 返回业务错误")
        pages = data["data"].get("webPages")
        rows = pages["value"] if pages is not None else []
    if not isinstance(rows, list):
        raise TypeError("期望搜索 API 返回结果列表")

    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = _text(row, "title", "name")
        if not title:
            continue
        default_tz = _CHINA_TZ if name == "Bocha" else timezone.utc
        summary = _text(row, "content", "summary", "snippet", "description")
        items.append({
            "title": title,
            "summary": summary,
            "published_at": _published_at(_text(row, "published_date", "datePublished"), default_tz),
            "source": _text(row, "siteName", "source") or name,
            "url": _text(row, "url") or None,
            "region": _region(row, title, summary, "unknown"),
        })
    return items


def _url_key(value: str) -> tuple | None:
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        return None
    if not host:
        return None
    params = [
        (key, val) for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_") and key.casefold() not in {"gclid", "fbclid", "spm"}
    ]
    return host.removeprefix("www."), parts.path.rstrip("/"), urlencode(sorted(params))


def _deduplicate(items: list[dict], limit: int) -> list[dict]:
    seen_titles, seen_urls = set(), set()
    unique = []
    for item in sorted(items, key=lambda entry: entry["published_at"] or "", reverse=True):
        title = re.sub(r"[\W_]+", "", _match_text(item["title"])) or _match_text(item["title"])
        url = _url_key(item["url"] or "")
        duplicate = title in seen_titles or (url and url in seen_urls)
        seen_titles.add(title)
        if url:
            seen_urls.add(url)
        if not duplicate:
            unique.append(item)
            if len(unique) == limit:
                break
    return unique


def get_financial_news(query: str, limit: int = 10, scope: str = "all") -> dict:
    if not isinstance(query, str):
        raise ValueError("query 须为字符串")
    query = query.strip()
    if not query:
        raise ValueError("query 不能为空")
    if scope not in ("all", "domestic", "global"):
        raise ValueError("scope 必须为 all/domestic/global")
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError("limit 必须为 1 到 30 的整数")

    feeds = []
    if scope in ("all", "domestic"):
        code = _STOCK_CODE.search(normalize("NFKC", query))
        feeds.append(("stock_news_em", "东方财富个股新闻", "domestic", {"symbol": code[0] if code else query}))
    if scope in ("all", "global"):
        feeds.append(("stock_info_global_em", "东方财富全球财经", "global", {}))
    # 财联社电报覆盖境内外，AkShare 未提供逐条地域字段。
    feeds.append(("stock_info_global_cls", "财联社电报", "unknown", {}))

    candidates, sources_used, warnings = [], [], []
    for endpoint, source, region, params in feeds:
        try:
            candidates.extend(_ak_items(endpoint, source, region, **params))
            sources_used.append(endpoint)
        except Exception as exc:
            warnings.append(f"{source}获取失败（{type(exc).__name__}）")
            sources_used.append(f"{endpoint}（暂不可用）")

    settings = get_settings()
    search_query = f"{query} {_SEARCH_CONTEXT[scope]}"
    for name, key in (("Tavily", settings.tavily_api_key), ("Bocha", settings.bocha_api_key)):
        if not key:
            warnings.append(f"{name} 未配置 API Key，已跳过该增强源")
            sources_used.append(f"{name}（未配置，使用公开源）")
            continue
        try:
            candidates.extend(_search_items(name, key, search_query, limit, settings.http_timeout))
            sources_used.append(name)
        except Exception as exc:
            warnings.append(f"{name} 请求失败（{type(exc).__name__}），保留其他来源结果")
            sources_used.append(f"{name}（请求失败，保留公开源）")

    words = _match_text(query).split()
    indexed = [
        (item, _match_text(f"{item['title']} {item['summary']}"))
        for item in candidates if scope == "all" or item["region"] == scope
    ]
    matches = [item for item, body in indexed if all(word in body for word in words)]
    items = _deduplicate(matches, limit)

    return {
        "query": query,
        "scope": scope,
        "sources_used": sources_used,
        "returned_count": len(items),
        "items": items,
        "warnings": warnings,
        "disclaimer": DISCLAIMER,
    }
