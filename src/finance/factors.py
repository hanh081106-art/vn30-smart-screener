"""Tính 5 nhân tố tài chính cho từng mã, từng phiên.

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
    "dong_luong": "Động lượng điều chỉnh rủi ro",
    "thanh_khoan": "Thanh khoản (log ADTV20)",
    "khoi_ngoai": "Dòng tiền khối ngoại ròng / thanh khoản",
    "cung_cau": "Mất cân bằng đặt mua - bán",
    "rui_ro": "Độ biến động năm hóa (càng thấp càng tốt)",
}
NHAN_TO = list(TEN_NHAN_TO)
NHAN_TO_BAT_BUOC = ["dong_luong", "thanh_khoan", "rui_ro"]   # thiếu thì không xếp hạng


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

    # 1) Động lượng điều chỉnh rủi ro = lợi suất 20 phiên / (độ lệch chuẩn ngày x căn 20)
    n = c.CUA_SO_DONG_LUONG
    r_n = close / close.shift(n) - 1
    vol_ngay = ret.rolling(n, min_periods=_toi_thieu(n)).std()
    dong_luong = r_n / (vol_ngay * np.sqrt(n))

    # 2) Thanh khoản: log của giá trị giao dịch bình quân 20 phiên (VND)
    m = c.CUA_SO_THANH_KHOAN
    adtv = value.rolling(m, min_periods=_toi_thieu(m)).mean()
    thanh_khoan = np.log(adtv.where(adtv > 0))

    # 3) Khối ngoại: giá trị mua ròng bình quân 10 phiên chia ADTV20
    #    (= tỷ trọng giao dịch của thị trường mà khối ngoại hấp thụ ròng, so sánh được giữa các mã)
    k = c.CUA_SO_KHOI_NGOAI
    khoi_ngoai = bang["fnet"].rolling(k, min_periods=_toi_thieu(k)).mean() / adtv

    # 4) Mất cân bằng cung cầu: (KL đặt mua - KL đặt bán) / (KL đặt mua + KL đặt bán), bình quân 5 phiên
    b, s = bang["buy_vol"], bang["sell_vol"]
    tong = (b + s).where((b + s) > 0)
    oi_ngay = (b - s) / tong
    q = c.CUA_SO_CUNG_CAU
    cung_cau = oi_ngay.rolling(q, min_periods=_toi_thieu(q)).mean()

    # 5) Rủi ro: độ biến động năm hóa
    rui_ro = vol_ngay * np.sqrt(c.SO_PHIEN_MOT_NAM)

    return {
        "dong_luong": dong_luong, "thanh_khoan": thanh_khoan, "khoi_ngoai": khoi_ngoai,
        "cung_cau": cung_cau, "rui_ro": rui_ro,
        # bảng phụ để hiển thị / lọc / cảnh báo
        "_adtv": adtv, "_loi_suat_n": r_n, "_room": bang["room"], "_ret": ret,
    }
