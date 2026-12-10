import asyncio
import threading
import time
import uuid
from datetime import date, timedelta

import pytest
from psycopg.errors import IdleInTransactionSessionTimeout
from sqlalchemy import event, select, text

from .conftest import auth_headers

from app import models
from app.database import SessionLocal, engine
from app.services.analysis import orchestrator
from app.services.fundamentals.base import FundamentalsSnapshot
from app.services.market_data.base import OHLCV


class FakeMarketData:
    def get_ltp(self, symbol: str) -> float:
        return 110.0

    def get_ohlcv(self, symbol: str, period: str = "1y") -> list[OHLCV]:
        bars = []
        start = date(2024, 1, 1)
        for i in range(120):
            close = 100.0 + i * 0.5
            bars.append(
                OHLCV(
                    date=start + timedelta(days=i),
                    open=close,
                    high=close + 1.0,
                    low=close - 1.0,
                    close=close,
                    volume=1000.0,
                )
            )
        return bars


class FakeFundamentals:
    def get_snapshot(self, symbol: str) -> FundamentalsSnapshot:
        return FundamentalsSnapshot(
            symbol=symbol,
            company_name=f"{symbol} Corp",
            sector="IT",
            industry="Software",
            market_cap=1_000_000_000.0,
            currency="INR",
            pe_trailing=22.0,
            pe_forward=18.0,
            pb=3.0,
            ev_to_ebitda=15.0,
            dividend_yield=0.01,
            roe=0.18,
            net_profit_margin=0.12,
            operating_margin=0.15,
            revenue_growth=0.12,
            earnings_growth=0.1,
            debt_to_equity=0.5,
            current_ratio=2.0,
            total_cash=1e8,
            total_debt=5e7,
            free_cashflow=2e7,
            operating_cashflow=3e7,
            fifty_two_week_high=150.0,
            fifty_two_week_low=80.0,
            beta=0.9,
            source="yfinance",
        )


@pytest.fixture(autouse=True)
def _fake_providers(monkeypatch):
    monkeypatch.setattr(orchestrator, "MARKET_DATA", FakeMarketData())
    monkeypatch.setattr(orchestrator, "FUNDAMENTALS", FakeFundamentals())
    yield


def _register(client, email="a@test.com"):
    return client.post(
        "/auth/register",
        json={"email": email, "password": "password123", "name": "Analyst"},
    ).json()["access_token"]


def _holding_payload(**overrides):
    payload = {
        "symbol": "RELIANCE",
        "quantity": 10,
        "avgBuyPrice": 100.0,
        "stopLoss": 90.0,
        "targetPrice": 130.0,
        "broker": "Zerodha",
    }
    payload.update(overrides)
    return payload


def _add_holding(client, headers, **overrides):
    r = client.post("/holdings", json=_holding_payload(**overrides), headers=headers)
    assert r.status_code == 201
    return r.json()


