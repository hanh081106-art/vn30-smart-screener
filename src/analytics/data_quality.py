"""Báo cáo chất lượng dữ liệu - tính TRỰC TIẾP từ dữ liệu đã lưu (không phụ thuộc cờ cũ).
Hiển thị công khai trên web và dùng cho mục Kiểm thử của báo cáo."""
import pandas as pd


def bao_cao_chat_luong(stock: pd.DataFrame, lich: list) -> pd.DataFrame:
    lich = sorted(lich)
    dong = []
    for ma, g in stock.groupby("symbol"):
        ngay_co = set(g["trading_date"])
        dau = g["trading_date"].min()
        thieu = [d for d in lich if d >= dau and d not in ngay_co]
        gt = g["average"] * g["match_volume"]
        lech = ((g["match_value"] - gt).abs() / g["match_value"]).where(g["match_value"] > 0)
        dong.append({
            "Mã": ma,
            "Số phiên": len(g),
            "Phiên đầu tiên": dau,
            "Phiên cuối": g["trading_date"].max(),
            "Phiên thiếu (so với lịch sàn)": len(thieu),
            "Thiếu dữ liệu khối ngoại": int(g["foreign_buy_value"].isna().sum()),
            "Room ngoại âm / tổng room = 0": int(((g["foreign_room_remain"] < 0) |
                                                   (g["foreign_room_total"] == 0)).sum()),
            "High < Low": int((g["high"] < g["low"]).sum()),
            "Phiên giá đã điều chỉnh (lệch GT > 1%)": int((lech > 0.01).sum()),
            "Ghi chú": "; ".join(x for x in [
                "Niêm yết/giao dịch sau đầu kỳ" if dau > lich[0] else "",
                f"Thiếu {len(thieu)} phiên: {thieu[0]} → {thieu[-1]}" if thieu else ""] if x),
        })
    return pd.DataFrame(dong)
