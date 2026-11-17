"""Làm sạch dữ liệu thô từ SSI.

Các vấn đề đã phát hiện khi đọc phản hồi thật (ghi vào báo cáo mục 4):
1. Mọi con số trả về dạng chữ ("51000") -> phải đổi sang số.
2. Ngày dạng "2026/11/09" -> chuẩn hóa về "2026-11-09" (ISO) để sắp xếp đúng.
3. Các dòng KHÔNG được sắp theo ngày -> phải sắp xếp trước khi tính toán.
4. Giá lịch sử là giá ĐÃ ĐIỀU CHỈNH (có số lẻ, ví dụ 93187.485), còn khối lượng
   và giá trị là số thực tế -> lợi suất tính từ giá đóng cửa, thanh khoản tính
   bằng giá trị (VND); không dùng priceChange (chưa điều chỉnh).
5. Tổng hợp sàn: totalBuyForeignValue/totalSellForeignValue có thể = "0" dù khối
   lượng > 0 -> chỉ dùng giá trị ròng netPurchasesForeignValue.
"""
import math
from datetime import datetime, timedelta, timezone

# Việt Nam không áp dụng giờ mùa hè nên UTC+7 cố định là chính xác cho Asia/Ho_Chi_Minh
VN_TZ = timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh")

# Tên trường của SSI -> tên cột trong cơ sở dữ liệu
COT_GIA = {
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",                         # giá đóng cửa (đã điều chỉnh)
    "average": "average",                     # giá bình quân (đã điều chỉnh)
    "totalMatch": "match_volume",             # khối lượng khớp lệnh
    "totalMatchValue": "match_value",         # giá trị khớp lệnh (VND)
    "totalBuy": "buy_orders",                 # số lệnh đặt mua
    "totalTradeBuy": "buy_order_volume",      # khối lượng đặt mua
    "totalSell": "sell_orders",               # số lệnh đặt bán
    "totalTradeSell": "sell_order_volume",    # khối lượng đặt bán
    "totalForeignBuy": "foreign_buy_volume",
    "totalForeignBuyValue": "foreign_buy_value",
    "totalForeignSell": "foreign_sell_volume",
    "totalForeignSellValue": "foreign_sell_value",
    "remainForeignRoom": "foreign_room_remain",
    "totalForeignRoom": "foreign_room_total",
    "totalDeal": "deal_volume",               # khớp thỏa thuận
    "totalDealValue": "deal_value",
}

COT_THI_TRUONG = {
    "indexValue": "index_value",
    "indexChange": "index_change",
    "indexChangePercentage": "index_change_pct",
    "totalMatch": "match_volume",
    "totalMatchValue": "match_value",
    "totalDealValue": "deal_value",
    "totalAdvanceStock": "advances",
    "totalDeclineStock": "declines",
    "totalNoChangeStock": "unchanged",
    "totalCeilingStock": "ceiling_count",
    "totalFloorStock": "floor_count",
    "netPurchasesForeignVolume": "foreign_net_volume",
    "netPurchasesForeignValue": "foreign_net_value",
    "totalPropBuyValue": "prop_buy_value",
    "totalPropSellValue": "prop_sell_value",
}


def gio_viet_nam_hien_tai() -> str:
    """Thời điểm hiện tại theo giờ Việt Nam, dạng ISO có múi giờ: 2026-11-17T15:30:00+07:00"""
    return datetime.now(VN_TZ).isoformat(timespec="seconds")


