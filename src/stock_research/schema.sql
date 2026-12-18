-- 5단계: PostgreSQL 테이블 구조 (스키마)
--
-- 이 파일은 두 곳에서 실행돼요.
--   1) docker compose 로 PostgreSQL 을 처음 켤 때 자동으로 (docker-compose.yml 참고)
--   2) python -m stock_research.pipeline init  (이미 있으면 건너뛰어서 여러 번 실행해도 안전해요)
--
-- PostgreSQL 과 SQLite(테스트용) 둘 다에서 돌아가게 기본 문법만 써요.
-- 문장은 세미콜론(;)으로 끝내야 해요. 파이썬 코드가 세미콜론으로 문장을 나눠서 실행해요.

-- 종목 정보: config/watchlist.csv 의 내용이 그대로 들어가요.
CREATE TABLE IF NOT EXISTS tickers (
    ticker      TEXT PRIMARY KEY,              -- 종목 코드 ('005930', 'SPY', '^GSPC')
    name        TEXT NOT NULL,                 -- 알아보기 쉬운 이름
    market      TEXT NOT NULL,                 -- 'KR' 또는 'US'
    asset_type  TEXT NOT NULL,                 -- 'stock', 'etf', 'index'
    currency    TEXT NOT NULL,                 -- 'KRW' 또는 'USD'
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 일별 시세: 한 종목의 하루 = 한 줄. (ticker, date) 가 같으면 같은 줄이에요.
CREATE TABLE IF NOT EXISTS daily_prices (
    ticker        TEXT NOT NULL REFERENCES tickers (ticker),
    date          DATE NOT NULL,
    open          DOUBLE PRECISION,
    high          DOUBLE PRECISION,
    low           DOUBLE PRECISION,
    close         DOUBLE PRECISION NOT NULL,
    adj_close     DOUBLE PRECISION NOT NULL,   -- 수익률 계산은 이 컬럼으로!
    volume        BIGINT,
    dividends     DOUBLE PRECISION,            -- 미국 종목만 (yfinance)
    stock_splits  DOUBLE PRECISION,            -- 미국 종목만 (yfinance)
    loaded_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (ticker, date)
);

-- 날짜로 자주 찾아서 색인(인덱스)을 만들어 둬요. 책 뒤의 '찾아보기'와 같은 역할이에요.
CREATE INDEX IF NOT EXISTS idx_daily_prices_date ON daily_prices (date);

-- 환율: 지금은 원/달러('USD/KRW') 하나만 써요.
CREATE TABLE IF NOT EXISTS fx_rates (
    pair       TEXT NOT NULL,                  -- 'USD/KRW'
    date       DATE NOT NULL,
    rate       DOUBLE PRECISION NOT NULL,      -- 1달러 = rate 원
    loaded_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (pair, date)
);
