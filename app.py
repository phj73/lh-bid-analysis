import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import xml.etree.ElementTree as ET
import time
import os
from datetime import date, timedelta
from dotenv import load_dotenv
from db import init_db, fetched_dates, save_rows, mark_fetched, load_from_db

load_dotenv()
init_db()

st.set_page_config(page_title="입찰 투찰 분석", layout="wide")
st.title("입찰 투찰 패턴 분석")

API_KEY = os.environ.get("API_KEY") or st.secrets.get("API_KEY", "")
LIST_URL = "https://apis.data.go.kr/B552555/OpenTenderopenList/getOpenTenderopenList"


def get_text(item, tag):
    el = item.find(tag)
    return el.text.strip() if el is not None and el.text else ""


def fetch_one_day(day_str):
    """하루치 API 호출 → rows 반환"""
    rows = []
    page = 1
    while True:
        params = {
            "serviceKey": API_KEY,
            "pageNo": page,
            "numOfRows": 1000,
            "openDtmStart": day_str,
            "openDtmEnd": day_str,
        }
        for attempt in range(3):
            try:
                res = requests.get(LIST_URL, params=params, timeout=30)
                if res.status_code == 429:
                    time.sleep(5 * (attempt + 1))
                    continue
                res.raise_for_status()
                break
            except Exception as e:
                if attempt == 2:
                    st.warning(f"API 오류 ({day_str}): {e}")
                    return rows
                time.sleep(3)
        else:
            continue
        try:
            content = res.content.decode("euc-kr", errors="replace")
            root = ET.fromstring(content)
        except Exception as e:
            st.warning(f"파싱 오류 ({day_str}): {e}")
            continue

        items = root.findall(".//item")
        if not items:
            break

        for item in items:
            rows.append({
                "공고번호":   get_text(item, "bidNum"),
                "공고명":     get_text(item, "bidnmKor"),
                "개찰일시":   get_text(item, "openDtm"),
                "예정가격":   get_text(item, "expectPrc"),
                "기초금액":   get_text(item, "fdmtlAmt"),
                "사업자번호": get_text(item, "taxregno"),
                "업체명":     get_text(item, "tndrVndrNm"),
                "투찰금액":   get_text(item, "decTndrAmt"),
                "투찰률(%)":  get_text(item, "invtgtRate"),
                "투찰시간":   get_text(item, "tndrTm"),
                "낙찰여부":   get_text(item, "vndrSccfBidStatusNm"),
            })

        if len(items) < 1000:
            break
        page += 1
        time.sleep(0.2)
    return rows


def get_min_bid_rate(base_amount, bid_date):
    """기초금액(부가세별도)·개찰일시 기준 LH 환경영향평가 용역 낙찰하한율(%) 반환
      고시금액 2.2억(VAT포함) → 부가세별도 기준 2.0억(200,000,000)
      ~2024-02-29 : 10억이상 72.995 / 5억~10억 72.995 / 2억~5억 80.495 / 2억미만 82.995
      2024-03-01~ : 79.995 / 85.495 / 86.745 / 87.745
      2026-05-26~ : 81.995 / 87.495 / 88.745 / 89.745
    """
    if pd.isna(base_amount) or pd.isna(bid_date):
        return None
    cutoff1 = pd.Timestamp("2024-03-01")
    cutoff2 = pd.Timestamp("2026-05-26")
    # 기초금액은 VAT포함이므로 구간 임계값도 VAT포함 기준 (×1.1)
    if bid_date < cutoff1:
        if base_amount >= 1_100_000_000: return 72.995
        elif base_amount >= 550_000_000:  return 72.995
        elif base_amount >= 220_000_000:  return 80.495
        else:                             return 82.995
    elif bid_date < cutoff2:
        if base_amount >= 1_100_000_000: return 79.995
        elif base_amount >= 550_000_000:  return 85.495
        elif base_amount >= 220_000_000:  return 86.745
        else:                             return 87.745
    else:
        if base_amount >= 1_100_000_000: return 81.995
        elif base_amount >= 550_000_000:  return 87.495
        elif base_amount >= 220_000_000:  return 88.745
        else:                             return 89.745


def date_range(start, end):
    """start~end 사이 날짜 YYYYMMDD 리스트"""
    days = []
    cur = start
    while cur <= end:
        days.append(cur.strftime("%Y%m%d"))
        cur += timedelta(days=1)
    return days


