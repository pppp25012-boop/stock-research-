# Airflow 공식 이미지에 우리 수집 코드가 쓰는 라이브러리를 더해요.
# 우리 코드(src/)는 이미지에 굽지 않고 docker-compose.yml 에서 폴더를 연결(mount)해요.
# 그래서 코드를 고치면 다시 빌드하지 않아도 다음 실행부터 바로 반영돼요.
FROM apache/airflow:3.4.1

COPY docker/airflow-requirements.txt /tmp/airflow-requirements.txt
RUN pip install --no-cache-dir -r /tmp/airflow-requirements.txt

ENV PYTHONPATH=/opt/stock/src
