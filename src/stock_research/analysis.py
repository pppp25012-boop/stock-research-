"""2단계 기초 분석: 수익률, 변동성, 최대낙폭(MDD), 베타, 상관관계.

입력은 1단계에서 만든 수정종가 표(data/processed/adj_close.parquet)예요.
    행 = 날짜, 열 = 종목, 값 = 수정종가(adj_close)
종목 하나(Series)를 넣어도, 여러 종목(DataFrame)을 넣어도 같은 함수로 계산돼요.

한국과 미국은 휴장일이 달라서 표에 빈칸(NaN)이 있어요.
그래서 수익률은 **종목마다 빈칸을 빼고** 계산해요. 그러면 휴장일 다음 날의 수익률이
"직전 거래일 대비"로 제대로 나오고, 빈칸 때문에 수익률이 사라지지 않아요.

용어 설명은 docs/glossary.md 의 '2단계' 부분을 같이 보세요.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252  # 1년 거래일 수 (주말, 공휴일 제외하면 대략 252일)

Prices = pd.Series | pd.DataFrame


def _per_column(data: Prices, fn) -> Prices:
    """Series 면 그대로, DataFrame 이면 열마다 fn 을 적용하고 원래 열 순서를 지켜요."""
    if isinstance(data, pd.Series):
        return fn(data)
    out = pd.concat({col: fn(data[col]) for col in data.columns}, axis=1)
    return out.reindex(columns=data.columns)


# --- 수익률 ----------------------------------------------------------------

def daily_returns(prices: Prices, log: bool = False) -> Prices:
    """일간 수익률 = 오늘 가격 / 직전 거래일 가격 - 1.

    log=True 면 로그수익률 ln(오늘/어제) 을 돌려줘요. 작은 값에서는 일반 수익률과 거의 같아요.
    종목마다 빈칸(휴장일)을 빼고 계산한 뒤, 날짜 순서대로 다시 합쳐요.
    첫날은 비교할 전날이 없어서 빠져요.
    """

    def one(s: pd.Series) -> pd.Series:
        s = s.dropna()
        r = np.log(s / s.shift(1)) if log else s / s.shift(1) - 1
        return r.iloc[1:]

    return _per_column(prices, one).sort_index()


def cumulative_returns(prices: Prices) -> Prices:
    """누적 수익률 = 그날 가격 / 첫 가격 - 1. (처음에 100만 원을 넣었다면 얼마나 불었나)

    종목마다 데이터가 시작되는 첫날을 기준(0%)으로 잡아요.
    휴장일 빈칸은 직전 값으로 채워서 선이 끊기지 않게 해요.
    """

    def one(s: pd.Series) -> pd.Series:
        s = s.dropna()
        return s / s.iloc[0] - 1

    return _per_column(prices, one).sort_index().ffill()


def annualized_return(prices: Prices, periods: int = TRADING_DAYS) -> float | pd.Series:
    """연환산 수익률(CAGR) = (마지막 / 처음) ** (1 / 년수) - 1.

    년수는 거래일 수 / 252 로 계산해요. "매년 평균 몇 %씩 불어났나"예요.
    """

    def one(s: pd.Series) -> float:
        s = s.dropna()
        years = (len(s) - 1) / periods
        if years <= 0:
            return np.nan
        return (s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1

    if isinstance(prices, pd.Series):
        return one(prices)
    return prices.apply(one)


# --- 변동성 ----------------------------------------------------------------

def annualized_volatility(returns: Prices, periods: int = TRADING_DAYS) -> float | pd.Series:
    """연환산 변동성 = 일간 수익률의 표준편차 x √252.

    하루 단위 출렁임을 1년 단위로 바꾼 값이에요. 주간 수익률이면 periods=52 를 넣어요.
    """
    return returns.std() * np.sqrt(periods)


def rolling_volatility(returns: Prices, window: int = 60, periods: int = TRADING_DAYS) -> Prices:
    """이동(롤링) 변동성: 최근 window 거래일만 보고 계산한 연환산 변동성을 날마다 구해요.

    window=60 이면 "최근 약 3개월 동안 얼마나 출렁였나". 시기마다 위험이 어떻게 변하는지 볼 수 있어요.
    """
    return _per_column(
        returns, lambda r: r.dropna().rolling(window).std() * np.sqrt(periods)
    ).sort_index()


# --- 낙폭 ------------------------------------------------------------------

def drawdown(prices: Prices) -> Prices:
    """낙폭(드로다운) = 그날 가격 / 그때까지의 최고가 - 1.

    항상 0 이하예요. 0 이면 신고가, -0.3 이면 고점 대비 30% 빠진 상태.
    휴장일 빈칸은 직전 값으로 채워서 차트 선이 끊기지 않게 해요.
    """
    return _per_column(prices, lambda s: s.dropna() / s.dropna().cummax() - 1).sort_index().ffill()


def max_drawdown(prices: Prices) -> float | pd.Series:
    """최대낙폭(MDD) = 낙폭 중 가장 깊은 값 (예: -0.35 는 -35%)."""
    return drawdown(prices).min()


def max_drawdown_info(prices: pd.Series) -> dict:
    """MDD 가 언제 시작해서 언제 바닥을 찍고, 언제 회복했는지 알려 줘요 (종목 하나).

    돌려주는 값
        mdd          최대낙폭 (음수)
        peak         떨어지기 직전 고점 날짜
        trough       가장 많이 떨어진 바닥 날짜
        recovery     고점 가격을 다시 넘어선 날짜 (아직 회복 못 했으면 None)
        days_to_trough   고점 → 바닥까지 걸린 거래일 수
        days_to_recover  바닥 → 회복까지 걸린 거래일 수 (회복 못 했으면 None)
    """
    s = prices.dropna()
    dd = s / s.cummax() - 1
    trough = dd.idxmin()
    peak = s.loc[:trough].idxmax()
    after = s.loc[trough:]
    recovered = after[after >= s.loc[peak]]
    recovery = recovered.index[0] if len(recovered) else None
    pos = s.index.get_loc
    return {
        "mdd": float(dd.min()),
        "peak": peak,
        "trough": trough,
        "recovery": recovery,
        "days_to_trough": pos(trough) - pos(peak),
        "days_to_recover": (pos(recovery) - pos(trough)) if recovery is not None else None,
    }


# --- 베타, 상관관계 ----------------------------------------------------------

def beta(returns: Prices, benchmark_returns: pd.Series) -> float | pd.Series:
    """베타 = Cov(종목, 시장) / Var(시장).

    "시장이 1% 움직일 때 이 종목은 평균 몇 % 움직였나"예요.
    종목과 벤치마크가 **둘 다 거래한 날**만 골라서 계산해요.
    (예: 미국 휴장일에는 S&P500 수익률이 없으니 그날은 빼요)
    """

    def one(r: pd.Series) -> float:
        both = pd.concat([r, benchmark_returns], axis=1, join="inner").dropna()
        if len(both) < 2:
            return np.nan
        stock, market = both.iloc[:, 0], both.iloc[:, 1]
        return stock.cov(market) / market.var()

    if isinstance(returns, pd.Series):
        return one(returns)
    return returns.apply(one)


def correlation_matrix(returns: pd.DataFrame, min_periods: int = 20) -> pd.DataFrame:
    """종목 간 상관계수 표 (-1 ~ +1).

    두 종목이 함께 거래한 날이 min_periods 보다 적으면 빈칸(NaN)으로 둬요.
    """
    return returns.corr(min_periods=min_periods)


def to_period_prices(prices: Prices, freq: str = "W-FRI") -> Prices:
    """일별 가격을 주간(기본: 금요일 종가)이나 월간('ME') 가격으로 바꿔요.

    한국과 미국은 장이 열리는 시간이 달라서(한국 장 마감 후 미국 장이 열림)
    일간 수익률로 상관관계를 재면 실제보다 낮게 나와요. 주간으로 바꾸면 이 시차 효과가 줄어요.
    """
    return prices.resample(freq).last()


# --- 한눈에 보기 -------------------------------------------------------------

def summary(
    prices: pd.DataFrame,
    benchmarks: dict[str, str] | str | None = None,
    periods: int = TRADING_DAYS,
) -> pd.DataFrame:
    """종목마다 주요 지표를 한 표로 정리해요.

    benchmarks
        None         베타를 계산하지 않아요
        'KS11'       모든 종목의 베타를 이 열(벤치마크) 기준으로
        {종목: 벤치마크}  종목마다 다른 벤치마크 (예: 국내는 KS11, 미국은 ^GSPC)
    """
    rets = daily_returns(prices)
    table = pd.DataFrame(
        {
            "시작일": prices.apply(lambda s: s.first_valid_index()),
            "누적수익률": cumulative_returns(prices).iloc[-1],
            "연환산수익률": annualized_return(prices, periods),
            "연환산변동성": annualized_volatility(rets, periods),
            "MDD": max_drawdown(prices),
        }
    )
    if benchmarks is not None:
        if isinstance(benchmarks, str):
            benchmarks = {col: benchmarks for col in prices.columns}
        table["벤치마크"] = pd.Series(benchmarks)
        table["베타"] = pd.Series(
            {
                col: beta(rets[col], rets[bm]) if bm in rets else np.nan
                for col, bm in benchmarks.items()
                if col in rets
            }
        )
    return table
