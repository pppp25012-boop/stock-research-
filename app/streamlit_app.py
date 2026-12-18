"""4단계: 주식/ETF 포트폴리오 분석 대시보드 (Streamlit).

실행 (프로젝트 폴더에서, .venv 를 켠 상태로)
    streamlit run app/streamlit_app.py
    또는 docker compose up -d 후 http://localhost:8501 (5단계)

데이터는 PostgreSQL 에서 먼저 읽고, DB 가 꺼져 있거나 비어 있으면 data/ 의 parquet 파일을 읽어요.

화면 구성
    왼쪽 사이드바  데이터 새로 받기, 종목, 기간, 무위험수익률 고르기
    탭 1 성과       첫날 = 100 으로 맞춘 가격 추이, 낙폭
    탭 2 지표       종목별 수익률, 변동성, MDD, 샤프지수
    탭 3 상관관계   종목끼리 얼마나 같이 움직였나
    탭 4 효율적 투자선  최적 비중 (샤프최대, 최소분산)
    탭 5 백테스트   비중을 정해 리밸런싱하며 투자했다면?

계산은 src/stock_research/ 의 모듈(analysis, portfolio, dashboard)을 그대로 써요.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from stock_research import analysis, dashboard, portfolio

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
WATCHLIST_PATH = ROOT / "config" / "watchlist.csv"

# 종목 색: 관심 종목 순서대로 고정 (종목을 빼고 넣어도 색이 바뀌지 않게)
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
DASHES = ["solid", "dash", "dot"]
DEFAULT_PICK = ["069500", "360750", "148070", "132030"]

st.set_page_config(page_title="포트폴리오 분석 대시보드", page_icon="📈", layout="wide")


# --- 데이터 불러오기 (파일이 바뀌면 다시 읽어요) ------------------------------------

def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


# ttl=300: DB 는 Airflow 가 바꿔 놓을 수 있어서 5분마다 다시 읽어요.
@st.cache_data(ttl=300)
def _load_prices(mtime: float) -> tuple[pd.DataFrame | None, str]:
    return dashboard.load_prices_auto(DATA_DIR)


@st.cache_data(ttl=300)
def _load_usdkrw(mtime: float) -> pd.Series | None:
    return dashboard.load_usdkrw_auto(DATA_DIR)


@st.cache_data(show_spinner="효율적 투자선을 계산하고 있어요...")
def _frontier(rets: pd.DataFrame, rf: float, periods: int, max_w: float):
    bounds = (0.0, max_w)
    cloud = portfolio.random_portfolios(rets, n=3000, risk_free=rf, periods=periods)
    front = portfolio.efficient_frontier(rets, n_points=30, periods=periods, bounds=bounds)
    w_ms = portfolio.max_sharpe_weights(rets, rf, periods, bounds)
    w_mv = portfolio.min_variance_weights(rets, periods, bounds)
    return cloud, front, w_ms, w_mv


def pct(x: float) -> str:
    return "-" if pd.isna(x) else f"{x:+.1%}"


def style_for(tickers: list[str], watch_order: list[str]) -> dict[str, dict]:
    """종목마다 선 색과 모양. 관심 종목 순서로 고정해요. 8개를 넘으면 선 모양으로 구분해요."""
    out = {}
    for t in tickers:
        i = watch_order.index(t) if t in watch_order else len(watch_order)
        out[t] = {"color": PALETTE[i % len(PALETTE)], "dash": DASHES[(i // len(PALETTE)) % len(DASHES)]}
    return out


def line_chart(df: pd.DataFrame, labels: dict, styles: dict, y_title: str, y_fmt: str, hover_fmt: str) -> go.Figure:
    fig = go.Figure()
    for col in df.columns:
        s = df[col].dropna()
        fig.add_trace(go.Scatter(
            x=s.index, y=s.values, mode="lines", name=labels.get(col, col),
            line=dict(width=2, color=styles[col]["color"], dash=styles[col]["dash"]),
            hovertemplate=f"%{{y:{hover_fmt}}}<extra>{labels.get(col, col)}</extra>",
        ))
    fig.update_layout(
        height=430, hovermode="x unified", yaxis_title=y_title, yaxis_tickformat=y_fmt,
        margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.15),
    )
    return fig


def pad_range(values, ratio: float = 0.12) -> list[float]:
    """축 양 끝에 여유를 둬서 점 옆 이름표가 잘리지 않게 해요."""
    lo, hi = float(np.nanmin(values)), float(np.nanmax(values))
    span = (hi - lo) or abs(hi) or 0.01
    return [lo - span * ratio, hi + span * ratio]


# --- 사이드바 -------------------------------------------------------------------

watchlist = dashboard.load_watchlist(WATCHLIST_PATH)
labels = dashboard.ticker_labels(watchlist)
watch_order = watchlist["ticker"].tolist()
asset_type = watchlist.set_index("ticker")["asset_type"].to_dict()

st.sidebar.title("📈 포트폴리오 대시보드")

with st.sidebar.expander("🔄 데이터 새로 받기", expanded=False):
    st.caption("관심 종목(config/watchlist.csv) 전체 시세와 원/달러 환율을 다시 받아 저장해요. 1~2분 걸릴 수 있어요.")
    fetch_start = st.date_input("수집 시작일", value=pd.Timestamp("2018-01-01"))
    if st.button("지금 받기", width="stretch"):
        with st.spinner("수집 중이에요..."):
            try:
                log = dashboard.refresh_data(f"{fetch_start:%Y-%m-%d}", WATCHLIST_PATH, DATA_DIR)
                st.session_state["refresh_log"] = log
            except Exception as e:  # noqa: BLE001 - 화면에 에러를 보여 주려고
                st.session_state["refresh_log"] = f"수집 실패: {e}"
        st.cache_data.clear()
    if "refresh_log" in st.session_state:
        st.code(st.session_state["refresh_log"], language=None)

prices_all, data_source = _load_prices(_mtime(dashboard.adj_close_path(DATA_DIR)))
if prices_all is None or prices_all.empty:
    st.title("포트폴리오 분석 대시보드")
    st.info(
        "아직 저장된 시세가 없어요. 왼쪽 **🔄 데이터 새로 받기**를 누르거나, 터미널에서 "
        "`python -m stock_research.cli --start 2018-01-01` 을 먼저 실행해 주세요."
    )
    st.stop()

st.sidebar.caption(
    f"저장된 데이터: {prices_all.index.min():%Y-%m-%d} ~ {prices_all.index.max():%Y-%m-%d}, {prices_all.shape[1]}종목"
    f" · 출처: {data_source}"
)

available = [t for t in watch_order if t in prices_all.columns] + [
    t for t in prices_all.columns if t not in watch_order
]
picked = st.sidebar.multiselect(
    "종목 고르기", available, default=[t for t in DEFAULT_PICK if t in available] or available[:3],
    format_func=lambda t: labels.get(t, t),
)

preset = st.sidebar.radio("기간", [*dashboard.PERIOD_PRESETS, "직접 선택"], index=3, horizontal=True)
last_day = prices_all.index.max()
if preset == "직접 선택":
    rng = st.sidebar.date_input("시작일 ~ 종료일", value=(last_day - pd.DateOffset(years=3), last_day),
                                min_value=prices_all.index.min(), max_value=last_day)
    start, end = (pd.Timestamp(rng[0]), pd.Timestamp(rng[1])) if len(rng) == 2 else (pd.Timestamp(rng[0]), last_day)
else:
    start, end = dashboard.period_start(last_day, preset), last_day

rf = st.sidebar.number_input(
    "무위험수익률 (연 %)", min_value=0.0, max_value=10.0, value=3.0, step=0.25,
    help="은행 예금이나 국고채처럼 위험 없이 받을 수 있는 이자율이에요. 샤프지수 계산에 써요.",
) / 100

usd_in_pick = dashboard.usd_tickers(watchlist, picked)
to_krw = True
if usd_in_pick:
    to_krw = st.sidebar.checkbox(
        "미국 종목을 원화로 환산", value=True,
        help="달러 가격 x 원/달러 환율. 한국 투자자가 원화로 투자했을 때 실제 수익률(환율 효과 포함)이 돼요.",
    )

st.sidebar.caption("학습용이에요. 투자 권유가 아니에요.")

# --- 고른 데이터 준비 --------------------------------------------------------------

st.title("포트폴리오 분석 대시보드")
if len(picked) == 0:
    st.warning("왼쪽에서 종목을 하나 이상 골라 주세요.")
    st.stop()

prices = dashboard.slice_period(prices_all[picked], start, end)
if prices.empty or len(prices) < 3:
    st.warning("이 기간에는 데이터가 거의 없어요. 기간을 넓혀 보세요.")
    st.stop()
dropped = [t for t in picked if t not in prices.columns]
if dropped:
    st.caption("이 기간에 데이터가 없어 빠진 종목: " + ", ".join(labels.get(t, t) for t in dropped))

currency_note = ""
if usd_in_pick and to_krw:
    usdkrw = _load_usdkrw(_mtime(dashboard.usdkrw_path(DATA_DIR)))
    prices, ok = dashboard.convert_to_krw(prices, watchlist, usdkrw)
    currency_note = "미국 종목은 원화 환산 가격이에요." if ok else ""
    if not ok:
        st.warning("원/달러 환율 파일이 없어 미국 종목은 달러 가격 그대로예요. 🔄 데이터 새로 받기를 눌러 주세요.")
elif usd_in_pick:
    currency_note = "미국 종목은 달러 가격이에요 (환율 효과 제외)."

tickers = list(prices.columns)
styles = style_for(tickers, watch_order)
st.caption(" · ".join(filter(None, [
    f"기간: {prices.index.min():%Y-%m-%d} ~ {prices.index.max():%Y-%m-%d}", f"{len(tickers)}종목", currency_note])))

tab_perf, tab_metric, tab_corr, tab_front, tab_bt = st.tabs(
    ["📈 성과", "📋 지표", "🔗 상관관계", "🎯 효율적 투자선", "🔁 리밸런싱 백테스트"]
)

# --- 탭 1: 성과 -----------------------------------------------------------------------

with tab_perf:
    st.subheader("첫날 = 100 으로 맞춘 가격")
    st.caption("가격 수준이 다른 종목을 한 차트에서 비교하려고 첫날을 100으로 맞췄어요. 150이면 +50%예요.")
    st.plotly_chart(line_chart(dashboard.normalize(prices), labels, styles, "첫날 = 100", ",.0f", ",.1f"),
                    width="stretch")

    st.subheader("낙폭 (고점 대비 얼마나 빠져 있나)")
    st.caption("0%면 그때까지의 최고가, -30%면 고점에서 30% 내려온 상태예요. 가장 깊은 곳이 MDD예요.")
    st.plotly_chart(line_chart(analysis.drawdown(prices), labels, styles, "낙폭", ".0%", ".1%"),
                    width="stretch")

    with st.expander("표로 보기"):
        st.dataframe(dashboard.normalize(prices).rename(columns=labels).round(1), width="stretch")

# --- 탭 2: 지표 -------------------------------------------------------------------------

with tab_metric:
    st.subheader("종목별 성적표")
    table = dashboard.metrics_table(prices, risk_free=rf, labels=labels)
    st.dataframe(
        table.style.format({
            "시작일": lambda d: f"{d:%Y-%m-%d}", "누적수익률": "{:+.1%}", "연환산수익률": "{:+.1%}",
            "연환산변동성": "{:.1%}", "MDD": "{:.1%}", "샤프지수": "{:.2f}",
        }),
        width="stretch", hide_index=True,
    )
    st.markdown(
        f"""
