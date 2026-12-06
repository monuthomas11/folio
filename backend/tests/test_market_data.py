import pytest

import yfinance_service as ys

from app.services.market_data.yfinance_provider import YFinanceMarketDataProvider


class FakeSession:
    def close(self):
        pass


def _payload():
    return {
        "chart": {
            "result": [
                {
                    "meta": {
                        "regularMarketPrice": 105.0,
                        "chartPreviousClose": 100.0,
                        "regularMarketChangePercent": 5.0,
                    },
                    "timestamp": [1_700_000_000, 1_700_086_400],
                    "indicators": {
                        "quote": [
                            {
                                "open": [99.0, 104.0],
                                "high": [101.0, 106.0],
                                "low": [98.0, 103.0],
                                "close": [100.0, 105.0],
                                "volume": [1000, 2000],
                            }
                        ]
                    },
                }
            ]
        }
    }


def test_price_from_chart_uses_meta():
    price, change = ys._price_from_chart(_payload(), "RELIANCE")
    assert price == pytest.approx(105.0)
    assert change == pytest.approx(5.0)


def test_price_from_chart_falls_back_to_closes():
    payload = _payload()
    payload["chart"]["result"][0]["meta"] = {}
    price, change = ys._price_from_chart(payload, "RELIANCE")
    assert price == pytest.approx(105.0)
    assert change == pytest.approx(5.0)


def test_price_from_chart_raises_without_data():
    with pytest.raises(ValueError):
        ys._price_from_chart({"chart": {"result": []}}, "XYZ")


def test_fetch_ohlcv_parses_bars(monkeypatch):
    monkeypatch.setattr(ys, "_session", lambda: FakeSession())
    monkeypatch.setattr(ys, "_get_json", lambda session, url, params: _payload())
    bars = ys.fetch_ohlcv("RELIANCE", "1y")
    assert len(bars) == 2
    assert bars[-1]["close"] == pytest.approx(105.0)
    assert bars[-1]["volume"] == pytest.approx(2000.0)


def test_fetch_sector_reads_search_quote(monkeypatch):
    monkeypatch.setattr(ys, "_session", lambda: FakeSession())
    monkeypatch.setattr(
        ys,
        "_get_json",
        lambda session, url, params: {
            "quotes": [
                {"quoteType": "EQUITY", "sector": "Energy"},
            ]
        },
    )
    assert ys.fetch_sector("RELIANCE") == "Energy"


def test_fetch_sector_returns_none_when_missing(monkeypatch):
    monkeypatch.setattr(ys, "_session", lambda: FakeSession())
    monkeypatch.setattr(ys, "_get_json", lambda session, url, params: {"quotes": []})
    assert ys.fetch_sector("RELIANCE") is None


def test_parse_rss_extracts_items():
    xml = """<rss><channel><item>
        <title>Company posts results</title>
        <link>https://example.test/a</link>
        <pubDate>Mon, 01 Jan 2024 00:00:00 +0000</pubDate>
        <description>Strong quarter</description>
    </item></channel></rss>"""
    items = ys._parse_rss(xml, 3)
    assert items == [
        {
            "title": "Company posts results",
            "publisher": None,
            "link": "https://example.test/a",
            "published_at": "Mon, 01 Jan 2024 00:00:00 +0000",
            "summary": "Strong quarter",
        }
    ]


def test_parse_rss_rejects_broken_xml():
    assert ys._parse_rss("<rss><channel>", 3) == []


def test_provider_maps_ohlcv_and_news(monkeypatch):
    monkeypatch.setattr(
        "yfinance_service.fetch_ohlcv",
        lambda symbol, period: [
            {
                "date": ys.datetime(2024, 1, 1, tzinfo=ys.timezone.utc).date(),
                "open": 1.0,
                "high": 2.0,
                "low": 0.5,
                "close": 1.5,
                "volume": 10.0,
            }
        ],
    )
    monkeypatch.setattr(
        "yfinance_service.fetch_news",
        lambda symbol, limit: [
            {
                "title": "Headline",
                "publisher": None,
                "link": None,
                "published_at": None,
                "summary": None,
            }
        ],
    )
    provider = YFinanceMarketDataProvider()
    bars = provider.get_ohlcv("RELIANCE")
    assert len(bars) == 1
    assert bars[0].close == pytest.approx(1.5)
    news = provider.get_news("RELIANCE")
    assert len(news) == 1
    assert news[0].title == "Headline"