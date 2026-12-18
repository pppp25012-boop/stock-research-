"""시세 데이터 수집 모듈.

어떤 데이터 소스를 쓰든 결과는 같은 모양(표준 컬럼)으로 맞춰서 돌려줍니다.
그래야 2단계(수익률, 변동성 계산)에서 국내/해외를 구분하지 않고 같은 코드로 분석할 수 있어요.

표준 컬럼 (인덱스는 날짜 `date`):
    open       시가: 그날 첫 거래 가격
    high       고가: 그날 가장 높았던 가격
    low        저가: 그날 가장 낮았던 가격
    close      종가: 그날 마지막 거래 가격
    adj_close  수정종가: 배당, 액면분할 등을 반영해 과거 가격을 고친 종가 (수익률 계산은 이걸로!)
    volume     거래량: 그날 거래된 주식 수

데이터 소스
    - 국내 주식/ETF/지수: FinanceDataReader (네이버 금융 기반, 로그인 필요 없음)
    - 해외 주식/ETF/지수: yfinance (Yahoo Finance)
    - 국내 ETF NAV, 시가총액: pykrx (KRX 정보데이터시스템 로그인 필요.
      프로젝트 루트의 .env 파일에 KRX_ID, KRX_PW 를 적어 두면 자동으로 읽어요)
"""

from __future__ import annotations

import os

import pandas as pd

STANDARD_COLUMNS = ["open", "high", "low", "close", "adj_close", "volume"]


# --- 라이브러리 로더 -------------------------------------------------------
# import 를 함수 안에서 하면 (1) 필요할 때만 불러오고
# (2) 테스트에서 가짜 객체로 바꿔 끼우기 쉬워요.

def _fdr():
    import FinanceDataReader as fdr

    return fdr


def _yf():
    import yfinance as yf

    return yf


def load_env() -> bool:
    """프로젝트의 .env 파일을 찾아 환경 변수(KRX_ID, KRX_PW 등)로 읽어 들여요.

    현재 폴더에서 위쪽으로 올라가며 .env 를 찾기 때문에, notebooks/ 안에서 실행해도
    프로젝트 루트의 .env 를 찾아요. 이미 설정된 환경 변수는 덮어쓰지 않아요.
    .env 를 찾아 읽었으면 True 를 돌려줘요.
    """
    try:
        from dotenv import find_dotenv, load_dotenv
    except ImportError:  # python-dotenv 가 없으면 터미널에서 export 한 값만 써요
        return False
    path = find_dotenv(usecwd=True)
    return bool(path) and load_dotenv(path, override=False)


def has_krx_login() -> bool:
    """KRX_ID, KRX_PW 가 둘 다 설정되어 있는지 확인해요 (.env 포함)."""
    load_env()
    return bool(os.getenv("KRX_ID") and os.getenv("KRX_PW"))


def _krx():
    # pykrx 는 KRX_ID/KRX_PW 환경 변수로 로그인하므로, import 전에 .env 를 먼저 읽어요.
    load_env()
    from pykrx import stock

    return stock


# --- 공통 도우미 -----------------------------------------------------------

def _yyyymmdd(date: str | pd.Timestamp | None) -> str:
    """'2024-01-02' 같은 날짜를 pykrx 가 원하는 '20240102' 형식으로 바꿔요."""
    ts = pd.Timestamp.today() if date is None else pd.Timestamp(date)
    return ts.strftime("%Y%m%d")


