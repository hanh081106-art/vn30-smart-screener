"""Tính các tiêu chí chấm điểm (4 tiêu chí) và chỉ số rủi ro cho từng mã, từng phiên.

4 tiêu chí chấm điểm (đánh giá HIỆN TẠI) - cơ sở tham khảo ghi ở trang Phương pháp:
  1. Động lượng: lợi suất 60 phiên (~3 tháng). Khung 3-12 tháng theo Jegadeesh & Titman (1993); khung 1 tháng dễ đảo
     chiều (Jegadeesh 1990).
  2. Thanh khoản: giá trị giao dịch bình quân 20 phiên (khả năng mua bán được, không phải tín hiệu sinh lời).
  3. Cung cầu: (KL đặt mua - KL đặt bán) / tổng, bình quân 5 phiên (Chordia, Roll & Subrahmanyam 2002).
  4. Khối ngoại: giá trị mua ròng bình quân 10 phiên / thanh khoản (Vo 2017, thị trường Việt Nam).
Rủi ro (độ biến động) KHÔNG nằm trong điểm; dùng cho trang Dự báo & rủi ro (EWMA, RiskMetrics 1996).

Nguyên tắc chống "nhìn trước tương lai": giá trị nhân tố tại phiên t CHỈ dùng dữ liệu
từ phiên t trở về trước (cửa sổ trượt kết thúc tại t).

Nguyên tắc trung thực dữ liệu:
- Không điền dữ liệu thiếu. Phiên thiếu -> NaN; cửa sổ không đủ số phiên tối thiểu -> NaN.
- Lợi suất tính trên LỊCH GIAO DỊCH CHUNG của thị trường: nếu một mã thiếu phiên
  (ví dụ MCH 18-24/12/2025), lợi suất của phiên ngay sau khoảng trống là NaN, không gán
  biến động nhiều ngày cho một ngày.
"""
import numpy as np
import pandas as pd

from src import config

TEN_NHAN_TO = {
    "dong_luong": "Động lượng (lợi suất 60 phiên)",
    "thanh_khoan": "Thanh khoản (giá trị giao dịch bình quân 20 phiên)",
    "cung_cau": "Cung cầu (chênh lệch đặt mua - đặt bán, 5 phiên)",
    "khoi_ngoai": "Khối ngoại (mua ròng 10 phiên / thanh khoản)",
}
NHAN_TO = list(TEN_NHAN_TO)                          # 4 tiêu chí chấm điểm
NHAN_TO_BAT_BUOC = ["dong_luong", "thanh_khoan"]     # thiếu thì không xếp hạng


def _toi_thieu(cua_so: int) -> int:
    return max(2, int(np.ceil(cua_so * config.TY_LE_PHIEN_TOI_THIEU)))


def tao_bang(stock: pd.DataFrame, lich: list) -> dict:
    """Chuyển dữ liệu dạng dòng (mã, ngày) thành các bảng ngày x mã, theo lịch giao dịch chung."""
    s = stock.copy()
    s["foreign_net_value"] = s["foreign_buy_value"] - s["foreign_sell_value"]   # thiếu -> NaN
    # Tỷ lệ room ngoại còn lại. Dữ liệu thật có trường hợp tổng room = 0 và room còn lại ÂM
    # (GVR từ 27/08/2026: khối ngoại sở hữu vượt giới hạn) -> kinh tế: khối ngoại KHÔNG được mua thêm
    # => coi là hết room (0), không chia cho 0 ra -inf.
    tong_room, con_lai = s["foreign_room_total"], s["foreign_room_remain"]
    s["room_ratio"] = np.where(tong_room > 0, con_lai.clip(lower=0) / tong_room,
                               np.where(tong_room == 0, 0.0, np.nan))
    cot = {"close": "close", "value": "match_value", "buy_vol": "buy_order_volume",
           "sell_vol": "sell_order_volume", "fnet": "foreign_net_value", "room": "room_ratio"}
    lich = sorted(lich)
    return {ten: s.pivot(index="trading_date", columns="symbol", values=c).reindex(lich)
            for ten, c in cot.items()}


