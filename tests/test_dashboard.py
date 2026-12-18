"""4단계 대시보드 계산 함수 테스트: 인터넷 없이, 작은 가짜 데이터로 확인해요."""

import numpy as np
import pandas as pd
import pytest

from stock_research import dashboard, storage

WATCHLIST = pd.DataFrame(
    {
        "ticker": ["005930", "069500", "SPY"],
        "name": ["삼성전자", "KODEX 200", "SPDR S&P 500 ETF"],
        "market": ["KR", "KR", "US"],
        "asset_type": ["stock", "etf", "etf"],
    }
)


def _prices(n=300, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2023-01-02", periods=n)
    rets = rng.normal([0.0005, 0.0003, 0.0004], [0.02, 0.01, 0.012], size=(n, 3))
    return pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=idx, columns=["005930", "069500", "SPY"])


def test_load_watchlist_keeps_leading_zero(tmp_path):
    path = tmp_path / "w.csv"
    path.write_text("ticker,name,market,asset_type\n005930,삼성전자,KR,stock\n", encoding="utf-8")
    wl = dashboard.load_watchlist(path)
    assert wl["ticker"].iloc[0] == "005930"
    assert dashboard.ticker_labels(wl) == {"005930": "삼성전자 (005930)"}


def test_load_prices_missing_returns_none(tmp_path):
    assert dashboard.load_prices(tmp_path) is None
    storage.save(_prices(5), dashboard.adj_close_path(tmp_path))
    assert dashboard.load_prices(tmp_path).shape == (5, 3)


def test_load_usdkrw_uses_cache_and_fetches_when_missing(tmp_path):
    calls = []

    def fake_fetch(start):
        calls.append(start)
        return pd.Series([1300.0, 1310.0], index=pd.bdate_range("2024-01-01", periods=2), name="Close")

    fx = dashboard.load_usdkrw(tmp_path, "2024-01-01", fetch=fake_fetch)
    assert fx.tolist() == [1300.0, 1310.0]
    assert dashboard.usdkrw_path(tmp_path).exists()
    # 두 번째는 저장된 파일을 읽으니 다시 받지 않아요
    dashboard.load_usdkrw(tmp_path, "2024-01-01", fetch=fake_fetch)
    assert len(calls) == 1


def test_load_usdkrw_falls_back_to_cache_when_fetch_fails(tmp_path):
    def broken(start):
        raise ConnectionError("막힘")

    assert dashboard.load_usdkrw(tmp_path, fetch=broken) is None
    storage.save(pd.Series([1300.0], index=pd.bdate_range("2024-01-01", periods=1), name="usdkrw").to_frame(),
                 dashboard.usdkrw_path(tmp_path))
    fx = dashboard.load_usdkrw(tmp_path, refresh=True, fetch=broken)
    assert fx.tolist() == [1300.0]


def test_period_start_and_slice():
    end = pd.Timestamp("2024-12-31")
    assert dashboard.period_start(end, "1년") == pd.Timestamp("2023-12-31")
    assert dashboard.period_start(end, "6개월") == pd.Timestamp("2024-06-30")
    assert dashboard.period_start(end, "전체") is None

    p = _prices(10)
    p.loc[:, "SPY"] = np.nan  # 기간 안에 데이터가 없는 종목은 빠져요
    out = dashboard.slice_period(p, p.index[2], p.index[5])
    assert list(out.columns) == ["005930", "069500"]
    assert len(out) == 4


def test_market_helpers():
    assert dashboard.usd_tickers(WATCHLIST, ["005930", "SPY"]) == ["SPY"]
    assert dashboard.is_mixed_market(WATCHLIST, ["005930", "SPY"])
    assert not dashboard.is_mixed_market(WATCHLIST, ["005930", "069500"])
    assert dashboard.return_freq(WATCHLIST, ["005930", "SPY"]) == "W-FRI"
    assert dashboard.return_freq(WATCHLIST, ["005930", "069500"]) is None


def test_convert_to_krw():
    p = pd.DataFrame({"005930": [70000.0, 71000.0], "SPY": [500.0, 510.0]}, index=pd.bdate_range("2024-01-01", periods=2))
    fx = pd.Series([1300.0, 1400.0], index=p.index)
    out, ok = dashboard.convert_to_krw(p, WATCHLIST, fx)
    assert ok and out["SPY"].tolist() == [650000.0, 714000.0]
    assert out["005930"].tolist() == [70000.0, 71000.0]

    same, ok = dashboard.convert_to_krw(p, WATCHLIST, None)  # 환율이 없으면 그대로 + 경고용 False
    assert not ok and same["SPY"].tolist() == [500.0, 510.0]

    kr_only, ok = dashboard.convert_to_krw(p[["005930"]], WATCHLIST, None)  # 달러 종목이 없으면 환율 필요 없음
    assert ok


