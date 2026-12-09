import time

import pytest

from app.services.fundamentals import cache as fundamentals_cache
from app.services.fundamentals.yahoo_crumb_free import (
    _get_json,
    build_snapshot,
    is_usable,
    parse_timeseries,
)
from app.services.fundamentals.yfinance_provider import (
    YFinanceFundamentalsProvider,
)


@pytest.fixture(autouse=True)
def _clean_cache():
    fundamentals_cache.clear_cache()
    fundamentals_cache.clear_overrides()
    yield
    fundamentals_cache.clear_cache()
    fundamentals_cache.clear_overrides()


def _timeseries(*types_values):
    result = [{"meta": {"symbol": ["RELIANCE.NS"]}, "timestamp": [1, 2]}]
    item = {"meta": {"symbol": ["RELIANCE.NS"]}}
    for key, values in types_values:
        item[key] = [
            {"asOfDate": "2024-03-31", "reportedValue": {"raw": value}}
            for value in values
        ]
    result.append(item)
    return {"timeseries": {"result": result}}


def _chart(meta):
    return {"chart": {"result": [{"meta": meta}]}}


def test_parse_timeseries_skips_missing_and_malformed_points():
    payload = {
        "timeseries": {
            "result": [
                {
                    "annualTotalRevenue": [
                        {"reportedValue": {"raw": 100.0}},
                        {"reportedValue": {"raw": None}},
                        "not-a-point",
                        {"reportedValue": {"raw": 120.0}},
                    ],
                    "meta": {"symbol": ["X"]},
                    "timestamp": [1],
                }
            ]
        }
    }
    series = parse_timeseries(payload)
    assert series == {"annualTotalRevenue": [100.0, 120.0]}


def test_build_snapshot_derives_metrics_from_timeseries_and_chart():
    timeseries = _timeseries(
        ("annualOrdinarySharesNumber", [1000.0]),
        ("annualTotalRevenue", [800.0, 1000.0]),
        ("annualNetIncome", [80.0, 100.0]),
        ("annualOperatingIncome", [120.0, 150.0]),
        ("annualStockholdersEquity", [500.0]),
        ("annualTotalDebt", [250.0]),
        ("annualCurrentAssets", [400.0]),
        ("annualCurrentLiabilities", [200.0]),
        ("annualCashAndCashEquivalents", [50.0]),
        ("annualFreeCashFlow", [60.0]),
        ("annualOperatingCashFlow", [90.0]),
        ("annualPeRatio", [18.0]),
        ("annualPbRatio", [3.0]),
        ("trailingEnterprisesValueEBITDARatio", [11.0]),
    )
    chart = _chart(
        {
            "currency": "INR",
            "regularMarketPrice": 10.0,
            "fiftyTwoWeekHigh": 15.0,
            "fiftyTwoWeekLow": 5.0,
            "longName": "Reliance Industries Limited",
        }
    )
    search = {
        "quotes": [
            {
                "quoteType": "EQUITY",
                "longname": "Reliance Industries Limited",
                "sector": "Energy",
                "industry": "Oil & Gas Refining",
            }
        ]
    }
    snapshot = build_snapshot("reliance", search, chart, timeseries)
    assert snapshot is not None
    assert snapshot.symbol == "RELIANCE"
    assert snapshot.source == "yahoo"
    assert snapshot.market_cap == pytest.approx(10_000.0)
    assert snapshot.pe_trailing == pytest.approx(18.0)
    assert snapshot.pb == pytest.approx(3.0)
    assert snapshot.ev_to_ebitda == pytest.approx(11.0)
    assert snapshot.roe == pytest.approx(0.2)
    assert snapshot.net_profit_margin == pytest.approx(0.1)
    assert snapshot.operating_margin == pytest.approx(0.15)
    assert snapshot.revenue_growth == pytest.approx(0.25)
    assert snapshot.earnings_growth == pytest.approx(0.25)
    assert snapshot.debt_to_equity == pytest.approx(0.5)
    assert snapshot.current_ratio == pytest.approx(2.0)
    assert snapshot.fifty_two_week_high == pytest.approx(15.0)
    assert snapshot.fifty_two_week_low == pytest.approx(5.0)


def test_build_snapshot_falls_back_to_ps_ratio_when_shares_missing():
    timeseries = _timeseries(
        ("annualTotalRevenue", [1000.0]),
        ("annualPsRatio", [2.5]),
    )
    snapshot = build_snapshot(
        "XYZ",
        None,
        _chart({"regularMarketPrice": 10.0, "currency": "INR"}),
        timeseries,
    )
    assert snapshot is not None
    assert snapshot.market_cap == pytest.approx(2500.0)


def test_build_snapshot_prefers_operating_revenue_alias():
    timeseries = _timeseries(
        ("annualOperatingRevenue", [800.0]),
        ("annualTotalRevenue", [1000.0]),
        ("annualNetIncome", [100.0]),
    )
    snapshot = build_snapshot("XYZ", None, _chart({}), timeseries)
    assert snapshot is not None
    assert snapshot.net_profit_margin == pytest.approx(0.125)


