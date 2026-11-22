"""Danh mục của tôi: chuẩn hóa, ghép với bảng xếp hạng, tổng hợp."""
import numpy as np
import pandas as pd

from src.finance.danh_muc import bang_danh_muc, chuan_hoa_danh_muc, tong_hop_danh_muc


def test_chuan_hoa():
    ds = chuan_hoa_danh_muc(["fpt", {"ma": "HPG", "so_luong": "1000"}, {"ma": "FPT", "so_luong": 200},
                             {"ma": "VNM", "so_luong": 0}, {"ma": " ", "so_luong": 5}, {"ma": "MWG", "so_luong": "abc"}])
    assert ds == [{"ma": "FPT", "so_luong": 200}, {"ma": "HPG", "so_luong": 1000}, {"ma": "VNM", "so_luong": None},
                  {"ma": "MWG", "so_luong": None}]


def _bx(ma, gia, diem, rui_ro, b_hat, qua, adtv_ty):
    return pd.DataFrame({"gia": gia, "diem": diem, "hang": pd.Series(diem).rank(ascending=False).values,
                         "rui_ro": rui_ro, "b_hat": b_hat, "qua_ho_so": qua, "adtv20_ty": adtv_ty}, index=ma)


def test_bang_va_tong_hop():
    bx = {"VN30": _bx(["FPT", "HPG"], [100000.0, 25000.0], [80.0, 40.0], ["Thấp", "Cao"], [0.008, 0.03],
                      [True, False], [500.0, 800.0]),
          "NGOAI_VN30": _bx(["AAA"], [10000.0], [np.nan], [None], [np.nan], [True], [2.0])}
    nhom = pd.Series({"FPT": "VN30", "HPG": "VN30", "AAA": "NGOAI_VN30"})
    nganh = pd.Series({"FPT": "Công nghệ", "HPG": "Thép", "AAA": "Thép"})
    ds = [{"ma": "FPT", "so_luong": 1000}, {"ma": "HPG", "so_luong": 4000}, {"ma": "AAA", "so_luong": None}]
    df = bang_danh_muc(ds, bx, nhom, nganh).set_index("ma")
    assert df.loc["FPT", "gia_tri"] == 100e6 and df.loc["HPG", "gia_tri"] == 100e6
    assert abs(df.loc["FPT", "ty_le_adtv"] - 100e6 / 500e9) < 1e-12
    assert abs(df.loc["HPG", "dao_dong_tien"] - 3e6) < 1e-6
    assert pd.isna(df.loc["AAA", "gia_tri"]) and pd.isna(df.loc["AAA", "rui_ro"])     # chỉ theo dõi, chưa xếp hạng
    assert df.loc["FPT", "so_xep"] == 2 and df.loc["HPG", "hang"] == 2
    th = tong_hop_danh_muc(df.reset_index())
    assert th["so_giu"] == 2 and th["so_theo_doi"] == 1 and th["tong_gia_tri"] == 200e6
    assert abs(th["dao_dong_tien"] - (0.8e6 + 3e6)) < 1e-6 and abs(th["dao_dong_pct"] - 3.8e6 / 200e6) < 1e-12
    assert th["so_khong_hop"] == 1 and th["so_chua_ro"] == 1 and list(th["ty_trong_nganh"].round(2)) == [0.5, 0.5]


def test_ma_khong_co_trong_bang():
    df = bang_danh_muc([{"ma": "XYZ", "so_luong": 100}], {}, pd.Series(dtype=object), pd.Series(dtype=object))
    assert len(df) == 1 and pd.isna(df.loc[0, "gia_tri"]) and not df.loc[0, "qua_ho_so"]
    th = tong_hop_danh_muc(df)
    assert th["tong_gia_tri"] == 0 and np.isnan(th["dao_dong_tien"])
