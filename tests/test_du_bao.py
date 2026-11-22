"""Kiểm thử mô hình dự báo biên độ nửa phiên. Dữ liệu MÔ PHỎNG dựng tay để biết trước đáp án."""
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from src.finance import du_bao as db


def nua_phien_mo_phong(so_ma=30, so_ngay=240, seed=1):
    """Biến động không đổi theo thời gian -> khoảng 80% (hiệu chỉnh trên 2/3 đầu) phải trúng khoảng 80% ở 1/3 sau."""
    rng = np.random.default_rng(seed)
    lich = pd.bdate_range("2025-11-24", periods=so_ngay).strftime("%Y-%m-%d")
    dong = []
    for j in range(so_ma):
        p, vol = 20000.0, 0.005 + 0.0005 * j
        for d in lich:
            for buoi, f in (("sang", 1.2), ("chieu", 0.9)):
                duong = p * np.exp(np.cumsum(rng.normal(0, vol * f / 4, 16)))
                dong.append((f"M{j:02d}", d, buoi, p, duong.max(), duong.min(), duong[-1], 1000.0))
                p = duong[-1]
    return pd.DataFrame(dong, columns=["symbol", "ngay", "buoi", "mo", "cao", "thap", "dong", "kl"])


def test_ty_le_trung_khoang_dung_thiet_ke_khi_bien_dong_on_dinh():
    bb, _ = db.them_sigma(db.bang_bien_do(nua_phien_mo_phong()))
    rg = db.chia_hai_phan(bb["ngay"])
    k = db.hieu_chinh_k(bb, rg)
    dg = db.danh_gia(bb, k, rg)
    assert dg["trung"] == pytest.approx(0.80, abs=0.02)
    assert dg["ty_le_qua_kupiec"] >= 0.8
    assert dg["ic_tb"] > 0.3                         # mã biến động mạnh hơn được dự báo biên độ rộng hơn


def test_du_bao_chi_dung_qua_khu():
    """Đổi biên độ của nửa phiên t không được làm đổi σ̂ dự báo cho chính nửa phiên t."""
    np_df = nua_phien_mo_phong(so_ma=1, so_ngay=60)
    bb1, _ = db.them_sigma(db.bang_bien_do(np_df))
    t = bb1.index[-5]
    np2 = np_df.copy()
    o = np2[(np2["ngay"] == bb1.loc[t, "ngay"]) & (np2["buoi"] == bb1.loc[t, "buoi"])].index
    np2.loc[o, "cao"] *= 1.5
    bb2, _ = db.them_sigma(db.bang_bien_do(np2))
    assert bb2.loc[t, "sigma"] == pytest.approx(bb1.loc[t, "sigma"])
    assert bb2.loc[t, "b"] > bb1.loc[t, "b"]


def test_goc_phien_sang_la_dong_cua_hom_truoc_va_bien_do_gom_khoang_nhay():
    np_df = pd.DataFrame([("AAA", "2026-11-19", "sang", 100, 101, 99, 100, 1), ("AAA", "2026-11-19", "chieu", 100, 102, 99, 101, 1),
                          ("AAA", "2026-11-20", "sang", 104, 105, 103, 104, 1)],
                         columns=["symbol", "ngay", "buoi", "mo", "cao", "thap", "dong", "kl"])
    bb = db.bang_bien_do(np_df).set_index(["ngay", "buoi"])
    assert bb.loc[("2026-11-20", "sang"), "goc"] == 101                  # đóng cửa phiên chiều hôm trước
    assert bb.loc[("2026-11-20", "sang"), "b"] == pytest.approx(105 / 101 - 1)
    assert bb.loc[("2026-11-19", "chieu"), "goc"] == 100                 # cuối phiên sáng cùng ngày