def _create_watchlist(client, headers, symbol="INFY", levels=None, notes="Watch the breakout"):
    r = client.post(
        "/watchlist",
        json={
            "symbol": symbol,
            "notes": notes,
            "levels": levels
            if levels is not None
            else [
                {"kind": "entry", "lowerPrice": 100, "upperPrice": 105},
                {"kind": "target", "lowerPrice": 140},
                {"kind": "stop-loss", "lowerPrice": 90},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _poll_run(client, headers, run_id, tries=40):
    body = None
    for _ in range(tries):
        r = client.get(f"/analysis/{run_id}", headers=headers)
        assert r.status_code == 200
        body = r.json()
        if body["status"] in ("COMPLETED", "PARTIAL_COMPLETION", "FAILED"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"run did not reach terminal state: {body}")


def test_holding_analysis_flow(client):
    token = _register(client)
    headers = auth_headers(token)
    holding = _add_holding(client, headers)

    r = client.post(f"/analysis/holding/{holding['id']}", headers=headers)
    assert r.status_code == 202
    run_id = r.json()["runId"]

    run = _poll_run(client, headers, run_id)
    assert run["status"] == "COMPLETED"
    assert run["kind"] == "holding"
    assert run["provider"] == "mock"
    assert run["recommendationIds"], "expected at least one recommendation"

    rec = client.get(
        f"/analysis/latest/holding/{holding['id']}", headers=headers
    ).json()
    assert rec["rating"] in ("BUY", "HOLD", "REDUCE", "EXIT")
    assert rec["symbol"] == "RELIANCE"
    assert rec["bullCase"] and rec["bearCase"]
    assert rec["evidenceIds"]
    assert rec["dataQuality"] in ("EXCELLENT", "GOOD", "MODERATE", "POOR")


def test_holding_recommendation_is_updated_in_place(client):
    token = _register(client)
    headers = auth_headers(token)
    holding = _add_holding(client, headers)

    r = client.post(f"/analysis/holding/{holding['id']}", headers=headers)
    assert r.status_code == 202
    run_id = r.json()["runId"]
    run = _poll_run(client, headers, run_id)
    assert run["status"] == "COMPLETED"

    with SessionLocal() as db:
        persisted_run = db.get(models.AnalysisRun, uuid.UUID(run_id))
        persisted_holding = db.get(models.Holding, uuid.UUID(holding["id"]))
        assert persisted_run is not None
        assert persisted_holding is not None

        first = db.scalar(
            select(models.Recommendation).where(
                models.Recommendation.holding_id == persisted_holding.id,
                models.Recommendation.kind == "holding",
            )
        )
        assert first is not None

        updated = orchestrator._persist_recommendation(
            db,
            persisted_run,
            persisted_holding,
            "holding",
            persisted_holding.symbol,
            {"rating": "REDUCE", "summary": "Updated recommendation"},
            [],
            {"generated_at": "updated"},
        )

        rows = db.scalars(
            select(models.Recommendation).where(
                models.Recommendation.holding_id == persisted_holding.id,
                models.Recommendation.kind == "holding",
            )
        ).all()
        assert len(rows) == 1
        assert updated.id == first.id
        assert updated.rating == "REDUCE"
        assert updated.summary == "Updated recommendation"


def test_latest_holding_analysis_404_before_any_run(client):
    token = _register(client)
    headers = auth_headers(token)
    holding = _add_holding(client, headers)
    r = client.get(f"/analysis/latest/holding/{holding['id']}", headers=headers)
    assert r.status_code == 404


def test_portfolio_analysis_flow(client):
    token = _register(client)
    headers = auth_headers(token)
    _add_holding(client, headers, symbol="RELIANCE")
    _add_holding(client, headers, symbol="TCS")

    r = client.post("/analysis/portfolio", headers=headers)
    assert r.status_code == 202
    run_id = r.json()["runId"]

    run = _poll_run(client, headers, run_id)
    assert run["status"] in ("COMPLETED", "PARTIAL_COMPLETION")
    assert len(run["recommendationIds"]) == 3

    latest = client.get("/analysis/latest/portfolio", headers=headers).json()
    assert latest["portfolio"] is not None
    assert latest["portfolio"]["kind"] == "portfolio"
    assert len(latest["holdings"]) == 2
    symbols = {h["symbol"] for h in latest["holdings"]}
    assert symbols == {"RELIANCE", "TCS"}


def test_latest_analysis_loads_rows_saved_before_condition_columns(client):
    token = _register(client)
    headers = auth_headers(token)
    holding = _add_holding(client, headers)

    r = client.post(f"/analysis/holding/{holding['id']}", headers=headers)
    assert r.status_code == 202
    run = _poll_run(client, headers, r.json()["runId"])
    assert run["status"] == "COMPLETED"

    with SessionLocal() as db:
        for column in ("keep_conditions", "remove_conditions"):
            db.execute(text(f"ALTER TABLE recommendations DROP COLUMN {column}"))
            db.execute(text(f"ALTER TABLE recommendations ADD COLUMN {column} JSON"))
        db.commit()

    latest = client.get("/analysis/latest/portfolio", headers=headers)
    assert latest.status_code == 200, latest.text
    assert latest.json()["holdings"][0]["keepConditions"] == []
    assert latest.json()["holdings"][0]["removeConditions"] == []

    rec = client.get(f"/analysis/latest/holding/{holding['id']}", headers=headers)
    assert rec.status_code == 200, rec.text
    assert rec.json()["keepConditions"] == []
    assert rec.json()["removeConditions"] == []


def test_second_immediate_run_rejected(client):
    token = _register(client)
    headers = auth_headers(token)
    holding = _add_holding(client, headers)

    r1 = client.post(f"/analysis/holding/{holding['id']}", headers=headers)
    assert r1.status_code == 202
    _poll_run(client, headers, r1.json()["runId"])

    r2 = client.post(f"/analysis/holding/{holding['id']}", headers=headers)
    assert r2.status_code == 409


def test_other_user_cannot_read_run(client):
    token_a = _register(client, "a@test.com")
    token_b = _register(client, "b@test.com")
    holding = _add_holding(client, auth_headers(token_a))

    r = client.post(
        f"/analysis/holding/{holding['id']}", headers=auth_headers(token_a)
    )
    run_id = r.json()["runId"]
    _poll_run(client, auth_headers(token_a), run_id)

    assert client.get(f"/analysis/{run_id}", headers=auth_headers(token_b)).status_code == 404


def test_other_user_cannot_analyze_my_holding(client):
    token_a = _register(client, "c@test.com")
    token_b = _register(client, "d@test.com")
    holding = _add_holding(client, auth_headers(token_a))
    r = client.post(
        f"/analysis/holding/{holding['id']}", headers=auth_headers(token_b)
    )
    assert r.status_code == 404


def test_profile_defaults_and_update(client):
    token = _register(client)
    headers = auth_headers(token)

    profile = client.get("/profile", headers=headers).json()
    assert profile["riskTolerance"] == "Medium"
    assert profile["maxSingleStockWeight"] == 15.0

    r = client.put(
        "/profile",
        json={"riskTolerance": "High", "maxSingleStockWeight": 20.0},
        headers=headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["riskTolerance"] == "High"
    assert body["maxSingleStockWeight"] == 20.0
    assert body["investmentStyle"] == "Moderate"


class RecordingMarketData(FakeMarketData):
    def __init__(self, events):
        self.events = events

    def get_ltp(self, symbol: str) -> float:
        self.events.append(("ltp", symbol))
        return 110.0

    def get_ohlcv(self, symbol: str, period: str = "1y") -> list[OHLCV]:
        self.events.append(("ohlcv", symbol))
        return super().get_ohlcv(symbol, period)


class RecordingProvider:
    provider_id = "mock"
    model_name = "recording"

    def __init__(self, events=None):
        self.events = events

    async def generate_json(self, system, user, temperature=0.2, max_tokens=2048):
        if self.events is not None:
            self.events.append(("llm", None))
        decision = {"rating": "HOLD", "summary": "Recorded"}
        if "<<AGENT:stock>>" in user:
            return {"committee": decision}
        return decision


class GatedProvider(RecordingProvider):
    def __init__(self):
        super().__init__()
        self.calls = 0
        self.gate = threading.Event()

    async def generate_json(self, system, user, temperature=0.2, max_tokens=2048):
        self.calls += 1
        await asyncio.to_thread(self.gate.wait, 10)
        return await super().generate_json(system, user, temperature, max_tokens)


def _wait_until(predicate, timeout=5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_portfolio_run_fetches_market_data_before_analysis(client, monkeypatch):
    events: list[tuple[str, str | None]] = []
    monkeypatch.setattr(orchestrator, "MARKET_DATA", RecordingMarketData(events))
    monkeypatch.setattr(orchestrator, "PROVIDER_FACTORY", lambda: RecordingProvider(events))

    token = _register(client)
    headers = auth_headers(token)
    for symbol in ("RELIANCE", "TCS", "INFY"):
        _add_holding(client, headers, symbol=symbol)

    r = client.post("/analysis/portfolio", headers=headers)
    assert r.status_code == 202
    run = _poll_run(client, headers, r.json()["runId"])
    assert run["status"] == "COMPLETED"

    first_llm = next(i for i, event in enumerate(events) if event[0] == "llm")
    fetched = [symbol for kind, symbol in events[:first_llm] if kind == "ohlcv"]
    assert sorted(fetched) == ["INFY", "RELIANCE", "TCS"]


def test_portfolio_run_makes_one_llm_call_per_stock(client, monkeypatch):
    events: list[tuple[str, str | None]] = []
    monkeypatch.setattr(orchestrator, "PROVIDER_FACTORY", lambda: RecordingProvider(events))

    token = _register(client)
    headers = auth_headers(token)
    for symbol in ("RELIANCE", "TCS", "INFY"):
        _add_holding(client, headers, symbol=symbol)

    r = client.post("/analysis/portfolio", headers=headers)
    assert r.status_code == 202
    run = _poll_run(client, headers, r.json()["runId"])
    assert run["status"] == "COMPLETED"

    assert [kind for kind, _ in events] == ["llm"] * 4


def test_portfolio_run_reports_stock_progress(client, monkeypatch):
    stages: list[str] = []
    original = orchestrator._RunContext.set_stage

    def recording(self, stage):
        stages.append(stage)
        return original(self, stage)

    monkeypatch.setattr(orchestrator._RunContext, "set_stage", recording)
    monkeypatch.setattr(orchestrator, "PROVIDER_FACTORY", RecordingProvider)

    token = _register(client)
    headers = auth_headers(token)
    _add_holding(client, headers, symbol="RELIANCE")
    _add_holding(client, headers, symbol="TCS")

    r = client.post("/analysis/portfolio", headers=headers)
    assert r.status_code == 202
    run = _poll_run(client, headers, r.json()["runId"])
    assert run["status"] in ("COMPLETED", "PARTIAL_COMPLETION")

    assert stages.index("FETCHING_MARKET_DATA") < stages.index("ANALYZING_STOCK 0/2")
    assert "ANALYZING_STOCK 1/2" in stages
    assert "ANALYZING_STOCK 2/2" in stages


def test_cancelled_portfolio_run_stops_and_stays_cancelled(client, monkeypatch):
    provider = GatedProvider()
    monkeypatch.setattr(orchestrator, "PROVIDER_FACTORY", lambda: provider)

    token = _register(client)
    headers = auth_headers(token)
    _add_holding(client, headers, symbol="RELIANCE")
    _add_holding(client, headers, symbol="TCS")

    outcome: dict[str, object] = {}

    def cancel_once_running():
        try:
            if not _wait_until(lambda: provider.calls >= 1):
                raise AssertionError("analysis never reached the LLM calls")
            r = client.post("/analysis/active/cancel", headers=headers)
            outcome["cancel"] = (r.status_code, r.json())
        except Exception as exc:
            outcome["error"] = exc
        finally:
            provider.gate.set()

    canceller = threading.Thread(target=cancel_once_running)
    canceller.start()
    try:
        r = client.post("/analysis/portfolio", headers=headers)
    finally:
        canceller.join(timeout=15)

    assert "error" not in outcome
    assert outcome["cancel"][0] == 200 and outcome["cancel"][1] is not None
    assert r.status_code == 202
    run = client.get(f"/analysis/{r.json()['runId']}", headers=headers).json()
    assert run["status"] == "FAILED"
    assert run["errorMessage"] == "Cancelled. Please start a new analysis."
    assert run["recommendationIds"] == []
    assert provider.calls <= 4


NEON_IDLE_TRANSACTION_LIMIT_SECONDS = 300


class SlowProvider(RecordingProvider):
    def __init__(self, clock):
        super().__init__()
        self.clock = clock

    async def generate_json(self, system, user, temperature=0.2, max_tokens=2048):
        self.clock[0] += NEON_IDLE_TRANSACTION_LIMIT_SECONDS + 60
        return await super().generate_json(system, user, temperature, max_tokens)


def _terminate_idle_transactions(engine, clock):
    def before_execute(conn, cursor, statement, parameters, context, executemany):
        state = conn.connection.info
        idle_for = clock[0] - state.get("last_statement_at", clock[0])
        was_idle_in_transaction = state.get("in_transaction") and (
            idle_for > NEON_IDLE_TRANSACTION_LIMIT_SECONDS
        )
        if state.get("terminated") or was_idle_in_transaction:
            state["terminated"] = True
            raise IdleInTransactionSessionTimeout(
                "terminating connection due to idle-in-transaction timeout"
            )
        state["in_transaction"] = True
        state["last_statement_at"] = clock[0]

    def on_checkin(dbapi_connection, connection_record):
        for key in ("in_transaction", "last_statement_at", "terminated"):
            connection_record.info.pop(key, None)

    event.listen(engine, "before_cursor_execute", before_execute)
    event.listen(engine, "checkin", on_checkin)

    def stop():
        event.remove(engine, "before_cursor_execute", before_execute)
        event.remove(engine, "checkin", on_checkin)

    return stop


@pytest.mark.parametrize("kind", ["portfolio", "holding"])
def test_analysis_survives_llm_calls_slower_than_idle_transaction_timeout(
    client, monkeypatch, kind
):
    clock = [0.0]
    monkeypatch.setattr(orchestrator, "PROVIDER_FACTORY", lambda: SlowProvider(clock))
    stop = _terminate_idle_transactions(engine, clock)
    try:
        token = _register(client)
        headers = auth_headers(token)
        holding = _add_holding(client, headers, symbol="RELIANCE")
        _add_holding(client, headers, symbol="TCS")

        if kind == "portfolio":
            r = client.post("/analysis/portfolio", headers=headers)
        else:
            r = client.post(f"/analysis/holding/{holding['id']}", headers=headers)
        assert r.status_code == 202
        run = _poll_run(client, headers, r.json()["runId"])
    finally:
        stop()

    assert run["status"] == "COMPLETED", run["errorMessage"]
    expected_recommendations = 3 if kind == "portfolio" else 1
    assert len(run["recommendationIds"]) == expected_recommendations


def test_watchlist_analysis_flow(client):
    token = _register(client)
    headers = auth_headers(token)
    item = _create_watchlist(client, headers)
    _add_holding(client, headers, symbol="RELIANCE")

    r = client.post(f"/analysis/watchlist/{item['id']}", headers=headers)
    assert r.status_code == 202
    run_id = r.json()["runId"]

    run = _poll_run(client, headers, run_id)
    assert run["status"] == "COMPLETED"
    assert run["kind"] == "watchlist"
    assert run["provider"] == "mock"
    assert run["recommendationIds"], "expected a watchlist recommendation"

    rec = client.get(
        f"/analysis/latest/watchlist/{item['id']}", headers=headers
    ).json()
    assert rec["rating"] in ("KEEP", "REMOVE")
    assert rec["kind"] == "watchlist"
    assert rec["symbol"] == "INFY"
    assert rec["watchlistItemId"] == item["id"]
    assert rec["keepConditions"] or rec["removeConditions"]
    assert rec["evidenceIds"]
    assert rec["dataQuality"] in ("EXCELLENT", "GOOD", "MODERATE", "POOR")

    latest = client.get("/analysis/latest/watchlist", headers=headers).json()
    assert len(latest["recommendations"]) == 1
    assert latest["recommendations"][0]["watchlistItemId"] == item["id"]
    assert latest["recommendations"][0]["rating"] in ("KEEP", "REMOVE")


def test_watchlist_batch_analysis_flow(client):
    token = _register(client)
    headers = auth_headers(token)
    _create_watchlist(client, headers, symbol="INFY")
    _create_watchlist(client, headers, symbol="TCS")

    r = client.post("/analysis/watchlist/all", headers=headers)
    assert r.status_code == 202
    run = _poll_run(client, headers, r.json()["runId"])

    assert run["status"] == "COMPLETED"
    assert run["kind"] == "watchlist"
    assert len(run["recommendationIds"]) == 2

    latest = client.get("/analysis/latest/watchlist", headers=headers).json()
    assert {rec["symbol"] for rec in latest["recommendations"]} == {"INFY", "TCS"}


def test_watchlist_recommendation_is_updated_in_place(client):
    token = _register(client)
    headers = auth_headers(token)
    item = _create_watchlist(client, headers, levels=[])

    r = client.post(f"/analysis/watchlist/{item['id']}", headers=headers)
    assert r.status_code == 202
    run_id = r.json()["runId"]
    run = _poll_run(client, headers, run_id)
    assert run["status"] == "COMPLETED"

    with SessionLocal() as db:
        persisted_run = db.get(models.AnalysisRun, uuid.UUID(run_id))
        persisted_item = db.get(models.WatchlistItem, uuid.UUID(item["id"]))
        assert persisted_run is not None
        assert persisted_item is not None

        first = db.scalar(
            select(models.Recommendation).where(
                models.Recommendation.watchlist_item_id == persisted_item.id,
                models.Recommendation.kind == "watchlist",
            )
        )
        assert first is not None

        updated = orchestrator._persist_recommendation(
            db,
            persisted_run,
            None,
            "watchlist",
            persisted_item.symbol,
            {"rating": "REMOVE", "summary": "Updated watchlist verdict"},
            [],
            {"generated_at": "updated"},
            None,
            None,
            watchlist_item=persisted_item,
        )

        rows = db.scalars(
            select(models.Recommendation).where(
                models.Recommendation.watchlist_item_id == persisted_item.id,
                models.Recommendation.kind == "watchlist",
            )
        ).all()
        assert len(rows) == 1
        assert updated.id == first.id
        assert updated.rating == "REMOVE"
        assert updated.summary == "Updated watchlist verdict"


def test_latest_watchlist_404_before_any_run(client):
    token = _register(client)
    headers = auth_headers(token)
    item = _create_watchlist(client, headers)
    assert (
        client.get(f"/analysis/latest/watchlist/{item['id']}", headers=headers).status_code
        == 404
    )
    assert client.get("/analysis/latest/watchlist", headers=headers).status_code == 404


def test_other_user_cannot_analyze_my_watchlist_item(client):
    token_a = _register(client, "wa@test.com")
    token_b = _register(client, "wb@test.com")
    item = _create_watchlist(client, auth_headers(token_a))

    r = client.post(
        f"/analysis/watchlist/{item['id']}", headers=auth_headers(token_b)
    )
    assert r.status_code == 404
    assert (
        client.get(
            f"/analysis/latest/watchlist/{item['id']}", headers=auth_headers(token_b)
        ).status_code
        == 404
    )