def tinh_nhan_to(bang: dict) -> dict:
    """Trả về dict: tên nhân tố -> DataFrame (ngày x mã) giá trị THÔ, kèm các bảng phụ."""
    c = config
    close, value = bang["close"], bang["value"]

    # Lợi suất ngày (NaN nếu phiên trước hoặc phiên này thiếu)
    ret = close.pct_change(fill_method=None)

    # 1) Động lượng: lợi suất 60 phiên (cần đủ giá đóng cửa tại t và t-60)
    n = c.CUA_SO_DONG_LUONG
    dong_luong = close / close.shift(n) - 1
    # Độ biến động 20 phiên (cho trang Dự báo & rủi ro, không nằm trong điểm)
    v = c.CUA_SO_BIEN_DONG
    vol_ngay = ret.rolling(v, min_periods=_toi_thieu(v)).std()

    # Phiên KHÔNG có dòng dữ liệu của một mã đã niêm yết = phiên không khớp lệnh (SSI không trả dòng khi không giao
    # dịch; mã UPCoM/HNX ít thanh khoản rất hay gặp). Về kinh tế, giá trị giao dịch phiên đó bằng 0, nên ADTV phải
    # tính cả các phiên này - nếu chỉ lấy trung bình trên các phiên có giao dịch thì thanh khoản bị THỔI PHỒNG
    # (vd khớp 15/20 phiên, mỗi phiên 13 tỷ -> ADTV thật 9,75 tỷ < ngưỡng 10 tỷ, cách cũ ra 13 tỷ).
    co_dong = close.notna()
    da_niem_yet = co_dong.cummax()                       # từ phiên đầu tiên có dữ liệu trở đi
    so_phien_gd = co_dong.astype(float)

    # 2) Thanh khoản: giá trị giao dịch bình quân 20 phiên (VND), phiên không giao dịch tính = 0.
    #    Yêu cầu >= 75% số phiên có giao dịch để có đủ thông tin.
    m = c.CUA_SO_THANH_KHOAN
    gt = value.where(co_dong, 0.0).where(da_niem_yet)
    adtv = gt.rolling(m, min_periods=_toi_thieu(m)).mean().where(
        so_phien_gd.rolling(m, min_periods=1).sum() >= _toi_thieu(m))
    thanh_khoan = adtv.where(adtv > 0)

    # 3) Khối ngoại: giá trị mua ròng bình quân 10 phiên chia ADTV20
    #    (= tỷ trọng giao dịch của thị trường mà khối ngoại hấp thụ ròng, so sánh được giữa các mã).
    #    Phiên không giao dịch: mua ròng = 0. Phiên CÓ giao dịch nhưng thiếu số liệu khối ngoại: giữ NaN (không đoán).
    k = c.CUA_SO_KHOI_NGOAI
    fnet = bang["fnet"].where(co_dong, 0.0).where(da_niem_yet)
    khoi_ngoai = fnet.rolling(k, min_periods=_toi_thieu(k)).mean() / adtv

    # 4) Mất cân bằng cung cầu: (KL đặt mua - KL đặt bán) / (KL đặt mua + KL đặt bán), bình quân 5 phiên
    b, s = bang["buy_vol"], bang["sell_vol"]
    tong = (b + s).where((b + s) > 0)
    oi_ngay = (b - s) / tong
    q = c.CUA_SO_CUNG_CAU
    cung_cau = oi_ngay.rolling(q, min_periods=_toi_thieu(q)).mean()

    # Rủi ro: độ biến động năm hóa (trang Dự báo & rủi ro; không dùng để chấm điểm)
    rui_ro = vol_ngay * np.sqrt(c.SO_PHIEN_MOT_NAM)

    return {
        "dong_luong": dong_luong, "thanh_khoan": thanh_khoan, "khoi_ngoai": khoi_ngoai, "cung_cau": cung_cau,
        "rui_ro": rui_ro,
        # bảng phụ để hiển thị / lọc / cảnh báo / tính điểm trong phiên
        "_adtv": adtv, "_room": bang["room"], "_ret": ret, "_fnet": fnet, "_oi_ngay": oi_ngay,
    }


def nhan_to_trong_phien(bang: dict, nt: dict, gia: pd.Series, fnet_hom_nay: pd.Series = None) -> dict:
    """Tiêu chí TẠM TÍNH trong phiên đang diễn ra (phiên chưa đóng cửa, chưa có trong `bang`).

    - Động lượng: giá hiện tại / giá đóng cửa 60 phiên trước - 1 (phiên hiện tại là phiên thứ 60).
    - Khối ngoại: (mua ròng 9 phiên đã xong + mua ròng hôm nay đến hiện tại) / 10 / thanh khoản. Không có số liệu
      khối ngoại hôm nay (fnet_hom_nay=None) thì giữ giá trị của phiên đã xong gần nhất.
    - Thanh khoản và cung cầu: giá trị của phiên đã xong gần nhất (số liệu đặt lệnh cả ngày chỉ có sau phiên; dùng
      giá trị dở dang trong ngày sẽ làm sai định nghĩa).
    Trả về dict tiêu chí -> Series theo mã, cùng định nghĩa với tinh_nhan_to."""
    c = config
    close = bang["close"]
    n = c.CUA_SO_DONG_LUONG
    goc = close.iloc[-n] if len(close) >= n else pd.Series(np.nan, index=close.columns)
    gia = gia.reindex(close.columns)
    adtv = nt["_adtv"].iloc[-1]
    kq = {"dong_luong": gia / goc - 1, "thanh_khoan": nt["thanh_khoan"].iloc[-1],
          "cung_cau": nt["cung_cau"].iloc[-1], "_adtv": adtv}
    if fnet_hom_nay is None:
        kq["khoi_ngoai"] = nt["khoi_ngoai"].iloc[-1]
    else:
        k = c.CUA_SO_KHOI_NGOAI
        cua_so = pd.concat([nt["_fnet"].iloc[-(k - 1):], fnet_hom_nay.reindex(close.columns).to_frame().T])
        tb = cua_so.mean().where(cua_so.notna().sum() >= _toi_thieu(k))
        kq["khoi_ngoai"] = tb / adtv
    return kq