def test_nua_phien_chua_dien_ra_khong_bi_coi_la_khong_giao_dich():
    np_df = pd.DataFrame([("AAA", "2026-11-19", "sang", 100, 101, 99, 100, 1), ("AAA", "2026-11-19", "chieu", 100, 102, 99, 101, 1),
                          ("AAA", "2026-11-20", "sang", 101, 103, 100, 102, 1)],
                         columns=["symbol", "ngay", "buoi", "mo", "cao", "thap", "dong", "kl"])
    bb = db.bang_bien_do(np_df)
    assert not ((bb["ngay"] == "2026-11-20") & (bb["buoi"] == "chieu")).any()


def test_tom_tat_nua_phien_va_loai_nen_bat_thuong():
    nen = pd.DataFrame({"symbol": "AAA", "minute": ["2026-11-20T09:15", "2026-11-20T11:30", "2026-11-20T13:00", "2026-11-20T14:45"],
                        "open": [100.0, 101, 102, 103], "high": [101.0, 102, 103, 104], "low": [99.0, 1.0, 101, 102],
                        "close": [100.5, 101.5, 102.5, 103.5], "volume": [10.0, 20, 30, 40]})
    tt = db.tom_tat_nua_phien(nen).set_index("buoi")
    assert tt.loc["sang", "mo"] == 100 and tt.loc["sang", "dong"] == 101.5 and tt.loc["sang", "kl"] == 30
    assert tt.loc["sang", "thap"] == 99                                  # giá thấp = 1 (bất thường) bị loại
    assert tt.loc["chieu", "cao"] == 104 and tt.loc["chieu", "thap"] == 101


def test_kupiec_va_christoffersen():
    rng = np.random.default_rng(0)
    dung = rng.random(500) < 0.2
    assert db.kupiec(dung) > 0.05                     # tỷ lệ trật 20% đúng thiết kế
    assert db.kupiec(rng.random(500) < 0.4) < 0.01    # trật 40% -> bác bỏ
    don = np.array(([1] * 10 + [0] * 40) * 10, dtype=bool)   # trật dồn thành cụm
    assert db.christoffersen(don) < 0.01 and db.christoffersen(dung) > 0.05


def test_muc_tieu_du_bao_theo_gio():
    sau = lambda d: (pd.Timestamp(d) + pd.offsets.BDay(1)).date()
    m = db.muc_tieu(datetime(2026, 11, 23, 10, 0), sau)
    assert (m["ngay"], m["buoi"], m["dang_chay"]) == ("2026-11-23", "chieu", True)
    m = db.muc_tieu(datetime(2026, 11, 23, 12, 0), sau)
    assert (m["buoi"], m["dang_chay"], m["goc_tu"]) == ("chieu", False, "cuoi_sang")
    m = db.muc_tieu(datetime(2026, 11, 23, 14, 0), sau)
    assert (m["ngay"], m["buoi"], m["dang_chay"]) == ("2026-11-24", "sang", True)
    m = db.muc_tieu(datetime(2026, 11, 27, 16, 0), sau)                 # thứ Sáu sau 15:00 -> sáng thứ Hai
    assert (m["ngay"], m["buoi"], m["dang_chay"]) == ("2026-11-30", "sang", False)
    m = db.muc_tieu(datetime(2026, 11, 28, 10, 0), sau)                 # thứ Bảy
    assert m["ngay"] == "2026-11-30"


def test_khoang_gia_chan_tran_san_va_muc_rui_ro():
    f = db.du_bao_nua_phien({("AAA", "chieu"): 0.05, ("BBB", "chieu"): 0.004}, {"chieu": 1.0}, "chieu",
                            pd.Series({"AAA": 10_000.0, "BBB": 10_000.0}), pd.Series({"AAA": 10_300.0}),
                            pd.Series({"AAA": 9_700.0}))
    assert f.loc["AAA", "cao"] == 10_300 and f.loc["AAA", "thap"] == 9_700
    assert f.loc["AAA", "muc"] == "Cao" and f.loc["BBB", "muc"] == "Thấp"
    assert db.muc_rui_ro(0.008, "chi_so") == "Trung bình"


