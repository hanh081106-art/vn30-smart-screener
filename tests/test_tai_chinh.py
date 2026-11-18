"""Kiểm thử phần logic tài chính và backtest. Dữ liệu ở đây là dữ liệu MÔ PHỎNG nhỏ,
dựng tay để biết trước đáp án đúng (không dùng để báo cáo kết quả)."""
import numpy as np
import pandas as pd
import pytest

from src import config
from src.analytics import backtest as bt
from src.finance.factors import tao_bang, tinh_nhan_to
from src.finance.scoring import bang_xep_hang, chuan_hoa_z, tinh_diem


def du_lieu_mo_phong(so_ma=12, so_phien=60, seed=0):
    rng = np.random.default_rng(seed)
    lich = [f"2026-01-{i:02d}" if i < 32 else f"2026-02-{i - 31:02d}" for i in range(1, so_phien + 1)]
    dong = []
    for j in range(so_ma):
        gia = 10000 * np.cumprod(1 + rng.normal(0.001 * j, 0.02, so_phien))
        for i, d in enumerate(lich):
            dong.append({"symbol": f"M{j:02d}", "trading_date": d, "close": gia[i],
                         "match_value": 20e9 + j * 1e9, "buy_order_volume": 1000 + 10 * j,
                         "sell_order_volume": 1000, "foreign_buy_value": 1e9 + j * 1e8,
                         "foreign_sell_value": 1e9, "foreign_room_remain": 1e6,
                         "foreign_room_total": 2e6})
    return pd.DataFrame(dong), lich


def test_dong_luong_tinh_dung_cong_thuc():
    stock, lich = du_lieu_mo_phong()
    nt = tinh_nhan_to(tao_bang(stock, lich))
    close = stock[stock.symbol == "M03"].set_index("trading_date")["close"]
    ret = close.pct_change()
    t = lich[40]
    r20 = close[t] / close[lich[20]] - 1
    vol = ret.loc[lich[21]:t].std()
    assert nt["dong_luong"].loc[t, "M03"] == pytest.approx(r20 / (vol * np.sqrt(20)))


def test_khong_nhin_truoc_tuong_lai():
    """Thay đổi dữ liệu SAU phiên t không được làm thay đổi nhân tố/điểm tại phiên t."""
    stock, lich = du_lieu_mo_phong()
    t = lich[40]
    goc = tinh_diem(tinh_nhan_to(tao_bang(stock, lich)), config.BO_TRONG_SO["Cân bằng"])
    sua = stock.copy()
    sau_t = sua["trading_date"] > t
    sua.loc[sau_t, "close"] *= 3          # tương lai thay đổi mạnh
    sua.loc[sau_t, "foreign_buy_value"] = 0
    moi = tinh_diem(tinh_nhan_to(tao_bang(sua, lich)), config.BO_TRONG_SO["Cân bằng"])
    pd.testing.assert_series_equal(goc["diem"].loc[t], moi["diem"].loc[t])


def test_thieu_phien_khong_dien_du_lieu():
    """Mã thiếu phiên: lợi suất phiên ngay sau khoảng trống phải là NaN (không gán nhiều ngày cho 1 ngày)."""
    stock, lich = du_lieu_mo_phong()
    stock = stock[~((stock.symbol == "M01") & stock.trading_date.isin(lich[10:13]))]
    nt = tinh_nhan_to(tao_bang(stock, lich))
    assert nt["_ret"]["M01"].loc[lich[10:14]].isna().all()
    assert pd.notna(nt["_ret"]["M01"].loc[lich[14]])


def test_chuan_hoa_z_va_cat_cuc_tri():
    x = pd.DataFrame([[1.0, 2, 3, 4, 100]])
    mask = pd.DataFrame([[True] * 5])
    z = chuan_hoa_z(x, mask)
    assert z.iloc[0].max() <= config.GIOI_HAN_Z
    x2 = pd.DataFrame([[1.0, 2, 3, 4, 5]])
    z2 = chuan_hoa_z(x2, pd.DataFrame([[True] * 5]))
    assert z2.iloc[0].mean() == pytest.approx(0) and z2.iloc[0].std() == pytest.approx(1)


def test_rui_ro_thap_duoc_diem_cao():
    stock, lich = du_lieu_mo_phong()
    nt = tinh_nhan_to(tao_bang(stock, lich))
    kq = tinh_diem(nt, config.BO_TRONG_SO["Cân bằng"])
    t = lich[-1]
    vol = nt["rui_ro"].loc[t]
    assert kq["z"]["rui_ro"].loc[t, vol.idxmin()] > kq["z"]["rui_ro"].loc[t, vol.idxmax()]


