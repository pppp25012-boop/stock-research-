"""4단계 대시보드용 계산 함수 (Streamlit 화면과 분리해 둔 순수 계산 부분).

화면 코드(app/streamlit_app.py)는 "무엇을 보여 줄지"만 다루고,
"무엇을 계산할지"는 여기서 해요. 그래서 이 파일의 함수는 pytest 로 바로 확인할 수 있어요.

이 모듈에서 하는 일
    1. 데이터 불러오기       load_watchlist, load_prices, load_usdkrw, refresh_data
                             load_prices_auto, load_usdkrw_auto (5단계: DB 먼저, 안 되면 parquet)
    2. 종목, 기간 고르기     ticker_labels, period_start, slice_period
    3. 통화, 주기 맞추기     usd_tickers, is_mixed_market, convert_to_krw, return_freq
    4. 화면용 표 만들기      normalize, metrics_table, weights_from_percent, strategy_weights
"""

from __future__ import annotations

import argparse
import contextlib
import io
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from . import analysis, cli, db, pipeline, portfolio, storage

PERIOD_PRESETS = {"6개월": 6, "1년": 12, "3년": 36, "5년": 60, "전체": None}
REBALANCE_OPTIONS = {"안 함 (바이앤홀드)": None, "매월": "M", "분기마다": "Q", "매년": "Y"}


# --- 1. 데이터 불러오기 -------------------------------------------------------

def load_watchlist(path: str | Path = "config/watchlist.csv") -> pd.DataFrame:
    """관심 종목 표. dtype=str 로 읽어서 '005930' 앞의 0이 사라지지 않게 해요."""
    return pd.read_csv(path, dtype=str)


def adj_close_path(data_dir: str | Path = "data") -> Path:
    return Path(data_dir) / "processed" / "adj_close.parquet"


def usdkrw_path(data_dir: str | Path = "data") -> Path:
    return Path(data_dir) / "processed" / "usdkrw.parquet"


def load_prices(data_dir: str | Path = "data") -> pd.DataFrame | None:
    """1단계에서 저장한 수정종가 표. 아직 수집 전이면 None."""
    path = adj_close_path(data_dir)
    if not path.exists():
        return None
    return storage.load(path).sort_index()


def _fetch_usdkrw_fdr(start: str) -> pd.Series:
    import FinanceDataReader as fdr

    return fdr.DataReader("USD/KRW", start)["Close"].rename("usdkrw")


def load_usdkrw(
    data_dir: str | Path = "data",
    start: str = "2015-01-01",
    refresh: bool = False,
    fetch: Callable[[str], pd.Series] | None = None,
) -> pd.Series | None:
    """원/달러 환율. 저장된 파일이 있으면 읽고, 없거나 refresh=True 면 새로 받아 저장해요.

    받기에 실패하면(인터넷, 사이트 문제) 저장된 파일이라도 쓰고, 그것도 없으면 None.
    fetch 는 테스트에서 가짜 함수를 넣으려고 열어 둔 자리예요.
    """
    path = usdkrw_path(data_dir)
    if path.exists() and not refresh:
        return storage.load(path)["usdkrw"]
    try:
        fx = (fetch or _fetch_usdkrw_fdr)(start).dropna()
        if fx.empty:
            raise ValueError("환율 데이터가 비어 있어요")
        storage.save(fx.rename("usdkrw").to_frame(), path)
        return fx.rename("usdkrw")
    except Exception:
        return storage.load(path)["usdkrw"] if path.exists() else None


def refresh_data(
    start: str,
    watchlist_path: str | Path = "config/watchlist.csv",
    data_dir: str | Path = "data",
) -> str:
    """관심 종목 전체를 다시 수집해요 (python -m stock_research.cli 와 같은 일).

    수집 중 출력되는 진행 상황 글을 모아 돌려줘요. 화면에 그대로 보여 주려고요.
    """
    args = argparse.Namespace(
        start=start, end=None, watchlist=str(watchlist_path), data_dir=str(data_dir),
        format="parquet", with_krx=False,
    )
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cli.run(args)
    fx = load_usdkrw(data_dir, start=start, refresh=True)
    buf.write("\n원/달러 환율: " + ("저장 완료" if fx is not None else "받지 못했어요 (이전 파일도 없음)"))
    engine = db_engine()
    if engine is not None:  # 5단계: DB 를 쓰고 있으면 받은 파일을 DB 에도 넣어요
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                db.init_schema(engine)
                res = pipeline.backfill_from_parquet(engine, load_watchlist(watchlist_path), Path(data_dir))
            buf.write(f"\nPostgreSQL 적재: {len(res['loaded'])}종목, 환율 {res['fx_rows']}행")
        except Exception as e:  # noqa: BLE001
            buf.write(f"\nPostgreSQL 적재 실패 (파일에는 저장됐어요): {e}")
    return buf.getvalue()


