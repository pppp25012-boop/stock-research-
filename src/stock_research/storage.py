"""수집한 데이터를 파일로 저장하고 다시 읽는 모듈.

폴더 구조
    data/raw/{market}/{ticker}.parquet       종목별 원본 시세
    data/raw/KR_nav/{ticker}.parquet         국내 ETF NAV (선택)
    data/raw/KR_marcap/{ticker}.parquet      국내 시가총액 (선택)
    data/processed/adj_close.parquet         종목들의 수정종가를 옆으로 붙인 표 (2단계 분석용)

parquet 은 CSV 보다 작고 빠르며, 날짜/숫자 타입이 그대로 보존돼요.
엑셀로 열어 보고 싶으면 fmt="csv" 로 저장하면 됩니다.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

DATA_DIR = Path("data")


def _safe_name(ticker: str) -> str:
    # '^GSPC' 처럼 파일 이름에 어색한 기호를 바꿔요.
    return ticker.replace("^", "_").replace("/", "_")


def raw_path(ticker: str, market: str, fmt: str = "parquet", data_dir: Path = DATA_DIR) -> Path:
    return Path(data_dir) / "raw" / market / f"{_safe_name(ticker)}.{fmt}"


def save(df: pd.DataFrame, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".parquet":
        df.to_parquet(path)
    elif path.suffix == ".csv":
        df.to_csv(path, encoding="utf-8-sig")  # utf-8-sig: 엑셀에서 한글이 안 깨져요
    else:
        raise ValueError(f"지원하지 않는 형식이에요: {path.suffix}")
    return path


def load(path: Path) -> pd.DataFrame:
    path = Path(path)
    if path.suffix == ".parquet":
        return pd.read_parquet(path)
    return pd.read_csv(path, index_col="date", parse_dates=["date"])


def load_price(ticker: str, market: str, fmt: str = "parquet", data_dir: Path = DATA_DIR) -> pd.DataFrame:
    return load(raw_path(ticker, market, fmt, data_dir))


def merge_save(df: pd.DataFrame, path: Path) -> pd.DataFrame:
    """이미 저장된 파일에 새 데이터를 이어 붙여 저장해요 (5단계: 매일 최근 며칠만 받을 때).

    같은 날짜가 겹치면 새 데이터로 바꿔요. 합친 전체 표를 돌려줘요.
    """
    path = Path(path)
    if path.exists():
        old = load(path)
        df = pd.concat([old[~old.index.isin(df.index)], df]).sort_index()
    save(df, path)
    return df


def build_panel(frames: dict[str, pd.DataFrame], field: str = "adj_close") -> pd.DataFrame:
    """여러 종목의 한 컬럼(기본: 수정종가)을 옆으로 붙여 한 표로 만들어요.

    결과: 행 = 날짜, 열 = 종목. 한국과 미국은 휴장일이 달라서 빈칸(NaN)이 생길 수 있어요.
    """
    panel = pd.concat({t: df[field] for t, df in frames.items() if field in df}, axis=1)
    return panel.sort_index()