def fetch_missing(start, end, keyword, force=False):
    """DB에 없는 날짜만 API 호출 후 저장"""
    all_days = date_range(start, end)
    done = fetched_dates(keyword) if not force else set()
    missing = [d for d in all_days if d not in done]

    if not missing:
        return 0

    progress = st.progress(0, text="데이터 수집 중...")
    total = len(missing)

    for i, day in enumerate(missing):
        progress.progress((i + 1) / total, text=f"수집 중... {day} ({i+1}/{total})")
        rows = fetch_one_day(day)
        keyword_rows = [r for r in rows if keyword in r.get("공고명", "")]
        save_rows(keyword_rows, keyword)
        mark_fetched(keyword, [day])
        time.sleep(1.0)

    progress.empty()
    return total


# ── 사이드바 ──
with st.sidebar:
    st.header("검색 조건")
    c1, c2 = st.columns(2)
    with c1:
        start = st.date_input("시작일", value=date(2026, 11, 1))
    with c2:
        end = st.date_input("종료일", value=date.today())
    keyword = st.text_input("키워드", value="환경영향")

    st.divider()
    st.subheader("기초금액 필터")
    st.caption("부가세 별도 기준")
    amt_filter = st.radio(
        "기초금액 구간",
        options=["전체", "2억 이상 5억 미만", "5억 이상 10억 미만", "10억 이상"],
        index=0,
        horizontal=False,
    )

    search_btn = st.button("검색", type="primary", use_container_width=True)
    refresh_btn = st.button("API에서 새로 가져오기", use_container_width=True)

    st.divider()
    st.caption("검색: DB 우선, 없는 날짜만 API 호출\n새로 가져오기: 전체 재수집")


# ── 검색 실행 ──
search_key = f"{start}_{end}_{keyword}"
need_reload = (
    refresh_btn or
    (search_btn and st.session_state.get("last_search_key") != search_key)
)