# --- 1-2. 5단계: PostgreSQL 에서 먼저 읽고, 안 되면 parquet 파일 ---------------------------

PARQUET = "parquet 파일"
POSTGRES = "PostgreSQL"


@lru_cache(maxsize=4)
def _engine_for(url: str):
    return db.get_engine(url)


def db_engine():
    """.env 에 DB 설정이 있으면 연결 도구를, 없으면 None 을 돌려줘요."""
    url = db.database_url()
    return _engine_for(url) if url else None


def load_prices_auto(data_dir: str | Path = "data", engine="auto") -> tuple[pd.DataFrame | None, str]:
    """수정종가 표와 '어디서 읽었는지'를 돌려줘요.

    DB 에 연결되고 데이터가 있으면 PostgreSQL 에서, 아니면(설정 없음, Docker 꺼짐, 테이블 비어 있음)
    1단계의 parquet 파일에서 읽어요. engine=None 이면 DB 를 안 써요.
    """
    engine = db_engine() if engine == "auto" else engine
    if engine is not None:
        try:
            prices = db.read_adj_close(engine)
            if not prices.empty:
                return prices, POSTGRES
        except Exception:  # noqa: BLE001 - DB 가 꺼져 있어도 화면은 떠야 해요
            pass
    return load_prices(data_dir), PARQUET


def load_usdkrw_auto(data_dir: str | Path = "data", engine="auto") -> pd.Series | None:
    """원/달러 환율. DB 에 있으면 DB, 없으면 저장된 parquet 파일 (없으면 None)."""
    engine = db_engine() if engine == "auto" else engine
    if engine is not None:
        try:
            fx = db.read_fx(engine)
            if fx is not None and not fx.empty:
                return fx
        except Exception:  # noqa: BLE001
            pass
    path = usdkrw_path(data_dir)
    return storage.load(path)["usdkrw"] if path.exists() else None


# --- 2. 종목, 기간 고르기 -------------------------------------------------------

def ticker_labels(watchlist: pd.DataFrame) -> dict[str, str]:
    """'005930' -> '삼성전자 (005930)' 처럼 화면에 보여 줄 이름."""
    return {r.ticker: f"{r.name} ({r.ticker})" for r in watchlist.itertuples(index=False)}


def period_start(end: pd.Timestamp, preset: str) -> pd.Timestamp | None:
    """끝 날짜에서 preset(6개월, 1년, ...)만큼 거슬러 올라간 시작일. '전체'면 None."""
    months = PERIOD_PRESETS[preset]
    if months is None:
        return None
    return pd.Timestamp(end) - pd.DateOffset(months=months)


def slice_period(prices: pd.DataFrame, start=None, end=None) -> pd.DataFrame:
    """기간을 잘라요. 그 기간에 데이터가 하나도 없는 종목(열)과 날짜(행)는 빼요."""
    out = prices.loc[start:end]
    return out.dropna(axis=1, how="all").dropna(axis=0, how="all")


# --- 3. 통화, 주기 맞추기 ---------------------------------------------------------

def usd_tickers(watchlist: pd.DataFrame, tickers) -> list[str]:
    """고른 종목 중 미국(달러) 종목."""
    us = set(watchlist.loc[watchlist["market"].str.upper() == "US", "ticker"])
    return [t for t in tickers if t in us]


def is_mixed_market(watchlist: pd.DataFrame, tickers) -> bool:
    """한국 종목과 미국 종목이 섞여 있나."""
    markets = watchlist.set_index("ticker").reindex(list(tickers))["market"].dropna().str.upper()
    return markets.nunique() > 1


