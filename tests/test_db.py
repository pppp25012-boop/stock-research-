"""5단계 DB 적재/조회 테스트. 기본은 SQLite, TEST_DATABASE_URL 이 있으면 PostgreSQL 에서도 돌아요."""

import numpy as np
import pandas as pd
import pytest

from stock_research import db, storage

WATCHLIST = pd.DataFrame(
    {
        "ticker": ["005930", "SPY"],
        "name": ["삼성전자", "SPDR S&P 500 ETF"],
        "market": ["KR", "US"],
        "asset_type": ["stock", "etf"],
    }
)


def _price_frame(dates, base=100.0, with_dividends=False):
    idx = pd.DatetimeIndex(pd.to_datetime(dates), name="date")
    n = len(idx)
    df = pd.DataFrame(
        {
            "open": base + np.arange(n), "high": base + 1 + np.arange(n), "low": base - 1 + np.arange(n),
            "close": base + 0.5 + np.arange(n), "adj_close": base + 0.4 + np.arange(n),
            "volume": np.arange(n, dtype="int64") * 1000,
        },
        index=idx,
    )
    if with_dividends:
        df["dividends"] = 0.0
        df["stock_splits"] = 0.0
    return df


def test_database_url_from_parts(monkeypatch):
    assert db.database_url() is None  # 설정이 없으면 None -> 대시보드는 parquet 을 써요
    monkeypatch.setenv("POSTGRES_USER", "stock")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/word")
    monkeypatch.setenv("POSTGRES_DB", "stock")
    assert db.database_url() == "postgresql+psycopg://stock:p%40ss%2Fword@localhost:5432/stock"
    monkeypatch.setenv("DATABASE_URL", "sqlite:///x.db")
    assert db.database_url() == "sqlite:///x.db"


def test_get_engine_without_config_explains():
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD"):
        db.get_engine()


def test_schema_statements_split():
    stmts = db._statements(db.schema_sql())
    assert len(stmts) == 4
    assert all(s.upper().startswith("CREATE") for s in stmts)


def test_init_schema_twice_is_safe(db_engine):
    db.init_schema(db_engine)  # 두 번 실행해도 에러가 나지 않아야 해요
    assert db.ping(db_engine)


def test_upsert_tickers_updates_name(db_engine):
    assert db.upsert_tickers(db_engine, WATCHLIST) == 2
    renamed = WATCHLIST.assign(name=["Samsung", "SPY ETF"])
    db.upsert_tickers(db_engine, renamed)
    s = db.summary(db_engine)
    assert sorted(s["name"]) == ["SPY ETF", "Samsung"]
    assert dict(zip(s["ticker"], s["rows"])) == {"005930": 0, "SPY": 0}


def test_upsert_prices_no_duplicates_and_updates(db_engine):
    db.upsert_tickers(db_engine, WATCHLIST)
    first = _price_frame(["2024-01-02", "2024-01-03", "2024-01-04"])
    assert db.upsert_prices(db_engine, "005930", first) == 3

    # 겹치는 날(01-04)은 새 값으로, 새 날(01-05)은 추가
    second = _price_frame(["2024-01-04", "2024-01-05"], base=200.0)
    db.upsert_prices(db_engine, "005930", second)

    out = db.read_prices(db_engine, "005930")
    assert list(out.index.strftime("%Y-%m-%d")) == ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    assert out.loc["2024-01-04", "close"] == pytest.approx(200.5)
    assert out.loc["2024-01-02", "close"] == pytest.approx(100.5)
    assert out["dividends"].isna().all()  # 국내 종목엔 배당 컬럼이 없어서 NULL


def test_upsert_prices_nan_becomes_null_and_skips_missing_close(db_engine):
    db.upsert_tickers(db_engine, WATCHLIST)
    df = _price_frame(["2024-01-02", "2024-01-03", "2024-01-04"], with_dividends=True)
    df.loc["2024-01-03", "volume"] = np.nan
    df.loc["2024-01-04", "close"] = np.nan  # 종가가 없는 날은 넣지 않아요
    df = df.drop(columns=["adj_close"])      # 수정종가가 없으면 종가로 채워요
    assert db.upsert_prices(db_engine, "SPY", df) == 2
    out = db.read_prices(db_engine, "SPY")
    assert len(out) == 2
    assert pd.isna(out.loc["2024-01-03", "volume"])
    assert out.loc["2024-01-02", "adj_close"] == out.loc["2024-01-02", "close"]


def test_read_adj_close_matches_parquet_panel(db_engine):
    db.upsert_tickers(db_engine, WATCHLIST)
    kr = _price_frame(["2024-01-02", "2024-01-03"])
    us = _price_frame(["2024-01-02", "2024-01-04"], base=400.0)
    db.upsert_prices(db_engine, "005930", kr)
    db.upsert_prices(db_engine, "SPY", us)

    from_db = db.read_adj_close(db_engine)
    from_files = storage.build_panel({"005930": kr, "SPY": us})
    pd.testing.assert_frame_equal(from_db, from_files[from_db.columns], check_freq=False)
    assert list(db.read_adj_close(db_engine, ["SPY"]).columns) == ["SPY"]


def test_read_adj_close_empty(db_engine):
    assert db.read_adj_close(db_engine).empty
    assert db.read_fx(db_engine) is None
    assert db.latest_dates(db_engine) == {}


def test_fx_roundtrip_and_latest_dates(db_engine):
    fx = pd.Series([1300.0, np.nan, 1310.0], index=pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]))
    assert db.upsert_fx(db_engine, fx) == 2
    db.upsert_fx(db_engine, pd.Series([1320.0], index=pd.to_datetime(["2024-01-04"])))
    out = db.read_fx(db_engine)
    assert out.name == "usdkrw"
    assert out.tolist() == [1300.0, 1320.0]

    db.upsert_tickers(db_engine, WATCHLIST)
    db.upsert_prices(db_engine, "SPY", _price_frame(["2024-01-02", "2024-01-09"]))
    assert db.latest_dates(db_engine) == {"SPY": pd.Timestamp("2024-01-09")}
