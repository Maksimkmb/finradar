from finradar.collectors.appstore import collect_appstore
from finradar.collectors.base import Collector, PoliteHttp, RawItem
from finradar.collectors.googleplay import collect_googleplay
from finradar.collectors.rss import collect_news, collect_rss
from finradar.collectors.webpage import collect_webpage

COLLECTORS: dict[str, Collector] = {
    "appstore": collect_appstore,
    "googleplay": collect_googleplay,
    "rss": collect_rss,
    "news": collect_news,
    "webpage": collect_webpage,
}

__all__ = ["COLLECTORS", "Collector", "PoliteHttp", "RawItem"]
