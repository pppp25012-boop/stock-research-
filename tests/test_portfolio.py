"""3단계 포트폴리오 함수 테스트: 손으로 풀 수 있는 공식과 작은 숫자로 확인해요."""

import numpy as np
import pandas as pd
import pytest

from stock_research import portfolio

DATES = pd.date_range("2024-01-01", periods=5, freq="B")


def _random_returns(n_days=3000, seed=0):
    """평균, 변동성, 상관관계를 알고 있는 가짜 일간 수익률 3종목."""
    rng = np.random.default_rng(seed)
    mu = np.array([0.0006, 0.0004, 0.0002])
    vol = np.array([0.02, 0.012, 0.006])
    corr = np.array([[1, 0.3, -0.1], [0.3, 1, 0.0], [-0.1, 0.0, 1]])
    cov = np.outer(vol, vol) * corr
    data = rng.multivariate_normal(mu, cov, size=n_days)
    return pd.DataFrame(data, columns=["A", "B", "C"], index=pd.bdate_range("2014-01-01", periods=n_days))


# --- 데이터 맞추기 ------------------------------------------------------------

def test_align_prices_fills_holidays_and_trims_start():
    prices = pd.DataFrame(
        {"KR": [100, 101, np.nan, 103, 104], "US": [np.nan, 50, 51, np.nan, 53]}, index=DATES
    )
    out = portfolio.align_prices(prices)
    assert out.index[0] == DATES[1]  # US 가 시작한 날부터
    assert out.loc[DATES[2], "KR"] == 101  # 한국 휴장일은 직전 가격
    assert out.loc[DATES[3], "US"] == 51  # 미국 휴장일은 직전 가격
    assert not out.isna().any().any()


def test_to_krw_multiplies_usd_columns_only():
    prices = pd.DataFrame({"005930": [70000, 71000], "AAPL": [100.0, 110.0]}, index=DATES[:2])
    fx = pd.Series([1300.0], index=[pd.Timestamp("2023-12-29")])  # 그 전 환율만 있어도 이어 써요
    fx = pd.concat([fx, pd.Series([1400.0], index=[DATES[1]])])
    out = portfolio.to_krw(prices, fx, ["AAPL"])
    assert out["005930"].tolist() == [70000, 71000]
    assert out["AAPL"].tolist() == [130000.0, 154000.0]
    # 원화 수익률 = (1 + 주가 +10%) x (1 + 환율 +7.69%) - 1
    krw_ret = out["AAPL"].pct_change().iloc[-1]
    assert krw_ret == pytest.approx(1.1 * 1400 / 1300 - 1)


def test_prepare_returns_weekly():
    idx = pd.bdate_range("2024-01-01", periods=10)
    prices = pd.DataFrame({"A": np.arange(10, 20.0), "B": np.arange(20, 30.0)}, index=idx)
    r = portfolio.prepare_returns(prices, freq="W-FRI")
    assert len(r) == 1  # 금요일 종가 2개 -> 주간 수익률 1개
    assert r["A"].iloc[0] == pytest.approx(19 / 14 - 1)
    assert portfolio.periods_for("W-FRI") == 52
    assert portfolio.periods_for(None) == 252


# --- 포트폴리오 성적 -----------------------------------------------------------

def test_portfolio_returns_is_weighted_sum():
    r = pd.DataFrame({"A": [0.10, -0.02], "B": [0.00, 0.04]})
    pr = portfolio.portfolio_returns(r, {"A": 0.6, "B": 0.4})
    assert pr.round(6).tolist() == [0.06, 0.004]


def test_weights_must_sum_to_one_and_exist():
    r = pd.DataFrame({"A": [0.1], "B": [0.0]})
    with pytest.raises(ValueError):
        portfolio.portfolio_returns(r, {"A": 0.6, "B": 0.6})
    with pytest.raises(KeyError):
        portfolio.portfolio_returns(r, {"A": 0.5, "Z": 0.5})


