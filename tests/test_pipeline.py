"""5단계 파이프라인 테스트: 가짜 수집 함수로 '수집 -> parquet -> DB' 흐름을 확인해요."""

import pandas as pd
import pytest

from stock_research import db, pipeline, storage

WATCHLIST = pd.DataFrame(
    {
        "ticker": ["005930", "SPY", "BAD"],
        "name": ["삼성전자", "SPDR S&P 500 ETF", "없는 종목"],
        "market": ["KR", "US", "US"],
        "asset_type": ["stock", "etf", "stock"],
    }
)


def _frame(start, end, base=100.0):
    idx = pd.bdate_range(start, end, name="date")
    close = base + pd.Series(range(len(idx)), index=idx, dtype=float)
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close,
                         "adj_close": close, "volume": 1000}, index=idx)


class FakeFetch:
    """요청받은 시작일을 기록하고, 시작일 ~ end 까지의 가짜 시세를 돌려줘요."""

    def __init__(self, end="2024-03-29"):
        self.end = end
        self.calls = {}

    def __call__(self, ticker, market, start, end=None):
        self.calls[ticker] = start
        if ticker == "BAD":
            raise ValueError("그런 종목은 없어요")
        return _frame(start, self.end, base=100.0 if market == "KR" else 400.0)


def test_start_for():
    assert pipeline.start_for(None) == pipeline.DEFAULT_START
    assert pipeline.start_for(pd.Timestamp("2024-03-15"), lookback_days=10) == "2024-03-05"
    # 시작일보다 앞으로는 안 가요
    assert pipeline.start_for(pd.Timestamp("2018-01-03"), 10, "2018-01-01") == "2018-01-01"


def test_merge_save_appends_and_overwrites(tmp_path):
    path = tmp_path / "x.parquet"
    storage.merge_save(_frame("2024-01-01", "2024-01-05"), path)
    merged = storage.merge_save(_frame("2024-01-04", "2024-01-09", base=500.0), path)
    assert len(merged) == 7  # 01-01~01-05 (5일) + 01-08, 01-09
    assert storage.load(path).loc["2024-01-04", "close"] == 500.0
    assert storage.load(path).loc["2024-01-02", "close"] == 101.0


def test_update_prices_first_run_then_incremental(db_engine, tmp_path):
    fetch = FakeFetch(end="2024-03-29")
    res = pipeline.update_prices(db_engine, WATCHLIST, tmp_path, default_start="2024-01-01",
                                 fetch=fetch, log=lambda _: None)
    assert res["ok"] == ["005930", "SPY"]
    assert [f["ticker"] for f in res["failed"]] == ["BAD"]
    assert fetch.calls == {"005930": "2024-01-01", "SPY": "2024-01-01", "BAD": "2024-01-01"}

    # 두 번째 실행: DB 의 마지막 날(03-29) - 10일 부터만 받아요
    fetch2 = FakeFetch(end="2024-04-05")
    pipeline.update_prices(db_engine, WATCHLIST, tmp_path, default_start="2024-01-01", fetch=fetch2, log=lambda _: None)
    assert fetch2.calls["005930"] == "2024-03-19"
    assert fetch2.calls["BAD"] == "2024-01-01"  # 한 번도 성공 못 한 종목은 처음부터

    rows = dict(zip(*db.summary(db_engine)[["ticker", "rows"]].T.values))
    expected = len(pd.bdate_range("2024-01-01", "2024-04-05"))
    assert rows["005930"] == expected and rows["SPY"] == expected and rows["BAD"] == 0

    # parquet 대체 경로도 전체 기간이 이어 붙어 있어야 해요
    raw = storage.load_price("005930", "KR", data_dir=tmp_path)
    assert len(raw) == expected
    panel = storage.load(tmp_path / "processed" / "adj_close.parquet")
    assert list(panel.columns) == ["005930", "SPY"] and len(panel) == expected
    pd.testing.assert_frame_equal(db.read_adj_close(db_engine), panel, check_freq=False)


def test_update_prices_full_refetches_everything(db_engine, tmp_path):
    pipeline.update_prices(db_engine, WATCHLIST, tmp_path, default_start="2024-01-01",
                           fetch=FakeFetch(), log=lambda _: None)
    fetch = FakeFetch()
    pipeline.update_prices(db_engine, WATCHLIST, tmp_path, default_start="2024-01-01", full=True,
                           fetch=fetch, log=lambda _: None)
    assert set(fetch.calls.values()) == {"2024-01-01"}


def test_update_fx_incremental(db_engine, tmp_path):
    seen = []

    def fake_fx(start):
        seen.append(start)
        idx = pd.bdate_range(start, "2024-02-29")
        return pd.Series(1300.0, index=idx)

    assert pipeline.update_fx(db_engine, tmp_path, default_start="2024-01-01", fetch=fake_fx, log=lambda _: None) > 0
    pipeline.update_fx(db_engine, tmp_path, default_start="2024-01-01", fetch=fake_fx, log=lambda _: None)
    assert seen == ["2024-01-01", "2024-02-19"]
    assert len(db.read_fx(db_engine)) == len(pd.bdate_range("2024-01-01", "2024-02-29"))
    assert (tmp_path / "processed" / "usdkrw.parquet").exists()


def test_update_fx_empty_raises(db_engine, tmp_path):
    with pytest.raises(ValueError):
        pipeline.update_fx(db_engine, tmp_path, fetch=lambda s: pd.Series(dtype=float), log=lambda _: None)


def test_backfill_from_parquet(db_engine, tmp_path):
    storage.save(_frame("2024-01-01", "2024-01-31"), storage.raw_path("005930", "KR", data_dir=tmp_path))
    fx = pd.Series([1300.0, 1301.0], index=pd.to_datetime(["2024-01-02", "2024-01-03"]), name="usdkrw")
    storage.save(fx.to_frame(), tmp_path / "processed" / "usdkrw.parquet")

    res = pipeline.backfill_from_parquet(db_engine, WATCHLIST, tmp_path, log=lambda _: None)
    assert res["loaded"] == {"005930": 23}
    assert res["missing"] == ["SPY", "BAD"]
    assert res["fx_rows"] == 2
    # 한 번 더 해도 줄 수는 그대로 (업서트)
    pipeline.backfill_from_parquet(db_engine, WATCHLIST, tmp_path, log=lambda _: None)
    assert len(db.read_prices(db_engine, "005930")) == 23


def test_check_freshness(db_engine):
    db.upsert_tickers(db_engine, WATCHLIST)
    db.upsert_prices(db_engine, "005930", _frame("2024-03-01", "2024-03-29"))
    db.upsert_prices(db_engine, "SPY", _frame("2024-03-01", "2024-03-15"))
    res = pipeline.check_freshness(db_engine, WATCHLIST, max_lag_days=7, today=pd.Timestamp("2024-04-01"))
    assert res["markets"] == {"KR": "2024-03-29", "US": "2024-03-15"}
    assert res["stale"] == ["US"]
