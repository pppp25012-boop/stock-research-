"""Airflow DAG: 평일 저녁마다 시세를 받아 PostgreSQL 에 넣어요.

DAG(Directed Acyclic Graph) 는 '작업 순서도'예요. 상자(task)를 화살표 순서대로 실행해요.

    init_db  -->  collect_prices  -->  check_data
             \\->  collect_fx    --/

언제 도나요?
    한국 시간 월~금 18:00. 한국장(15:30 마감)은 당일 데이터, 미국장(한국 시간 새벽 6시 마감)은
    전날 데이터까지 들어와 있을 시간이에요.
    Mac 이 꺼져 있거나 Docker 가 꺼져 있던 날은 건너뛰어요 (catchup=False). 다음 실행 때
    DB 의 마지막 날짜부터 다시 받으니까 빠진 날짜는 자동으로 채워져요.

실제 일은 src/stock_research/pipeline.py 가 해요. 여기서는 순서와 일정만 정해요.
"""

from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.sdk import dag, task


@dag(
    dag_id="stock_daily",
    schedule="0 18 * * 1-5",  # 분 시 일 월 요일 -> 월~금 18:00
    start_date=pendulum.datetime(2026, 1, 1, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10)},
    tags=["stock", "daily"],
    doc_md=__doc__,
)
def stock_daily():
    @task
    def init_db() -> None:
        """테이블이 없으면 만들고, 관심 종목 목록을 tickers 테이블에 넣어요."""
        from stock_research import db, pipeline

        engine = db.get_engine()
        db.init_schema(engine)
        db.upsert_tickers(engine, pipeline.load_watchlist())

    @task
    def collect_prices() -> dict:
        """관심 종목 시세를 받아 parquet 과 DB 에 넣어요. 모든 종목이 실패하면 빨간불(실패)."""
        from stock_research import db, pipeline

        res = pipeline.update_prices(db.get_engine(), pipeline.load_watchlist(), pipeline.data_dir())
        if not res["ok"]:
            raise RuntimeError(f"모든 종목 수집에 실패했어요: {res['failed'][:3]}")
        return res

    @task
    def collect_fx() -> int:
        """원/달러 환율을 받아 parquet 과 DB 에 넣어요."""
        from stock_research import db, pipeline

        return pipeline.update_fx(db.get_engine(), pipeline.data_dir())

    @task
    def check_data(prices: dict, fx_rows: int) -> dict:
        """데이터가 너무 오래되지 않았는지 확인해요. 일주일 넘게 멈춰 있으면 실패로 표시해요."""
        from stock_research import db, pipeline

        fresh = pipeline.check_freshness(db.get_engine(), pipeline.load_watchlist())
        print(f"성공 {len(prices['ok'])}종목, 실패 {len(prices['failed'])}종목, {prices['rows']}행, 환율 {fx_rows}행")
        for f in prices["failed"]:
            print(f"  실패: {f['ticker']} - {f['error']}")
        print("시장별 마지막 날짜:", fresh["markets"])
        if fresh["stale"]:
            raise RuntimeError(f"데이터가 오래됐어요: {fresh['stale']} (수집 로그를 확인하세요)")
        return fresh

    ready = init_db()
    prices = collect_prices()
    fx = collect_fx()
    ready >> [prices, fx]
    check_data(prices, fx)


stock_daily()