def _finalize(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """인덱스를 시간대 없는 날짜로 맞추고, 정렬하고, 필요한 컬럼만 남겨요."""
    df = df.copy()
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    df.index = df.index.normalize()
    df.index.name = "date"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df[[c for c in columns if c in df.columns]]


# --- 국내 -----------------------------------------------------------------

def fetch_kr(ticker: str, start: str, end: str | None = None) -> pd.DataFrame:
    """국내 주식, ETF, 지수의 일별 시세를 가져와요 (FinanceDataReader).

    ticker 예: '005930'(삼성전자), '069500'(KODEX 200), 'KS11'(코스피 지수)

    FinanceDataReader 의 국내 시세(네이버 차트)는 이미 수정주가가 반영된 값이라
    별도의 'Adj Close' 컬럼이 없어요. 그래서 close 를 그대로 adj_close 로 씁니다.
    """
    raw = _fdr().DataReader(ticker, start, end)
    df = raw.rename(
        columns={
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Adj Close": "adj_close",
            "Volume": "volume",
        }
    )
    if "adj_close" not in df.columns:
        df["adj_close"] = df["close"]
    return _finalize(df, STANDARD_COLUMNS)


def fetch_kr_etf_nav(ticker: str, start: str, end: str | None = None) -> pd.DataFrame:
    """국내 ETF 의 NAV(순자산가치)와 괴리율을 가져와요 (pykrx, KRX 로그인 필요).

    NAV  = ETF 가 담고 있는 자산의 1주당 실제 가치
    종가 = 시장에서 실제로 거래된 가격
    괴리율(premium) = 종가 / NAV - 1  (양수면 실제 가치보다 비싸게 거래되는 중)
    """
    raw = _krx().get_etf_ohlcv_by_date(_yyyymmdd(start), _yyyymmdd(end), ticker)
    df = raw.rename(
        columns={
            "NAV": "nav",
            "시가": "open",
            "고가": "high",
            "저가": "low",
            "종가": "close",
            "거래량": "volume",
            "거래대금": "value",
            "기초지수": "base_index",
        }
    )
    df["premium"] = df["close"] / df["nav"] - 1
    return _finalize(df, ["nav", "close", "premium", "volume", "value", "base_index"])


def fetch_kr_market_cap(ticker: str, start: str, end: str | None = None) -> pd.DataFrame:
    """국내 종목의 시가총액과 상장주식수를 가져와요 (pykrx, KRX 로그인 필요).

    시가총액 = 주가 x 상장주식수  (회사 전체를 지금 가격으로 사려면 드는 돈)
    """
    raw = _krx().get_market_cap(_yyyymmdd(start), _yyyymmdd(end), ticker)
    df = raw.rename(
        columns={
            "시가총액": "market_cap",
            "거래량": "volume",
            "거래대금": "value",
            "상장주식수": "shares",
        }
    )
    return _finalize(df, ["market_cap", "shares", "volume", "value"])


# --- 해외 -----------------------------------------------------------------

def fetch_us(ticker: str, start: str, end: str | None = None) -> pd.DataFrame:
    """해외 주식, ETF, 지수의 일별 시세를 가져와요 (yfinance).

    ticker 예: 'AAPL', 'SPY', '^GSPC'(S&P500 지수)

    auto_adjust=False 로 받아야 원래 종가(close)와 수정종가(adj_close)를 둘 다 볼 수 있어요.
    배당금(dividends)과 주식분할 비율(stock_splits)도 함께 저장합니다.
    주의: yfinance 의 end 는 그 날짜를 포함하지 않아요.
    """
    raw = _yf().Ticker(ticker).history(start=start, end=end, auto_adjust=False)
    df = raw.rename(
        columns={
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Adj Close": "adj_close",
            "Volume": "volume",
            "Dividends": "dividends",
            "Stock Splits": "stock_splits",
        }
    )
    if "adj_close" not in df.columns:
        df["adj_close"] = df["close"]
    return _finalize(df, STANDARD_COLUMNS + ["dividends", "stock_splits"])


# --- 진입점 ---------------------------------------------------------------

def fetch_price(ticker: str, market: str, start: str, end: str | None = None) -> pd.DataFrame:
    """market 값('KR' 또는 'US')에 따라 알맞은 소스에서 시세를 가져와요."""
    market = market.upper()
    if market == "KR":
        return fetch_kr(ticker, start, end)
    if market == "US":
        return fetch_us(ticker, start, end)
    raise ValueError(f"지원하지 않는 market 값이에요: {market!r} (KR 또는 US)")
