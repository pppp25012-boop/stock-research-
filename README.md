# 주식/ETF 포트폴리오 분석 플랫폼

금융 도메인을 공부하면서 **데이터 수집 → 분석 → 포트폴리오 이론 → 대시보드 → 인프라**까지 직접 만들어 보는 개인 프로젝트예요.
주식 용어는 [`docs/glossary.md`](docs/glossary.md)에 단계별로 정리해 나가요.

## 로드맵

| 단계 | 내용 | 상태 |
|---|---|---|
| 1. 데이터 수집 | pykrx, FinanceDataReader, yfinance로 국내외 주식/ETF 시세 수집, 저장 | 완료 |
| 2. 기초 분석 | 수익률, 변동성, MDD, 상관관계, 베타 | 완료 |
| 3. 포트폴리오 이론 | 효율적 투자선, 샤프지수 최대화, 최소분산, 리밸런싱 백테스트 | 완료 |
| 4. 대시보드 | Streamlit으로 종목 선택 → 성과, 비중 시각화 | 완료 |
| 5. 인프라 | PostgreSQL 저장, Airflow 매일 수집, Docker Compose (내 Mac 에서, 무료) | 진행 중 |

## 폴더 구조

```
stock-research-/
├── app/streamlit_app.py          # 4단계: 대시보드 화면 (streamlit run 으로 실행)
├── dags/stock_daily.py           # 5단계: Airflow 가 평일 18시에 돌리는 작업 순서도
├── docker/                       # 5단계: 이미지 만드는 법(Dockerfile), DB 첫 설정 스크립트
├── docker-compose.yml            # 5단계: PostgreSQL, Airflow, Streamlit, Adminer 를 한 번에 켜는 설정
├── config/watchlist.csv          # 관심 종목 목록 (여기에 종목을 추가/삭제하세요)
├── src/stock_research/
│   ├── collect.py                # 데이터 소스별 수집 함수 (결과 컬럼을 하나로 통일)
│   ├── storage.py                # parquet/csv 저장, 불러오기, 종목들을 한 표로 묶기
│   ├── analysis.py               # 2단계: 수익률, 변동성, MDD, 베타, 상관관계
│   ├── portfolio.py              # 3단계: 샤프지수, 효율적 투자선, 최적화, 리밸런싱 백테스트
│   ├── dashboard.py              # 4단계: 대시보드용 계산 (데이터 불러오기, 기간, 통화, 성적표)
│   ├── cli.py                    # watchlist 전체를 한 번에 수집하는 명령
│   ├── schema.sql                # 5단계: DB 테이블 설계도 (tickers, daily_prices, fx_rates)
│   ├── db.py                     # 5단계: DB 에 넣기(업서트), 꺼내기
│   ├── pipeline.py               # 5단계: 수집 → parquet → DB 를 잇는 파이프라인 (Airflow 가 부름)
│   └── plotting.py               # 차트 한글 폰트 자동 설정
├── notebooks/01_data_collection.ipynb   # 1단계 실습 노트북
├── notebooks/02_basic_analysis.ipynb    # 2단계 실습 노트북 (지표 설명 + 차트 읽는 법)
├── notebooks/03_portfolio.ipynb         # 3단계 실습 노트북 (분산투자, 효율적 투자선, 리밸런싱)
├── docs/glossary.md              # 용어 정리 (1~5단계)
├── tests/                        # 인터넷 없이 도는 테스트
└── data/                         # 수집 결과 (git에는 올리지 않음)
```

## 시작하기

Python 3.10 이상이 필요해요.

```bash
git clone https://github.com/pppp25012-boop/stock-research-.git
cd stock-research-

# 가상환경 만들기 (프로젝트마다 패키지를 따로 관리)
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r requirements.txt   # 필요한 패키지 + 우리 코드(stock_research)까지 한 번에 설치
```

설치가 잘 됐는지 확인:

```bash
python -c "import stock_research; print('OK')"
```

> **`No module named 'stock_research'` 에러가 나면**
> 1. 가상환경이 켜져 있는지 확인하세요. 프롬프트 앞에 `(.venv)`가 보여야 해요.
> 2. 프로젝트 폴더(`pyproject.toml`이 있는 곳)에서 `pip install -r requirements.txt`를 다시 실행하세요.
> 3. conda를 같이 쓰면 `(base)`가 함께 켜져 있어 헷갈릴 수 있어요. `which python`이 `.venv/bin/python`을 가리키는지 확인해 보세요.

## 사용법

### 1) 관심 종목 한 번에 수집

```bash
python -m stock_research.cli --start 2020-01-01
```

