"""Kiểm tra lại phiên không có dữ liệu: tải bù khi SSI có, phân loại khi không, mô tả trung thực."""
import pandas as pd

from src.data import storage
from src.data.phien_thieu import (doc_ket_qua, kiem_tra, mo_ta_ma, phan_loai, khoi_luong_nen_ngay,
                                  tim_phien_thieu)

LICH = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10"]


def _dong(ma, ngay, gia=10000.0):
    return {"symbol": ma, "tradingDate": ngay.replace("-", "/"), "open": gia, "high": gia, "low": gia, "close": gia,
            "average": gia, "totalMatch": 1000, "totalMatchValue": gia * 1000}


class ClientGia:
    def __init__(self, tong_hop, nen):
        self.tong_hop, self.nen, self.so_lan_goi = tong_hop, nen, 0

    def securities_summary(self, tu, den, symbol=None, index=None):
        tu, den = tu.replace("/", "-"), den.replace("/", "-")
        return [_dong(symbol, d) for d in self.tong_hop.get(symbol, []) if tu <= d <= den]

    def ohlc(self, ma, tu, den, khung="1m"):
        return [{"tradingDate": d.replace("-", "/"), "volume": v} for d, v in self.nen.get(ma, {}).items()
                if tu <= d <= den]


def _csdl():
    conn = storage.ket_noi(":memory:")
    conn.executemany("INSERT INTO market_daily (board, trading_date) VALUES ('HOSE', ?)", [(d,) for d in LICH])
    from src.data.cleaning import lam_sach_danh_sach_gia
    co = {"AAA": LICH[:2] + LICH[3:], "BBB": [LICH[0], LICH[1], LICH[5], LICH[6]], "CCC": LICH[:4]}
    for ma, ds in co.items():
        storage.luu_gia(conn, lam_sach_danh_sach_gia([_dong(ma, d) for d in ds]))
    return conn


def test_tim_phien_thieu():
    conn = _csdl()
    t = tim_phien_thieu(conn)
    assert t == {"AAA": ["2026-11-04"], "BBB": LICH[2:5], "CCC": LICH[4:]}


def test_tai_bu_va_phan_loai():
    conn = _csdl()
    # SSI nay có AAA 04/11 (lỗi tải trước đó); BBB: nến ngày 05/11 có khối lượng, 04/11 khối lượng 0, 06/11 không có
    client = ClientGia({"AAA": LICH, "BBB": [LICH[0], LICH[1], LICH[5], LICH[6]], "CCC": LICH[:4]},
                       {"BBB": {"2026-11-04": 0, "2026-11-05": 500}})
    dem = kiem_tra(client, conn)
    assert dem["da_tai_bu"] == 1 and dem["khong_khop"] == 1 and dem["nguon_thieu"] == 1 and dem["khong_gd"] == 4
    assert "AAA" not in tim_phien_thieu(conn)                    # đã tải bù
    kq = doc_ket_qua(conn).set_index(["symbol", "ngay"])["loai"]
    assert kq[("BBB", "2026-11-06")] == "khong_gd" and kq[("CCC", "2026-11-10")] == "khong_gd"
    # chạy lại: không kiểm tra lại phiên đã kiểm tra
    assert sum(kiem_tra(client, conn).values()) == 0


def test_khong_xoa_du_lieu_cu_khi_ban_moi_thieu():
    conn = _csdl()
    client = ClientGia({"AAA": ["2026-11-04"]}, {})               # SSI chỉ trả phiên bù, thiếu các phiên đã có
    kiem_tra(client, conn, cac_ma=["AAA"])
    so = conn.execute("SELECT COUNT(*) FROM stock_daily WHERE symbol = 'AAA'").fetchone()[0]
    assert so == len(LICH)


def test_mo_ta():
    assert mo_ta_ma(LICH[4:], LICH) == "không giao dịch từ 2026-11-06 đến nay (3 phiên)"
    assert mo_ta_ma(LICH[0:5], LICH + ["2026-11-11"]) == "ngừng giao dịch liên tục 5 phiên 2026-11-02 → 2026-11-06"
    assert mo_ta_ma([LICH[1], LICH[3]], LICH) == "2 phiên lẻ không có giao dịch"
    assert phan_loai(["a", "b", "c"], {"a": 0, "b": 10}) == {"a": ("khong_khop", 0), "b": ("nguon_thieu", 10),
                                                             "c": ("khong_gd", None)}
    assert khoi_luong_nen_ngay([{"TradingDate": "05/11/2026", "Volume": "1200"}]) == {"2026-11-05": 1200.0}


def test_bao_cao_chat_luong_tach_loai():
    from src.analytics.data_quality import bao_cao_chat_luong
    conn = _csdl()
    kiem_tra(ClientGia({"BBB": [LICH[0], LICH[1], LICH[5], LICH[6]]}, {"BBB": {"2026-11-05": 500}}), conn,
             cac_ma=["BBB"])
    st = pd.read_sql_query("SELECT * FROM stock_daily", conn)
    cl = bao_cao_chat_luong(st, LICH, doc_ket_qua(conn)).set_index("Mã")
    assert cl.loc["BBB", "Trong đó: không giao dịch"] == 2 and cl.loc["BBB", "Trong đó: SSI thiếu số liệu"] == 1
    assert cl.loc["CCC", "Trong đó: chưa kiểm tra"] == 3
