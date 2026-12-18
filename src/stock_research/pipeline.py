"""5단계: 매일 도는 데이터 파이프라인 (수집 -> parquet 저장 -> PostgreSQL 적재).

파이프라인(pipeline)은 '데이터가 흘러가는 관'이라는 뜻이에요.
    인터넷(네이버, 야후) --수집--> parquet 파일(data/) --적재--> PostgreSQL

Airflow(dags/stock_daily.py)가 매일 이 파일의 함수를 순서대로 불러요.
터미널에서 직접 돌려 볼 수도 있어요.

    python -m stock_research.pipeline init       # 테이블 만들기
    python -m stock_research.pipeline backfill   # 이미 받아 둔 parquet 을 DB 에 한꺼번에 넣기
    python -m stock_research.pipeline update     # 최근 시세 받아서 parquet + DB 에 넣기
    python -m stock_research.pipeline status     # DB 에 뭐가 들어 있나 보기

매일 전체 기간을 다시 받으면 느리고 사이트에도 부담이라, DB 에 있는 마지막 날짜에서
며칠(lookback_days) 앞부터만 받아요. 며칠 겹치게 받는 건 늦게 고쳐진 값을 덮어쓰려고요.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Callable

import pandas as pd
from sqlalchemy.engine import Engine

from . import collect, db, storage

DEFAULT_START = "2018-01-01"
LOOKBACK_DAYS = 10


def data_dir() -> Path:
    """시세 파일 폴더. Docker 안에서는 환경 변수 STOCK_DATA_DIR 로 정해요."""
    return Path(os.getenv("STOCK_DATA_DIR", "data"))


def watchlist_path() -> Path:
    return Path(os.getenv("STOCK_WATCHLIST", "config/watchlist.csv"))


def load_watchlist(path: str | Path | None = None) -> pd.DataFrame:
    return pd.read_csv(path or watchlist_path(), dtype=str)


def start_for(
    last_date: pd.Timestamp | None,
    lookback_days: int = LOOKBACK_DAYS,
    default_start: str = DEFAULT_START,
) -> str:
    """어느 날부터 받을지 정해요. DB 에 없으면 default_start, 있으면 마지막 날 - lookback_days."""
    if last_date is None or pd.isna(last_date):
        return default_start
    start = pd.Timestamp(last_date) - pd.DateOffset(days=int(lookback_days))
    return max(start, pd.Timestamp(default_start)).strftime("%Y-%m-%d")


def rebuild_panel(watchlist: pd.DataFrame, data_dir_: Path) -> Path | None:
    """종목별 parquet 을 모아 data/processed/adj_close.parquet 을 다시 만들어요 (대시보드 대체 경로용)."""
    frames = {}
    for r in watchlist.itertuples(index=False):
        path = storage.raw_path(r.ticker, r.market, "parquet", data_dir_)
        if path.exists():
            frames[r.ticker] = storage.load(path)
    if not frames:
        return None
    return storage.save(storage.build_panel(frames, "adj_close"), Path(data_dir_) / "processed" / "adj_close.parquet")


def update_prices(
    engine: Engine,
    watchlist: pd.DataFrame,
    data_dir_: Path,
    *,
    default_start: str = DEFAULT_START,
    lookback_days: int = LOOKBACK_DAYS,
    full: bool = False,
    end: str | None = None,
    fetch: Callable[..., pd.DataFrame] = collect.fetch_price,
    log: Callable[[str], None] = print,
) -> dict:
    """관심 종목 시세를 받아 parquet 에 이어 붙이고 DB 에 업서트해요.

    full=True 면 default_start 부터 전부 다시 받아요 (액면분할로 과거 수정주가가 바뀌었을 때).
    한 종목이 실패해도 나머지는 계속해요. 결과 요약(dict)을 돌려줘요. Airflow 화면에서도 보여요.
    """
    db.upsert_tickers(engine, watchlist)
    latest = {} if full else db.latest_dates(engine)
    ok, failed, total = [], [], 0

    for r in watchlist.itertuples(index=False):
        start = start_for(latest.get(r.ticker), lookback_days, default_start)
        try:
            df = fetch(r.ticker, r.market, start, end)
            if df is None or df.empty:
                raise ValueError("받은 데이터가 비어 있어요")
            storage.merge_save(df, storage.raw_path(r.ticker, r.market, "parquet", data_dir_))
            n = db.upsert_prices(engine, r.ticker, df)
            total += n
            ok.append(r.ticker)
            log(f"[OK]   {r.ticker:<8} {start} 부터 {n}행 적재 (마지막 날 {df.index.max():%Y-%m-%d})")
        except Exception as e:  # noqa: BLE001 - 한 종목 실패로 전체를 멈추지 않아요
            failed.append({"ticker": r.ticker, "error": str(e)[:300]})
            log(f"[FAIL] {r.ticker:<8} {e}")

    rebuild_panel(watchlist, data_dir_)
    return {"ok": ok, "failed": failed, "rows": total}


def _fetch_usdkrw(start: str, end: str | None = None) -> pd.Series:
    import FinanceDataReader as fdr

    return fdr.DataReader("USD/KRW", start, end)["Close"].rename("usdkrw")


def update_fx(
    engine: Engine,
    data_dir_: Path,
    *,
    default_start: str = DEFAULT_START,
    lookback_days: int = LOOKBACK_DAYS,
    full: bool = False,
    fetch: Callable[[str], pd.Series] | None = None,
    log: Callable[[str], None] = print,
) -> int:
    """원/달러 환율을 받아 data/processed/usdkrw.parquet 에 이어 붙이고 DB 에 넣어요."""
    last = None
    if not full:
        fx = db.read_fx(engine)
        last = None if fx is None else fx.index.max()
    start = start_for(last, lookback_days, default_start)
    s = (fetch or _fetch_usdkrw)(start).dropna().rename("usdkrw")
    if s.empty:
        raise ValueError("환율 데이터가 비어 있어요")
    s.index = pd.to_datetime(s.index).normalize()
    s.index.name = "date"
    storage.merge_save(s.to_frame(), Path(data_dir_) / "processed" / "usdkrw.parquet")
    n = db.upsert_fx(engine, s)
    log(f"[OK]   USD/KRW  {start} 부터 {n}행 적재")
    return n


def backfill_from_parquet(
    engine: Engine, watchlist: pd.DataFrame, data_dir_: Path, log: Callable[[str], None] = print
) -> dict:
    """1~4단계에서 이미 받아 둔 parquet 파일을 DB 에 한꺼번에 넣어요. 인터넷이 필요 없어요."""
    db.upsert_tickers(engine, watchlist)
    loaded, missing = {}, []
    for r in watchlist.itertuples(index=False):
        path = storage.raw_path(r.ticker, r.market, "parquet", data_dir_)
        if not path.exists():
            missing.append(r.ticker)
            continue
        loaded[r.ticker] = db.upsert_prices(engine, r.ticker, storage.load(path))
        log(f"[OK]   {r.ticker:<8} {loaded[r.ticker]}행")
    fx_path = Path(data_dir_) / "processed" / "usdkrw.parquet"
    fx_rows = db.upsert_fx(engine, storage.load(fx_path)["usdkrw"]) if fx_path.exists() else 0
    log(f"환율 {fx_rows}행" + ("" if fx_path.exists() else " (usdkrw.parquet 이 없어요)"))
    if missing:
        log("parquet 이 없어 건너뛴 종목: " + ", ".join(missing))
    return {"loaded": loaded, "missing": missing, "fx_rows": fx_rows}


def check_freshness(
    engine: Engine, watchlist: pd.DataFrame, max_lag_days: int = 7, today: pd.Timestamp | None = None
) -> dict:
    """시장(KR, US)별로 가장 최근 데이터가 며칠 전인지 봐요. 너무 오래됐으면 stale 에 담아요.

    주말, 공휴일이 있어서 하루 이틀 늦은 건 정상이에요. 기본 7일이 넘으면 수집이 고장난 거예요.
    """
    today = pd.Timestamp(today or pd.Timestamp.today()).normalize()
    latest = db.latest_dates(engine)
    result = {"markets": {}, "stale": []}
    for market, group in watchlist.groupby(watchlist["market"].str.upper()):
        dates = [latest[t] for t in group["ticker"] if t in latest]
        if not dates:
            result["stale"].append(market)
            result["markets"][market] = None
            continue
        last = max(dates)
        result["markets"][market] = last.strftime("%Y-%m-%d")
        if (today - last).days > max_lag_days:
            result["stale"].append(market)
    return result


# --- 터미널 명령 --------------------------------------------------------------------

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="수집 -> parquet -> PostgreSQL 파이프라인")
    p.add_argument("command", choices=["init", "backfill", "update", "status"])
    p.add_argument("--start", default=DEFAULT_START, help="DB 가 비어 있을 때 받을 시작일")
    p.add_argument("--full", action="store_true", help="update 때 시작일부터 전부 다시 받기")
    args = p.parse_args(argv)

    engine = db.get_engine()
    db.init_schema(engine)
    wl = load_watchlist()
    if args.command == "init":
        print("테이블 준비 완료:", db.database_url().split("@")[-1])
    elif args.command == "backfill":
        backfill_from_parquet(engine, wl, data_dir())
    elif args.command == "update":
        res = update_prices(engine, wl, data_dir(), default_start=args.start, full=args.full)
        try:
            update_fx(engine, data_dir(), default_start=args.start, full=args.full)
        except Exception as e:  # noqa: BLE001
            print(f"[FAIL] USD/KRW  {e}")
        print(f"\n성공 {len(res['ok'])}종목, 실패 {len(res['failed'])}종목, {res['rows']}행 적재")
    if args.command in ("status", "backfill", "update"):
        with pd.option_context("display.width", 120, "display.max_columns", 10):
            print(db.summary(engine).to_string(index=False))


if __name__ == "__main__":
    main()