def test_sharpe_ratio_formula():
    r = pd.Series([0.01, 0.03, -0.01, 0.01])
    expected = (r.mean() - 0.02 / 252) * 252 / (r.std() * np.sqrt(252))
    assert portfolio.sharpe_ratio(r, risk_free=0.02) == pytest.approx(expected)


def test_portfolio_performance_matches_direct_calculation():
    r = _random_returns()
    w = {"A": 0.5, "B": 0.3, "C": 0.2}
    perf = portfolio.portfolio_performance(w, r, risk_free=0.01)
    pr = portfolio.portfolio_returns(r, w)
    assert perf["return"] == pytest.approx(pr.mean() * 252)
    assert perf["volatility"] == pytest.approx(pr.std() * np.sqrt(252))
    assert perf["sharpe"] == pytest.approx(portfolio.sharpe_ratio(pr, 0.01))


def test_diversification_lowers_volatility():
    # 상관관계가 1 보다 작으면 섞은 포트폴리오의 변동성 < 각 변동성의 가중평균
    r = _random_returns()
    w = {"A": 0.5, "B": 0.5, "C": 0.0}
    perf = portfolio.portfolio_performance(w, r)
    vols = r.std() * np.sqrt(252)
    assert perf["volatility"] < 0.5 * vols["A"] + 0.5 * vols["B"]


# --- 최적화 ------------------------------------------------------------------

def test_min_variance_two_assets_matches_formula():
    r = _random_returns()[["A", "B"]]
    s1, s2 = r.std()
    rho = r.corr().iloc[0, 1]
    w1 = (s2**2 - rho * s1 * s2) / (s1**2 + s2**2 - 2 * rho * s1 * s2)
    w = portfolio.min_variance_weights(r)
    assert w["A"] == pytest.approx(w1, abs=1e-4)
    assert w.sum() == pytest.approx(1.0)


def test_max_sharpe_matches_tangency_formula():
    # 공매도 제한이 걸리지 않는 경우, 접점 포트폴리오 비중 ∝ Σ⁻¹(μ - rf)
    r = _random_returns()
    rf = 0.01
    mu = r.mean() * 252
    cov = r.cov() * 252
    raw = np.linalg.solve(cov.to_numpy(), (mu - rf).to_numpy())
    expected = raw / raw.sum()
    assert (expected > 0).all()
    w = portfolio.max_sharpe_weights(r, risk_free=rf)
    assert w.to_numpy() == pytest.approx(expected, abs=1e-3)


def test_optimizers_beat_random_portfolios_and_respect_bounds():
    r = _random_returns()
    rnd = portfolio.random_portfolios(r, n=2000, risk_free=0.01)
    assert np.allclose(rnd[["A", "B", "C"]].sum(axis=1), 1)
    ms = portfolio.portfolio_performance(portfolio.max_sharpe_weights(r, 0.01), r, 0.01)
    mv = portfolio.portfolio_performance(portfolio.min_variance_weights(r), r)
    assert ms["sharpe"] >= rnd["sharpe"].max() - 1e-9
    assert mv["volatility"] <= rnd["volatility"].min() + 1e-9

    capped = portfolio.max_sharpe_weights(r, 0.01, bounds=(0, 0.4))
    assert capped.max() <= 0.4 + 1e-6 and capped.min() >= -1e-9


def test_efficient_frontier_is_increasing_and_on_the_edge():
    r = _random_returns()
    ef = portfolio.efficient_frontier(r, n_points=15)
    assert ef["return"].is_monotonic_increasing
    assert ef["volatility"].is_monotonic_increasing  # 최소분산 지점 위쪽 가지만 그려요
    rnd = portfolio.random_portfolios(r, n=2000)
    # 투자선의 어느 점보다 수익률이 높으면서 변동성은 더 낮은 무작위 포트폴리오는 없어야 해요
    for _, pt in ef.iterrows():
        better = rnd[(rnd["return"] >= pt["return"]) & (rnd["volatility"] < pt["volatility"] - 1e-6)]
        assert better.empty