- **누적수익률**: 기간 첫날에 넣은 돈이 마지막 날 몇 % 불었나.
- **연환산수익률 (CAGR)**: 매년 평균 몇 %씩 불었나. 기간이 다른 종목끼리 비교할 때 써요.
- **연환산변동성**: 수익률이 얼마나 출렁였나 (일간 수익률 표준편차 x √252). 클수록 위험해요.
- **MDD (최대낙폭)**: 고점에서 바닥까지 가장 크게 빠진 비율. "최악의 경우 얼마나 잃었나"예요.
- **샤프지수**: (평균 수익률 - 무위험수익률 {rf:.1%}) / 변동성. 위험 1단위당 얼마나 더 벌었나. 1 이상이면 좋은 편이에요.
"""
    )
    risk = table.dropna(subset=["연환산변동성", "연환산수익률"])
    if len(risk):
        fig = go.Figure()
        for t, row in risk.iterrows():
            fig.add_trace(go.Scatter(
                x=[row["연환산변동성"]], y=[row["연환산수익률"]], mode="markers+text",
                marker=dict(size=12, color=styles[t]["color"], line=dict(width=2, color="white")),
                text=[labels.get(t, t)], textposition="top center", name=labels.get(t, t), showlegend=False,
                hovertemplate=f"{labels.get(t, t)}<br>변동성 %{{x:.1%}}<br>수익률 %{{y:+.1%}}<extra></extra>",
            ))
        fig.update_layout(height=420, xaxis_title="연환산변동성 (위험)", yaxis_title="연환산수익률",
                          xaxis_tickformat=".0%", yaxis_tickformat=".0%",
                          xaxis_range=pad_range(risk["연환산변동성"], 0.25), yaxis_range=pad_range(risk["연환산수익률"], 0.2), margin=dict(l=10, r=10, t=30, b=10))
        st.subheader("위험 대비 수익")
        st.caption("왼쪽 위(덜 출렁이고 더 번)일수록 좋아요.")
        st.plotly_chart(fig, width="stretch")

# --- 탭 3: 상관관계 -----------------------------------------------------------------------

with tab_corr:
    st.subheader("상관관계")
    mixed = dashboard.is_mixed_market(watchlist, tickers)
    if len(tickers) < 2:
        st.info("종목을 2개 이상 골라 주세요.")
    else:
        weekly = st.toggle("주간 수익률로 계산", value=mixed,
                           help="한국과 미국은 장 열리는 시간이 달라 일간으로 재면 상관관계가 실제보다 낮게 나와요.")
        base = analysis.to_period_prices(prices) if weekly else prices
        corr = analysis.correlation_matrix(analysis.daily_returns(base), min_periods=10)
        names = [labels.get(t, t) for t in corr.columns]
        fig = go.Figure(go.Heatmap(
            z=corr.values, x=names, y=names, zmin=-1, zmax=1, zmid=0,
            colorscale=[[0, "#257de0"], [0.5, "#f2f2f2"], [1, "#ec4647"]],
            text=np.round(corr.values, 2), texttemplate="%{text:.2f}",
            hovertemplate="%{y} ↔ %{x}<br>상관계수 %{z:.2f}<extra></extra>", xgap=2, ygap=2,
        ))
        fig.update_layout(height=120 + 50 * len(names), margin=dict(l=10, r=10, t=30, b=10), yaxis_autorange="reversed")
        st.plotly_chart(fig, width="stretch")
        st.markdown(
            "- **+1**: 항상 같은 방향으로 움직여요 (빨강). **0**: 서로 상관없어요. **-1**: 반대로 움직여요 (파랑).\n"
            "- 상관관계가 낮은 자산끼리 섞을수록 **분산투자 효과**가 커요. 한쪽이 빠질 때 다른 쪽이 버텨 주니까요."
        )

# --- 포트폴리오 계산 공통 (지수는 직접 살 수 없어서 빼요) ---------------------------------

investable = [t for t in tickers if asset_type.get(t) != "index"]
freq = dashboard.return_freq(watchlist, investable)
periods = portfolio.periods_for(freq)
port_rets = portfolio.prepare_returns(prices[investable], freq=freq) if len(investable) >= 2 else None
port_note = (
    ("지수(KOSPI, S&P500)는 직접 살 수 없어서 포트폴리오에서는 뺐어요. " if len(investable) < len(tickers) else "")
    + ("한국과 미국 종목이 섞여 있어서 주간 수익률로 계산해요." if freq else "일간 수익률로 계산해요.")
)

# --- 탭 4: 효율적 투자선 ---------------------------------------------------------------------

with tab_front:
    st.subheader("효율적 투자선")
    if port_rets is None or len(port_rets) < 10:
        st.info("지수가 아닌 종목을 2개 이상 고르고, 기간을 충분히 길게 잡아 주세요.")
    else:
        st.caption(port_note)
        max_w = st.slider("한 종목 최대 비중", 0.2, 1.0, 1.0, 0.05, format="%.2f",
                          help="한 종목에 너무 몰리지 않게 제한해요. 1.0이면 제한 없음.")
        max_w = dashboard.feasible_max_weight(len(investable), max_w)
        try:
            cloud, front, w_ms, w_mv = _frontier(port_rets, rf, periods, max_w)
        except RuntimeError as e:
            st.error(f"최적화가 실패했어요: {e}")
            st.stop()
        perf_ms = portfolio.portfolio_performance(w_ms, port_rets, rf, periods)
        perf_mv = portfolio.portfolio_performance(w_mv, port_rets, rf, periods)

        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=cloud["volatility"], y=cloud["return"], mode="markers", name="무작위 비중 3,000개",
            marker=dict(size=5, color=cloud["sharpe"], colorscale=[[0, "#dbe9fa"], [1, "#1a5ca8"]],
                        colorbar=dict(title="샤프지수"), opacity=0.6),
            hovertemplate="변동성 %{x:.1%}<br>수익률 %{y:+.1%}<extra>무작위 비중</extra>",
        ))
        fig.add_trace(go.Scatter(x=front["volatility"], y=front["return"], mode="lines", name="효율적 투자선",
                                 line=dict(width=3, color="#191919"),
                                 hovertemplate="변동성 %{x:.1%}<br>수익률 %{y:+.1%}<extra>효율적 투자선</extra>"))
        for name, perf, symbol in [("샤프최대", perf_ms, "star"), ("최소분산", perf_mv, "diamond")]:
            fig.add_trace(go.Scatter(
                x=[perf["volatility"]], y=[perf["return"]], mode="markers", name=name,
                marker=dict(size=16, symbol=symbol, color="#f2a600" if name == "샤프최대" else "#00b894",
                            line=dict(width=2, color="white")),
                hovertemplate=f"{name}<br>변동성 %{{x:.1%}}<br>수익률 %{{y:+.1%}}<extra></extra>",
            ))
        mu = port_rets.mean() * periods
        vol = port_rets.std() * np.sqrt(periods)
        for t in investable:
            fig.add_trace(go.Scatter(
                x=[vol[t]], y=[mu[t]], mode="markers+text", text=[labels.get(t, t)], textposition="top center",
                marker=dict(size=10, color=styles[t]["color"], line=dict(width=2, color="white")),
                showlegend=False, hovertemplate=f"{labels.get(t, t)}<br>변동성 %{{x:.1%}}<br>수익률 %{{y:+.1%}}<extra></extra>",
            ))
        all_x = pd.concat([cloud["volatility"], vol])
        all_y = pd.concat([cloud["return"], mu])
        fig.update_layout(height=520, xaxis_title="연환산변동성 (위험)", yaxis_title="연환산 기대수익률",
                          xaxis_tickformat=".0%", yaxis_tickformat=".0%",
                          xaxis_range=pad_range(all_x, 0.12), yaxis_range=pad_range(all_y, 0.08), legend=dict(orientation="h", y=-0.15),
                          margin=dict(l=10, r=10, t=30, b=10))
        st.plotly_chart(fig, width="stretch")

        c1, c2 = st.columns(2)
        for col, name, w, perf in [(c1, "⭐ 샤프최대", w_ms, perf_ms), (c2, "◆ 최소분산", w_mv, perf_mv)]:
            with col:
                st.markdown(f"**{name} 포트폴리오**")
                m1, m2, m3 = st.columns(3)
                m1.metric("기대수익률", pct(perf["return"]))
                m2.metric("변동성", f"{perf['volatility']:.1%}")
                m3.metric("샤프지수", f"{perf['sharpe']:.2f}")
                wdf = w.rename(labels).sort_values(ascending=True)
                bar = px.bar(x=wdf.values, y=wdf.index, orientation="h", text=[f"{v:.0%}" for v in wdf.values])
                bar.update_traces(marker_color="#257de0", hovertemplate="%{y}: %{x:.1%}<extra></extra>")
                bar.update_layout(height=60 + 35 * len(wdf), xaxis_tickformat=".0%", xaxis_title=None, yaxis_title=None,
                                  margin=dict(l=10, r=10, t=10, b=10))
                st.plotly_chart(bar, width="stretch")
        st.markdown(
            "- 점 하나하나가 비중을 무작위로 정한 포트폴리오예요. **왼쪽 위 가장자리를 이은 선**이 효율적 투자선이에요. "
            "같은 위험에서 가장 높은 수익을 내는 조합들이에요.\n"
            "- **샤프최대**: 위험 대비 수익이 가장 좋은 조합. **최소분산**: 가장 덜 출렁이는 조합.\n"
            "- 과거 데이터로 구한 비중이라 미래에도 최선이라는 보장은 없어요. 특히 기대수익률은 기간에 따라 크게 바뀌어요."
        )
        st.session_state["opt_weights"] = {"샤프최대": w_ms, "최소분산": w_mv}

# --- 탭 5: 리밸런싱 백테스트 ------------------------------------------------------------------

with tab_bt:
    st.subheader("리밸런싱 백테스트")
    if port_rets is None:
        st.info("지수가 아닌 종목을 2개 이상 골라 주세요.")
    else:
        st.caption("정한 비중으로 투자하고, 주기마다 원래 비중으로 되돌렸다면(리밸런싱) 어땠을지 과거 데이터로 실험해요.")
        c1, c2, c3 = st.columns(3)
        preset_w = c1.selectbox("시작 비중", ["동일비중", "샤프최대", "최소분산", "직접 입력"])
        rebalance_label = c2.selectbox("리밸런싱 주기", list(dashboard.REBALANCE_OPTIONS), index=2)
        cost = c3.number_input("거래비용 (%)", 0.0, 1.0, 0.1, 0.05,
                               help="사고판 금액에 붙는 수수료+세금 비율. 0.1%면 100만 원어치 거래에 1,000원.") / 100

        if preset_w == "직접 입력":
            cols = st.columns(min(len(investable), 4))
            pct_in = {
                t: cols[i % len(cols)].number_input(labels.get(t, t), 0.0, 100.0, round(100 / len(investable), 1), 5.0,
                                                    key=f"w_{t}")
                for i, t in enumerate(investable)
            }
            try:
                weights = dashboard.weights_from_percent(pct_in)
            except ValueError as e:
                st.error(str(e))
                st.stop()
            if not np.isclose(sum(pct_in.values()), 100):
                st.caption(f"입력 합계가 {sum(pct_in.values()):.1f}%라서 비율대로 100%에 맞췄어요.")
        else:
            weights = dashboard.strategy_weights(preset_w, port_rets, rf, periods)
        weights = weights.reindex(investable).fillna(0.0)
        st.write("적용 비중: " + " · ".join(f"{labels.get(t, t)} {w:.0%}" for t, w in weights.items()))

        rebalance = dashboard.REBALANCE_OPTIONS[rebalance_label]
        bt = portfolio.backtest(prices[investable], weights, rebalance=rebalance, cost=cost)
        series = {f"내 포트폴리오 ({rebalance_label})": bt.value}
        if rebalance is not None:
            series["같은 비중, 리밸런싱 안 함"] = portfolio.backtest(prices[investable], weights, rebalance=None).value

        bench_choices = [t for t in tickers if asset_type.get(t) == "index"] + investable
        bench = st.selectbox("비교할 종목 (벤치마크)", ["없음", *bench_choices],
                             format_func=lambda t: labels.get(t, t))
        if bench != "없음":
            series[labels.get(bench, bench)] = prices[bench]

        values = portfolio.align_prices(pd.DataFrame(series))
        values = values / values.iloc[0] * 100
        colors = ["#257de0", "#f47230", "#00b894"]
        fig = go.Figure()
        for i, col in enumerate(values.columns):
            fig.add_trace(go.Scatter(x=values.index, y=values[col], mode="lines", name=col,
                                     line=dict(width=2, color=colors[i]),
                                     hovertemplate=f"%{{y:,.1f}}<extra>{col}</extra>"))
        fig.update_layout(height=430, hovermode="x unified", yaxis_title="처음 = 100",
                          legend=dict(orientation="h", y=-0.15), margin=dict(l=10, r=10, t=30, b=10))
        st.plotly_chart(fig, width="stretch")

        perf = portfolio.performance_table(series, risk_free=rf)
        st.dataframe(perf.style.format({"누적수익률": "{:+.1%}", "연환산수익률": "{:+.1%}", "연환산변동성": "{:.1%}",
                                        "샤프지수": "{:.2f}", "MDD": "{:.1%}"}), width="stretch")

        if rebalance is not None and len(bt.turnover):
            st.caption(f"리밸런싱 {len(bt.turnover)}번, 한 번에 평균 평가금액의 {bt.turnover.mean():.1%}를 사고팔았어요.")

        with st.expander("비중이 어떻게 변했나 보기"):
            st.caption("가격이 움직이면 비중이 목표에서 벗어나요. 리밸런싱하는 날 다시 목표 비중으로 돌아와요.")
            wh = bt.weights.rename(columns=labels)
            area = go.Figure()
            for t, col in zip(investable, wh.columns):
                area.add_trace(go.Scatter(x=wh.index, y=wh[col], mode="lines", stackgroup="w", name=col,
                                          line=dict(width=0.5, color=styles[t]["color"]),
                                          hovertemplate=f"%{{y:.1%}}<extra>{col}</extra>"))
            area.update_layout(height=360, yaxis_tickformat=".0%", hovermode="x unified",
                               legend=dict(orientation="h", y=-0.15), margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(area, width="stretch")

        st.markdown(
            "- **리밸런싱**: 많이 오른 자산을 조금 팔고 덜 오른 자산을 사서 처음 비중으로 되돌리는 것. "
            "위험이 한쪽으로 쏠리는 걸 막아 줘요.\n"
            "- **바이앤홀드**: 처음에 사고 그대로 두기. 오른 자산의 비중이 점점 커져요.\n"
            "- 거래비용은 리밸런싱할 때만 빼요. 세금, 환전 수수료는 단순화했어요."
        )
