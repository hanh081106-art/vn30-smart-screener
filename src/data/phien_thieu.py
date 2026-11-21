"""Kiểm tra lại các phiên một mã KHÔNG có dữ liệu ngày, dù sàn HOSE có họp (lịch sàn = các ngày có tổng hợp sàn).

Với mỗi mã còn phiên thiếu chưa kiểm tra:
  1. Hỏi lại SSI securitiesSummary cả lịch sử của mã. Nếu SSI nay trả thêm phiên nào đang thiếu thì đó là lỗi tải:
     thay toàn bộ lịch sử của mã bằng bản vừa tải (cả chuỗi giá cùng một gốc điều chỉnh) -> phiên đó "đã tải bù".
  2. Phiên vẫn thiếu: đối chiếu nến ngày của SSI (/data/ohlc, timeFrame 1d), một nguồn độc lập trong cùng API.
     - nến ngày có khối lượng > 0  -> "nguon_thieu": có giao dịch nhưng SSI không có số liệu tổng hợp ngày (không tự
       điền vì thiếu giá trị giao dịch, cung cầu, khối ngoại của phiên đó);
     - nến ngày có khối lượng 0    -> "khong_khop": có giá tham chiếu nhưng không có lệnh nào khớp;
     - không có nến ngày           -> "khong_gd": mã không giao dịch phiên đó (tạm ngừng, đình chỉ, chuyển sàn,
       hoặc không có lệnh khớp). Nguyên nhân cụ thể SSI không cung cấp nên web chỉ mô tả, không đoán.
Kết quả lưu ở bảng phien_thieu; mỗi phiên chỉ kiểm tra một lần. Phiên sau đó có dữ liệu thì tự hết bị tính là thiếu.
"""
import logging
import re
from datetime import date, timedelta

import pandas as pd

from src import config
from src.data import storage
from src.data.cleaning import gio_viet_nam_hien_tai, lam_sach_danh_sach_gia, sang_so

log = logging.getLogger("phien_thieu")

SCHEMA = """
CREATE TABLE IF NOT EXISTS phien_thieu (
    symbol TEXT NOT NULL, ngay TEXT NOT NULL,
    loai TEXT NOT NULL,              -- da_tai_bu | nguon_thieu | khong_khop | khong_gd
    kl_nen_ngay REAL,                -- khối lượng theo nến ngày (nếu có)
    kiem_luc TEXT,
    PRIMARY KEY (symbol, ngay));
"""
TEN_LOAI = {"da_tai_bu": "Đã tải bù", "nguon_thieu": "SSI thiếu số liệu ngày (nến ngày có giao dịch)",
            "khong_khop": "Không có lệnh khớp", "khong_gd": "Không giao dịch"}
SO_PHIEN_LIEN_TIEP = 5               # >= 5 phiên liền nhau không giao dịch: mô tả là "ngừng giao dịch liên tục"


def tao_bang(conn):
    conn.executescript(SCHEMA)


def lich_san(conn) -> list:
    return [r[0] for r in conn.execute("SELECT DISTINCT trading_date FROM market_daily WHERE board = 'HOSE' "
                                       "ORDER BY 1")]


def tim_phien_thieu(conn, cac_ma: list = None, lich: list = None) -> dict:
    """{mã: [ngày thiếu]}: các phiên của lịch sàn từ phiên đầu tiên của mã mà mã không có dữ liệu ngày."""
    lich = lich or lich_san(conn)
    st = pd.read_sql_query("SELECT symbol, trading_date FROM stock_daily", conn)
    if cac_ma is not None:
        st = st[st["symbol"].isin(cac_ma)]
    kq = {}
    for ma, g in st.groupby("symbol"):
        co, dau = set(g["trading_date"]), g["trading_date"].min()
        thieu = [d for d in lich if d >= dau and d not in co]
        if thieu:
            kq[ma] = thieu
    return kq


def doc_ket_qua(conn) -> pd.DataFrame:
    tao_bang(conn)
    return pd.read_sql_query("SELECT * FROM phien_thieu", conn)


def _ngay_nen(d: dict):
    for k in ("tradingDate", "TradingDate", "date", "Date", "time", "Time", "tradingTime", "TradingTime"):
        v = d.get(k)
        if v in (None, ""):
            continue
        s = str(v).strip()
        if re.fullmatch(r"\d{10,13}", s):
            t = int(s) / (1000 if len(s) == 13 else 1)
            return pd.Timestamp(t, unit="s", tz="UTC").tz_convert("Asia/Ho_Chi_Minh").strftime("%Y-%m-%d")
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", s) or re.search(r"(\d{2})[-/](\d{2})[-/](\d{4})", s)
        if m:
            a, b, c = m.groups()
            return f"{a}-{b}-{c}" if len(a) == 4 else f"{c}-{b}-{a}"
    return None


def khoi_luong_nen_ngay(cac_nen: list) -> dict:
    """{ngày: khối lượng} từ nến ngày thô của SSI."""
    kq = {}
    for d in cac_nen:
        ngay = _ngay_nen(d)
        if not ngay:
            continue
        kl = None
        for k in ("volume", "Volume", "vol", "Vol", "totalVolume", "TotalVolume"):
            if d.get(k) not in (None, ""):
                kl = sang_so(d.get(k))
                break
        kq[ngay] = kl
    return kq


