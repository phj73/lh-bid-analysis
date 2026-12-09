import requests
import pandas as pd
import time
import xml.etree.ElementTree as ET
import os
from dotenv import load_dotenv

load_dotenv()

# ───────────────────────────────────────────
# 설정 (여기만 수정하세요)
# ───────────────────────────────────────────
API_KEY    = os.environ.get("API_KEY", "")
START_DATE = "20261109"   # 개찰일 시작 (YYYYMMDD)
END_DATE   = "20261209"   # 개찰일 종료 (YYYYMMDD)
KEYWORD    = "환경영향"
OUTPUT_FILE = f"입찰결과_{START_DATE}_{END_DATE}.xlsx"
# ───────────────────────────────────────────

LIST_URL = "https://apis.data.go.kr/B552555/OpenTenderopenList/getOpenTenderopenList"


def get_text(item, tag):
    el = item.find(tag)
    return el.text.strip() if el is not None and el.text else ""


def fetch_all(start_date, end_date, keyword):
    all_rows = []
    page = 1
    rows_per_page = 1000

    while True:
        print(f"  조회 중... {page}페이지 (수집: {len(all_rows)}건)", flush=True)
        params = {
            "serviceKey": API_KEY,
            "pageNo": page,
            "numOfRows": rows_per_page,
            "openDtmStart": start_date,
            "openDtmEnd": end_date,
        }
        try:
            res = requests.get(LIST_URL, params=params, timeout=30)
            res.raise_for_status()
            content = res.content.decode("euc-kr", errors="replace")
            root = ET.fromstring(content)
        except Exception as e:
            print(f"\n  API 오류 (page={page}): {e}")
            break

        items = root.findall(".//item")
        if not items:
            break

        for item in items:
            bid_name = get_text(item, "bidnmKor")
            if keyword not in bid_name:
                continue
            all_rows.append({
                "공고번호":    get_text(item, "bidNum"),
                "공고명":      bid_name,
                "개찰일시":    get_text(item, "openDtm"),
                "예정가격":    get_text(item, "expectPrc"),
                "기초금액":    get_text(item, "fdmtlAmt"),
                "사업자번호":  get_text(item, "taxregno"),
                "업체명":      get_text(item, "tndrVndrNm"),
                "투찰금액":    get_text(item, "decTndrAmt"),
                "투찰률(%)":   get_text(item, "invtgtRate"),
                "투찰시간":    get_text(item, "tndrTm"),
                "낙찰여부":    get_text(item, "vndrSccfBidStatusNm"),
            })

        # 받은 건수가 페이지 크기보다 작으면 마지막 페이지
        if len(items) < rows_per_page:
            break
        page += 1
        time.sleep(0.3)

    print(f"\n  총 {len(all_rows)}건 수집 완료 ('{keyword}' 필터 적용)")
    return all_rows


def main():
    print(f"[1] 개찰결과 수집 ({START_DATE} ~ {END_DATE}, 키워드: {KEYWORD})")
    rows = fetch_all(START_DATE, END_DATE, KEYWORD)

    if not rows:
        print("조건에 맞는 데이터가 없습니다.")
        return

    print(f"[2] 엑셀 저장 중... ({len(rows)}행)")
    df = pd.DataFrame(rows)

    # 숫자 컬럼 변환
    for col in ["예정가격", "기초금액", "투찰금액", "투찰률(%)"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="투찰결과")

        ws = writer.sheets["투찰결과"]
        for col_cells in ws.columns:
            max_len = max(len(str(c.value)) if c.value else 0 for c in col_cells)
            ws.column_dimensions[col_cells[0].column_letter].width = min(max_len + 2, 40)

    print(f"저장 완료: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
