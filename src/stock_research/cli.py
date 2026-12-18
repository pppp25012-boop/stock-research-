"""관심 종목 목록(config/watchlist.csv)의 시세를 한 번에 수집하는 명령.

사용 예
    python -m stock_research.cli --start 2020-01-01
    python -m stock_research.cli --start 2020-01-01 --format csv
    python -m stock_research.cli --start 2024-01-01 --with-krx   # ETF NAV, 시가총액도 (KRX 로그인 필요)
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from . import collect, storage


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="관심 종목 시세 수집")
    p.add_argument("--start", default="2020-01-01", help="시작일 (YYYY-MM-DD)")
    p.add_argument("--end", default=None, help="종료일 (YYYY-MM-DD, 비우면 오늘까지)")
    p.add_argument("--watchlist", default="config/watchlist.csv", help="종목 목록 CSV")
    p.add_argument("--data-dir", default="data", help="저장 폴더")
    p.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    p.add_argument("--with-krx", action="store_true", help="pykrx 로 국내 ETF NAV, 시가총액도 수집")
    return p.parse_args(argv)


def run(args) -> dict[str, pd.DataFrame]:
    watchlist = pd.read_csv(args.watchlist, dtype=str)  # dtype=str: '005930' 앞의 0이 사라지지 않게
    data_dir = Path(args.data_dir)
    frames: dict[str, pd.DataFrame] = {}
    failed: list[tuple[str, str]] = []

    for row in watchlist.itertuples(index=False):
        label = f"{row.ticker} ({row.name})"
        try:
            df = collect.fetch_price(row.ticker, row.market, args.start, args.end)
            if df.empty:
                raise ValueError("받은 데이터가 비어 있어요")
            path = storage.save(df, storage.raw_path(row.ticker, row.market, args.format, data_dir))
            frames[row.ticker] = df
            print(f"[OK]   {label:<28} {len(df):>5}행  {df.index.min():%Y-%m-%d} ~ {df.index.max():%Y-%m-%d}  -> {path}")
        except Exception as e:  # 한 종목이 실패해도 나머지는 계속 받아요
            failed.append((label, str(e)))
            print(f"[FAIL] {label:<28} {e}")
            continue

        if args.with_krx and row.market.upper() == "KR":
            _collect_krx_extra(row, args, data_dir)

    if frames:
        panel = storage.build_panel(frames, "adj_close")
        path = storage.save(panel, data_dir / "processed" / f"adj_close.{args.format}")
        print(f"\n수정종가 묶음 저장: {path}  ({panel.shape[0]}일 x {panel.shape[1]}종목)")

    if failed:
        print(f"\n실패 {len(failed)}건:")
        for label, err in failed:
            print(f"  - {label}: {err}")
    return frames


def _collect_krx_extra(row, args, data_dir: Path) -> None:
    if not collect.has_krx_login():
        print("       + 건너뜀: .env 에 KRX_ID, KRX_PW 가 없어요 (README 의 'pykrx 로그인 설정' 참고)")
        return
    jobs = []
    if row.asset_type == "etf":
        jobs.append(("KR_nav", collect.fetch_kr_etf_nav))
    if row.asset_type == "stock":
        jobs.append(("KR_marcap", collect.fetch_kr_market_cap))
    for folder, fn in jobs:
        try:
            df = fn(row.ticker, args.start, args.end)
            storage.save(df, storage.raw_path(row.ticker, folder, args.format, data_dir))
            print(f"       + {folder} {len(df)}행")
        except Exception as e:
            print(f"       + {folder} 실패: {e} (.env 의 KRX_ID/KRX_PW 를 확인하세요)")


def main(argv=None):
    run(parse_args(argv))


if __name__ == "__main__":
    main()