- 종목별 시세: `data/raw/KR/005930.parquet`, `data/raw/US/AAPL.parquet` ...
- 수정종가 묶음(2단계 분석용): `data/processed/adj_close.parquet` (행=날짜, 열=종목)
- 엑셀로 보고 싶으면 `--format csv`
- 한 종목이 실패해도 나머지는 계속 받고, 마지막에 실패 목록을 보여 줘요.

### 2) 코드에서 직접 쓰기

```python
from stock_research import collect

samsung = collect.fetch_kr("005930", start="2023-01-01")   # 삼성전자
kospi   = collect.fetch_kr("KS11",   start="2023-01-01")   # 코스피 지수
apple   = collect.fetch_us("AAPL",   start="2023-01-01")   # 애플
```

모든 결과는 같은 컬럼을 가져요: `open, high, low, close, adj_close, volume` (해외는 `dividends, stock_splits` 추가)

### 3) 기초 분석 (2단계)

```python
from stock_research import analysis, storage

prices  = storage.load("data/processed/adj_close.parquet")   # 1) 에서 만든 수정종가 표
returns = analysis.daily_returns(prices)                     # 일간 수익률
analysis.cumulative_returns(prices)                          # 누적 수익률
analysis.annualized_volatility(returns)                      # 연환산 변동성
analysis.max_drawdown(prices)                                # MDD
analysis.beta(returns["005930"], returns["KS11"])            # 베타 (삼성전자 vs 코스피)
analysis.correlation_matrix(returns)                         # 상관관계 표
analysis.summary(prices, benchmarks="KS11")                  # 한눈에 보는 성적표
```

### 4) 포트폴리오 (3단계)

```python
from stock_research import portfolio

assets  = ["069500", "360750", "148070", "132030"]           # 한국 주식, 미국 주식(원화), 국고채, 금
rets    = portfolio.prepare_returns(prices[assets])           # 날짜 맞추기 + 일간 수익률
portfolio.sharpe_ratio(rets, risk_free=0.03)                  # 자산별 샤프지수
w_ms = portfolio.max_sharpe_weights(rets, risk_free=0.03, bounds=(0, 0.4))   # 샤프 최대 (한 자산 최대 40%)
w_mv = portfolio.min_variance_weights(rets)                   # 최소분산
portfolio.efficient_frontier(rets)                            # 효율적 투자선
bt = portfolio.backtest(prices[assets], w_ms, rebalance="Q", cost=0.001)    # 분기 리밸런싱 백테스트
bt.value                                                      # 평가금액
```

미국 종목(달러)을 섞을 때는 `portfolio.to_krw(prices, usdkrw, ["SPY"])`로 원화로 바꾸고, `prepare_returns(..., freq="W-FRI")`로 주간 수익률을 쓰세요.

### 5) 노트북으로 실습

```bash
jupyter lab notebooks/01_data_collection.ipynb   # 1단계: 수집
jupyter lab notebooks/02_basic_analysis.ipynb    # 2단계: 기초 분석
jupyter lab notebooks/03_portfolio.ipynb         # 3단계: 포트폴리오 이론
```

차트의 한글 폰트는 `set_korean_font()`가 운영체제에 맞게 자동으로 골라요 (Mac: AppleGothic, Windows: 맑은 고딕).

#### Jupyter 에서 `.venv` 를 커널로 쓰기

conda `(base)`에 있는 Jupyter를 쓰면 노트북이 `.venv`가 아닌 다른 파이썬으로 실행돼서 `No module named 'stock_research'`가 날 수 있어요.
`.venv`를 Jupyter 커널로 한 번 등록해 두면 해결돼요.

```bash
source .venv/bin/activate
python -m ipykernel install --user --name stock-research --display-name "Python (stock-research)"
```

노트북 오른쪽 위 커널 선택(또는 메뉴 Kernel → Change Kernel)에서 **Python (stock-research)** 를 고르세요.
제대로 골랐는지는 노트북에서 `import sys; print(sys.executable)`을 실행해 `.venv/bin/python`이 나오는지 보면 돼요.

### 6) 대시보드 (4단계)

```bash
source .venv/bin/activate
pip install -r requirements.txt          # streamlit, plotly 가 새로 추가됐어요
streamlit run app/streamlit_app.py
```

브라우저가 자동으로 열려요 (안 열리면 터미널에 나온 `http://localhost:8501` 을 여세요). 끌 때는 터미널에서 `Ctrl + C`.

