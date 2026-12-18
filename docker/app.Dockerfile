# Streamlit 대시보드용 이미지.
FROM python:3.12-slim

WORKDIR /opt/stock
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

# 코드는 docker-compose.yml 에서 폴더를 연결해서, 고치면 바로 반영돼요 (설치된 복사본보다 먼저 읽혀요).
ENV PYTHONPATH=/opt/stock/src
EXPOSE 8501
CMD ["streamlit", "run", "app/streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", "--browser.gatherUsageStats=false"]
