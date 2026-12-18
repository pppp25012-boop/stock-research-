#!/bin/bash
# PostgreSQL 컨테이너를 "처음" 켤 때 한 번만 실행돼요 (데이터 폴더가 비어 있을 때).
# Airflow 가 자기 기록(언제 무엇을 실행했나)을 남길 데이터베이스 'airflow' 를 따로 만들어요.
# 우리 시세 데이터는 POSTGRES_DB(기본 stock) 에, Airflow 기록은 airflow 에 들어가요.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE DATABASE airflow;
EOSQL