def convert_to_krw(
    prices: pd.DataFrame, watchlist: pd.DataFrame, usdkrw: pd.Series | None
) -> tuple[pd.DataFrame, bool]:
    """미국 종목 가격을 원화로 바꿔요. (바꾼 표, 실제로 바꿨는지) 를 돌려줘요.

    환율이 없으면 바꾸지 않고 False 를 돌려줘요. 화면에서 경고를 띄우는 데 써요.
    """
    usd = usd_tickers(watchlist, prices.columns)
    if not usd:
        return prices, True
    if usdkrw is None or usdkrw.empty:
        return prices, False
    return portfolio.to_krw(prices, usdkrw, usd), True


def return_freq(watchlist: pd.DataFrame, tickers) -> str | None:
    """포트폴리오 계산에 쓸 수익률 주기. 한국 + 미국이 섞이면 주간(W-FRI), 아니면 일간(None)."""
    return "W-FRI" if is_mixed_market(watchlist, tickers) else None


# --- 4. 화면용 표 만들기 ------------------------------------------------------------

def normalize(prices: pd.DataFrame, base: float = 100.0) -> pd.DataFrame:
    """종목마다 첫날 가격을 base(100)로 맞춰요. 가격 수준이 달라도 성과를 한 차트에서 비교할 수 있어요."""
    return (analysis.cumulative_returns(prices) + 1) * base


def metrics_table(
    prices: pd.DataFrame,
    risk_free: float = 0.0,
    labels: dict[str, str] | None = None,
    periods: int = analysis.TRADING_DAYS,
) -> pd.DataFrame:
    """종목별 성적표: 누적수익률, 연환산수익률, 연환산변동성, MDD, 샤프지수.

    종목마다 자기 거래일만 써서 계산해요 (휴장일 빈칸은 빼요).
    """
    rets = analysis.daily_returns(prices)
    table = pd.DataFrame(
        {
            "시작일": prices.apply(lambda s: s.first_valid_index()),
            "누적수익률": cumulative_last(prices),
            "연환산수익률": analysis.annualized_return(prices, periods),
            "연환산변동성": analysis.annualized_volatility(rets, periods),
            "MDD": analysis.max_drawdown(prices),
            "샤프지수": portfolio.sharpe_ratio(rets, risk_free, periods),
        }
    )
    if labels:
        table.insert(0, "종목", [labels.get(t, t) for t in table.index])
    return table


def cumulative_last(prices: pd.DataFrame) -> pd.Series:
    """종목마다 마지막 누적 수익률 (마지막 가격 / 첫 가격 - 1)."""
    return prices.apply(lambda s: s.dropna().iloc[-1] / s.dropna().iloc[0] - 1 if s.notna().any() else np.nan)


def weights_from_percent(percent: dict[str, float]) -> pd.Series:
    """화면에서 입력한 % 비중을 합계 1 인 비중으로 바꿔요.

    합이 100 이 아니어도 비율대로 맞춰 줘요 (예: 30, 30, 60 -> 25%, 25%, 50%).
    """
    w = pd.Series(percent, dtype=float).clip(lower=0)
    total = w.sum()
    if total <= 0:
        raise ValueError("비중을 하나 이상 0보다 크게 입력해 주세요.")
    return w / total


def strategy_weights(
    name: str,
    returns: pd.DataFrame,
    risk_free: float = 0.0,
    periods: int = analysis.TRADING_DAYS,
    bounds: tuple[float, float] = (0.0, 1.0),
) -> pd.Series:
    """'동일비중', '샤프최대', '최소분산' 중 하나로 비중을 계산해요."""
    n = returns.shape[1]
    if name == "동일비중":
        return pd.Series(1.0 / n, index=returns.columns, name=name)
    if name == "샤프최대":
        return portfolio.max_sharpe_weights(returns, risk_free, periods, bounds)
    if name == "최소분산":
        return portfolio.min_variance_weights(returns, periods, bounds)
    raise ValueError(f"모르는 전략이에요: {name}")


def feasible_max_weight(n_assets: int, max_weight: float) -> float:
    """한 종목 최대 비중이 너무 작으면 합계 100%를 못 채워요 (예: 3종목 x 30% = 90%).

    그럴 땐 1/n (동일비중) 까지 올려서 최적화가 실패하지 않게 해요.
    """
    return max(max_weight, 1.0 / n_assets)