def test_build_snapshot_derives_valuation_for_banks():
    timeseries = _timeseries(
        ("annualOrdinarySharesNumber", [1000.0]),
        ("annualOperatingRevenue", [500.0]),
        ("annualNetIncome", [100.0]),
        ("annualStockholdersEquity", [400.0]),
    )
    snapshot = build_snapshot(
        "HDFCBANK", None, _chart({"regularMarketPrice": 20.0, "currency": "INR"}), timeseries
    )
    assert snapshot is not None
    assert snapshot.market_cap == pytest.approx(20_000.0)
    assert snapshot.pe_trailing == pytest.approx(200.0)
    assert snapshot.pb == pytest.approx(50.0)
    assert snapshot.net_profit_margin == pytest.approx(0.2)
    assert snapshot.operating_margin is None
    assert snapshot.ev_to_ebitda is None
    assert set(snapshot.derived_fields) == {"pe_trailing", "pb"}


def test_build_snapshot_derives_ev_to_ebitda_from_normalized_ebitda():
    timeseries = _timeseries(
        ("annualOrdinarySharesNumber", [1000.0]),
        ("annualNormalizedEBITDA", [200.0]),
        ("annualTotalDebt", [100.0]),
        ("annualCashAndCashEquivalents", [50.0]),
    )
    snapshot = build_snapshot("XYZ", None, _chart({"regularMarketPrice": 10.0}), timeseries)
    assert snapshot is not None
    assert snapshot.market_cap == pytest.approx(10_000.0)
    assert snapshot.ev_to_ebitda == pytest.approx(50.25)
    assert "ev_to_ebitda" in snapshot.derived_fields


def test_build_snapshot_uses_reported_ratios_when_present():
    timeseries = _timeseries(
        ("annualPeRatio", [18.0]),
        ("annualPbRatio", [3.0]),
        ("annualNetIncome", [100.0]),
        ("annualStockholdersEquity", [400.0]),
        ("annualOrdinarySharesNumber", [1000.0]),
    )
    snapshot = build_snapshot("XYZ", None, _chart({"regularMarketPrice": 20.0}), timeseries)
    assert snapshot is not None
    assert snapshot.pe_trailing == pytest.approx(18.0)
    assert snapshot.pb == pytest.approx(3.0)
    assert snapshot.derived_fields == []


def test_build_snapshot_computes_trailing_dividend_yield():
    chart = _chart({"regularMarketPrice": 100.0, "currency": "INR"})
    chart["chart"]["result"][0]["events"] = {
        "dividends": {
            "1": {"amount": 2.0},
            "2": {"amount": 3.0},
            "3": {"amount": None},
        }
    }
    snapshot = build_snapshot("ITC", None, chart, _timeseries(("annualTotalRevenue", [1.0])))
    assert snapshot is not None
    assert snapshot.dividend_yield == pytest.approx(5.0)


def test_get_json_retries_transient_status(monkeypatch):
    import app.services.fundamentals.yahoo_crumb_free as module

    class Response:
        def __init__(self, status):
            self.status_code = status

        def json(self):
            return {"ok": True}

    class Session:
        def __init__(self):
            self.calls = 0

        def get(self, url, params, timeout):
            self.calls += 1
            return Response(503 if self.calls == 1 else 200)

    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    session = Session()
    assert _get_json(session, "https://example.test", {}) == {"ok": True}
    assert session.calls == 2


def test_get_json_does_not_retry_non_transient_status(monkeypatch):
    import app.services.fundamentals.yahoo_crumb_free as module

    class Response:
        status_code = 401

        def json(self):
            return {}

    class Session:
        def __init__(self):
            self.calls = 0

        def get(self, url, params, timeout):
            self.calls += 1
            return Response()

    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    session = Session()
    assert _get_json(session, "https://example.test", {}) is None
    assert session.calls == 1


def test_is_usable_rejects_empty_snapshot():
    snapshot = build_snapshot("XYZ", None, {}, {})
    assert snapshot is not None
    assert is_usable(snapshot) is False


def test_cache_stores_none_with_failure_ttl(monkeypatch):
    monkeypatch.setattr(fundamentals_cache.settings, "fundamentals_failure_ttl_seconds", 60)
    monkeypatch.setattr(fundamentals_cache.settings, "fundamentals_cache_ttl_seconds", 3600)
    calls = []

    def loader(symbol):
        calls.append(symbol)
        return None

    assert fundamentals_cache.with_cache(loader, "XYZ") is None
    assert fundamentals_cache.with_cache(loader, "XYZ") is None
    assert calls == ["XYZ"]


def test_cache_expires_failure_after_short_ttl(monkeypatch):
    monkeypatch.setattr(fundamentals_cache.settings, "fundamentals_failure_ttl_seconds", 0)
    calls = []

    def loader(symbol):
        calls.append(symbol)
        return None

    fundamentals_cache.with_cache(loader, "XYZ")
    time.sleep(0.01)
    fundamentals_cache.with_cache(loader, "XYZ")
    assert calls == ["XYZ", "XYZ"]


def test_yfinance_provider_returns_none_and_does_not_poison_cache(monkeypatch):
    monkeypatch.setattr(fundamentals_cache.settings, "fundamentals_failure_ttl_seconds", 0)
    provider = YFinanceFundamentalsProvider()

    def boom(symbol):
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr("app.services.fundamentals.yfinance_provider.yf.Ticker", boom)
    assert provider.get_snapshot("RELIANCE") is None

    good = type(
        "Ticker",
        (),
        {"info": {"longName": "Reliance", "trailingPE": 20.0, "marketCap": 1000.0}},
    )
    monkeypatch.setattr(
        "app.services.fundamentals.yfinance_provider.yf.Ticker",
        lambda symbol: good(),
    )
    snapshot = provider.get_snapshot("RELIANCE")
    assert snapshot is not None
    assert snapshot.pe_trailing == pytest.approx(20.0)