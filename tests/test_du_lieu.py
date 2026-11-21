"""Kiểm thử tự động cho lớp dữ liệu. Chạy: python -m pytest -v

Dữ liệu mẫu lấy từ phản hồi THẬT của SSI (FPT phiên 09/11/2026 và 03/11/2025).
"""
from datetime import date

import pytest

from src.data import storage
from src.data.cleaning import (chuan_hoa_ngay, lam_sach_danh_sach_gia, lam_sach_dong_gia,
                               lam_sach_dong_thi_truong, sang_so)
from src.data.collector import chia_khoang_ngay
from src.ssi_api.client import SSIAPIError, trich_du_lieu

FPT_20261109 = {
    "symbol": "FPT", "tradingDate": "2026/11/09", "priceChange": "200",
    "priceChangePercentage": "0.39", "open": "51300", "high": "51600", "low": "50600",
    "close": "51000", "average": "50958", "totalMatch": "5362500",
    "totalMatchValue": "273264350000", "totalBuy": "11808", "totalTradeBuy": "11184571",
    "totalSell": "6198", "totalTradeSell": "10451287", "totalForeignBuy": "829590",
    "totalForeignBuyValue": "42297921800", "totalForeignSell": "2482720",
    "totalForeignSellValue": "126633578600", "remainForeignRoom": "420038037",
    "totalForeignRoom": "924006547", "totalDeal": "384600", "totalDealValue": "19598646800",
    "openInterest": None, "settlementPrice": None,
}

FPT_20251103 = {  # giá đã điều chỉnh (có số lẻ)
    "symbol": "FPT", "tradingDate": "2025/11/03", "open": "92122.485", "high": "94341.235",
    "low": "91856.235", "close": "93187.485", "average": "93670.285",
    "totalMatch": "20963600", "totalMatchValue": "2212582190000",
    "totalForeignBuyValue": "402479171900", "totalForeignSellValue": "152838247100",
}

HOSE_20261113 = {
    "tradingDate": "2026/11/13", "totalMatch": "453533975", "totalMatchValue": "9772507765900",
    "indexChange": "0.18", "indexChangePercentage": "0.01", "indexValue": "1734.93",
    "totalAdvanceStock": "100", "totalCeilingStock": "8", "totalDeclineStock": "189",
    "totalFloorStock": "3", "totalNoChangeStock": "69",
    "netPurchasesForeignVolume": "24868887", "netPurchasesForeignValue": "320596913600",
}


# ---------- Đổi kiểu dữ liệu ----------
def test_sang_so():
    assert sang_so("51000") == 51000.0
    assert sang_so("93187.485") == pytest.approx(93187.485)
    assert sang_so(None) is None
    assert sang_so("") is None
    assert sang_so("null") is None
    assert sang_so("abc") is None


def test_chuan_hoa_ngay():
    assert chuan_hoa_ngay("2026/11/09") == "2026-11-09"
    assert chuan_hoa_ngay("2026/11/09 00:00:00") == "2026-11-09"
    assert chuan_hoa_ngay("09/11/2026") == "2026-11-09"
    assert chuan_hoa_ngay("sai") is None


# ---------- Làm sạch dòng giá ----------
def test_lam_sach_dong_gia_that():
    d = lam_sach_dong_gia(FPT_20261109)
    assert d["symbol"] == "FPT" and d["trading_date"] == "2026-11-09"
    assert d["close"] == 51000.0
    assert d["buy_order_volume"] == 11184571.0      # khối lượng đặt mua
    assert d["buy_orders"] == 11808.0               # số lệnh đặt mua
    assert d["quality_flag"] is None
    assert d["collected_at"].endswith("+07:00")     # giờ Việt Nam


def test_doi_chieu_gia_tri_khop_lenh():
    """Giá bình quân x khối lượng ≈ giá trị khớp (sai số < 0.1%) với phiên chưa điều chỉnh."""
    d = lam_sach_dong_gia(FPT_20261109)
    assert d["implied_adj_factor"] == pytest.approx(1.0, abs=0.001)


def test_phat_hien_gia_da_dieu_chinh():
    """Phiên cũ có giá điều chỉnh -> hệ số ngầm khác 1 rõ rệt."""
    d = lam_sach_dong_gia(FPT_20251103)
    assert abs(d["implied_adj_factor"] - 1.0) > 0.05


def test_loai_dong_hong():
    assert lam_sach_dong_gia({"symbol": "FPT", "tradingDate": "2026/11/09", "close": "0"}) is None
    assert lam_sach_dong_gia({"symbol": "", "tradingDate": "2026/11/09", "close": "1"}) is None
    assert lam_sach_dong_gia({"symbol": "FPT", "tradingDate": None, "close": "1"}) is None


def test_gan_co_bat_thuong():
    xau = dict(FPT_20261109, high="50000", low="52000")
    assert "high<low" in lam_sach_dong_gia(xau)["quality_flag"]


