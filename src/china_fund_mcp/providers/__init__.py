"""公募基金数据和财经新闻数据源适配器。"""

from .fund_provider import get_fund_holdings, get_fund_position, search_fund
from .news_provider import get_financial_news

__all__ = ["search_fund", "get_fund_position", "get_fund_holdings", "get_financial_news"]