def test_thieu_khoi_ngoai_van_xep_hang_va_ghi_chu():
    stock, lich = du_lieu_mo_phong()
    stock.loc[stock.symbol == "M05", "foreign_buy_value"] = np.nan
    nt = tinh_nhan_to(tao_bang(stock, lich))
    kq = tinh_diem(nt, config.BO_TRONG_SO["Cân bằng"])
    bx = bang_xep_hang(nt, kq, lich[-1])
    assert pd.notna(bx.loc["M05", "diem"])
    assert "Thiếu dữ liệu khối ngoại" in bx.loc["M05", "ghi_chu"]


def test_khong_du_lich_su_thi_khong_xep_hang():
    stock, lich = du_lieu_mo_phong()
    stock = stock[~((stock.symbol == "M07") & (stock.trading_date < lich[50]))]   # "mới niêm yết"
    nt = tinh_nhan_to(tao_bang(stock, lich))
    kq = tinh_diem(nt, config.BO_TRONG_SO["Cân bằng"])
    bx = bang_xep_hang(nt, kq, lich[-1])
    assert pd.isna(bx.loc["M07", "diem"])
    assert "Không đủ lịch sử" in bx.loc["M07", "ghi_chu"]


def test_room_am_hoac_tong_room_0_la_het_room():
    stock, lich = du_lieu_mo_phong()
    stock.loc[stock.symbol == "M02", ["foreign_room_total", "foreign_room_remain"]] = [0, -5e5]
    bang = tao_bang(stock, lich)
    assert (bang["room"]["M02"] == 0).all()
    assert np.isfinite(bang["room"].values).all()


def test_spearman():
    a = pd.Series([1, 2, 3, 4, 5])
    assert bt.spearman(a, a * 10) == pytest.approx(1)
    assert bt.spearman(a, -a) == pytest.approx(-1)


def test_backtest_vao_lenh_phien_sau_va_ky_khong_chong_lan():
    """Giá nhảy đúng ở phiên tín hiệu: nếu backtest mua tại phiên t (nhìn trước) thì sẽ ăn được
    cú nhảy; thiết kế đúng (mua phiên t+1) thì KHÔNG."""
    lich = [f"d{i:03d}" for i in range(40)]
    ma = [f"M{j}" for j in range(12)]
    close = pd.DataFrame(100.0, index=lich, columns=ma)
    diem = pd.DataFrame(np.arange(12, dtype=float)[None, :].repeat(40, 0), index=lich, columns=ma)
    close.loc[lich[11]:, "M11"] = 200.0          # mã điểm cao nhất nhảy giá tại phiên d011
    chi_so = pd.Series(1000.0, index=lich)
    kq = bt.chay_backtest(close, diem, chi_so, lich, H=5, top_n=3, phi_mua=0, phi_ban=0)
    ngay = list(kq["ngay_tin_hieu"])
    assert all(lich.index(b) - lich.index(a) == 5 for a, b in zip(ngay, ngay[1:]))   # không chồng lấn
    for _, r in kq.iterrows():
        assert lich.index(r["ngay_vao"]) == lich.index(r["ngay_tin_hieu"]) + 1         # vào phiên sau
    # Kỳ có tín hiệu tại d010: vào d011 (giá đã 200), ra d016 (200) -> lợi suất 0, không ăn cú nhảy
    k = kq[kq["ngay_tin_hieu"] == "d010"]
    if not k.empty:
        assert k["top"].iloc[0] == pytest.approx(0)


def test_phi_giao_dich_theo_ty_le_thay_doi():
    lich = [f"d{i:03d}" for i in range(30)]
    ma = [f"M{j}" for j in range(12)]
    close = pd.DataFrame(100.0, index=lich, columns=ma)
    diem = pd.DataFrame(np.arange(12, dtype=float)[None, :].repeat(30, 0), index=lich, columns=ma)
    kq = bt.chay_backtest(close, diem, pd.Series(1.0, index=lich), lich, H=5, top_n=3,
                          phi_mua=0.0015, phi_ban=0.0025)
    assert kq["phi"].iloc[0] == pytest.approx(0.0015)    # kỳ đầu: chỉ mua
    assert (kq["phi"].iloc[1:] == 0).all()               # top không đổi -> không phát sinh phí


# ---------- Kiểm định H2 / H3 ----------
from src.analytics import kiem_dinh as kd


