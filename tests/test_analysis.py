"""2단계 분석 함수 테스트: 손으로 계산할 수 있는 작은 숫자로 확인해요."""

import numpy as np
import pandas as pd
import pytest

from stock_research import analysis

DATES = pd.date_range("2024-01-01", periods=5, freq="B")


def test_daily_returns_simple_and_log():
    p = pd.Series([100, 110, 99, 99, 108.9], index=DATES)
    r = analysis.daily_returns(p)
    assert r.round(4).tolist() == [0.1, -0.1, 0.0, 0.1]
    assert r.index[0] == DATES[1]  # 첫날은 전날이 없어서 빠져요
    lr = analysis.daily_returns(p, log=True)
    assert lr.iloc[0] == pytest.approx(np.log(1.1))


def test_daily_returns_skips_holiday_gaps():
    # 한국 휴장일(NaN)이 있어도 직전 거래일 대비로 계산돼야 해요
    panel = pd.DataFrame({"KR": [100, np.nan, 110, 121, 121], "US": [10, 11, 11, np.nan, 22]}, index=DATES)
    r = analysis.daily_returns(panel)
    assert r.loc[DATES[2], "KR"] == pytest.approx(0.10)  # 100 -> (휴장) -> 110
    assert np.isnan(r.loc[DATES[1], "KR"])
    assert r.loc[DATES[4], "US"] == pytest.approx(1.0)  # 11 -> (휴장) -> 22
    assert list(r.columns) == ["KR", "US"]


def test_cumulative_returns_matches_compounding():
    p = pd.Series([100, 150, 75, 90, 120], index=DATES)
    cum = analysis.cumulative_returns(p)
    assert cum.iloc[0] == 0
    assert cum.iloc[-1] == pytest.approx(0.2)
    # 일간 수익률을 곱해서 구한 값과 같아야 해요 (+50% 후 -50% 는 -25%)
    via_returns = (1 + analysis.daily_returns(p)).cumprod() - 1
    assert via_returns.iloc[1] == pytest.approx(-0.25)
    assert via_returns.iloc[-1] == pytest.approx(cum.iloc[-1])


def test_cumulative_returns_each_column_starts_at_zero():
    panel = pd.DataFrame({"A": [100, 110, 121, 121, 121], "B": [np.nan, np.nan, 50, 100, 100]}, index=DATES)
    cum = analysis.cumulative_returns(panel)
    assert cum.loc[DATES[2], "B"] == 0
    assert cum.loc[DATES[3], "B"] == pytest.approx(1.0)
    assert np.isnan(cum.loc[DATES[0], "B"])


def test_annualized_return_doubles_in_two_years():
    idx = pd.bdate_range("2020-01-01", periods=2 * 252 + 1)
    p = pd.Series(np.linspace(100, 200, len(idx)), index=idx)
    assert analysis.annualized_return(p) == pytest.approx(2 ** 0.5 - 1)


def test_annualized_volatility():
    r = pd.Series([0.01, -0.01] * 50)
    assert analysis.annualized_volatility(r) == pytest.approx(r.std() * np.sqrt(252))
    assert analysis.annualized_volatility(r, periods=52) == pytest.approx(r.std() * np.sqrt(52))


def test_rolling_volatility_window():
    r = pd.Series(np.random.default_rng(0).normal(0, 0.01, 100), index=pd.bdate_range("2024-01-01", periods=100))
    rv = analysis.rolling_volatility(r, window=20)
    assert rv.iloc[:19].isna().all()
    assert rv.iloc[-1] == pytest.approx(r.iloc[-20:].std() * np.sqrt(252))


def test_drawdown_and_mdd_from_glossary_example():
    # 용어 노트 예시: 100 -> 150(고점) -> 90 -> 160  =>  MDD -40%
    p = pd.Series([100, 150, 90, 120, 160], index=DATES)
    dd = analysis.drawdown(p)
    assert (dd <= 0).all()
    assert dd.round(4).tolist() == [0.0, 0.0, -0.4, -0.2, 0.0]
    assert analysis.max_drawdown(p) == pytest.approx(-0.4)

    info = analysis.max_drawdown_info(p)
    assert info["peak"] == DATES[1]
    assert info["trough"] == DATES[2]
    assert info["recovery"] == DATES[4]
    assert info["days_to_trough"] == 1
    assert info["days_to_recover"] == 2


def test_mdd_not_recovered():
    p = pd.Series([100, 120, 60, 80, 90], index=DATES)
    info = analysis.max_drawdown_info(p)
    assert info["mdd"] == pytest.approx(-0.5)
    assert info["recovery"] is None and info["days_to_recover"] is None


def test_beta_of_leveraged_series_is_two():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2024-01-01", periods=200)
    market = pd.Series(rng.normal(0, 0.01, 200), index=idx)
    returns = pd.DataFrame({"x2": market * 2, "same": market, "inverse": -market})
    b = analysis.beta(returns, market)
    assert b["x2"] == pytest.approx(2.0)
    assert b["same"] == pytest.approx(1.0)
    assert b["inverse"] == pytest.approx(-1.0)


def test_beta_uses_only_common_dates():
    idx = pd.bdate_range("2024-01-01", periods=6)
    market = pd.Series([0.01, -0.02, np.nan, 0.03, -0.01, 0.02], index=idx)
    stock = pd.Series([0.02, -0.04, 0.50, 0.06, -0.02, 0.04], index=idx)  # 시장 휴장일의 0.50 은 무시돼야 해요
    assert analysis.beta(stock, market) == pytest.approx(2.0)


def test_correlation_matrix():
    idx = pd.bdate_range("2024-01-01", periods=30)
    a = pd.Series(np.sin(np.arange(30)), index=idx)
    r = pd.DataFrame({"a": a, "same": a * 3, "opposite": -a})
    corr = analysis.correlation_matrix(r)
    assert corr.loc["a", "same"] == pytest.approx(1.0)
    assert corr.loc["a", "opposite"] == pytest.approx(-1.0)
    assert np.allclose(np.diag(corr), 1.0)
    # 함께 거래한 날이 너무 적으면 빈칸
    short = r.copy()
    short.iloc[5:, 2] = np.nan
    assert np.isnan(analysis.correlation_matrix(short).loc["a", "opposite"])


def test_to_period_prices_weekly():
    idx = pd.bdate_range("2024-01-01", periods=10)  # 월~금 2주
    p = pd.Series(range(10), index=idx, dtype=float)
    w = analysis.to_period_prices(p)
    assert w.tolist() == [4.0, 9.0]
    assert all(d.dayofweek == 4 for d in w.index)


def test_summary_with_per_ticker_benchmark():
    rng = np.random.default_rng(2)
    idx = pd.bdate_range("2023-01-02", periods=300)
    mkt = 100 * np.cumprod(1 + rng.normal(0, 0.01, 300))
    stock = 100 * np.cumprod(1 + 1.5 * (mkt[1:] / mkt[:-1] - 1))
    prices = pd.DataFrame({"KS11": mkt, "005930": np.r_[100, stock]}, index=idx)

    table = analysis.summary(prices, benchmarks={"005930": "KS11", "KS11": "KS11"})
    assert table.loc["005930", "베타"] == pytest.approx(1.5)
    assert table.loc["KS11", "베타"] == pytest.approx(1.0)
    assert {"누적수익률", "연환산수익률", "연환산변동성", "MDD"} <= set(table.columns)
    assert (table["MDD"] <= 0).all()

    no_beta = analysis.summary(prices)
    assert "베타" not in no_beta.columns
