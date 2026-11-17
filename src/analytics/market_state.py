"""Nhận định trạng thái thị trường cho trang Tổng quan.

Mỗi chỉ báo được so với LỊCH SỬ của chính nó bằng phân vị (percentile rank), nên mức "cao/thấp"
có cơ sở thống kê thay vì ngưỡng tự đặt. Kết luận tổng hợp theo quy tắc đếm tín hiệu minh bạch.
Đây là MÔ TẢ trạng thái hiện tại, không phải dự báo.
"""
import numpy as np
import pandas as pd

from src.analytics import kiem_dinh as kd


def phan_vi(chuoi: pd.Series, gia_tri: float) -> float:
    """Tỷ lệ % số phiên trong lịch sử có giá trị <= giá trị hiện tại."""
    s = chuoi.dropna()
    if s.empty or pd.isna(gia_tri):
        return np.nan
    return float((s <= gia_tri).mean() * 100)


def chuoi_lien_tiep(s: pd.Series) -> tuple:
    """Số phiên liên tiếp gần nhất cùng dấu (dương/âm). Trả về (số phiên, dấu)."""
    s = s.dropna()
    if s.empty:
        return 0, 0
    dau = np.sign(s.iloc[-1])
    n = 0
    for v in reversed(s.values):
        if np.sign(v) == dau and dau != 0:
            n += 1
        else:
            break
    return n, int(dau)


def nhan_dinh(market: pd.DataFrame, close: pd.DataFrame, ret: pd.DataFrame) -> dict:
    m = market.sort_values("trading_date").reset_index(drop=True)
    cuoi = m.iloc[-1]
    kq = {"ngay": cuoi["trading_date"], "tin_hieu": [], "chi_tiet": {}}

    # 1) Xu hướng: VNINDEX so với trung bình 20 và 50 phiên
    ma20 = m["index_value"].rolling(20).mean().iloc[-1]
    ma50 = m["index_value"].rolling(50).mean().iloc[-1]
    tren20, tren50 = cuoi["index_value"] > ma20, cuoi["index_value"] > ma50
    kq["chi_tiet"]["xu_huong"] = {"ma20": ma20, "ma50": ma50}
    kq["tin_hieu"].append(("Xu hướng", 1 if tren20 else -1,
                           f"VNINDEX {cuoi['index_value']:,.0f} {'trên' if tren20 else 'dưới'} đường TB 20 phiên "
                           f"({ma20:,.0f}) và {'trên' if tren50 else 'dưới'} TB 50 phiên ({ma50:,.0f})."))

    # 2) Độ rộng: tỷ lệ mã tăng / (tăng + giảm), so với lịch sử
    ty_le = m["advances"] / (m["advances"] + m["declines"])
    pv = phan_vi(ty_le, ty_le.iloc[-1])
    diem = 1 if pv >= 60 else (-1 if pv <= 40 else 0)
    kq["tin_hieu"].append(("Độ rộng", diem,
                           f"{cuoi['advances']:.0f} mã tăng / {cuoi['declines']:.0f} mã giảm "
                           f"(tỷ lệ tăng {ty_le.iloc[-1] * 100:.0f}%, cao hơn {pv:.0f}% số phiên trong lịch sử)."))

    # 3) Khối ngoại: tổng mua ròng 20 phiên + chuỗi liên tiếp
    tong20 = m["foreign_net_value"].rolling(20).sum()
    pv_ng = phan_vi(tong20, tong20.iloc[-1])
    n, dau = chuoi_lien_tiep(m["foreign_net_value"])
    mua = tong20.iloc[-1] > 0
    so_sanh = ("mạnh hơn" if (mua and pv_ng >= 50) or (not mua and pv_ng < 50) else "nhẹ hơn")
    kq["tin_hieu"].append(("Khối ngoại", 1 if mua else -1,
                           f"20 phiên gần nhất khối ngoại {'mua' if mua else 'bán'} ròng "
                           f"{abs(tong20.iloc[-1]) / 1e9:,.0f} tỷ, {so_sanh} mức thường thấy "
                           f"(phân vị {pv_ng:.0f}% của tổng 20 phiên trong lịch sử); "
                           f"đang {'mua' if dau > 0 else 'bán'} ròng {n} phiên liên tiếp."))

    # 4) Độ rộng theo xu hướng: % cổ phiếu (trong phạm vi dữ liệu) trên trung bình 20 phiên của chính nó
    tren_ma = (close.iloc[-1] > close.rolling(20, min_periods=15).mean().iloc[-1])
    co_du = close.rolling(20, min_periods=15).mean().iloc[-1].notna()
    pct_tren = tren_ma[co_du].mean() * 100 if co_du.any() else np.nan
    kq["chi_tiet"]["pct_tren_ma20"] = pct_tren
    kq["tin_hieu"].append(("Cổ phiếu", 1 if pct_tren > 50 else -1,
                           f"{pct_tren:.0f}% số cổ phiếu ({int(co_du.sum())} mã đủ dữ liệu) đang trên đường TB 20 phiên "
                           f"của chính nó."))

    # Thanh khoản (thông tin, không tính điểm: thanh khoản cao có thể do mua hoặc bán mạnh)
    ty_so_tk = m["match_value"] / m["match_value"].shift(1).rolling(20).mean()
    pv_tk = phan_vi(ty_so_tk, ty_so_tk.iloc[-1])
    kq["thanh_khoan"] = (f"Giá trị khớp lệnh bằng {ty_so_tk.iloc[-1]:.2f} lần TB 20 phiên trước "
                         f"(cao hơn {pv_tk:.0f}% số phiên trong lịch sử).")

    # Rủi ro chung: biến động EWMA bình quân các mã so với lịch sử
    ewma = kd.ewma_vol(ret).mean(axis=1) * np.sqrt(250)
    pv_rr = phan_vi(ewma, ewma.iloc[-1])
    kq["rui_ro_ro"] = {"gia_tri": float(ewma.iloc[-1]), "phan_vi": pv_rr}

    tong = sum(d for _, d, _ in kq["tin_hieu"])
    kq["diem"] = tong
    kq["ket_luan"] = "Tích cực" if tong >= 2 else ("Tiêu cực" if tong <= -2 else "Trung tính")
    return kq