def test_ewma_khong_nhin_truoc():
    rng = np.random.default_rng(1)
    ret = pd.DataFrame(rng.normal(0, 0.02, (60, 3)))
    goc = kd.ewma_vol(ret).iloc[40]
    sua = ret.copy()
    sua.iloc[41:] *= 10
    pd.testing.assert_series_equal(goc, kd.ewma_vol(sua).iloc[40])


def test_h3_chi_dung_ic_cua_ky_da_ket_thuc():
    """Trọng số tại ngày t chỉ được dùng các kỳ có ngày ra <= t."""
    lich = [f"d{i:03d}" for i in range(200)]
    ma = [f"M{j}" for j in range(12)]
    z = {k: pd.DataFrame(1.0, index=lich, columns=ma) for k in
         ["dong_luong", "thanh_khoan", "khoi_ngoai", "cung_cau", "rui_ro"]}
    tin_hieu = lich[0:190:5]
    ic_ky = pd.DataFrame({"ngay_tin_hieu": tin_hieu,
                          **{k: 0.1 for k in z}})
    _, ts = kd.diem_thich_ung(z, ic_ky, lich, H=5)
    vi_tri = {d: i for i, d in enumerate(lich)}
    for _, r in ts.iterrows():
        t = vi_tri[r["ngay_tin_hieu"]]
        so_ky_da_xong = sum(1 for s in tin_hieu if vi_tri[s] + 6 <= t)
        assert r["so_ky_qua_khu"] == min(26, so_ky_da_xong)


def test_h4_chay_duoc_va_dung_nhom_20pct():
    """Dữ liệu MÔ PHỎNG 60 mã x 120 phiên chỉ để kiểm tra quy trình H4 chạy đúng (không dùng để báo cáo)."""
    from src.analytics.evidence import bang_chung_h4
    stock, lich = du_lieu_mo_phong(so_ma=60, so_phien=120, seed=3)
    lich = [f"d{i:03d}" for i in range(120)]
    stock["trading_date"] = stock.groupby("symbol").cumcount().map(lambda i: lich[i])
    nt = tinh_nhan_to(tao_bang(stock, lich))
    kq = tinh_diem(nt, config.BO_TRONG_SO["Cân bằng"])
    h4 = bang_chung_h4(nt, kq["diem"], tao_bang(stock, lich)["close"], lich, 60)
    assert h4["du_du_lieu"]
    assert h4["co_nhom"] == 12                         # 20% của 60 mã
    assert -1 <= h4["a"]["ic_tb"] <= 1 and -1 <= h4["b_dau"]["ic_tb"] <= 1


def test_hang_trong_nganh():
    from src.finance.scoring import them_hang_nganh
    bx = pd.DataFrame({"diem": [1.0, 0.5, 2.0, np.nan]}, index=["A", "B", "C", "D"])
    r = them_hang_nganh(bx, pd.Series({"A": "Ngân hàng", "B": "Ngân hàng", "C": "Thép", "D": "Thép"}))
    assert r.loc["A", "hang_nganh"] == 1 and r.loc["B", "hang_nganh"] == 2 and r.loc["C", "hang_nganh"] == 1
    assert r.loc["C", "so_ma_nganh"] == 1 and pd.isna(r.loc["D", "hang_nganh"])


def test_adtv_tinh_ca_phien_khong_giao_dich():
    """Mã khớp 16/20 phiên, mỗi phiên 12 tỷ: ADTV đúng = 16*12/20 = 9,6 tỷ (< ngưỡng 10 tỷ), không phải 12 tỷ."""
    import numpy as np
    import pandas as pd
    from src.finance.factors import tinh_nhan_to
    lich = pd.date_range("2026-01-01", periods=30, freq="B").strftime("%Y-%m-%d")
    close = pd.DataFrame({"AAA": 10000.0}, index=lich)
    value = pd.DataFrame({"AAA": 12e9}, index=lich)
    nghi = lich[[12, 15, 18, 21]]                        # 4 phiên không có dòng dữ liệu trong 20 phiên cuối
    close.loc[nghi] = np.nan
    value.loc[nghi] = np.nan
    rong = pd.DataFrame({"AAA": 0.0}, index=lich)
    nt = tinh_nhan_to({"close": close, "value": value, "buy_vol": rong + 1, "sell_vol": rong + 1, "fnet": rong,
                       "room": rong})
    assert abs(nt["_adtv"]["AAA"].iloc[-1] - 9.6e9) < 1