if need_reload or search_btn or "df_raw" in st.session_state:
    if need_reload:
        fetched = fetch_missing(start, end, keyword, force=refresh_btn)
        if fetched:
            st.toast(f"{fetched}일치 데이터 수집 완료")
        df = load_from_db(
            start.strftime("%Y%m%d"),
            end.strftime("%Y%m%d"),
            keyword,
        )
        st.session_state["df_raw"] = df
        st.session_state["last_search_key"] = search_key
        st.session_state.pop("selected_companies", None)
    elif "df_raw" in st.session_state:
        df = st.session_state["df_raw"]
    else:
        st.stop()

    if df.empty:
        st.warning("조건에 맞는 데이터가 없습니다.")
        st.stop()

    # 기초금액 필터 적용 (부가세 별도 기준)
    amt_ranges = {
        "전체":             (0, None),
        "2억 이상 5억 미만": (220_000_000, 550_000_000),
        "5억 이상 10억 미만":(550_000_000, 1_100_000_000),
        "10억 이상":        (1_100_000_000, None),
    }
    min_amt, max_amt = amt_ranges[amt_filter]
    if min_amt:
        df = df[df["기초금액"] >= min_amt]
    if max_amt:
        df = df[df["기초금액"] < max_amt]

    def short_name(name):
        name = str(name).replace("주식회사", "").replace("(주)", "").strip()
        return name[:3]

    df["업체명단축"] = df["업체명"].apply(short_name)

    st.success(f"총 {len(df)}건 ({df['업체명'].nunique()}개 업체)"
               + (f" — {amt_filter}" if amt_filter != "전체" else ""))

    # 낙찰여부 정규화
    def normalize_status(s):
        s = str(s)
        if "낙찰자" in s:
            return "낙찰"
        elif "적격" in s and "부적격" not in s:
            return "적격"
        elif "부적격" in s:
            return "부적격"
        elif "미심사" in s:
            return "심사중"
        elif "하한율미만" in s:
            return "탈락"
        return s

    df["상태"] = df["낙찰여부"].apply(normalize_status)

    # 각 공고별 투찰금액 오름차순 기준 첫 번째 심사중 → 1순위
    for bid_num, group in df.groupby("공고번호"):
        simsa_idx = group.sort_values("투찰금액")[group["상태"] == "심사중"].index
        if len(simsa_idx) > 0:
            df.loc[simsa_idx[0], "상태"] = "1순위"

    df["낙찰하한율(%)"] = df.apply(
        lambda r: get_min_bid_rate(r["기초금액"], r["개찰일시"]), axis=1
    )
    df["기초대비투찰률(%)"] = (
        df["투찰금액"] / df["기초금액"] * 100 / df["낙찰하한율(%)"] * 100
    ).round(2)

    # 금액 컬럼 공통 포맷
    money_cfg = {
        "예정가격": st.column_config.NumberColumn("예정가격", format="%,.0f"),
        "기초금액": st.column_config.NumberColumn("기초금액", format="%,.0f"),
        "투찰금액": st.column_config.NumberColumn("투찰금액", format="%,.0f"),
    }

    # ── 건명 필터 ──
    all_bids = sorted(df["공고명"].dropna().unique())
    selected_bids = st.multiselect(
        "건명 선택 (미선택 시 전체)",
        options=all_bids,
        placeholder="건명을 검색하거나 선택하세요...",
    )
    if selected_bids:
        df = df[df["공고명"].isin(selected_bids)]
        st.caption(f"선택된 건명: {len(selected_bids)}건 / 데이터: {len(df)}행")

    tab1, tab2, tab3 = st.tabs(["업체별 패턴 분석", "업체 비교", "전체 데이터"])

    # ── 탭1: 업체별 패턴 ──
    with tab1:
        companies = sorted(df["업체명"].dropna().unique())
        if selected_bids:
            default_companies = companies
        else:
            prev = st.session_state.get("selected_companies", [])
            default_companies = [c for c in prev if c in companies]
        selected_list = st.multiselect(
            "업체 선택 (복수 가능)", companies, default=default_companies
        )
        st.session_state["selected_companies"] = selected_list

        if not selected_list:
            st.info("업체를 선택하세요.")
        else:
            cdf = df[df["업체명"].isin(selected_list)].copy()

            # 건명 선택 시 → 해당 건의 업체별 투찰 현황 표
            if selected_bids:
                for bid in selected_bids:
                    bdf = cdf[cdf["공고명"] == bid].sort_values("투찰금액", ascending=True)
                    if bdf.empty:
                        continue
                    st.subheader(bid[:60])
                    st.caption(f"예정가격: {bdf['예정가격'].iloc[0]:,.0f}원  |  참여업체: {len(bdf)}개사")
                    st.dataframe(
                        bdf[["업체명", "기초금액", "투찰금액", "투찰률(%)", "낙찰하한율(%)", "기초대비투찰률(%)", "상태"]]
                        .reset_index(drop=True),
                        column_config=money_cfg,
                        use_container_width=True,
                        hide_index=True,
                    )
                st.divider()

            # 업체별 요약 지표 (건명 미선택 시 또는 항상 표시)
            summary_rows = []
            for company in selected_list:
                cdf_c = cdf[cdf["업체명"] == company]
                summary_rows.append({
                    "업체명": company,
                    "총참여": len(cdf_c),
                    "1순위": (cdf_c["상태"] == "1순위").sum(),
                    "심사대상": cdf_c["상태"].isin(["낙찰", "적격", "심사중"]).sum(),
                    "탈락": cdf_c["상태"].isin(["탈락", "부적격"]).sum(),
                    "평균투찰률(%)": round(cdf_c["투찰률(%)"].mean(), 3),
                })
            st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

            st.divider()
            c1, c2 = st.columns(2)
            with c1:
                st.subheader("투찰률 분포")
                fig = px.histogram(
                    cdf, x="투찰률(%)", color="업체명단축",
                    nbins=20, barmode="overlay", opacity=0.7, height=350,
                )
                fig.update_layout(bargap=0.1)
                st.plotly_chart(fig, use_container_width=True)

            with c2:
                st.subheader("기초대비투찰률 추이")
                fig2 = go.Figure()
                for company in selected_list:
                    cdf_s = cdf[cdf["업체명"] == company].sort_values("개찰일시")
                    sname = short_name(company)
                    fig2.add_trace(go.Scatter(
                        x=cdf_s["개찰일시"], y=cdf_s["기초대비투찰률(%)"],
                        mode="lines+markers", name=sname,
                        marker=dict(size=8),
                        text=cdf_s["공고명"],
                        hovertemplate=f"{sname}<br>%{{text}}<br>기초대비투찰률: %{{y:.2f}}%<extra></extra>",
                    ))
                fig2.update_layout(height=350, yaxis_title="기초대비투찰률 (%)")
                st.plotly_chart(fig2, use_container_width=True)

            st.subheader("참여 이력")
            st.dataframe(
                cdf[["업체명", "개찰일시", "공고명", "기초금액", "예정가격", "투찰금액", "투찰률(%)", "낙찰하한율(%)", "기초대비투찰률(%)", "상태"]]
                .sort_values("개찰일시", ascending=True),
                column_config=money_cfg,
                use_container_width=True, hide_index=True,
            )

    # ── 탭2: 업체 비교 ──
    with tab2:
        companies_all = sorted(df["업체명"].dropna().unique())
        default_multi = companies_all if selected_bids else []
        selected_multi = st.multiselect(
            "비교할 업체 선택 (복수 가능)", companies_all, default=default_multi
        )

        if not selected_multi:
            st.info("업체를 선택하세요.")
        else:
            mdf = df[df["업체명"].isin(selected_multi)].copy()

            c1, c2 = st.columns(2)
            with c1:
                st.subheader("기초대비투찰률 비교")
                summary = (
                    mdf.groupby("업체명")
                    .agg(
                        평균기초대비투찰률=("기초대비투찰률(%)", "mean"),
                        참여횟수=("공고번호", "count"),
                        **{"1순위": ("상태", lambda x: (x == "1순위").sum())},
                        통과횟수=("상태", lambda x: x.isin(["낙찰", "적격", "심사중"]).sum()),
                        탈락횟수=("상태", lambda x: x.isin(["탈락", "부적격"]).sum()),
                    )
                    .reset_index()
                    .sort_values("평균기초대비투찰률", ascending=False)
                )
                summary["통과율(%)"] = (summary["통과횟수"] / summary["참여횟수"] * 100).round(1)
                summary["단축명"] = summary["업체명"].apply(short_name)
                fig_bar = px.bar(
                    summary, x="단축명", y="평균기초대비투찰률", color="단축명",
                    text="평균기초대비투찰률", height=380,
                )
                fig_bar.update_traces(texttemplate="%{text:.2f}%", textposition="outside")
                fig_bar.update_layout(showlegend=False, xaxis_tickangle=-20)
                st.plotly_chart(fig_bar, use_container_width=True)

            with c2:
                st.subheader("기초대비투찰률 분포 비교")
                fig_box = px.box(
                    mdf, x="업체명단축", y="기초대비투찰률(%)", color="업체명단축",
                    points="all", height=380,
                )
                fig_box.update_layout(showlegend=False, xaxis_tickangle=-20)
                st.plotly_chart(fig_box, use_container_width=True)

            st.subheader("동일 공고에서 업체간 기초대비투찰률 비교")
            pivot = (
                mdf.pivot_table(
                    index=["공고번호", "공고명", "개찰일시"],
                    columns="업체명", values="기초대비투찰률(%)", aggfunc="first",
                )
                .reset_index()
                .sort_values("개찰일시", ascending=False)
            )
            pivot_filtered = pivot.dropna(thresh=len(selected_multi) + 1)
            if pivot_filtered.empty:
                st.info("선택한 업체들이 동시에 참여한 공고가 없습니다.")
            else:
                st.dataframe(pivot_filtered, use_container_width=True, hide_index=True)

            st.subheader("업체별 지표 요약")
            st.dataframe(
                summary[["업체명", "참여횟수", "1순위", "통과횟수", "탈락횟수", "통과율(%)", "평균기초대비투찰률"]]
                .rename(columns={"평균기초대비투찰률": "평균기초대비투찰률(%)"}),
                use_container_width=True, hide_index=True,
            )

            st.subheader("참여 이력")
            st.dataframe(
                mdf[["업체명", "개찰일시", "공고명", "기초금액", "예정가격", "투찰금액", "투찰률(%)", "낙찰하한율(%)", "기초대비투찰률(%)", "상태"]]
                .sort_values("개찰일시", ascending=True),
                column_config=money_cfg,
                use_container_width=True, hide_index=True,
            )

    # ── 탭3: 전체 데이터 ──
    with tab3:
        st.subheader(f"전체 데이터 ({len(df)}건)")
        st.dataframe(df, column_config=money_cfg, use_container_width=True, hide_index=True)

        csv = df.to_csv(index=False, encoding="utf-8-sig")
        st.download_button(
            "엑셀(CSV) 다운로드",
            data=csv,
            file_name=f"입찰결과_{start}_{end}.csv",
            mime="text/csv",
        )
