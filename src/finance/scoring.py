"""Chuẩn hóa nhân tố và tính điểm tổng hợp.

Quy trình cho mỗi phiên t:
1. Bộ lọc đủ điều kiện: ADTV20 >= 10 tỷ VND và có đủ 3 nhân tố bắt buộc
   (động lượng, thanh khoản, rủi ro). Không đủ -> không xếp hạng, ghi rõ lý do.
2. Chuẩn hóa theo mặt cắt (so với các mã khác CÙNG phiên): z = (x - trung bình) / độ lệch chuẩn,
   cắt ở ±3. Nhân tố rủi ro lấy dấu âm (biến động thấp -> điểm cao).
3. Điểm tổng = trung bình có trọng số các điểm z hiện có. Nếu thiếu nhân tố không bắt buộc
   (khối ngoại / cung cầu) thì chia lại trọng số trên các nhân tố còn lại VÀ gắn ghi chú.
4. Cần >= 10 mã đủ điều kiện trong phiên, nếu không thì cả phiên không xếp hạng.
"""
import numpy as np
import pandas as pd

from src import config
from src.finance.factors import NHAN_TO, NHAN_TO_BAT_BUOC, TEN_NHAN_TO


def du_dieu_kien(nt: dict, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> pd.DataFrame:
    dk = nt["_adtv"] >= nguong_adtv
    for k in NHAN_TO_BAT_BUOC:
        dk &= nt[k].notna()
    du_so_ma = dk.sum(axis=1) >= config.SO_MA_TOI_THIEU_XEP_HANG
    return dk & du_so_ma.values[:, None]


def chuan_hoa_z(x: pd.DataFrame, mask: pd.DataFrame) -> pd.DataFrame:
    """Điểm z theo từng phiên (hàng), chỉ trên các mã đủ điều kiện, cắt ở ±GIOI_HAN_Z."""
    x = x.where(mask)
    tb = x.mean(axis=1)
    dlc = x.std(axis=1).replace(0, np.nan)
    z = x.sub(tb, axis=0).div(dlc, axis=0)
    return z.clip(-config.GIOI_HAN_Z, config.GIOI_HAN_Z)


def tinh_diem(nt: dict, trong_so: dict, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> dict:
    """Tính điểm cho TẤT CẢ các phiên (dùng cho backtest và giao diện)."""
    mask = du_dieu_kien(nt, nguong_adtv)
    z = {}
    for k in NHAN_TO:
        zk = chuan_hoa_z(nt[k], mask)
        z[k] = -zk if k == "rui_ro" else zk
    tu = sum(trong_so[k] * z[k].fillna(0) for k in NHAN_TO)
    mau = sum(trong_so[k] * z[k].notna() for k in NHAN_TO)
    diem = (tu / mau.replace(0, np.nan)).where(mask)
    return {"diem": diem, "z": z, "mask": mask}


def bang_xep_hang(nt: dict, kq: dict, ngay: str, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> pd.DataFrame:
    """Bảng xếp hạng của MỘT phiên, kèm giá trị thô, điểm z, ghi chú lý do/cảnh báo."""
    cac_ma = nt["dong_luong"].columns
    df = pd.DataFrame(index=cac_ma)
    df["diem"] = kq["diem"].loc[ngay]
    for k in NHAN_TO:
        df[f"tho_{k}"] = nt[k].loc[ngay]
        df[f"z_{k}"] = kq["z"][k].loc[ngay]
    df["adtv20_ty"] = nt["_adtv"].loc[ngay] / 1e9
    df["loi_suat_20p"] = nt["_loi_suat_n"].loc[ngay]
    df["room_con_lai"] = nt["_room"].loc[ngay]

    ghi_chu = []
    for ma, r in df.iterrows():
        g = []
        if pd.isna(r["diem"]):
            if pd.isna(r["adtv20_ty"]) or pd.isna(r["tho_dong_luong"]) or pd.isna(r["tho_rui_ro"]):
                g.append("Không đủ lịch sử để tính nhân tố bắt buộc")
            elif r["adtv20_ty"] * 1e9 < nguong_adtv:
                g.append(f"Thanh khoản dưới ngưỡng {nguong_adtv / 1e9:,.0f} tỷ/phiên")
            else:
                g.append("Không xếp hạng")
        else:
            if pd.isna(r["tho_khoi_ngoai"]):
                g.append("Thiếu dữ liệu khối ngoại - điểm tính trên 4 nhân tố")
            if pd.isna(r["tho_cung_cau"]):
                g.append("Thiếu dữ liệu đặt mua/bán - điểm tính trên các nhân tố còn lại")
        if pd.notna(r["room_con_lai"]) and r["room_con_lai"] < config.NGUONG_HET_ROOM:
            g.append("Gần hết room ngoại: khối ngoại khó mua thêm")
        ghi_chu.append("; ".join(g))
    df["ghi_chu"] = ghi_chu
    df = df.sort_values("diem", ascending=False, na_position="last")
    df.insert(0, "hang", df["diem"].rank(ascending=False, method="min"))
    return df


def giai_thich(dong: pd.Series) -> str:
    """Câu giải thích ngắn: nhân tố đóng góp mạnh nhất (dương) và yếu nhất (âm)."""
    zs = {k: dong.get(f"z_{k}") for k in NHAN_TO if pd.notna(dong.get(f"z_{k}"))}
    if not zs:
        return ""
    manh = max(zs, key=zs.get)
    yeu = min(zs, key=zs.get)
    return (f"Điểm mạnh nhất: {TEN_NHAN_TO[manh]} (z = {zs[manh]:+.2f}); "
            f"điểm yếu nhất: {TEN_NHAN_TO[yeu]} (z = {zs[yeu]:+.2f}).")


def them_hang_nganh(bx: pd.DataFrame, nganh: pd.Series) -> pd.DataFrame:
    """Hạng trong ngành ICB (chỉ giữa các mã có điểm cùng ngành) và số mã có điểm của ngành.
    So sánh trong ngành công bằng hơn vì đặc điểm thanh khoản, biến động khác nhau giữa các ngành."""
    bx = bx.copy()
    bx["nganh"] = nganh.reindex(bx.index).fillna("Chưa phân ngành").values
    bx["hang_nganh"] = bx.groupby("nganh")["diem"].rank(ascending=False, method="min")
    bx["so_ma_nganh"] = bx.groupby("nganh")["diem"].transform("count")
    return bx