def test_normalize_starts_at_100_per_ticker():
    p = pd.DataFrame({"A": [10.0, 12.0, 15.0], "B": [np.nan, 200.0, 100.0]}, index=pd.bdate_range("2024-01-01", periods=3))
    out = dashboard.normalize(p)
    assert out["A"].tolist() == pytest.approx([100, 120, 150])
    assert out["B"].iloc[1:].tolist() == pytest.approx([100, 50])  # B 는 데이터가 시작한 날이 100


def test_metrics_table_hand_numbers():
    p = pd.DataFrame({"A": [100.0, 150.0, 90.0]}, index=pd.bdate_range("2024-01-01", periods=3))
    t = dashboard.metrics_table(p, labels={"A": "에이"})
    assert t.loc["A", "종목"] == "에이"
    assert t.loc["A", "누적수익률"] == pytest.approx(-0.1)
    assert t.loc["A", "MDD"] == pytest.approx(-0.4)
    assert list(t.columns) == ["종목", "시작일", "누적수익률", "연환산수익률", "연환산변동성", "MDD", "샤프지수"]


def test_weights_from_percent():
    w = dashboard.weights_from_percent({"A": 30, "B": 30, "C": 60})
    assert w.tolist() == pytest.approx([0.25, 0.25, 0.5])
    with pytest.raises(ValueError):
        dashboard.weights_from_percent({"A": 0, "B": 0})


def test_strategy_weights_sum_to_one_and_respect_bounds():
    rets = _prices(500).pct_change().dropna()
    for name in ["동일비중", "샤프최대", "최소분산"]:
        w = dashboard.strategy_weights(name, rets, risk_free=0.03, bounds=(0, 0.5))
        assert w.sum() == pytest.approx(1.0)
        assert (w <= 0.5 + 1e-6).all() and (w >= 0).all()
    with pytest.raises(ValueError):
        dashboard.strategy_weights("몰라", rets)


def test_feasible_max_weight():
    assert dashboard.feasible_max_weight(3, 0.3) == pytest.approx(1 / 3)
    assert dashboard.feasible_max_weight(4, 0.4) == 0.4


def test_refresh_data_runs_collection(tmp_path, monkeypatch):
    wl = tmp_path / "w.csv"
    WATCHLIST.to_csv(wl, index=False)
    fake = _prices(5)

    def fake_fetch_price(ticker, market, start, end):
        return pd.DataFrame({"close": fake[ticker], "adj_close": fake[ticker]})

    monkeypatch.setattr(dashboard.cli.collect, "fetch_price", fake_fetch_price)
    monkeypatch.setattr(dashboard, "_fetch_usdkrw_fdr", lambda start: pd.Series([1300.0], index=fake.index[:1]))
    log = dashboard.refresh_data("2023-01-01", wl, tmp_path)
    assert "[OK]" in log and "환율: 저장 완료" in log
    assert dashboard.load_prices(tmp_path).shape == (5, 3)


# --- 5단계: DB 먼저, 안 되면 parquet ----------------------------------------------

def test_load_prices_auto_prefers_db_then_falls_back(tmp_path, db_engine):
    from stock_research import db

    storage.save(_prices(5), dashboard.adj_close_path(tmp_path))

    # DB 설정이 없으면 parquet
    prices, source = dashboard.load_prices_auto(tmp_path)
    assert source == dashboard.PARQUET and prices.shape == (5, 3)

    # DB 가 비어 있어도 parquet
    prices, source = dashboard.load_prices_auto(tmp_path, engine=db_engine)
    assert source == dashboard.PARQUET

    # DB 에 데이터가 있으면 DB
    db.upsert_tickers(db_engine, WATCHLIST)
    df = _prices(4)[["SPY"]].rename(columns={"SPY": "close"}).assign(adj_close=lambda d: d["close"])
    db.upsert_prices(db_engine, "SPY", df)
    prices, source = dashboard.load_prices_auto(tmp_path, engine=db_engine)
    assert source == dashboard.POSTGRES and list(prices.columns) == ["SPY"] and len(prices) == 4


def test_load_prices_auto_survives_db_down(tmp_path):
    from stock_research import db

    storage.save(_prices(5), dashboard.adj_close_path(tmp_path))
    broken = db.get_engine(f"sqlite:///{tmp_path}/no_such_dir/x.db")  # 연결이 안 되는 DB
    prices, source = dashboard.load_prices_auto(tmp_path, engine=broken)
    assert source == dashboard.PARQUET and prices.shape == (5, 3)


def test_load_usdkrw_auto(tmp_path, db_engine):
    from stock_research import db

    assert dashboard.load_usdkrw_auto(tmp_path, engine=None) is None
    fx = pd.Series([1300.0], index=pd.to_datetime(["2024-01-02"]), name="usdkrw")
    storage.save(fx.to_frame(), dashboard.usdkrw_path(tmp_path))
    assert dashboard.load_usdkrw_auto(tmp_path, engine=db_engine).tolist() == [1300.0]  # DB 비어 있음 -> 파일
    db.upsert_fx(db_engine, pd.Series([1400.0], index=pd.to_datetime(["2024-01-03"])))
    assert dashboard.load_usdkrw_auto(tmp_path, engine=db_engine).tolist() == [1400.0]
