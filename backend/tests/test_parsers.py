from mm.collector.parsers import canonical_url, parse_feed, parse_news_sitemap, parse_telegram_page
from mm.query import build_forms, parse
from mm.snippet import make_snippet

from conftest import FIX


def test_feed():
    items = parse_feed((FIX / "feed.xml").read_bytes())
    assert len(items) == 2
    assert items[0].url == "https://example.ua/news/1"
    assert "Віталій Кличко" in items[0].text and "<p>" not in items[0].text
    assert items[0].published_at.tzinfo is not None


def test_telegram_page():
    items = parse_telegram_page((FIX / "tg.html").read_text(), "testchan")
    assert len(items) == 1  # фото без підпису пропускаємо
    assert items[0].url == "https://t.me/testchan/101"
    assert items[0].text.startswith("Віталія Кличка")


def test_sitemap():
    items = parse_news_sitemap((FIX / "news-sitemap.xml").read_bytes())
    assert items[0].title == "Нафтогаз підвищив ціни"


def test_canonical():
    assert canonical_url("https://a.ua/x?utm_source=1&id=5#top") == "https://a.ua/x?id=5"


def test_snippet_highlight():
    q = parse("Кличко")
    s = make_snippet("Довгий вступ. " * 30 + "Тут Кличка згадали. Кінець.", q, build_forms(q))
    assert "<b>Кличка</b>" in s and s.startswith("…")


def test_sitemap_index_and_post_id():
    from mm.collector.parsers import parse_sitemap, telegram_post_id
    entries = parse_sitemap((FIX / "sitemap-index.xml").read_bytes())
    assert entries[0].is_index and entries[0].lastmod.year == 2026
    assert telegram_post_id("https://t.me/testchan/101") == 101


def test_catalog_helpers():
    from mm.catalog import extract_handles, parse_subscribers, uk_share
    html = ('<a href="https://t.me/suspilnenews/123">x</a><a href="https://t.me/s/abc">y</a>'
            '<a href="https://t.me/Some_Chan">z</a><a href="https://t.me/joinchat/xx">j</a>'
            '<a href="https://t.me/helpbot">b</a>'
            '<div class="tgme_channel_info_counter"><span>12.3K</span> subscribers</div>')
    assert set(extract_handles(html)) == {"suspilnenews", "some_chan"}
    assert parse_subscribers(html) == 12300
    assert uk_share("Київ і Львів, їжак") > 0.9 and uk_share("Это ещё объект") == 0.0


def test_youtube_feed():
    items = parse_feed((FIX / "youtube.xml").read_bytes())
    assert items[0].url == "https://www.youtube.com/watch?v=abc123"
    assert "укриття" in items[0].text


def test_url_period_end():
    from mm.collector.backfill import url_period_end
    assert url_period_end("https://x.ua/sitemap-2024-04.xml.gz").month == 4
    assert url_period_end("https://x.ua/sitemaps/2026/12/09.xml") is not None
    assert url_period_end("https://x.ua/sitemap-posts.xml") is None


async def test_backfill_relative_sitemaps(monkeypatch):
    from datetime import datetime, timedelta, timezone

    from mm.collector.backfill import Backfill
    now = datetime.now(timezone.utc)
    pages = {
        "https://ex.ua/robots.txt": "Sitemap: /sitemap-index.xml",
        "https://ex.ua/sitemap-index.xml": '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            '<sitemap><loc>news.xml</loc></sitemap></sitemapindex>',
        "https://ex.ua/news.xml": '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f'<url><loc>/a/1</loc><lastmod>{now.isoformat()}</lastmod></url></urlset>',
    }

    class R:
        def __init__(self, url):
            self.status_code = 200 if url in pages else 404
            self.text = pages.get(url, "")
            self.content = self.text.encode()
    b = Backfill()

    async def get(url):
        return R(url)
    monkeypatch.setattr(b, "get", get)
    urls = await b.article_urls("https://ex.ua", now - timedelta(days=1))
    assert [u for u, _ in urls] == ["https://ex.ua/a/1"]