def sang_so(gia_tri):
    """Đổi giá trị SSI trả về (thường là chữ) sang số thực. Giá trị thiếu/lỗi -> None."""
    if gia_tri is None or isinstance(gia_tri, bool):
        return None
    if isinstance(gia_tri, (int, float)):
        return None if (isinstance(gia_tri, float) and math.isnan(gia_tri)) else float(gia_tri)
    s = str(gia_tri).strip().replace(",", "")
    if s == "" or s.lower() in ("null", "none", "nan"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def chuan_hoa_ngay(chuoi):
    """'2026/11/09' hoặc '2026/11/09 00:00:00' -> '2026-11-09'. Không đọc được -> None."""
    if not chuoi:
        return None
    s = str(chuoi).strip()[:10]
    for dinh_dang in ("%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, dinh_dang).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def lam_sach_dong_gia(tho: dict, thoi_diem_thu_thap: str = None):
    """Làm sạch 1 dòng securitiesSummary. Trả về dict sạch, hoặc None nếu dòng hỏng nặng
    (thiếu mã, thiếu ngày, giá đóng cửa không hợp lệ)."""
    symbol = (tho.get("symbol") or "").strip().upper()
    ngay = chuan_hoa_ngay(tho.get("tradingDate"))
    if not symbol or not ngay:
        return None
    dong = {"symbol": symbol, "trading_date": ngay}
    for ten_api, ten_cot in COT_GIA.items():
        dong[ten_cot] = sang_so(tho.get(ten_api))
    if dong["close"] is None or dong["close"] <= 0:
        return None

    # Gắn cờ bất thường (giữ dòng lại nhưng ghi chú để kiểm tra)
    co = []
    h, l, c = dong["high"], dong["low"], dong["close"]
    if h is not None and l is not None:
        if h < l:
            co.append("high<low")
        elif not (l - 1e-6 <= c <= h + 1e-6):
            co.append("close_ngoai_bien_do")
    if dong["match_volume"] is not None and dong["match_volume"] < 0:
        co.append("khoi_luong_am")
    if dong["foreign_buy_value"] is None or dong["foreign_sell_value"] is None:
        co.append("thieu_khoi_ngoai")
    if dong["foreign_room_remain"] is not None and dong["foreign_room_remain"] < 0:
        co.append("room_ngoai_am")          # khối ngoại sở hữu vượt giới hạn
    if dong["foreign_room_total"] == 0:
        co.append("tong_room_bang_0")
    dong["quality_flag"] = ";".join(co) if co else None

    # Hệ số điều chỉnh ngầm = giá trị thực / (giá bình quân đã điều chỉnh x khối lượng).
    # ~1.0 nghĩa là giá chưa bị điều chỉnh; khác 1 cho thấy có sự kiện chia tách/cổ tức sau ngày đó.
    dong["implied_adj_factor"] = he_so_dieu_chinh_ngam(
        dong["match_value"], dong["average"], dong["match_volume"])
    dong["collected_at"] = thoi_diem_thu_thap or gio_viet_nam_hien_tai()
    return dong


def he_so_dieu_chinh_ngam(gia_tri, gia_binh_quan, khoi_luong):
    if not gia_tri or not gia_binh_quan or not khoi_luong:
        return None
    return round(gia_tri / (gia_binh_quan * khoi_luong), 6)


def lam_sach_dong_thi_truong(tho: dict, board: str, thoi_diem_thu_thap: str = None):
    """Làm sạch 1 dòng indexSummary (tổng hợp sàn)."""
    ngay = chuan_hoa_ngay(tho.get("tradingDate"))
    if not ngay:
        return None
    dong = {"board": board, "trading_date": ngay}
    for ten_api, ten_cot in COT_THI_TRUONG.items():
        dong[ten_cot] = sang_so(tho.get(ten_api))
    if dong["ceiling_count"] is None:          # tài liệu SSI viết sai chính tả "totalCeiLingStock"
        dong["ceiling_count"] = sang_so(tho.get("totalCeiLingStock"))
    if dong["index_value"] is None or dong["index_value"] <= 0:
        return None
    dong["collected_at"] = thoi_diem_thu_thap or gio_viet_nam_hien_tai()
    return dong


def lam_sach_danh_sach_gia(cac_dong_tho: list) -> list:
    """Làm sạch nhiều dòng, bỏ dòng hỏng, bỏ trùng (mã, ngày) - giữ dòng xuất hiện sau cùng,
    và sắp xếp theo (mã, ngày)."""
    thoi_diem = gio_viet_nam_hien_tai()
    theo_khoa = {}
    for tho in cac_dong_tho:
        dong = lam_sach_dong_gia(tho, thoi_diem)
        if dong:
            theo_khoa[(dong["symbol"], dong["trading_date"])] = dong
    return [theo_khoa[k] for k in sorted(theo_khoa)]
