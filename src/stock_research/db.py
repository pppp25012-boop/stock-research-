"""5단계: PostgreSQL 에 시세를 넣고(적재) 꺼내는(조회) 모듈.

왜 데이터베이스(DB)를 쓰나요?
    parquet 파일은 혼자 분석하기엔 편하지만, 여러 프로그램(Airflow, 대시보드, 노트북)이
    동시에 같은 데이터를 읽고 쓰기엔 불편해요. DB 는 여러 프로그램이 함께 쓰는 '공용 창고'예요.

자주 나오는 말
    스키마(schema)   테이블 구조. 어떤 칸(컬럼)에 어떤 타입의 값이 들어가는지 정한 것 (schema.sql)
    적재(load)       수집한 데이터를 DB 에 넣는 것
    업서트(upsert)   update + insert. 없으면 새로 넣고, 이미 있으면(같은 종목, 같은 날짜) 고쳐 써요.
                     그래서 같은 데이터를 여러 번 넣어도 줄이 중복되지 않아요.

연결 정보는 환경 변수에서 읽어요 (.env 파일 포함).
    DATABASE_URL 이 있으면 그걸 쓰고, 없으면 POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB,
    POSTGRES_HOST(기본 localhost), POSTGRES_PORT(기본 5432) 로 만들어요.
    둘 다 없으면 None 이에요. 이때 대시보드는 parquet 파일을 읽어요.

테스트에서는 PostgreSQL 대신 SQLite(파일 하나짜리 DB)를 써서 인터넷이나 Docker 없이 확인해요.
그래서 SQL 은 두 DB 에서 다 되는 기본 문법만 써요.
"""

from __future__ import annotations

import math
import os
from datetime import date
from importlib import resources
from urllib.parse import quote_plus

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from .collect import load_env

USDKRW = "USD/KRW"
PRICE_COLUMNS = ["open", "high", "low", "close", "adj_close", "volume", "dividends", "stock_splits"]


# --- 연결 -------------------------------------------------------------------

def database_url() -> str | None:
    """환경 변수(.env 포함)로 DB 주소를 만들어요. 설정이 없으면 None."""
    load_env()
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    user, password, name = os.getenv("POSTGRES_USER"), os.getenv("POSTGRES_PASSWORD"), os.getenv("POSTGRES_DB")
    if not (user and password and name):
        return None
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    # 비밀번호에 @, / 같은 기호가 있어도 주소가 깨지지 않게 바꿔 줘요.
    return f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{name}"


def get_engine(url: str | None = None) -> Engine:
    """DB 연결 도구(engine)를 만들어요. url 을 비우면 database_url() 을 써요."""
    url = url or database_url()
    if not url:
        raise RuntimeError(
            "DB 연결 정보가 없어요. .env 에 POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB 를 적어 주세요."
        )
    connect_args = {"connect_timeout": 3} if url.startswith("postgresql") else {}
    if url.startswith("sqlite"):  # 테스트용 SQLite: 날짜를 'YYYY-MM-DD' 글자로 저장해요
        import sqlite3

        sqlite3.register_adapter(date, date.isoformat)
    # pool_pre_ping: 오래 쉬었다가 쓸 때 끊긴 연결을 자동으로 다시 맺어요.
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


def ping(engine: Engine) -> bool:
    """DB 에 연결되는지 확인해요."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def schema_sql() -> str:
    return resources.files("stock_research").joinpath("schema.sql").read_text(encoding="utf-8")


def _statements(sql: str) -> list[str]:
    """SQL 파일을 문장 단위로 나눠요. '--' 로 시작하는 주석 줄은 버려요."""
    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def init_schema(engine: Engine) -> None:
    """테이블을 만들어요. 이미 있으면 건너뛰어요 (CREATE TABLE IF NOT EXISTS)."""
    with engine.begin() as conn:
        for stmt in _statements(schema_sql()):
            conn.execute(text(stmt))


# --- 값 정리 도우미 -------------------------------------------------------------

def _clean(value):
    """NaN(빈 값)은 DB 의 NULL 로, numpy 숫자는 파이썬 숫자로 바꿔요."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


def _to_date(value) -> date:
    return pd.Timestamp(value).date()


def _volume(value):
    v = _clean(value)
    return None if v is None else int(round(float(v)))


# --- 적재 (넣기) ---------------------------------------------------------------

def upsert_tickers(engine: Engine, watchlist: pd.DataFrame) -> int:
    """관심 종목 표를 tickers 테이블에 넣어요. 이름이 바뀌었으면 고쳐 써요."""
    rows = [
        {
            "ticker": r.ticker,
            "name": r.name,
            "market": str(r.market).upper(),
            "asset_type": r.asset_type,
            "currency": "USD" if str(r.market).upper() == "US" else "KRW",
        }
        for r in watchlist.itertuples(index=False)
    ]
    if not rows:
        return 0
    sql = text(
        """
        INSERT INTO tickers (ticker, name, market, asset_type, currency)
        VALUES (:ticker, :name, :market, :asset_type, :currency)
        ON CONFLICT (ticker) DO UPDATE SET
            name = EXCLUDED.name, market = EXCLUDED.market, asset_type = EXCLUDED.asset_type,
            currency = EXCLUDED.currency, updated_at = CURRENT_TIMESTAMP
        """
    )
    with engine.begin() as conn:
        conn.execute(sql, rows)
    return len(rows)


