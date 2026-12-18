"""3단계 포트폴리오 이론: 여러 종목을 섞었을 때 가장 좋은 비중 찾기.

이 모듈에서 하는 일
    1. 데이터 맞추기       align_prices, to_krw, prepare_returns
    2. 포트폴리오 성적      portfolio_returns, portfolio_performance, sharpe_ratio
    3. 효율적 투자선        random_portfolios, efficient_frontier
    4. 최적 비중 찾기       max_sharpe_weights, min_variance_weights (scipy)
    5. 리밸런싱 백테스트    backtest, performance_table

입력은 2단계와 같은 수정종가 표예요 (행 = 날짜, 열 = 종목).

두 가지를 꼭 조심해야 해요.
- **통화**: 국내 종목은 원화, 미국 종목은 달러 가격이에요. 한 포트폴리오에 섞으려면
  미국 종목 가격을 원/달러 환율로 곱해 **원화로 바꾼 뒤** 계산해야 해요 (to_krw).
- **거래일 달력**: 한국과 미국은 휴장일이 달라요. 포트폴리오는 "모든 종목을 같은 날 함께 들고 있는"
  계산이라서, 날짜를 하나로 맞추고(휴장일은 직전 가격 유지) 모든 종목이 상장된 이후만 써요 (align_prices).
  한국-미국을 섞을 때는 주간 수익률(freq="W-FRI")로 계산하면 시차 효과도 줄어요.

용어 설명은 docs/glossary.md 의 '3단계' 부분을 같이 보세요.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from . import analysis

TRADING_DAYS = analysis.TRADING_DAYS
PERIODS_PER_YEAR = {"D": 252, "W": 52, "M": 12}

Weights = pd.Series | dict | list | np.ndarray


# --- 1. 데이터 맞추기 ---------------------------------------------------------

def align_prices(prices: pd.DataFrame) -> pd.DataFrame:
    """여러 종목 가격을 하나의 날짜 축으로 맞춰요.

    - 한쪽 나라만 쉬는 날(휴장일)은 직전 가격을 그대로 써요 (그날 수익률 0%).
    - 모든 종목이 거래를 시작한 날부터만 남겨요. (상장이 늦은 종목이 있으면 그날부터)
    - 모든 종목이 쉬는 날(주말 등)은 표에 원래 없어요.
    """
    start = prices.apply(lambda s: s.first_valid_index()).max()
    return prices.sort_index().ffill().loc[start:].dropna(how="any")


def to_krw(prices: pd.DataFrame, usdkrw: pd.Series, usd_columns: list[str]) -> pd.DataFrame:
    """달러 가격 열을 원화 가격으로 바꿔요: 원화 가격 = 달러 가격 x 그날 원/달러 환율.

    환율 데이터가 없는 날(휴일)은 직전 환율을 써요. 원화로 바꾼 수익률에는
    주가 변화와 환율 변화가 함께 들어가요 (원화로 투자한 한국 투자자의 실제 수익률).
    """
    out = prices.copy()
    fx = usdkrw.sort_index().reindex(out.index.union(usdkrw.index)).ffill().reindex(out.index)
    for col in usd_columns:
        if col in out:
            out[col] = out[col] * fx
    return out


def prepare_returns(prices: pd.DataFrame, freq: str | None = None) -> pd.DataFrame:
    """포트폴리오 계산용 수익률 표를 만들어요.

    freq=None      일간 수익률 (같은 나라 종목끼리면 이걸로 충분해요)
    freq="W-FRI"   주간 수익률 (한국 + 미국을 섞을 때 추천: 휴장일, 시차 효과가 줄어요)
    freq="ME"      월간 수익률
    연환산할 때는 periods 를 일간 252, 주간 52, 월간 12 로 맞춰 주세요 (periods_for 함수).
    """
    p = align_prices(prices)
    if freq:
        p = p.resample(freq).last().dropna(how="any")
    return p.pct_change().dropna(how="any")


def periods_for(freq: str | None) -> int:
    """수익률 주기에 맞는 1년 기간 수: None/일간 252, 주간 52, 월간 12."""
    if not freq:
        return TRADING_DAYS
    return PERIODS_PER_YEAR.get(freq[0].upper(), TRADING_DAYS)


# --- 2. 포트폴리오 성적 --------------------------------------------------------

def _as_weights(weights: Weights, columns) -> pd.Series:
    """비중을 종목 순서에 맞는 Series 로 바꾸고, 합이 1 인지 확인해요."""
    if isinstance(weights, dict):
        w = pd.Series(weights, dtype=float)
    elif isinstance(weights, pd.Series):
        w = weights.astype(float)
    else:
        w = pd.Series(np.asarray(weights, dtype=float), index=list(columns))
    missing = set(w.index) - set(columns)
    if missing:
        raise KeyError(f"가격/수익률 표에 없는 종목이에요: {sorted(missing)}")
    w = w.reindex(list(columns)).fillna(0.0)
    if not np.isclose(w.sum(), 1.0):
        raise ValueError(f"비중의 합이 1(100%)이어야 해요. 지금 합계: {w.sum():.4f}")
    return w


def portfolio_returns(returns: pd.DataFrame, weights: Weights) -> pd.Series:
    """포트폴리오 수익률 = 종목 수익률의 가중합 (w1 x r1 + w2 x r2 + ...).

    매일(매 기간) 비중을 처음 정한 대로 맞춘다고 가정한 계산이에요.
    실제로는 가격이 움직이면 비중이 조금씩 바뀌는데, 그건 backtest 에서 다뤄요.
    """
    w = _as_weights(weights, returns.columns)
    return (returns[w.index] * w).sum(axis=1, min_count=1).rename("portfolio")


def portfolio_performance(
    weights: Weights,
    returns: pd.DataFrame,
    risk_free: float = 0.0,
    periods: int = TRADING_DAYS,
) -> dict:
    """비중 하나로 연환산 기대수익률, 변동성, 샤프지수를 계산해요.

    기대수익률 = 평균 수익률 x periods (산술평균 기준)
    변동성     = sqrt(w' Σ w) x sqrt(periods)   (Σ = 공분산 행렬)
    샤프지수   = (기대수익률 - 무위험수익률) / 변동성
    """
    w = _as_weights(weights, returns.columns).to_numpy()
    mu = returns.mean().to_numpy() * periods
    cov = returns.cov().to_numpy() * periods
    ret = float(w @ mu)
    vol = float(np.sqrt(w @ cov @ w))
    return {"return": ret, "volatility": vol, "sharpe": (ret - risk_free) / vol if vol > 0 else np.nan}


def sharpe_ratio(returns: pd.Series | pd.DataFrame, risk_free: float = 0.0, periods: int = TRADING_DAYS):
    """샤프지수 = (연환산 평균 수익률 - 무위험수익률) / 연환산 변동성.

    "위험 1단위를 감수하고 무위험수익률보다 얼마나 더 벌었나"예요. 클수록 좋아요.
    risk_free 는 연 이율 (예: 0.03 = 연 3%).
    """
    excess = returns - risk_free / periods
    return excess.mean() * periods / (returns.std() * np.sqrt(periods))


# --- 3. 효율적 투자선 --------------------------------------------------------

def random_portfolios(
    returns: pd.DataFrame,
    n: int = 5000,
    risk_free: float = 0.0,
    periods: int = TRADING_DAYS,
    seed: int | None = 42,
) -> pd.DataFrame:
    """비중을 무작위로 n 번 뽑아 각각의 수익률, 변동성, 샤프지수를 계산해요.

    점으로 찍으면 왼쪽 위 가장자리가 "효율적 투자선" 모양으로 드러나요.
    돌려주는 표: return, volatility, sharpe 열 + 종목별 비중 열.
    비중은 디리클레 분포로 뽑아요 (모두 0 이상, 합계 1).
    """
    rng = np.random.default_rng(seed)
    w = rng.dirichlet(np.ones(returns.shape[1]), size=n)
    mu = returns.mean().to_numpy() * periods
    cov = returns.cov().to_numpy() * periods
    rets = w @ mu
    vols = np.sqrt(np.einsum("ij,jk,ik->i", w, cov, w))
    out = pd.DataFrame({"return": rets, "volatility": vols, "sharpe": (rets - risk_free) / vols})
    return pd.concat([out, pd.DataFrame(w, columns=returns.columns)], axis=1)


def _optimize(objective, n: int, bounds, constraints=()) -> np.ndarray:
    cons = [{"type": "eq", "fun": lambda w: w.sum() - 1.0}, *constraints]
    x0 = np.full(n, 1.0 / n)
    res = minimize(objective, x0, method="SLSQP", bounds=[bounds] * n, constraints=cons,
                   options={"maxiter": 1000, "ftol": 1e-12})
    if not res.success:
        raise RuntimeError(f"최적화가 실패했어요: {res.message}")
    w = res.x
    if bounds[0] is not None and bounds[0] >= 0:
        w = np.clip(w, 0.0, None)  # 0 근처의 아주 작은 음수(계산 오차) 정리
    return w / w.sum()


def min_variance_weights(
    returns: pd.DataFrame,
    periods: int = TRADING_DAYS,
    bounds: tuple[float, float] = (0.0, 1.0),
) -> pd.Series:
    """최소분산 포트폴리오: 변동성이 가장 작아지는 비중.

    수익률 예측은 전혀 쓰지 않고 공분산(얼마나 출렁이고, 얼마나 같이 움직이나)만 써요.
    bounds=(0, 1) 은 "공매도 없음, 한 종목 최대 100%". 한 종목 최대 40% 로 하려면 (0, 0.4).
    """
    cov = returns.cov().to_numpy() * periods
    w = _optimize(lambda w: w @ cov @ w, returns.shape[1], bounds)
    return pd.Series(w, index=returns.columns, name="최소분산")


def max_sharpe_weights(
    returns: pd.DataFrame,
    risk_free: float = 0.0,
    periods: int = TRADING_DAYS,
    bounds: tuple[float, float] = (0.0, 1.0),
) -> pd.Series:
    """샤프지수 최대 포트폴리오(접점 포트폴리오): 위험 대비 수익이 가장 좋은 비중."""
    mu = returns.mean().to_numpy() * periods
    cov = returns.cov().to_numpy() * periods

    def neg_sharpe(w):
        vol = np.sqrt(w @ cov @ w)
        return -(w @ mu - risk_free) / vol

    w = _optimize(neg_sharpe, returns.shape[1], bounds)
    return pd.Series(w, index=returns.columns, name="샤프최대")


def efficient_frontier(
    returns: pd.DataFrame,
    n_points: int = 40,
    periods: int = TRADING_DAYS,
    bounds: tuple[float, float] = (0.0, 1.0),
) -> pd.DataFrame:
    """효율적 투자선: 목표 수익률마다 변동성을 가장 작게 만드는 비중을 구해 이은 선.

    최소분산 포트폴리오의 수익률부터 가장 수익률이 높은 종목의 수익률까지 n_points 개를 계산해요.
    돌려주는 표: return, volatility 열 + 종목별 비중 열.
    """
    mu = returns.mean().to_numpy() * periods
    cov = returns.cov().to_numpy() * periods
    w_min = min_variance_weights(returns, periods, bounds).to_numpy()
    lo, hi = float(w_min @ mu), float(mu.max())
    rows = []
    for target in np.linspace(lo, hi, n_points):
        cons = [{"type": "eq", "fun": lambda w, t=target: w @ mu - t}]
        try:
            w = _optimize(lambda w: w @ cov @ w, len(mu), bounds, cons)
        except RuntimeError:
            continue  # 비중 제한 때문에 도달할 수 없는 목표 수익률은 건너뛰어요
        rows.append([float(w @ mu), float(np.sqrt(w @ cov @ w)), *w])
    return pd.DataFrame(rows, columns=["return", "volatility", *returns.columns])


# --- 4. 리밸런싱 백테스트 -----------------------------------------------------

REBALANCE_FREQ = {"W": "W", "M": "M", "Q": "Q", "Y": "Y"}


@dataclass
class BacktestResult:
    """백테스트 결과.

    value      날마다 포트폴리오 평가금액 (처음 = initial)
    weights    날마다 실제 비중 (가격이 움직이면서 목표 비중에서 벗어나는 모습)
    turnover   리밸런싱한 날 사고판 금액 비율 (매수+매도 합 / 2 / 평가금액)
    """

    value: pd.Series
    weights: pd.DataFrame
    turnover: pd.Series

    @property
    def returns(self) -> pd.Series:
        return self.value.pct_change().dropna()


def rebalance_dates(index: pd.DatetimeIndex, freq: str | None) -> pd.DatetimeIndex:
    """각 기간(주/월/분기/년)의 마지막 거래일. 마지막 날은 빼요 (그날 사도 의미가 없어서)."""
    if not freq:
        return pd.DatetimeIndex([])
    key = REBALANCE_FREQ[freq[0].upper()]
    last = pd.Series(index, index=index).groupby(index.to_period(key)).max()
    return pd.DatetimeIndex(last.values[:-1])


def backtest(
    prices: pd.DataFrame,
    weights: Weights,
    rebalance: str | None = "Q",
    initial: float = 1.0,
    cost: float = 0.0,
) -> BacktestResult:
    """정해진 비중으로 투자하고, 주기마다 원래 비중으로 되돌리는(리밸런싱) 실험을 해요.

    rebalance  None = 처음에 사고 그대로 두기(바이앤홀드)
               "M" 매월 / "Q" 분기마다 / "Y" 매년 말 (그 기간의 마지막 거래일 종가에 맞춰요)
    cost       거래비용 비율 (예: 0.001 = 사고판 금액의 0.1%). 리밸런싱할 때 평가금액에서 빼요.

    가격 표는 align_prices 로 날짜를 맞춘 뒤 계산해요. 통화가 섞여 있으면 먼저 to_krw 로 바꾸세요.
    """
    p = align_prices(prices)
    w_target = _as_weights(weights, p.columns)
    p = p[w_target.index]
    dates = set(rebalance_dates(p.index, rebalance))

    px = p.to_numpy()
    target = w_target.to_numpy()
    shares = initial * target / px[0]
    values, weights_hist, turnover = [], [], {}
    for i, day in enumerate(p.index):
        holdings = shares * px[i]
        total = holdings.sum()
        if day in dates:
            traded = np.abs(total * target - holdings).sum() / 2
            turnover[day] = traded / total
            total -= 2 * traded * cost  # 판 금액 + 산 금액에 각각 비용
            shares = total * target / px[i]
            holdings = shares * px[i]
        values.append(total)
        weights_hist.append(holdings / total)
    return BacktestResult(
        value=pd.Series(values, index=p.index, name="value"),
        weights=pd.DataFrame(weights_hist, index=p.index, columns=p.columns),
        turnover=pd.Series(turnover, dtype=float, name="turnover"),
    )


def performance_table(
    values: dict[str, pd.Series],
    risk_free: float = 0.0,
    periods: int = TRADING_DAYS,
) -> pd.DataFrame:
    """평가금액(또는 가격) 시리즈 여러 개를 같은 기준으로 비교하는 성적표.

    전략끼리 공정하게 비교하려고 모두 겹치는 기간만 쓰고, 날짜는 align_prices 로 맞춰요.
    """
    df = align_prices(pd.DataFrame(values))
    rets = df.pct_change().dropna()
    return pd.DataFrame(
        {
            "누적수익률": df.iloc[-1] / df.iloc[0] - 1,
            "연환산수익률": analysis.annualized_return(df, periods),
            "연환산변동성": analysis.annualized_volatility(rets, periods),
            "샤프지수": sharpe_ratio(rets, risk_free, periods),
            "MDD": analysis.max_drawdown(df),
        }
    )
