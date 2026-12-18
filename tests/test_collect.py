"""네트워크 없이 돌아가는 테스트: 데이터 소스를 가짜 객체로 바꿔 끼워서 확인해요."""

from types import SimpleNamespace

import pandas as pd
import pytest

from stock_research import cli, collect, storage

DATES = pd.date_range("2024-01-02", periods=3, freq="B")


def fake_fdr_frame():
    return pd.DataFrame(
        {"Open": [1, 2, 3], "High": [2, 3, 4], "Low": [0, 1, 2], "Close": [1.5, 2.5, 3.5],
         "Volume": [10, 20, 30], "Change": [0.0, 0.1, 0.1]},
        index=pd.Index(DATES, name="Date"),
    )


def fake_yf_frame():
    idx = DATES.tz_localize("America/New_York")
    return pd.DataFrame(
        {"Open": [1, 2, 3], "High": [2, 3, 4], "Low": [0, 1, 2], "Close": [10, 11, 12],
         "Adj Close": [9, 10, 11], "Volume": [5, 6, 7], "Dividends": [0, 0.2, 0],
         "Stock Splits": [0, 0, 0]},
        index=idx,
    )


@pytest.fixture
def fake_sources(monkeypatch):
    fdr = SimpleNamespace(DataReader=lambda t, s, e=None: fake_fdr_frame())
    yf = SimpleNamespace(Ticker=lambda t: SimpleNamespace(history=lambda **kw: fake_yf_frame()))
    krx = SimpleNamespace(
        get_etf_ohlcv_by_date=lambda s, e, t: pd.DataFrame(
            {"NAV": [100.0, 100.0, 100.0], "시가": [1, 1, 1], "고가": [1, 1, 1], "저가": [1, 1, 1],
             "종가": [101.0, 99.0, 100.0], "거래량": [1, 1, 1], "거래대금": [1, 1, 1], "기초지수": [1, 1, 1]},
            index=DATES,
        ),
        get_market_cap=lambda s, e, t: pd.DataFrame(
            {"시가총액": [1e12] * 3, "거래량": [1] * 3, "거래대금": [1] * 3, "상장주식수": [100] * 3},
            index=DATES,
        ),
    )
    monkeypatch.setattr(collect, "_fdr", lambda: fdr)
    monkeypatch.setattr(collect, "_yf", lambda: yf)
    monkeypatch.setattr(collect, "_krx", lambda: krx)


def test_fetch_kr_standard_columns(fake_sources):
    df = collect.fetch_kr("005930", "2024-01-01")
    assert list(df.columns) == collect.STANDARD_COLUMNS
    assert df.index.name == "date"
    assert (df["adj_close"] == df["close"]).all()  # 국내는 이미 수정주가


def test_fetch_us_keeps_adj_close_and_drops_timezone(fake_sources):
    df = collect.fetch_us("AAPL", "2024-01-01")
    assert df.index.tz is None
    assert df["adj_close"].tolist() == [9, 10, 11]
    assert df["dividends"].sum() == pytest.approx(0.2)


def test_etf_nav_premium(fake_sources):
    df = collect.fetch_kr_etf_nav("069500", "2024-01-01", "2024-01-05")
    assert df["premium"].round(4).tolist() == [0.01, -0.01, 0.0]


def test_market_cap(fake_sources):
    df = collect.fetch_kr_market_cap("005930", "2024-01-01")
    assert {"market_cap", "shares"} <= set(df.columns)


def test_unknown_market():
    with pytest.raises(ValueError):
        collect.fetch_price("X", "JP", "2024-01-01")


@pytest.mark.parametrize("fmt", ["parquet", "csv"])
def test_cli_end_to_end(fake_sources, tmp_path, fmt):
    wl = tmp_path / "wl.csv"
    wl.write_text(
        "ticker,name,market,asset_type\n005930,삼성전자,KR,stock\n069500,KODEX 200,KR,etf\n^GSPC,S&P500,US,index\n",
        encoding="utf-8",
    )
    args = cli.parse_args(["--watchlist", str(wl), "--data-dir", str(tmp_path / "data"),
                           "--format", fmt, "--with-krx"])
    frames = cli.run(args)
    assert set(frames) == {"005930", "069500", "^GSPC"}

    back = storage.load_price("005930", "KR", fmt, tmp_path / "data")
    pd.testing.assert_frame_equal(back, frames["005930"], check_freq=False, check_dtype=False)
    assert (tmp_path / "data" / "raw" / "US" / f"_GSPC.{fmt}").exists()
    assert (tmp_path / "data" / "raw" / "KR_nav" / f"069500.{fmt}").exists()
    assert (tmp_path / "data" / "raw" / "KR_marcap" / f"005930.{fmt}").exists()

    panel = storage.load(tmp_path / "data" / "processed" / f"adj_close.{fmt}")
    assert list(panel.columns) == ["005930", "069500", "^GSPC"]