def upsert_prices(engine: Engine, ticker: str, df: pd.DataFrame) -> int:
    """한 종목의 시세(collect.fetch_price 결과 모양)를 daily_prices 에 넣어요.

    같은 (종목, 날짜)가 이미 있으면 새 값으로 고쳐 써요. 넣은 줄 수를 돌려줘요.
    종가(close)가 비어 있는 날은 건너뛰어요.
    """
    if df is None or df.empty:
        return 0
    df = df.reindex(columns=PRICE_COLUMNS)
    if df["adj_close"].isna().all():
        df["adj_close"] = df["close"]
    df = df.dropna(subset=["close"])
    rows = []
    for idx, r in df.iterrows():
        row = {"ticker": ticker, "date": _to_date(idx)}
        for col in PRICE_COLUMNS:
            row[col] = _volume(r[col]) if col == "volume" else _clean(r[col])
        if row["adj_close"] is None:
            row["adj_close"] = row["close"]
        rows.append(row)
    if not rows:
        return 0
    cols = ", ".join(PRICE_COLUMNS)
    params = ", ".join(f":{c}" for c in PRICE_COLUMNS)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in PRICE_COLUMNS)
    sql = text(
        f"""
        INSERT INTO daily_prices (ticker, date, {cols})
        VALUES (:ticker, :date, {params})
        ON CONFLICT (ticker, date) DO UPDATE SET {updates}, loaded_at = CURRENT_TIMESTAMP
        """
    )
    with engine.begin() as conn:
        conn.execute(sql, rows)
    return len(rows)


def upsert_fx(engine: Engine, series: pd.Series, pair: str = USDKRW) -> int:
    """환율(날짜 -> 값)을 fx_rates 에 넣어요."""
    s = series.dropna()
    rows = [{"pair": pair, "date": _to_date(d), "rate": float(v)} for d, v in s.items()]
    if not rows:
        return 0
    sql = text(
        """
        INSERT INTO fx_rates (pair, date, rate) VALUES (:pair, :date, :rate)
        ON CONFLICT (pair, date) DO UPDATE SET rate = EXCLUDED.rate, loaded_at = CURRENT_TIMESTAMP
        """
    )
    with engine.begin() as conn:
        conn.execute(sql, rows)
    return len(rows)


# --- 조회 (꺼내기) --------------------------------------------------------------

def _fetch_frame(engine: Engine, sql: str, params: dict | None = None) -> pd.DataFrame:
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


def read_prices(engine: Engine, ticker: str) -> pd.DataFrame:
    """한 종목의 시세를 1단계 parquet 과 같은 모양(인덱스 date, 표준 컬럼)으로 꺼내요."""
    df = _fetch_frame(
        engine,
        f"SELECT date, {', '.join(PRICE_COLUMNS)} FROM daily_prices WHERE ticker = :t ORDER BY date",
        {"t": ticker},
    )
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").astype({c: float for c in PRICE_COLUMNS if c != "volume"})


def read_adj_close(engine: Engine, tickers: list[str] | None = None) -> pd.DataFrame:
    """수정종가를 '행 = 날짜, 열 = 종목' 표로 꺼내요 (data/processed/adj_close.parquet 과 같은 모양)."""
    df = _fetch_frame(engine, "SELECT ticker, date, adj_close FROM daily_prices")
    if tickers is not None:
        df = df[df["ticker"].isin(tickers)]
    if df.empty:
        return pd.DataFrame()
    df["date"] = pd.to_datetime(df["date"])
    panel = df.pivot(index="date", columns="ticker", values="adj_close").sort_index().astype(float)
    panel.index.name = "date"
    panel.columns.name = None
    return panel


def read_fx(engine: Engine, pair: str = USDKRW) -> pd.Series | None:
    """환율을 날짜 -> 값 Series 로 꺼내요. 없으면 None."""
    df = _fetch_frame(engine, "SELECT date, rate FROM fx_rates WHERE pair = :p ORDER BY date", {"p": pair})
    if df.empty:
        return None
    s = pd.Series(df["rate"].astype(float).values, index=pd.to_datetime(df["date"]), name="usdkrw")
    s.index.name = "date"
    return s


def latest_dates(engine: Engine) -> dict[str, pd.Timestamp]:
    """종목별로 DB 에 들어 있는 가장 최근 날짜. 매일 수집할 때 어디서부터 받을지 정하는 데 써요."""
    df = _fetch_frame(engine, "SELECT ticker, MAX(date) AS last_date FROM daily_prices GROUP BY ticker")
    return {r.ticker: pd.Timestamp(r.last_date) for r in df.itertuples(index=False)}


def summary(engine: Engine) -> pd.DataFrame:
    """종목별 줄 수, 첫날, 마지막 날. '데이터가 잘 들어갔나?' 확인용이에요."""
    df = _fetch_frame(
        engine,
        """
        SELECT t.ticker, t.name, t.market, COUNT(p.date) AS rows,
               MIN(p.date) AS first_date, MAX(p.date) AS last_date
        FROM tickers t LEFT JOIN daily_prices p ON p.ticker = t.ticker
        GROUP BY t.ticker, t.name, t.market
        ORDER BY t.market, t.ticker
        """,
    )
    for col in ("first_date", "last_date"):
        df[col] = pd.to_datetime(df[col])
    return df