def test_bo_trung_va_sap_xep():
    """SSI trả dòng lộn xộn và có thể trùng -> phải bỏ trùng, sắp theo ngày."""
    dong_12 = dict(FPT_20261109, tradingDate="2026/11/12")
    dong_09_ban_sua = dict(FPT_20261109, close="51100")
    ket_qua = lam_sach_danh_sach_gia([dong_12, FPT_20261109, dong_09_ban_sua])
    assert [d["trading_date"] for d in ket_qua] == ["2026-11-09", "2026-11-12"]
    assert ket_qua[0]["close"] == 51100.0           # giữ bản xuất hiện sau cùng


def test_lam_sach_thi_truong():
    d = lam_sach_dong_thi_truong(HOSE_20261113, "HOSE")
    assert d["index_value"] == pytest.approx(1734.93)
    assert d["advances"] == 100 and d["declines"] == 189 and d["unchanged"] == 69
    assert d["foreign_net_value"] == pytest.approx(320596913600)


# ---------- Đọc phản hồi API ----------
def test_trich_du_lieu_cac_dang():
    assert trich_du_lieu({"code": 200, "msg": "", "data": [{"a": 1}]}) == [{"a": 1}]
    assert trich_du_lieu({"code": 204, "msg": "No Content"}) == []
    assert trich_du_lieu([{"a": 1}]) == [{"a": 1}]
    with pytest.raises(SSIAPIError):
        trich_du_lieu({"code": 400213, "msg": "Invalid Date/Timestamp Format"})


# ---------- Chia khoảng ngày ----------
def test_chia_khoang_ngay_phu_kin_khong_chong_lan():
    doan = list(chia_khoang_ngay(date(2025, 5, 1), date(2025, 12, 31), 90))
    assert doan[0][0] == date(2025, 5, 1) and doan[-1][1] == date(2025, 12, 31)
    for (a1, b1), (a2, b2) in zip(doan, doan[1:]):
        assert (a2 - b1).days == 1                  # liền nhau, không trùng, không hở
    assert all((b - a).days < 90 for a, b in doan)


# ---------- Lưu trữ chống trùng ----------
def test_luu_trung_khong_nhan_doi():
    conn = storage.ket_noi(":memory:")
    dong = lam_sach_danh_sach_gia([FPT_20261109])
    storage.luu_gia(conn, dong)
    storage.luu_gia(conn, dong)                      # ghi lại lần 2
    assert conn.execute("SELECT COUNT(*) FROM stock_daily").fetchone()[0] == 1
    assert storage.ngay_moi_nhat_gia(conn) == "2026-11-09"


def test_khong_luu_phien_do_dang_truoc_15h(monkeypatch):
    """Giữa phiên (10:00) cập nhật chỉ được lấy đến hết HÔM QUA; sau 15:00 mới lấy hôm nay."""
    from datetime import datetime as _dt
    from src.data import collector

    goi = []

    class KhachGia:
        def securities_summary(self, tu, den, symbol=None, index=None, page_size=100):
            goi.append(den)
            return []

        def get(self, path, params):
            return [{"symbol": f"M{i:02d}"} for i in range(30)] if path.endswith("securitiesByBoard") else []

        def index_summary(self, board, ngay):
            return []

        def securities_by_board(self, board):
            return [{"symbol": f"{'A' if board == 'HOSE' else 'B'}{i:02d}", "stockType": "Stock"} for i in range(60)]

    for gio, ky_vong in [(10, "2026/11/16"), (16, "2026/11/17")]:
        class GioGia(_dt):
            @classmethod
            def now(cls, tz=None):
                return _dt(2026, 11, 17, gio, 0, tzinfo=tz)
        monkeypatch.setattr(collector, "datetime", GioGia)
        goi.clear()
        conn = storage.ket_noi(":memory:")
        storage.luu_gia(conn, lam_sach_danh_sach_gia([FPT_20261109]))
        collector.cap_nhat_tang_dan(KhachGia(), conn)
        assert max(goi) == ky_vong


def test_danh_sach_toan_bo_chi_lay_co_phieu_pho_thong():
    from src.data import collector

    class K:
        def securities_by_board(self, board):
            assert board == "HOSE"                       # phạm vi sản phẩm: chỉ HOSE
            ds = [{"symbol": f"{chr(65 + i // 26)}{chr(65 + i % 26)}X", "stockType": "Stock", "icbName": "Ngành X"} for i in range(120)]
            ds += [{"symbol": "E1VFVN30", "stockType": "ETF"}, {"symbol": "CFPT2401", "stockType": "CW"}]
            return ds
    conn = storage.ket_noi(":memory:")
    ma = collector.lay_danh_sach_toan_bo(K(), conn)
    assert len(ma) == 120 and "E1VFVN30" not in ma and "CFPT2401" not in ma
    assert conn.execute("SELECT DISTINCT board FROM universe WHERE index_code = 'TOAN_BO'").fetchall() == [("HOSE",)]