def phan_loai(thieu: list, kl_nen: dict) -> dict:
    """{ngày thiếu: (loại, khối lượng nến ngày)}."""
    kq = {}
    for d in thieu:
        if d in kl_nen:
            kl = kl_nen[d]
            kq[d] = ("nguon_thieu", kl) if kl and kl > 0 else ("khong_khop", kl or 0.0)
        else:
            kq[d] = ("khong_gd", None)
    return kq


def _tai_lich_su(client, ma: str, tu: date, den: date) -> list:
    from src.data.collector import chia_khoang_ngay, ngay_api
    dong = []
    for a, b in chia_khoang_ngay(tu, den):
        dong += client.securities_summary(ngay_api(a), ngay_api(b), symbol=ma)
    return lam_sach_danh_sach_gia(dong)


def kiem_tra(client, conn, cac_ma: list = None, chi_tu_ngay: str = None, tien_do=None) -> dict:
    """Kiểm tra các phiên thiếu CHƯA kiểm tra (tùy chọn: chỉ phiên từ chi_tu_ngay). Trả về số phiên theo loại."""
    from src.ssi_api.client import SSIAPIError, SSIBlockedError
    tao_bang(conn)
    lich = lich_san(conn)
    if not lich:
        return {}
    da_kiem = {(r[0], r[1]) for r in conn.execute("SELECT symbol, ngay FROM phien_thieu")}
    can = {}
    for ma, ds in tim_phien_thieu(conn, cac_ma, lich).items():
        ds = [d for d in ds if (ma, d) not in da_kiem and (chi_tu_ngay is None or d >= chi_tu_ngay)]
        if ds:
            can[ma] = ds
    dem = {k: 0 for k in TEN_LOAI}
    tu_ls = date.fromisoformat(config.NGAY_BAT_DAU_LICH_SU.replace("/", "-"))
    den = date.fromisoformat(lich[-1])
    for i, (ma, thieu) in enumerate(sorted(can.items()), 1):
        if tien_do:
            tien_do(i, len(can), ma, len(thieu))
        bay_gio = gio_viet_nam_hien_tai()
        try:
            # 1) hỏi lại số liệu tổng hợp ngày
            moi = _tai_lich_su(client, ma, tu_ls, den)
            co_moi = {d["trading_date"] for d in moi}
            tai_bu = [d for d in thieu if d in co_moi]
            if tai_bu:
                cu = {r[0] for r in conn.execute("SELECT trading_date FROM stock_daily WHERE symbol = ?", [ma])}
                if cu <= co_moi:          # bản mới đủ mọi phiên đã có: thay cả chuỗi (cùng một gốc điều chỉnh)
                    conn.execute("DELETE FROM stock_daily WHERE symbol = ?", [ma])
                    storage.luu_gia(conn, moi)
                else:                     # bản mới thiếu phiên cũ: không xóa gì, chỉ thêm các phiên bù
                    storage.luu_gia(conn, [d for d in moi if d["trading_date"] in set(tai_bu)])
                storage.ghi_nhat_ky(conn, f"tai_bu_{ma}", len(tai_bu), "OK",
                                    f"tải lại toàn bộ lịch sử, bù {len(tai_bu)} phiên thiếu")
            con = [d for d in thieu if d not in co_moi]
            # 2) đối chiếu nến ngày
            kl_nen = {}
            if con:
                kl_nen = khoi_luong_nen_ngay(client.ohlc(ma, con[0], con[-1], "1d"))
            pl = phan_loai(con, kl_nen)
            pl.update({d: ("da_tai_bu", None) for d in tai_bu})
            conn.executemany("INSERT OR REPLACE INTO phien_thieu VALUES (?, ?, ?, ?, ?)",
                             [(ma, d, loai, kl, bay_gio) for d, (loai, kl) in pl.items()])
            conn.commit()
            for loai, _ in pl.values():
                dem[loai] += 1
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            log.error("%s: không kiểm tra được (%s) - để lần sau", ma, e)
    return dem


# ---------------- Mô tả cho trang Tình trạng dữ liệu ----------------
def _cac_doan(ngay_thieu: list, lich: list) -> list:
    """Gom các ngày thiếu thành các đoạn liên tiếp theo lịch sàn: [(từ, đến, số phiên)]."""
    vi_tri = {d: i for i, d in enumerate(lich)}
    doan = []
    for d in sorted(ngay_thieu, key=lambda x: vi_tri.get(x, -1)):
        i = vi_tri.get(d)
        if i is None:
            continue
        if doan and doan[-1][3] == i - 1:
            doan[-1] = (doan[-1][0], d, doan[-1][2] + 1, i)
        else:
            doan.append((d, d, 1, i))
    return [(a, b, n) for a, b, n, _ in doan]


def mo_ta_ma(ngay_khong_gd: list, lich: list) -> str:
    """Mô tả trung thực các phiên không giao dịch của một mã (không đoán nguyên nhân)."""
    if not ngay_khong_gd:
        return ""
    phan, le = [], 0
    for a, b, n in _cac_doan(ngay_khong_gd, lich):
        if b == lich[-1] and n >= 1:
            phan.append(f"không giao dịch từ {a} đến nay ({n} phiên)")
        elif n >= SO_PHIEN_LIEN_TIEP:
            phan.append(f"ngừng giao dịch liên tục {n} phiên {a} → {b}")
        else:
            le += n
    if le:
        phan.append(f"{le} phiên lẻ không có giao dịch")
    return "; ".join(phan)
