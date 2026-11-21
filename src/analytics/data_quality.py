"""Báo cáo chất lượng dữ liệu - tính TRỰC TIẾP từ dữ liệu đã lưu (không phụ thuộc cờ cũ).
Hiển thị công khai trên web và dùng cho mục Kiểm thử của báo cáo.

Phiên thiếu được tách theo kết quả kiểm tra lại với SSI (src/data/phien_thieu.py): không giao dịch (gồm không có
lệnh khớp), SSI thiếu số liệu ngày dù nến ngày có giao dịch, và chưa kiểm tra."""
import pandas as pd

from src.data.phien_thieu import mo_ta_ma


def bao_cao_chat_luong(stock: pd.DataFrame, lich: list, phien_thieu: pd.DataFrame = None) -> pd.DataFrame:
    lich = sorted(lich)
    pl = {}
    if phien_thieu is not None and not phien_thieu.empty:
        pl = {(r.symbol, r.ngay): r.loai for r in phien_thieu.itertuples(index=False)}
    dong = []
    for ma, g in stock.groupby("symbol"):
        ngay_co = set(g["trading_date"])
        dau = g["trading_date"].min()
        thieu = [d for d in lich if d >= dau and d not in ngay_co]
        loai = [pl.get((ma, d)) for d in thieu]
        khong_gd = [d for d, l in zip(thieu, loai) if l in ("khong_gd", "khong_khop")]
        nguon = [d for d, l in zip(thieu, loai) if l in ("nguon_thieu", "da_tai_bu")]
        chua = [d for d, l in zip(thieu, loai) if l is None]
        gt = g["average"] * g["match_volume"]
        lech = ((g["match_value"] - gt).abs() / g["match_value"]).where(g["match_value"] > 0)
        dong.append({
            "Mã": ma,
            "Số phiên": len(g),
            "Phiên đầu tiên": dau,
            "Phiên cuối": g["trading_date"].max(),
            "Phiên không có dữ liệu": len(thieu),
            "Trong đó: không giao dịch": len(khong_gd),
            "Trong đó: SSI thiếu số liệu": len(nguon),
            "Trong đó: chưa kiểm tra": len(chua),
            "Thiếu khối ngoại (SSI để trống)": int(g["foreign_buy_value"].isna().sum()),
            "Room ngoại âm / tổng room = 0": int(((g["foreign_room_remain"] < 0) |
                                                   (g["foreign_room_total"] == 0)).sum()),
            "High < Low": int((g["high"] < g["low"]).sum()),
            "Phiên giá đã điều chỉnh (lệch GT > 1%)": int((lech > 0.01).sum()),
            "Ghi chú": "; ".join(x for x in [
                "Niêm yết/giao dịch sau đầu kỳ" if dau > lich[0] else "",
                mo_ta_ma(khong_gd, lich),
                f"SSI thiếu số liệu ngày {len(nguon)} phiên ({nguon[0]} → {nguon[-1]})" if nguon else "",
                f"{len(chua)} phiên chưa kiểm tra ({chua[0]} → {chua[-1]})" if chua else ""] if x),
        })
    return pd.DataFrame(dong)