# --- 백테스트 ----------------------------------------------------------------

def test_buy_and_hold_lets_weights_drift():
    prices = pd.DataFrame({"A": [100, 200, 200, 200, 200], "B": [100, 100, 100, 100, 100]}, index=DATES)
    bt = portfolio.backtest(prices, {"A": 0.5, "B": 0.5}, rebalance=None)
    assert bt.value.iloc[-1] == pytest.approx(1.5)  # 0.5 x 2 + 0.5 x 1
    assert bt.weights.iloc[-1]["A"] == pytest.approx(2 / 3)
    assert bt.turnover.empty


def test_rebalancing_resets_weights_and_harvests_mean_reversion():
    # A 가 두 배가 됐다가 원래대로 돌아오는 동안 B 는 그대로.
    # 바이앤홀드는 제자리(1.0), 리밸런싱은 오른 A 를 일부 팔고 B 를 사 둬서 이득을 봐요.
    idx = pd.bdate_range("2024-01-01", periods=3)
    prices = pd.DataFrame({"A": [100, 200, 100], "B": [100, 100, 100]}, index=idx)
    hold = portfolio.backtest(prices, {"A": 0.5, "B": 0.5}, rebalance=None)
    assert hold.value.iloc[-1] == pytest.approx(1.0)

    # 2일째 종가에 리밸런싱: 1.5 -> A 0.75, B 0.75 -> 3일째 A 반토막 -> 0.375 + 0.75
    idx2 = pd.DatetimeIndex(["2024-01-31", "2024-02-29", "2024-03-29"])
    prices2 = prices.set_axis(idx2)
    monthly = portfolio.backtest(prices2, {"A": 0.5, "B": 0.5}, rebalance="M")
    assert list(monthly.turnover.index) == list(idx2[:2])  # 마지막 날은 리밸런싱 안 해요
    assert monthly.value.iloc[-1] == pytest.approx(1.125)
    assert monthly.weights.loc[idx2[1]].tolist() == pytest.approx([0.5, 0.5])


def test_transaction_cost_reduces_value():
    idx = pd.DatetimeIndex(["2024-01-31", "2024-02-29", "2024-03-29"])
    prices = pd.DataFrame({"A": [100, 200, 100], "B": [100, 100, 100]}, index=idx)
    free = portfolio.backtest(prices, {"A": 0.5, "B": 0.5}, rebalance="M")
    costly = portfolio.backtest(prices, {"A": 0.5, "B": 0.5}, rebalance="M", cost=0.01)
    assert costly.value.iloc[-1] < free.value.iloc[-1]
    # 2월 말: 평가금액 1.5 에서 0.25 를 팔고 0.25 를 사요 -> 회전율 1/6
    assert free.turnover.iloc[1] == pytest.approx(0.25 / 1.5)


def test_rebalance_dates_are_period_ends():
    idx = pd.bdate_range("2024-01-01", "2024-12-31")
    q = portfolio.rebalance_dates(idx, "Q")
    assert [d.strftime("%Y-%m-%d") for d in q] == ["2024-03-29", "2024-06-28", "2024-09-30"]
    assert len(portfolio.rebalance_dates(idx, "M")) == 11


def test_performance_table_aligns_calendars():
    kr = pd.Series([100, 110, np.nan, 121.0], index=DATES[:4])
    us = pd.Series([10, np.nan, 11, 12.0], index=DATES[:4])
    table = portfolio.performance_table({"kr": kr, "us": us})
    assert table.loc["kr", "누적수익률"] == pytest.approx(0.21)
    assert table.loc["us", "누적수익률"] == pytest.approx(0.2)
    assert set(table.columns) == {"누적수익률", "연환산수익률", "연환산변동성", "샤프지수", "MDD"}