- 왼쪽에서 **종목, 기간, 무위험수익률**을 고르면 모든 탭이 바로 바뀌어요.
- 탭: 📈 성과(첫날=100 가격, 낙폭) · 📋 지표(수익률, 변동성, MDD, 샤프지수) · 🔗 상관관계 · 🎯 효율적 투자선(샤프최대, 최소분산 비중) · 🔁 리밸런싱 백테스트(비중, 주기, 거래비용 조절)
- 데이터는 `data/processed/adj_close.parquet`(1단계 결과)를 읽어요. 사이드바 **🔄 데이터 새로 받기**를 누르면 관심 종목 전체와 원/달러 환율을 다시 받아요.
- 미국 종목을 섞으면 원화로 환산하고(환율 효과 포함), 포트폴리오 계산은 주간 수익률로 해요. KOSPI, S&P500 같은 지수는 직접 살 수 없어서 포트폴리오 탭에서는 빠지고 백테스트의 비교 대상으로만 써요.
- `streamlit` 명령을 못 찾는다고 나오면 `.venv` 가 켜져 있는지, `which streamlit` 이 `.venv/bin/streamlit` 인지 확인하세요.

### 7) 데이터 인프라: Docker 로 PostgreSQL + Airflow + 대시보드 (5단계)

지금까지는 내가 직접 수집 명령을 치고, 결과를 parquet 파일로 저장했어요.
5단계에서는 **매일 저녁 자동으로 수집해서 데이터베이스에 쌓고, 대시보드는 그 DB 를 읽는** 구조를 만들어요.
전부 내 Mac 안에서 돌아가서 돈이 들지 않아요. 실무 데이터 팀이 쓰는 구성과 같은 모양이에요.

```
            (평일 18:00)
  Airflow ──────────────▶ 수집 (네이버, 야후) ──▶ parquet 파일 (data/)  ← 예전 방식, 대체용으로 유지
     │                                        └─▶ PostgreSQL (DB)
     └ 웹 화면 :8080                                     │
                                       Streamlit 대시보드 :8501 이 DB 에서 읽어요
                                       Adminer :8081 로 DB 안을 구경해요
```

#### 서비스 4개가 하는 일

| 서비스 | 쉽게 말하면 | 주소 |
|---|---|---|
| **postgres** | 시세를 쌓아 두는 데이터베이스(공용 창고). Mac 을 껐다 켜도 데이터가 남아요 | `localhost:5432` |
| **airflow** | 알람 시계 + 작업 관리자. 평일 18시에 "수집 → DB 적재 → 점검"을 순서대로 돌리고, 실패하면 10분 뒤 두 번까지 다시 해요 | http://localhost:8080 |
| **streamlit** | 4단계 대시보드. 이제 DB 에서 데이터를 읽어요 | http://localhost:8501 |
| **adminer** | DB 안의 표를 엑셀처럼 들여다보는 웹 도구 | http://localhost:8081 |

#### 준비 (처음 한 번)

