from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT.parent / "data" / "kanji.sqlite3"
SCHEMA = ROOT / "schema.sql"
ANNOUNCEMENTS = ROOT / "announcements.csv"
JST = ZoneInfo("Asia/Tokyo")
YEARS = range(2005, 2027)
RANKING_SIZE = 20
JOYO_SIZE = 2136
JIS_SIZE = 6355
RESULT_URL = "https://www.kanken.or.jp/kotoshinokanji/former/{year}.html"
INDEX_URL = "https://www.kanjipedia.jp/sakuin/soukakusu/1"
NEWS_URL = "https://news.livedoor.com/"
CATEGORY_URL = NEWS_URL + "article/category/{code}/"
SETTINGS = {
    "USER_AGENT": "KanjiOfTheYearStudy/1.0",
    "ROBOTSTXT_OBEY": True,
    "CONCURRENT_REQUESTS": 4,
    "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
    "DOWNLOAD_DELAY": 1.25,
    "DOWNLOAD_DELAY_JITTER": 0,
    "DOWNLOAD_TIMEOUT": 30,
    "RETRY_TIMES": 2,
    "COOKIES_ENABLED": False,
    "TELNETCONSOLE_ENABLED": False,
    "LOG_LEVEL": "WARNING",
}
