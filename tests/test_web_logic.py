"""Kiểm thử phần tính toán phía sau web: trong phiên, kiểm định H1, đăng nhập, dự báo rủi ro.
Dữ liệu ở đây là MÔ PHỎNG, dựng tay để biết trước đáp án."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from src.app import auth
from src.finance import realtime as rt


def quotes_mo_phong(du_bao_duoc: bool, so_ma=20, ngay=date(2026, 11, 17), seed=0):
    """Mỗi giây một bản ghi sổ lệnh cho mỗi mã. Nếu du_bao_duoc=True: OBI tại phút m quyết định
    hướng giá giữa 5 phút sau."""
    rng = np.random.default_rng(seed)
    dong = []
    for j in range(so_ma):
        gia = 20000.0
        for khoi_dau, khoi_cuoi in [(datetime.combine(ngay, rt.time(9, 15)), datetime.combine(ngay, rt.time(11, 30))),
                                    (datetime.combine(ngay, rt.time(13, 0)), datetime.combine(ngay, rt.time(14, 30)))]:
            t = khoi_dau
            obi = rng.uniform(-1, 1)
            while t <= khoi_cuoi:
                if t.second == 0 and t.minute % 5 == 0:
                    obi = rng.uniform(-1, 1)          # OBI mới mỗi 5 phút
                if du_bao_duoc:
                    gia *= 1 + 0.00002 * obi           # giá trôi theo hướng OBI
                else:
                    gia *= 1 + rng.normal(0, 0.00002)
                bv = 1000 * (1 + obi)
                av = 1000 * (1 - obi)
                dong.append({"symbol": f"M{j:02d}", "trading_time": t.strftime("%Y-%m-%dT%H:%M:%S.000+07:00"),
                             "bid1": round(gia - 25, 2), "bid2": gia - 75, "bid3": gia - 125,
                             "ask1": round(gia + 25, 2), "ask2": gia + 75, "ask3": gia + 125,
                             "bidv1": bv, "bidv2": bv, "bidv3": bv, "askv1": av, "askv2": av, "askv3": av})
                t += timedelta(seconds=10)
    q = pd.DataFrame(dong)
    q["ts"] = pd.to_datetime(q["trading_time"].str[:23])
    return rt.them_chi_so_so_lenh(q)


def test_obi_cong_thuc():
    q = pd.DataFrame([{"bid1": 100, "ask1": 101, "bidv1": 300, "bidv2": 0, "bidv3": 0,
                       "askv1": 100, "askv2": 0, "askv3": 0}])
    r = rt.them_chi_so_so_lenh(q).iloc[0]
    assert r["obi"] == pytest.approx(0.5)
    assert r["mid"] == pytest.approx(100.5)
    assert r["spread_bps"] == pytest.approx(1 / 100.5 * 1e4)


def test_moc_lay_mau_dung_ke_hoach():
    moc = rt.moc_lay_mau(date(2026, 11, 17))
    assert moc[0].strftime("%H:%M") == "09:20" and moc[-1].strftime("%H:%M") == "14:25"
    assert all(not (m.time() > rt.time(11, 25) and m.time() < rt.time(13, 5)) for m in moc)
    assert len(moc) == 26 + 17


def test_ty_le_thoi_gian():
    d = date(2026, 11, 17)
    assert rt.ty_le_thoi_gian_da_qua(datetime.combine(d, rt.time(8, 30))) == 0
    assert rt.ty_le_thoi_gian_da_qua(datetime.combine(d, rt.time(12, 0))) == pytest.approx(150 / 255)
    assert rt.ty_le_thoi_gian_da_qua(datetime.combine(d, rt.time(15, 0))) == 1


def test_anh_chup_khong_dung_du_lieu_cu_hon_60s():
    q = quotes_mo_phong(False, so_ma=1)
    q = q[q["ts"] < pd.Timestamp("2026-11-17 10:00:00")]        # ngừng nhận dữ liệu lúc 10:00
    chup = rt.anh_chup(q, [datetime(2026, 11, 17, 10, 0, 30), datetime(2026, 11, 17, 10, 5)])
    assert chup["mid"].notna().tolist() == [True, False]


def test_h1_phat_hien_khi_co_quan_he_va_khong_khi_khong_co():
    co = rt.kiem_dinh_h1(quotes_mo_phong(True))
    assert co["ic_tb"] > 0.5 and co["t_stat"] > 2 and co["dat"]
    khong = rt.kiem_dinh_h1(quotes_mo_phong(False))
    assert abs(khong["ic_tb"]) < 0.15 and not khong["dat"]


def test_dang_ky_dang_nhap_va_bam_mat_khau():
    conn = auth.ket_noi_users(":memory:")
    ok, _ = auth.dang_ky(conn, "thay_giao", "matkhau123")
    assert ok
    assert auth.dang_nhap(conn, "thay_giao", "matkhau123")
    assert not auth.dang_nhap(conn, "thay_giao", "sai")
    assert not auth.dang_nhap(conn, "khong_ton_tai", "x")
    luu = conn.execute("SELECT password_hash FROM users").fetchone()[0]
    assert "matkhau123" not in luu and len(luu) == 64
    assert not auth.dang_ky(conn, "THAY_GIAO", "abcdef")[0]      # trùng tên (không phân biệt hoa thường)
    assert not auth.dang_ky(conn, "a b", "abcdef")[0]            # tên không hợp lệ
    assert not auth.dang_ky(conn, "hoc_vien", "123")[0]          # mật khẩu quá ngắn


def test_hai_tai_khoan_cung_mat_khau_khac_hash():
    conn = auth.ket_noi_users(":memory:")
    auth.dang_ky(conn, "user_a", "giongnhau")
    auth.dang_ky(conn, "user_b", "giongnhau")
    h = [r[0] for r in conn.execute("SELECT password_hash FROM users")]
    assert h[0] != h[1]                                           # nhờ salt ngẫu nhiên


def test_luu_cai_dat():
    conn = auth.ket_noi_users(":memory:")
    auth.dang_ky(conn, "user_a", "abcdef")
    auth.luu_cai_dat(conn, "user_a", {"theo_doi": ["FPT", "HPG"], "bo_trong_so": "Phòng thủ"})
    assert auth.doc_cai_dat(conn, "user_a")["theo_doi"] == ["FPT", "HPG"]


def test_phan_vi_va_chuoi_lien_tiep():
    from src.analytics.market_state import chuoi_lien_tiep, phan_vi
    s = pd.Series([1, 2, 3, 4, 5])
    assert phan_vi(s, 4) == 80
    assert chuoi_lien_tiep(pd.Series([-1, 2, 3, -4, -5, -6])) == (3, -1)
    assert chuoi_lien_tiep(pd.Series([5, 1, 2])) == (3, 1)


def test_buoc_gia_va_tran_san_hose():
    assert rt.buoc_gia(9_990) == 10 and rt.buoc_gia(25_000) == 50 and rt.buoc_gia(51_000) == 100
    tran, san = rt.gia_tran_san(51_000)          # 54.570 -> 54.500 ; 47.430 -> 47.450
    assert (tran, san) == (54_500, 47_450)
    tran, san = rt.gia_tran_san(20_950)          # 22.416,5 -> 22.400 ; 19.483,5 -> 19.500
    assert (tran, san) == (22_400, 19_500)


def test_thi_truong_trong_phien_khong_noi_suy_va_dem_dung():
    nen = pd.DataFrame({"ts": pd.to_datetime(["2026-11-17 09:15", "2026-11-17 09:15", "2026-11-17 09:17"]),
                        "symbol": ["AAA", "BBB", "AAA"], "close": [110.0, 95.0, 120.0], "volume": [100, 200, 100]})
    gia, kl = rt.gia_theo_phut(nen)
    assert gia.loc[pd.Timestamp("2026-11-17 09:17"), "BBB"] == 95.0      # giữ giá khớp gần nhất
    assert pd.Timestamp("2026-11-17 09:16") not in gia.index              # không tạo phút không có giao dịch
    v = rt.thi_truong_trong_phien(gia, pd.Series({"AAA": 100.0, "BBB": 100.0}))
    assert v.loc[pd.Timestamp("2026-11-17 09:15"), "so_tang"] == 1
    assert v.loc[pd.Timestamp("2026-11-17 09:15"), "so_giam"] == 1
    assert v.loc[pd.Timestamp("2026-11-17 09:17"), "binh_quan_pct"] == pytest.approx((20 - 5) / 2)


def test_tran_san_hose_theo_buoc_gia():
    assert rt.gia_tran_san(25_000) == (26_750, 23_250)
    assert rt.gia_tran_san(12_350) == (13_200, 11_500)   # 13.214,5 -> 13.200 (bước 50) ; 11.485,5 -> 11.500
    assert rt.gia_tran_san(9_000) == (9_630, 8_370)      # dưới 10.000 đ: bước 10 đ


def _moc(gio, ngay_ct, co=lambda n, d: False):
    from src.finance.moc_phien import xac_dinh_moc
    return xac_dinh_moc(gio, ngay_ct, co)


def test_moc_tong_quan_theo_gio():
    """Trước 11:30: cuối ngày giao dịch trước; 11:30-15:00: cuối phiên sáng; từ 15:00: cuối ngày."""
    ct = ["2026-11-19", "2026-11-20"]
    co = lambda n, d: n == "2026-11-23"                   # đã có nến phút ngày 23/11 (cả sáng và chiều)
    m = _moc(datetime(2026, 11, 23, 9, 30), ct, co)
    assert (m["ngay"], m["loai"], m["nguon"]) == ("2026-11-20", "ngay", "chinh_thuc") and m["ghi_chu"] == ""
    assert m["ke_tiep"] == datetime(2026, 11, 23, 11, 30)
    m = _moc(datetime(2026, 11, 23, 11, 30), ct, co)
    assert (m["ngay"], m["loai"], m["den_phut"]) == ("2026-11-23", "sang", "11:30")
    assert m["ke_tiep"] == datetime(2026, 11, 23, 15, 0)
    m = _moc(datetime(2026, 11, 23, 14, 59), ct, co)
    assert m["loai"] == "sang"                           # phiên chiều vẫn giữ mốc cuối phiên sáng
    m = _moc(datetime(2026, 11, 23, 15, 0), ct + ["2026-11-23"], co)
    assert (m["ngay"], m["loai"], m["nguon"]) == ("2026-11-23", "ngay", "chinh_thuc")
    assert m["ke_tiep"] == datetime(2026, 11, 24, 11, 30)


def test_moc_cuoi_tuan_va_thieu_du_lieu():
    ct = ["2026-11-18", "2026-11-19", "2026-11-20"]
    m = _moc(datetime(2026, 11, 21, 10, 0), ct)          # thứ Bảy -> cuối ngày thứ Sáu
    assert (m["ngay"], m["loai"]) == ("2026-11-20", "ngay") and m["ke_tiep"] == datetime(2026, 11, 23, 11, 30)
    m = _moc(datetime(2026, 11, 23, 9, 0), ct)           # thứ Hai sáng -> thứ Sáu
    assert m["ngay"] == "2026-11-20"
    # 12:00 thứ Hai nhưng chưa có nến phiên sáng (đang tải / nghỉ lễ) -> lùi về phiên chính thức gần nhất, có ghi chú
    m = _moc(datetime(2026, 11, 23, 12, 0), ct)
    assert (m["ngay"], m["loai"]) == ("2026-11-20", "ngay") and "phiên sáng" in m["ghi_chu"]
    # sau 15:00, chưa có số chính thức nhưng có nến phút cả ngày -> tạm tính từ nến phút
    m = _moc(datetime(2026, 11, 23, 15, 10), ct, lambda n, d: n == "2026-11-23")
    assert (m["ngay"], m["nguon"]) == ("2026-11-23", "nen_phut") and "chưa có" in m["ghi_chu"]
    # dữ liệu ngày đang tải dở (CSDL mới đến 18/11), thứ Bảy 21/11 -> hiện 18/11 và ghi rõ lý do
    m = _moc(datetime(2026, 11, 21, 9, 40), ["2026-11-18"])
    assert m["ngay"] == "2026-11-18" and "20/11/2026" in m["ghi_chu"]


def test_ma_can_bo_sung_nen_sang_va_ca_ngay():
    """Mốc 11:30: chỉ cần có nến từ đầu phiên. Cả ngày: cần cả nến cuối phiên (>= 14:29)."""
    from src.data.intraday import ket_noi_intraday
    from src.data.nen_phut_rest import ma_can_bo_sung
    c = ket_noi_intraday(":memory:")
    for ma, phut in [("AAA", "09:15"), ("AAA", "11:29"), ("BBB", "09:16"), ("BBB", "14:45"), ("CCC", "10:30")]:
        c.execute("INSERT INTO trade_minute (symbol, minute, close) VALUES (?, ?, 1)", [ma, f"2026-11-23T{phut}"])
    assert ma_can_bo_sung(c, "2026-11-23", ["AAA", "BBB", "CCC", "DDD"], den_phut="11:30") == ["CCC", "DDD"]
    assert ma_can_bo_sung(c, "2026-11-23", ["AAA", "BBB", "CCC", "DDD"]) == ["AAA", "CCC", "DDD"]


def test_anh_co_phieu_tai_moc():
    """Trạng thái từng mã từ nến cuối: % so với tham chiếu, GT = KL lũy kế × giá bình quân, đếm trần/sàn."""
    nc = pd.DataFrame({"symbol": ["AAA", "BBB", "CCC"], "close": [10_700.0, 9_300.0, 10_000.0],
                       "total_volume": [1000.0, 2000.0, 500.0], "avg": [10_500.0, 9_500.0, 10_000.0]})
    ref = pd.Series({"AAA": 10_000.0, "BBB": 10_000.0, "CCC": 10_000.0})
    a = rt.anh_co_phieu(nc, ref, pd.DataFrame(columns=["ceil", "floor"]))
    d = rt.dem_tang_giam(a)
    assert (d["tang"], d["giam"], d["dung"], d["tran"], d["san"]) == (1, 1, 1, 1, 1)
    assert a.loc["AAA", "gt"] == 10_500_000 and abs(a.loc["BBB", "doi"] + 0.07) < 1e-12


def test_gt_luy_ke_dung_khi_bat_dau_ghi_giua_phien():
    """Bắt đầu ghi lúc 11:00: GT lũy kế phải lấy từ KL lũy kế của sở, không chỉ cộng các lệnh nhận được."""
    t = pd.DataFrame({"ts": pd.to_datetime(["2026-11-17 11:00:05", "2026-11-17 11:01:10"]),
                      "symbol": ["AAA", "AAA"], "price": [100.0, 101.0], "quantity": [10, 10],
                      "total_volume": [1_000_000, 1_000_010], "avg": [100.0, 100.0]})
    tk = rt.nhip_thanh_khoan_luy_ke(t, pd.Series({"AAA": 1e9}))
    assert tk["thuc_te_ty"].iloc[-1] == pytest.approx(1_000_010 * 100 / 1e9)


def test_chi_cap_nhat_du_lieu_ngay_khi_can():
    """Không tải lại khi dữ liệu đã đủ và đã làm mới sau khi số liệu phiên chốt (vd mở web cuối tuần)."""
    from src.app.services import can_cap_nhat, phien_du_kien
    assert phien_du_kien(datetime(2026, 11, 21, 12, 0)).isoformat() == "2026-11-20"      # thứ Bảy -> thứ Sáu
    assert phien_du_kien(datetime(2026, 11, 23, 10, 0)).isoformat() == "2026-11-20"      # thứ Hai sáng -> thứ Sáu
    assert phien_du_kien(datetime(2026, 11, 23, 15, 0)).isoformat() == "2026-11-23"
    # thứ Bảy, CSDL đã có thứ Sáu và đã làm mới tối thứ Sáu -> không tải
    assert not can_cap_nhat(datetime(2026, 11, 21, 12, 0), "2026-11-20", datetime(2026, 11, 20, 18, 0))[0]
    # đã có thứ Sáu nhưng chỉ cập nhật lúc 15:20 (trước khi số liệu chốt) -> làm mới thêm một lần
    assert can_cap_nhat(datetime(2026, 11, 21, 12, 0), "2026-11-20", datetime(2026, 11, 20, 15, 20))[0]
    # thiếu thứ Sáu -> tải
    assert can_cap_nhat(datetime(2026, 11, 21, 12, 0), "2026-11-18", datetime(2026, 11, 19, 18, 0))[0]
    # vừa thử 3 phút trước mà SSI chưa có phiên hôm nay -> chờ
    assert not can_cap_nhat(datetime(2026, 11, 23, 15, 13), "2026-11-20", datetime(2026, 11, 23, 15, 10))[0]
    # đã thử sau 21:00 mà vẫn không có -> coi là ngày nghỉ, không gọi lại
    assert not can_cap_nhat(datetime(2026, 11, 24, 9, 0), "2026-11-20", datetime(2026, 11, 23, 21, 30))[0]
    # trong giờ giao dịch, dữ liệu đã đủ tới hôm trước -> không tải
    assert not can_cap_nhat(datetime(2026, 11, 24, 10, 0), "2026-11-23", datetime(2026, 11, 23, 17, 30))[0]
    assert can_cap_nhat(datetime(2026, 11, 24, 10, 0), None, None)[0]


def test_doi_mat_khau_va_xoa_tai_khoan():
    from src.app import auth
    conn = auth.ket_noi_users(":memory:")
    auth.dang_ky(conn, "nguoi_dung", "matkhau1")
    assert not auth.doi_mat_khau(conn, "nguoi_dung", "sai", "moi12345")[0]
    assert not auth.doi_mat_khau(conn, "nguoi_dung", "matkhau1", "123")[0]          # mật khẩu mới quá ngắn
    assert auth.doi_mat_khau(conn, "nguoi_dung", "matkhau1", "moi12345")[0]
    assert auth.dang_nhap(conn, "nguoi_dung", "moi12345") and not auth.dang_nhap(conn, "nguoi_dung", "matkhau1")
    assert not auth.xoa_tai_khoan(conn, "nguoi_dung", "sai")[0]
    assert auth.xoa_tai_khoan(conn, "nguoi_dung", "moi12345")[0]
    assert not auth.dang_nhap(conn, "nguoi_dung", "moi12345")


def test_ma_khoi_phuc_quen_mat_khau():
    from datetime import datetime, timedelta
    from src.app import auth
    conn = auth.ket_noi_users(":memory:")
    assert auth.dang_ky(conn, "an_123", "matkhau1")[0]
    assert not auth.co_ma_khoi_phuc(conn, "an_123")
    ma = auth.tao_ma_khoi_phuc(conn, "an_123")
    assert len(ma) == 19 and ma.count("-") == 3 and auth.co_ma_khoi_phuc(conn, "an_123")
    # không lưu mã dạng rõ
    assert ma.replace("-", "") not in str(conn.execute("SELECT * FROM users").fetchall())
    t0 = datetime(2026, 11, 23, 20, 0)
    ok, tb, moi = auth.khoi_phuc_mat_khau(conn, "an_123", "SAI-SAI", "moi12345", t0)
    assert not ok and moi is None
    # nhập thường, có dấu cách vẫn nhận; đặt được mật khẩu mới; mã cũ hết hiệu lực, có mã mới
    ok, tb, moi = auth.khoi_phuc_mat_khau(conn, "an_123", " " + ma.lower() + " ", "moi12345", t0)
    assert ok and moi and moi != ma
    assert auth.dang_nhap(conn, "an_123", "moi12345") and not auth.dang_nhap(conn, "an_123", "matkhau1")
    assert not auth.khoi_phuc_mat_khau(conn, "an_123", ma, "khac12345", t0)[0]
    # chờ tăng dần: sai lần 1-2 không chờ, lần 3 chờ 30 giây, lần 4 chờ 50 giây, sau đó mỗi lần +20 giây
    assert [auth.thoi_gian_cho(n) for n in range(1, 7)] == [0, 0, 30, 50, 70, 90]
    t1 = t0 + timedelta(hours=1)
    assert auth.khoi_phuc_mat_khau(conn, "an_123", "SAI", "khac12345", t1)[1].endswith("không đúng.")
    tb = auth.khoi_phuc_mat_khau(conn, "an_123", "SAI", "khac12345", t1)[1]
    assert "30 giây" in tb
    ok, tb, _ = auth.khoi_phuc_mat_khau(conn, "an_123", moi, "khac12345", t1 + timedelta(seconds=10))
    assert not ok and "20 giây" in tb                     # đang chờ: nhập đúng cũng chưa nhận
    assert "50 giây" in auth.khoi_phuc_mat_khau(conn, "an_123", "SAI", "khac12345", t1 + timedelta(seconds=31))[1]
    assert auth.khoi_phuc_mat_khau(conn, "an_123", moi, "khac12345", t1 + timedelta(seconds=82))[0]
    # tên không tồn tại: cùng thông báo như sai mã
    assert auth.khoi_phuc_mat_khau(conn, "khong_co", "ABCD", "khac12345", t0)[1] == "Tên đăng nhập hoặc mã khôi phục không đúng."


def test_dang_nhap_sai_cho_tang_dan():
    conn = auth.ket_noi_users(":memory:")
    auth.dang_ky(conn, "binh_1", "matkhau1")
    t = datetime(2026, 11, 23, 20, 0)
    assert auth.thu_dang_nhap(conn, "binh_1", "sai", t) == (False, "Sai tên đăng nhập hoặc mật khẩu.")
    assert not auth.thu_dang_nhap(conn, "binh_1", "sai", t)[0]
    ok, tb = auth.thu_dang_nhap(conn, "binh_1", "sai", t)
    assert not ok and "30 giây" in tb
    assert not auth.thu_dang_nhap(conn, "binh_1", "matkhau1", t + timedelta(seconds=29))[0]
    assert auth.thu_dang_nhap(conn, "binh_1", "matkhau1", t + timedelta(seconds=30)) == (True, "")
    # đúng rồi thì đếm lại từ đầu
    assert auth.thu_dang_nhap(conn, "binh_1", "sai", t + timedelta(seconds=31)) == (False, "Sai tên đăng nhập hoặc mật khẩu.")
    # tên không tồn tại cũng bị đếm, thông báo giống hệt
    assert auth.thu_dang_nhap(conn, "khong_co", "x", t)[1] == "Sai tên đăng nhập hoặc mật khẩu."

