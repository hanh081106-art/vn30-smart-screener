"""Lưu trữ dữ liệu vào SQLite (một file duy nhất data/screener.db, không cần cài máy chủ).

Chống trùng: mỗi bảng có khóa chính (mã, ngày) / (sàn, ngày). Ghi lại cùng một ngày
sẽ THAY THẾ dòng cũ bằng dòng mới (phòng trường hợp SSI sửa dữ liệu muộn).
"""
import sqlite3
from pathlib import Path

import pandas as pd

from src import config
from src.data.cleaning import COT_GIA, COT_THI_TRUONG, gio_viet_nam_hien_tai

_COT_GIA_SQL = ",\n    ".join(f"{c} REAL" for c in COT_GIA.values())
_COT_TT_SQL = ",\n    ".join(f"{c} REAL" for c in COT_THI_TRUONG.values())

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS stock_daily (
    symbol TEXT NOT NULL,
    trading_date TEXT NOT NULL,          -- YYYY-MM-DD, ngày giao dịch tại Việt Nam
    {_COT_GIA_SQL},
    quality_flag TEXT,
    implied_adj_factor REAL,
    collected_at TEXT,                   -- thời điểm thu thập, giờ VN (+07:00)
    PRIMARY KEY (symbol, trading_date)
);
CREATE TABLE IF NOT EXISTS index_daily (     -- lịch sử chính chỉ số (VN30) làm benchmark
    symbol TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    {_COT_GIA_SQL},
    quality_flag TEXT,
    implied_adj_factor REAL,
    collected_at TEXT,
    PRIMARY KEY (symbol, trading_date)
);
CREATE TABLE IF NOT EXISTS market_daily (
    board TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    {_COT_TT_SQL},
    collected_at TEXT,
    PRIMARY KEY (board, trading_date)
);
CREATE TABLE IF NOT EXISTS universe (
    index_code TEXT NOT NULL,            -- 'VN30' hoặc 'TOAN_BO' (toàn bộ cổ phiếu HOSE)
    symbol TEXT NOT NULL,
    company_name TEXT,
    icb_name TEXT,
    board TEXT,                          -- sàn niêm yết
    updated_at TEXT,
    PRIMARY KEY (index_code, symbol)
);
CREATE TABLE IF NOT EXISTS master_daily (     -- giá tham chiếu / trần / sàn chính thức từ SSI masterdata
    symbol TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    ref_price REAL, ceiling REAL, floor REAL,
    collected_at TEXT,
    PRIMARY KEY (symbol, trading_date)
);
CREATE TABLE IF NOT EXISTS collection_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TEXT,
    task TEXT,
    rows INTEGER,
    status TEXT,
    note TEXT
);
"""


def ket_noi(duong_dan=None) -> sqlite3.Connection:
    duong_dan = Path(duong_dan or config.DB_PATH)
    if str(duong_dan) != ":memory:":
        duong_dan.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(duong_dan), check_same_thread=False, timeout=30)
    conn.executescript(SCHEMA)
    _nang_cap(conn)
    return conn


def _nang_cap(conn) -> None:
    """Nâng cấp CSDL tạo bởi phiên bản cũ (thêm cột mới, không mất dữ liệu)."""
    cot = {r[1] for r in conn.execute("PRAGMA table_info(universe)")}
    if "board" not in cot:
        conn.execute("ALTER TABLE universe ADD COLUMN board TEXT")
        conn.execute("UPDATE universe SET board = 'HOSE' WHERE index_code = 'VN30'")
        conn.commit()


def _ghi_nhieu(conn, bang: str, cac_dong: list) -> int:
    if not cac_dong:
        return 0
    cot = list(cac_dong[0].keys())
    sql = (f"INSERT OR REPLACE INTO {bang} ({', '.join(cot)}) "
           f"VALUES ({', '.join('?' for _ in cot)})")
    conn.executemany(sql, [tuple(d.get(c) for c in cot) for d in cac_dong])
    conn.commit()
    return len(cac_dong)


def luu_gia(conn, cac_dong: list) -> int:
    return _ghi_nhieu(conn, "stock_daily", cac_dong)


def luu_chi_so(conn, cac_dong: list) -> int:
    return _ghi_nhieu(conn, "index_daily", cac_dong)


def luu_master(conn, cac_dong: list) -> int:
    return _ghi_nhieu(conn, "master_daily", cac_dong)


def luu_thi_truong(conn, cac_dong: list) -> int:
    return _ghi_nhieu(conn, "market_daily", cac_dong)


def luu_danh_sach_ma(conn, index_code: str, cac_ma: list, thong_tin: dict = None) -> int:
    """Lưu danh sách mã của rổ chỉ số (thay thế danh sách cũ của rổ đó)."""
    thong_tin = thong_tin or {}
    bay_gio = gio_viet_nam_hien_tai()
    conn.execute("DELETE FROM universe WHERE index_code = ?", (index_code,))
    dong = [{"index_code": index_code, "symbol": m,
             "company_name": thong_tin.get(m, {}).get("symbolNameVi"),
             "icb_name": thong_tin.get(m, {}).get("icbName"),
             "board": thong_tin.get(m, {}).get("board"),
             "updated_at": bay_gio} for m in cac_ma]
    return _ghi_nhieu(conn, "universe", dong)


def ma_hose(conn) -> set:
    """Tập mã cổ phiếu HOSE trong danh sách đã lưu (toàn sàn + rổ VN30)."""
    return {r[0] for r in conn.execute(
        "SELECT symbol FROM universe WHERE index_code IN (?, ?) AND COALESCE(board, 'HOSE') = 'HOSE'",
        (config.MA_TOAN_BO, config.CHI_SO_MAC_DINH))}


def chi_giu_hose(conn) -> int:
    """Phạm vi sản phẩm chỉ còn HOSE: xóa dữ liệu HNX/UPCoM và các rổ chỉ số không dùng còn lại từ phiên bản trước
    (giảm dung lượng, đọc và tính nhanh hơn). Không làm gì nếu chưa có danh sách mã HOSE (tránh xóa nhầm). Trả về số
    dòng đã xóa; gọi lại nhiều lần không sao (lần sau không còn gì để xóa)."""
    giu = ma_hose(conn)
    if len(giu) < 20:
        return 0
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS _giu (symbol TEXT PRIMARY KEY)")
    conn.execute("DELETE FROM _giu")
    conn.executemany("INSERT OR IGNORE INTO _giu VALUES (?)", [(m,) for m in giu])
    xoa = 0
    for sql in ("DELETE FROM universe WHERE index_code NOT IN (?, ?) OR COALESCE(board, 'HOSE') <> 'HOSE'",
                "DELETE FROM stock_daily WHERE symbol NOT IN (SELECT symbol FROM _giu)",
                "DELETE FROM master_daily WHERE symbol NOT IN (SELECT symbol FROM _giu)",
                "DELETE FROM market_daily WHERE board <> ?"):
        thamso = (config.MA_TOAN_BO, config.CHI_SO_MAC_DINH) if "universe" in sql else \
            (config.SAN_MAC_DINH,) if "market_daily" in sql else ()
        xoa += conn.execute(sql, thamso).rowcount
    conn.commit()
    if xoa:
        conn.execute("VACUUM")                       # trả lại dung lượng ổ đĩa
    return xoa


def ghi_nhat_ky(conn, task: str, rows: int, status: str, note: str = "") -> None:
    conn.execute("INSERT INTO collection_log (run_at, task, rows, status, note) VALUES (?,?,?,?,?)",
                 (gio_viet_nam_hien_tai(), task, rows, status, note[:500]))
    conn.commit()


def doc_danh_sach_ma(conn, index_code: str = config.CHI_SO_MAC_DINH) -> list:
    return [r[0] for r in conn.execute(
        "SELECT symbol FROM universe WHERE index_code = ? ORDER BY symbol", (index_code,))]


def ngay_moi_nhat_tung_ma(conn) -> dict:
    return dict(conn.execute("SELECT symbol, MAX(trading_date) FROM stock_daily GROUP BY symbol").fetchall())


def ngay_moi_nhat_gia(conn):
    r = conn.execute("SELECT MAX(trading_date) FROM stock_daily").fetchone()
    return r[0] if r else None


def cac_ngay_da_co_thi_truong(conn, board: str) -> set:
    return {r[0] for r in conn.execute(
        "SELECT trading_date FROM market_daily WHERE board = ?", (board,))}


def doc_bang(conn, bang: str) -> pd.DataFrame:
    """Đọc cả bảng ra DataFrame (dùng cho phân tích và giao diện)."""
    return pd.read_sql_query(f"SELECT * FROM {bang}", conn)


def bao_cao_do_phu(conn) -> pd.DataFrame:
    """Mỗi mã có bao nhiêu phiên, từ ngày nào đến ngày nào, bao nhiêu dòng bị gắn cờ."""
    return pd.read_sql_query("""
        SELECT symbol,
               COUNT(*) AS so_phien,
               MIN(trading_date) AS tu_ngay,
               MAX(trading_date) AS den_ngay,
               SUM(CASE WHEN quality_flag IS NOT NULL THEN 1 ELSE 0 END) AS so_dong_gan_co
        FROM stock_daily GROUP BY symbol ORDER BY symbol
    """, conn)


def ma_lech_goc_dieu_chinh(conn, cac_ma: list = None, nguong: float = 0.01) -> dict:
    """Phát hiện mã có lịch sử giá LỆCH GỐC ĐIỀU CHỈNH.

    SSI trả giá lịch sử đã điều chỉnh theo các sự kiện quyền (cổ tức, chia tách) tính đến lúc tải. Cập nhật hằng ngày
    chỉ lấy lại vài ngày gần nhất, nên khi một sự kiện quyền xảy ra SAU lần tải đầu, các dòng cũ vẫn theo gốc cũ còn
    dòng mới theo gốc mới -> xuất hiện một "lợi suất" giả đúng bằng tỷ lệ điều chỉnh, làm sai động lượng, độ biến
    động, rủi ro và backtest.

    Cách phát hiện (không cần gọi API): hệ số điều chỉnh ngầm f = giá trị khớp thực / (giá bình quân đã điều chỉnh x
    khối lượng). Với chuỗi điều chỉnh NHẤT QUÁN, f của phiên cũ >= f của phiên mới hơn. Lệch gốc là một BẬC TĂNG KÉO DÀI
    của f: trung vị f của 5 phiên từ t trở đi lớn hơn trung vị 5 phiên trước t quá `nguong`. Dùng trung vị để không báo
    nhầm khi f nhiễu một vài phiên (giá bình quân làm tròn ở mã giá thấp, phiên có số liệu bất thường).

    Mã đã được TẢI LẠI TOÀN BỘ sau ngày phát hiện thì bỏ qua: chuỗi đó do SSI trả trong MỘT lần tải nên nhất quán theo
    định nghĩa; nếu f vẫn tăng thì đó là đặc điểm số liệu của SSI (vd gộp cổ phiếu), không phải lệch gốc do cập nhật.
    Trả về {mã: ngày phát hiện lệch}."""
    q = "SELECT symbol, trading_date, implied_adj_factor AS f FROM stock_daily WHERE implied_adj_factor > 0"
    df = pd.read_sql_query(q, conn)
    if cac_ma is not None:
        df = df[df["symbol"].isin(cac_ma)]
    if df.empty:
        return {}
    df = df.sort_values(["symbol", "trading_date"]).reset_index(drop=True)
    g = df.groupby("symbol")["f"]
    df["truoc"] = g.transform(lambda x: x.rolling(5, min_periods=3).median().shift(1))
    df["sau"] = g.transform(lambda x: x[::-1].rolling(5, min_periods=3).median()[::-1])
    buoc = (df["f"] > df["truoc"] * (1 + nguong)) & (df["sau"] > df["truoc"] * (1 + nguong))
    lech = df[buoc].groupby("symbol")["trading_date"].first().to_dict()
    if not lech:
        return {}
    da_tai_lai = {}
    for task, run_at in conn.execute("SELECT task, MAX(run_at) FROM collection_log "
                                     "WHERE task LIKE 'dieu_chinh_%' AND status = 'OK' GROUP BY task"):
        da_tai_lai[task[len("dieu_chinh_"):]] = (run_at or "")[:10]
    return {m: d for m, d in lech.items() if not (m in da_tai_lai and da_tai_lai[m] >= d)}