def test_chi_luu_nua_phien_da_ket_thuc():
    import sqlite3
    from datetime import datetime
    from src.finance import du_bao as db
    conn = sqlite3.connect(":memory:")
    tt = pd.DataFrame({"symbol": ["AAA"] * 3, "ngay": ["2026-11-20", "2026-11-23", "2026-11-23"],
                       "buoi": ["chieu", "sang", "chieu"], "mo": 10.0, "cao": 11.0, "thap": 9.0, "dong": 10.0,
                       "kl": 100.0})
    db.luu_nua_phien(conn, tt, datetime(2026, 11, 23, 10, 0))          # giữa phiên sáng: chỉ lưu hôm trước
    assert conn.execute("SELECT COUNT(*) FROM nua_phien").fetchone()[0] == 1
    db.luu_nua_phien(conn, tt, datetime(2026, 11, 23, 11, 31))         # đã chốt phiên sáng
    assert conn.execute("SELECT COUNT(*) FROM nua_phien").fetchone()[0] == 2
    db.luu_nua_phien(conn, tt, datetime(2026, 11, 23, 15, 1))
    assert conn.execute("SELECT COUNT(*) FROM nua_phien").fetchone()[0] == 3


def test_moc_nua_phien():
    from datetime import datetime
    from src.finance.du_bao import moc_nua_phien
    assert moc_nua_phien(datetime(2026, 11, 23, 11, 30)) == "2026-11-23 chua"
    assert moc_nua_phien(datetime(2026, 11, 23, 11, 31)) == "2026-11-23 sang"
    assert moc_nua_phien(datetime(2026, 11, 23, 15, 1)) == "2026-11-23 chieu"
    assert moc_nua_phien(datetime(2026, 11, 21, 12, 0)) == "cuoi_tuan"


def test_rui_ro_tung_ma_va_gioi_han():
    from src.finance.du_bao import qua_gioi_han_rui_ro, rui_ro_tung_ma
    sig = {("AAA", "chieu"): 0.005, ("BBB", "chieu"): 0.02, ("CCC", "chieu"): 0.012, ("AAA", "sang"): 0.5}
    k = {"VN30": {"chieu": 1.5}, "NGOAI_VN30": {"chieu": 1.5}}
    nhom = pd.Series({"AAA": "VN30", "BBB": "NGOAI_VN30", "CCC": "NGOAI_VN30", "DDD": "VN30"})
    r = rui_ro_tung_ma(sig, k, nhom, "chieu")
    assert abs(r.loc["AAA", "b_hat"] - 0.0075) < 1e-12 and r.loc["AAA", "muc"] == "Thấp"
    assert r.loc["BBB", "muc"] == "Cao" and r.loc["CCC", "muc"] == "Trung bình"
    assert pd.isna(r.loc["DDD", "b_hat"]) and pd.isna(r.loc["DDD", "muc"])          # chưa đủ lịch sử
    assert qua_gioi_han_rui_ro(r["muc"], "tat_ca").all()
    assert list(qua_gioi_han_rui_ro(r["muc"], "loai_cao")) == [True, False, True, False]
    assert list(qua_gioi_han_rui_ro(r["muc"], "chi_thap")) == [True, False, False, False]


def test_bang_bien_do_bo_qua_sau_ngay_thieu():
    """Thiếu dữ liệu cả ngày 19/11: phiên sáng 20/11 không được tính b (gốc sẽ là giá của ngày 18/11)."""
    from src.finance.du_bao import bang_bien_do
    dong = []
    for ngay in ["2026-11-17", "2026-11-18", "2026-11-20"]:
        for buoi in ("sang", "chieu"):
            dong.append({"symbol": "AAA", "ngay": ngay, "buoi": buoi, "mo": 10.0, "cao": 10.2, "thap": 9.9, "dong": 10.0,
                         "kl": 100.0})
    df = pd.DataFrame(dong)
    lich = ["2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]
    bb = bang_bien_do(df, lich)
    assert not ((bb["ngay"] == "2026-11-20") & (bb["buoi"] == "sang")).any()
    assert ((bb["ngay"] == "2026-11-20") & (bb["buoi"] == "chieu")).any()
    assert len(bang_bien_do(df)) == len(bb) + 1                    # không có lịch: giữ hành vi cũ