def test_chi_giu_hose_xoa_du_lieu_hnx_upcom():
    """CSDL của phiên bản cũ còn mã HNX/UPCoM và các rổ chỉ số không dùng -> xóa; mã HOSE giữ nguyên."""
    conn = storage.ket_noi(":memory:")
    hose = [f"H{i:02d}" for i in range(25)]
    storage.luu_danh_sach_ma(conn, "TOAN_BO", hose + ["NNN", "UUU"],
                             {**{m: {"board": "HOSE"} for m in hose}, "NNN": {"board": "HNX"}, "UUU": {"board": "UPCOM"}})
    storage.luu_danh_sach_ma(conn, "VN30", hose[:5], {m: {"board": "HOSE"} for m in hose[:5]})
    storage.luu_danh_sach_ma(conn, "HNX30", ["NNN"], {"NNN": {"board": "HNX"}})
    for m in hose + ["NNN", "UUU"]:
        conn.execute("INSERT INTO stock_daily (symbol, trading_date, close) VALUES (?, '2026-11-16', 10)", [m])
    for b in ("HOSE", "HNX", "UPCOM"):
        conn.execute("INSERT INTO market_daily (board, trading_date) VALUES (?, '2026-11-16')", [b])
    assert storage.chi_giu_hose(conn) > 0
    assert {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM stock_daily")} == set(hose)
    assert {r[0] for r in conn.execute("SELECT DISTINCT board FROM market_daily")} == {"HOSE"}
    assert {r[0] for r in conn.execute("SELECT DISTINCT index_code FROM universe")} == {"TOAN_BO", "VN30"}
    assert storage.chi_giu_hose(conn) == 0                       # chạy lại không còn gì để xóa


def test_khong_xoa_khi_chua_co_danh_sach_hose():
    conn = storage.ket_noi(":memory:")
    conn.execute("INSERT INTO stock_daily (symbol, trading_date, close) VALUES ('FPT', '2026-11-16', 10)")
    assert storage.chi_giu_hose(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM stock_daily").fetchone()[0] == 1


def test_tai_tiep_khong_tai_lai_phan_da_co():
    """Mã đã có dữ liệu chỉ tải lại từ (phiên mới nhất − 7 ngày); mã mới tải từ đầu."""
    from src.data import collector
    goi = {}

    class K:
        def securities_summary(self, tu, den, symbol=None, index=None, page_size=100):
            goi.setdefault(symbol, []).append(tu)
            return []
    conn = storage.ket_noi(":memory:")
    storage.luu_gia(conn, lam_sach_danh_sach_gia([FPT_20261109]))      # FPT đã có đến 2026-11-09
    collector.thu_thap_gia(K(), conn, ["FPT", "NEW"], date(2025, 5, 1), date(2026, 11, 16))
    assert goi["FPT"][0] == "2026/11/02"
    assert goi["NEW"][0] == "2025/05/01" and len(goi["NEW"]) >= 4


def test_phat_hien_gia_lech_goc_dieu_chinh():
    """Bậc tăng KÉO DÀI của hệ số điều chỉnh (dòng cũ thiếu một lần điều chỉnh) -> báo lệch. Nhiễu 1 phiên, chuỗi nhất
    quán (hệ số giảm dần), và mã đã tải lại toàn bộ sau ngày lệch -> không báo."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE stock_daily (symbol TEXT, trading_date TEXT, implied_adj_factor REAL)")
    conn.execute("CREATE TABLE collection_log (id INTEGER PRIMARY KEY, run_at TEXT, task TEXT, rows INTEGER, "
                 "status TEXT, note TEXT)")
    ngay = [f"2026-10-{d:02d}" for d in range(1, 21)]
    dong = []
    for i, d in enumerate(ngay):
        dong.append(("LECH", d, 1.0 if i < 10 else 1.2))          # bậc tăng kéo dài từ phiên thứ 11
        dong.append(("DUNG", d, 1.2 if i < 10 else 1.0))          # sự kiện quyền điều chỉnh đúng
        dong.append(("NHIEU", d, 1.08 if i == 7 else 1.0))        # nhiễu một phiên
        dong.append(("DA_SUA", d, 1.0 if i < 10 else 1.2))        # giống LECH nhưng đã tải lại toàn bộ
    conn.executemany("INSERT INTO stock_daily VALUES (?,?,?)", dong)
    conn.execute("INSERT INTO collection_log (run_at, task, rows, status) VALUES ('2026-11-18 15:20:00', "
                 "'dieu_chinh_DA_SUA', 20, 'OK')")
    assert storage.ma_lech_goc_dieu_chinh(conn) == {"LECH": "2026-10-11"}
