# 주식/ETF 포트폴리오 분석 플랫폼

금융 도메인을 공부하면서 **데이터 수집 → 분석 → 포트폴리오 이론 → 대시보드 → 인프라**까지 직접 만들어 보는 개인 프로젝트예요.
주식 용어는 [`docs/glossary.md`](docs/glossary.md)에 단계별로 정리해 나가요.

## 로드맵

| 단계 | 내용 | 상태 |
|---|---|---|
| 1. 데이터 수집 | pykrx, FinanceDataReader, yfinance로 국내외 주식/ETF 시세 수집, 저장 | 완료 |
| 2. 기초 분석 | 수익률, 변동성, MDD, 상관관계, 베타 | 완료 |
| 3. 포트폴리오 이론 | 효율적 투자선, 샤프지수 최대화, 최소분산, 리밸런싱 백테스트 | 완료 |
| 4. 대시보드 | Streamlit으로 종목 선택 → 성과, 비중 시각화 | 진행 중 |
| 5. 인프라 | PostgreSQL 저장, Airflow 매일 수집, Docker, AWS/GCP 배포 | |

## 폴더 구조

```
stock-research-/
├── app/streamlit_app.py          # 4단계: 대시보드 화면 (streamlit run 으로 실행)
├── config/watchlist.csv          # 관심 종목 목록 (여기에 종목을 추가/삭제하세요)
├── src/stock_research/
│   ├── collect.py                # 데이터 소스별 수집 함수 (결과 컬럼을 하나로 통일)
│   ├── storage.py                # parquet/csv 저장, 불러오기, 종목들을 한 표로 묶기
│   ├── analysis.py               # 2단계: 수익률, 변동성, MDD, 베타, 상관관계
│   ├── portfolio.py              # 3단계: 샤프지수, 효율적 투자선, 최적화, 리밸런싱 백테스트
│   ├── dashboard.py              # 4단계: 대시보드용 계산 (데이터 불러오기, 기간, 통화, 성적표)
│   ├── cli.py                    # watchlist 전체를 한 번에 수집하는 명령
│   └── plotting.py               # 차트 한글 폰트 자동 설정
├── notebooks/01_data_collection.ipynb   # 1단계 실습 노트북
├── notebooks/02_basic_analysis.ipynb    # 2단계 실습 노트북 (지표 설명 + 차트 읽는 법)
├── notebooks/03_portfolio.ipynb         # 3단계 실습 노트북 (분산투자, 효율적 투자선, 리밸런싱)
├── docs/glossary.md              # 용어 정리 (1~3단계)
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

## 주의

- 학습용 프로젝트이고, 투자 권유가 아니에요.
- 무료 데이터 소스는 사이트 사정에 따라 막히거나 형식이 바뀔 수 있어요. 에러가 나면 라이브러리를 최신 버전으로 올려 보세요 (`pip install -U finance-datareader yfinance pykrx`).