1. **Docker Desktop 설치**: [docker.com](https://www.docker.com/products/docker-desktop/)에서 Mac (Apple Silicon) 용을 받아 설치하고 실행하세요. 메뉴 막대에 고래 아이콘이 보이면 준비 끝이에요. 개인 학습용은 무료예요.
   - 메모리: Docker Desktop → Settings → Resources 에서 **4GB 이상**을 주세요 (Airflow 가 메모리를 좀 써요).
2. **`.env` 에 DB 비밀번호 추가**: 이미 `.env` 가 있으면 `.env.example` 맨 아래 `POSTGRES_...` 다섯 줄을 복사해 붙이고, 없으면 `cp .env.example .env`.
   ```
   POSTGRES_USER=stock
   POSTGRES_PASSWORD=아무거나_정한_비밀번호   # 영문, 숫자만
   POSTGRES_DB=stock
   POSTGRES_HOST=localhost
   POSTGRES_PORT=5432
   ```
3. `.venv` 에 새 패키지(SQLAlchemy, psycopg) 설치: `pip install -r requirements.txt`

#### 켜기, 끄기

```bash
docker compose up -d      # 켜기. 처음엔 이미지를 받고 만드느라 5~10분 걸려요. -d 는 "뒤에서 돌려 줘"
docker compose ps         # 상태 보기. postgres 가 (healthy), 나머지가 Up 이면 정상
docker compose down       # 끄기. DB 데이터는 볼륨에 남아 있어요
```

- 켜 둔 동안만 Airflow 가 일해요. Mac 이 잠자거나 Docker 가 꺼져 있던 날은 건너뛰고, 다음 실행 때 빠진 날짜까지 한꺼번에 받아요.
- 코드(`src/`, `app/`, `dags/`)를 고치면 다시 빌드할 필요 없이 바로 반영돼요. `pyproject.toml` 이나 `docker/` 를 바꿨을 때만 `docker compose up -d --build`.

#### 처음 켠 뒤 할 일: 이미 받아 둔 데이터를 DB 에 넣기

1~4단계에서 받아 둔 `data/` 의 parquet 파일을 DB 에 한 번에 넣어요 (인터넷 필요 없음, 몇 초).

```bash
docker compose exec airflow python -m stock_research.pipeline backfill
```

끝에 종목별 줄 수, 첫날, 마지막 날 표가 나오면 성공이에요. 안 해도 첫 자동 실행 때 2018년부터 전부 받아 오긴 해요.

#### 잘 돌아가는지 하나씩 확인하기

| 무엇을 | 어떻게 | 정상이면 |
|---|---|---|
| DB | `docker compose exec postgres psql -U stock -d stock -c "SELECT ticker, COUNT(*), MAX(date) FROM daily_prices GROUP BY ticker;"` | 종목별 줄 수와 마지막 날짜가 나와요 |
| DB (화면) | http://localhost:8081 → 시스템 `PostgreSQL`, 서버 `postgres`, 사용자/비밀번호/DB 는 `.env` 값 | `daily_prices` 표를 눌러 내용을 볼 수 있어요 |
| Airflow | http://localhost:8080 → Dags → `stock_daily` → 오른쪽 위 **Trigger** 로 지금 바로 실행 | 상자 4개(init_db, collect_prices, collect_fx, check_data)가 초록색 |
| Airflow 로그 | 상자를 누르고 **Logs** 탭 | `[OK] 005930 ... 행 적재` 같은 줄 |
| 대시보드 | http://localhost:8501 | 왼쪽 사이드바 아래 `출처: PostgreSQL` |
| 터미널에서 | `python -m stock_research.pipeline status` (`.venv` 켠 상태) | DB 요약표 |

- Airflow 화면의 시간은 기본이 UTC(한국 -9시간)라 "다음 실행 09:00" 으로 보여요. 한국 시간 18:00 과 같아요. 왼쪽 아래 시계(`+00:00`) 아이콘에서 `Asia/Seoul` 로 바꿀 수 있어요.
- 이 컴퓨터에서만 쓰는 설정이라 Airflow 는 로그인 없이 바로 열려요. 인터넷에 공개하는 서버에서는 절대 이렇게 하면 안 돼요.

#### Airflow 작업 순서 (`dags/stock_daily.py`)

```
init_db ──▶ collect_prices ──▶ check_data
        └─▶ collect_fx ─────┘
```

1. **init_db**: 테이블이 없으면 만들고, `config/watchlist.csv` 를 `tickers` 표에 넣어요.
2. **collect_prices**: 종목마다 DB 의 마지막 날짜 10일 전부터 받아서 parquet 에 이어 붙이고 DB 에 **업서트**해요. 한 종목이 실패해도 나머지는 계속하고, 전부 실패할 때만 빨간불이에요.
3. **collect_fx**: 원/달러 환율도 같은 방식으로.
4. **check_data**: 시장(KR, US)별 마지막 날짜가 7일 넘게 멈춰 있으면 빨간불로 알려 줘요.

#### DB 테이블 (`src/stock_research/schema.sql`)

| 테이블 | 한 줄의 의미 | 기본키 |
|---|---|---|
| `tickers` | 관심 종목 하나 (이름, 시장, 종류, 통화) | `ticker` |
| `daily_prices` | 한 종목의 하루 시세 (시가, 고가, 저가, 종가, 수정종가, 거래량, 배당, 분할) | `ticker` + `date` |
| `fx_rates` | 하루 환율 (`USD/KRW`) | `pair` + `date` |

SQL 연습용 예시:

```sql
-- 삼성전자 최근 5일
SELECT date, close, volume FROM daily_prices WHERE ticker = '005930' ORDER BY date DESC LIMIT 5;
-- 종목별 2025년 수익률 (마지막 수정종가 / 첫 수정종가 - 1)
SELECT ticker,
       (ARRAY_AGG(adj_close ORDER BY date DESC))[1] / (ARRAY_AGG(adj_close ORDER BY date))[1] - 1 AS ret_2025
FROM daily_prices WHERE date BETWEEN '2025-01-01' AND '2025-12-31' GROUP BY ticker ORDER BY ret_2025 DESC;
```

#### 대시보드는 어디서 데이터를 읽나요?

PostgreSQL 에 연결되고 데이터가 있으면 DB 에서, 아니면 예전처럼 `data/processed/adj_close.parquet` 에서 읽어요.
그래서 Docker 를 끄고 `streamlit run app/streamlit_app.py` 로 띄워도 그대로 동작해요. 사이드바의 `출처:` 로 어느 쪽인지 알 수 있어요.

#### 자주 겪는 문제

- **`.env 에 POSTGRES_PASSWORD 를 적어 주세요`**: `.env` 에 2번 준비 단계의 값이 없어요.
- **`port is already allocated` (5432)**: Mac 에 다른 PostgreSQL 이 켜져 있어요. `.env` 의 `POSTGRES_PORT=5433` 으로 바꾸고 다시 `up -d`.
- **`password authentication failed`**: DB 를 처음 만든 뒤에 비밀번호를 바꿨어요. DB 는 처음 만들 때의 비밀번호를 기억해요. 아래 '처음부터 다시'를 하세요.
- **액면분할 뒤 과거 가격이 이상해요**: 매일은 최근 10일만 다시 받아서 그래요. `docker compose exec airflow python -m stock_research.pipeline update --full` 로 전체를 다시 받으세요.
- **처음부터 다시**: `docker compose down -v` (DB 와 Airflow 기록까지 지워요. `data/` 의 parquet 은 남아요) → `docker compose up -d` → backfill.

## 데이터 소스

| 대상 | 라이브러리 | 로그인 | 비고 |
|---|---|---|---|
| 국내 주식/ETF/지수 시세 | FinanceDataReader | 필요 없음 | 네이버 금융 기반, 종가가 수정주가로 제공돼요 |
| 해외 주식/ETF/지수 시세 | yfinance | 필요 없음 | Yahoo Finance, 종가와 수정종가를 따로 줘요 |
| 국내 ETF NAV, 시가총액 | pykrx | **KRX 계정 필요** | `--with-krx` 옵션으로 수집 |

### pykrx 로그인 설정 (선택)

최근 pykrx는 KRX 정보데이터시스템 로그인이 필요해요. 아이디와 비밀번호는 **`.env` 파일**에 적어 두면 코드가 자동으로 읽어요.

1. [data.krx.co.kr](https://data.krx.co.kr)에서 회원가입
2. 예시 파일을 복사해서 `.env` 만들기
   ```bash
   cp .env.example .env        # Windows: copy .env.example .env
   ```
3. `.env`를 열어 값 채우기
   ```
   KRX_ID=내아이디
   KRX_PW=내비밀번호
   ```
4. `python -m stock_research.cli --start 2024-01-01 --with-krx`

> `.env`는 `.gitignore`에 들어 있어서 `git add .`를 해도 GitHub에 올라가지 않아요.
> `git status`에 `.env`가 보이지 않는지 한 번 확인해 보세요. 비밀번호는 코드나 노트북에 직접 쓰지 마세요.

## 관심 종목 바꾸기

`config/watchlist.csv`를 수정하면 돼요.

| 컬럼 | 값 |
|---|---|
| ticker | 국내는 6자리 코드(`005930`), 해외는 영문(`AAPL`), 지수는 `KS11`, `^GSPC` |
| name | 알아보기 쉬운 이름 |
| market | `KR` 또는 `US` |
| asset_type | `stock`, `etf`, `index` (`--with-krx`일 때 ETF는 NAV, 주식은 시가총액을 받아요) |

## 테스트

```bash
pytest
```

데이터 소스를 가짜 객체로 바꿔 끼워서, 인터넷 없이 수집 → 저장 → 불러오기 흐름을 확인해요.
분석 함수는 손으로 계산할 수 있는 작은 숫자(예: 100 → 150 → 90 이면 MDD −40%)로 확인해요.
DB 테스트는 Docker 없이도 돌도록 SQLite(파일 하나짜리 DB)를 써요. 진짜 PostgreSQL 에서도 확인하려면:

```bash
docker compose exec postgres createdb -U stock stock_test
TEST_DATABASE_URL=postgresql+psycopg://stock:비밀번호@localhost:5432/stock_test pytest
```

Airflow DAG 테스트(`tests/test_dag.py`)는 `.venv` 에 Airflow 가 없어서 건너뛰어요(skipped). Airflow 컨테이너 안에서는 돌아요:

```bash
docker compose exec airflow python -m pytest -p no:cacheprovider /opt/stock/tests/test_dag.py
```

## 주의

- 학습용 프로젝트이고, 투자 권유가 아니에요.
- 무료 데이터 소스는 사이트 사정에 따라 막히거나 형식이 바뀔 수 있어요. 에러가 나면 라이브러리를 최신 버전으로 올려 보세요 (`pip install -U finance-datareader yfinance pykrx`).
