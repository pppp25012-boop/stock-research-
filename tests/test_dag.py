"""Airflow DAG 가 문법 에러 없이 읽히는지, 순서와 일정이 맞는지 확인해요.

Airflow 는 무거워서 .venv 에는 설치하지 않아요. 그래서 보통은 이 테스트를 건너뛰고(skip),
Airflow 컨테이너 안에서 돌려요:  docker compose exec airflow python -m pytest /opt/stock/tests/test_dag.py
"""

from pathlib import Path

import pytest

pytest.importorskip("airflow")

DAG_DIR = Path(__file__).resolve().parents[1] / "dags"


def test_dag_loads_without_errors():
    from airflow.dag_processing.dagbag import DagBag

    bag = DagBag(dag_folder=str(DAG_DIR))
    assert bag.import_errors == {}
    dag = bag.get_dag("stock_daily")
    assert dag is not None
    assert dag.catchup is False
    assert set(dag.task_ids) == {"init_db", "collect_prices", "collect_fx", "check_data"}
    assert dag.get_task("collect_prices").upstream_task_ids == {"init_db"}
    assert dag.get_task("collect_fx").upstream_task_ids == {"init_db"}
    assert dag.get_task("check_data").upstream_task_ids == {"collect_prices", "collect_fx"}
    assert dag.schedule == "0 18 * * 1-5"  # 월~금 18:00
    assert str(dag.timezone) == "Asia/Seoul"
