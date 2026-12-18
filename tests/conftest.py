"""모든 테스트에 공통으로 적용되는 준비.

개발자 컴퓨터의 .env 에 POSTGRES_* 가 있어도 테스트가 진짜 DB 에 접속하지 않게 막아요.
DB 테스트는 db_engine 픽스처가 주는 임시 DB(SQLite, 또는 TEST_DATABASE_URL 의 PostgreSQL)만 써요.
"""

import os

import pytest
from sqlalchemy import text

from stock_research import db

DB_ENV = ["DATABASE_URL", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "POSTGRES_HOST", "POSTGRES_PORT"]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def _no_real_database(monkeypatch):
    for name in DB_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(db, "load_env", lambda: False)


def _params():
    params = ["sqlite"]
    if TEST_DATABASE_URL:
        params.append(pytest.param("postgres", marks=pytest.mark.postgres))
    return params


@pytest.fixture(params=_params())
def db_engine(request, tmp_path):
    """테이블까지 만들어 둔 빈 DB. 기본은 SQLite, TEST_DATABASE_URL 이 있으면 PostgreSQL 로도 한 번 더."""
    if request.param == "sqlite":
        engine = db.get_engine(f"sqlite:///{tmp_path / 'test.db'}")
    else:
        engine = db.get_engine(TEST_DATABASE_URL)
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS daily_prices, fx_rates, tickers CASCADE"))
    db.init_schema(engine)
    yield engine
    engine.dispose()
