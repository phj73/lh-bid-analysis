import sqlite3
import pandas as pd
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "bid_data.db")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS bids (
                공고번호    TEXT,
                공고명      TEXT,
                개찰일시    TEXT,
                예정가격    REAL,
                기초금액    REAL,
                사업자번호  TEXT,
                업체명      TEXT,
                투찰금액    REAL,
                투찰률      REAL,
                투찰시간    TEXT,
                낙찰여부    TEXT,
                키워드      TEXT,
                PRIMARY KEY (공고번호, 사업자번호, 키워드)
            );

            CREATE TABLE IF NOT EXISTS fetch_log (
                키워드  TEXT,
                날짜    TEXT,
                PRIMARY KEY (키워드, 날짜)
            );
        """)


def fetched_dates(keyword):
    """DB에 이미 수집된 날짜 집합 반환 (YYYYMMDD)"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT 날짜 FROM fetch_log WHERE 키워드 = ?", (keyword,)
        ).fetchall()
    return {r[0] for r in rows}


def save_rows(rows, keyword):
    """rows(list of dict) → DB 저장. 중복은 무시."""
    if not rows:
        return
    with get_conn() as conn:
        conn.executemany(
            """INSERT OR REPLACE INTO bids
               (공고번호, 공고명, 개찰일시, 예정가격, 기초금액,
                사업자번호, 업체명, 투찰금액, 투찰률, 투찰시간, 낙찰여부, 키워드)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                (
                    r.get("공고번호", ""),
                    r.get("공고명", ""),
                    r.get("개찰일시", ""),
                    _to_float(r.get("예정가격")),
                    _to_float(r.get("기초금액")),
                    r.get("사업자번호", ""),
                    r.get("업체명", ""),
                    _to_float(r.get("투찰금액")),
                    _to_float(r.get("투찰률(%)")),
                    r.get("투찰시간", ""),
                    r.get("낙찰여부", ""),
                    keyword,
                )
                for r in rows
            ],
        )


def mark_fetched(keyword, dates):
    """날짜 목록을 fetch_log에 기록"""
    with get_conn() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO fetch_log (키워드, 날짜) VALUES (?, ?)",
            [(keyword, d) for d in dates],
        )


def load_from_db(start_date, end_date, keyword):
    """DB에서 조건에 맞는 데이터 로드"""
    query = """
        SELECT 공고번호, 공고명, 개찰일시, 예정가격, 기초금액,
               사업자번호, 업체명, 투찰금액, 투찰률, 투찰시간, 낙찰여부
        FROM bids
        WHERE 키워드 = ?
          AND replace(substr(개찰일시, 1, 10), '/', '') BETWEEN ? AND ?
        ORDER BY 개찰일시
    """
    with get_conn() as conn:
        df = pd.read_sql_query(query, conn, params=(keyword, start_date, end_date))
    if not df.empty:
        df = df.rename(columns={"투찰률": "투찰률(%)"})
        df["개찰일시"] = pd.to_datetime(df["개찰일시"], format="%Y/%m/%d %H:%M", errors="coerce")
    return df


def _to_float(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None
