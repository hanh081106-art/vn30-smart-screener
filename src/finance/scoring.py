"""Chấm điểm 4 tiêu chí theo thang 0-100, RIÊNG trong từng nhóm (VN30 / HOSE ngoài VN30).

Quy trình cho mỗi phiên t (chỉ dùng dữ liệu đến phiên t):
1. Đủ điều kiện xếp hạng: thanh khoản bình quân 20 phiên >= ngưỡng (nhóm VN30 không lọc) và có đủ 2 tiêu chí bắt buộc
   (động lượng, thanh khoản). Không đủ -> không xếp hạng, ghi rõ lý do.
2. Điểm từng tiêu chí = thứ hạng phần trăm trong nhóm, đổi ra 0-100: mã tốt nhất nhóm 100, kém nhất 0. Dùng thứ hạng
   thay cho giá trị tuyệt đối nên thang đo khác nhau giữa các tiêu chí và giữa hai nhóm không gây lệch, và một giá trị
   cực đoan không chi phối điểm.
3. Điểm tổng = trung bình có trọng số các điểm tiêu chí hiện có (vẫn thang 0-100, người dùng tự kiểm được: ví dụ
   4 tiêu chí 50, 21, 18, 4 chia đều thì điểm tổng 23). Thứ hạng trong nhóm xếp theo điểm tổng này. Thiếu tiêu chí
   không bắt buộc (cung cầu / khối ngoại) thì chia lại trọng số trên phần còn lại VÀ ghi chú.
   (Bản trước đổi điểm tổng ra thứ hạng phần trăm lần nữa: thứ tự xếp hạng y hệt, nhưng mã kém nhất nhóm luôn 0 điểm dù
   các điểm tiêu chí không bằng 0, gây khó hiểu; nay bỏ bước đó.)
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


def diem_phan_vi(x: pd.DataFrame, mask: pd.DataFrame) -> pd.DataFrame:
    """Thứ hạng phần trăm theo từng phiên (hàng), chỉ trong các mã đủ điều kiện, đổi ra 0-100 (lớn nhất = 100).
    Bằng nhau thì cùng điểm (hạng trung bình). Phiên chỉ có 1 giá trị: 100."""
    x = x.where(mask)
    hang = x.rank(axis=1, method="average")
    n = x.notna().sum(axis=1)
    d = hang.sub(1).div(n - 1, axis=0).mul(100)
    d = d.mask(x.notna() & (n == 1).values[:, None], 100.0)
    return d.where(x.notna())


def tinh_diem(nt: dict, trong_so: dict, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> dict:
    """Điểm cho TẤT CẢ các phiên (dùng cho backtest và giao diện).
    Trả về: diem (điểm tổng 0-100), s (điểm từng tiêu chí 0-100), z (điểm tiêu chí quy về [-1, 1] quanh 0, cho
    kiểm định trọng số thích ứng), mask (đủ điều kiện)."""
    mask = du_dieu_kien(nt, nguong_adtv)
    s = {k: diem_phan_vi(nt[k], mask) for k in NHAN_TO}
    tu = sum(trong_so[k] * s[k].fillna(0) for k in NHAN_TO)
    mau = sum(trong_so[k] * s[k].notna() for k in NHAN_TO)
    tb = (tu / mau.replace(0, np.nan)).where(mask)
    return {"diem": tb, "diem_hang": diem_phan_vi(tb, mask), "s": s,
            "z": {k: (v - 50) / 50 for k, v in s.items()}, "mask": mask}


def diem_mot_phien(nt_mot: dict, trong_so: dict, nguong_adtv: float) -> dict:
    """Như tinh_diem nhưng cho MỘT mặt cắt (dict tiêu chí -> Series theo mã), ví dụ điểm tạm tính trong phiên."""
    cot = nt_mot["dong_luong"].index
    khung = {k: pd.DataFrame([v.reindex(cot).values], index=["t"], columns=cot) for k, v in nt_mot.items()}
    kq = tinh_diem(khung, trong_so, nguong_adtv)
    return {"diem": kq["diem"].iloc[0], "s": {k: v.iloc[0] for k, v in kq["s"].items()}, "mask": kq["mask"].iloc[0]}


def bang_xep_hang(nt: dict, kq: dict, ngay: str, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU,
                  mot_phien: dict = None) -> pd.DataFrame:
    """Bảng xếp hạng của MỘT phiên: điểm tổng, điểm và giá trị gốc từng tiêu chí, ghi chú lý do/cảnh báo.
    mot_phien: (nt_mot, kq_mot) của điểm tạm tính trong phiên; khi có thì dùng thay cho phiên `ngay`."""
    cac_ma = nt["dong_luong"].columns
    df = pd.DataFrame(index=cac_ma)
    if mot_phien:
        nt_mot, kq_mot = mot_phien
        df["diem"] = kq_mot["diem"]
        for k in NHAN_TO:
            df[f"tho_{k}"] = nt_mot[k].reindex(cac_ma)
            df[f"s_{k}"] = kq_mot["s"][k].reindex(cac_ma)
        df["adtv20_ty"] = nt_mot["_adtv"].reindex(cac_ma) / 1e9
    else:
        df["diem"] = kq["diem"].loc[ngay]
        for k in NHAN_TO:
            df[f"tho_{k}"] = nt[k].loc[ngay]
            df[f"s_{k}"] = kq["s"][k].loc[ngay]
        df["adtv20_ty"] = nt["_adtv"].loc[ngay] / 1e9
    df["room_con_lai"] = nt["_room"].loc[ngay]
    for k in NHAN_TO:
        df[f"hang_{k}"] = df[f"s_{k}"].rank(ascending=False, method="min")
    ghi_chu = []
    for ma, r in df.iterrows():
        g = []
        if pd.isna(r["diem"]):
            if pd.isna(r["adtv20_ty"]) or pd.isna(r["tho_dong_luong"]):
                g.append(f"Chưa đủ lịch sử ({config.CUA_SO_DONG_LUONG} phiên) để tính động lượng")
            elif r["adtv20_ty"] * 1e9 < nguong_adtv:
                g.append(f"Thanh khoản dưới ngưỡng {nguong_adtv / 1e9:,.0f} tỷ/phiên")
            else:
                g.append("Không xếp hạng")
        else:
            if pd.isna(r["tho_khoi_ngoai"]):
                g.append("Thiếu dữ liệu khối ngoại - điểm tính trên các tiêu chí còn lại")
            if pd.isna(r["tho_cung_cau"]):
                g.append("Thiếu dữ liệu đặt mua/bán - điểm tính trên các tiêu chí còn lại")
        if pd.notna(r["room_con_lai"]) and r["room_con_lai"] < config.NGUONG_HET_ROOM:
            g.append("Gần hết room ngoại: khối ngoại khó mua thêm")
        ghi_chu.append("; ".join(g))
    df["ghi_chu"] = ghi_chu
    df = df.sort_values("diem", ascending=False, na_position="last")
    df.insert(0, "hang", df["diem"].rank(ascending=False, method="min"))
    return df


def giai_thich(dong: pd.Series) -> str:
    """Câu giải thích ngắn: tiêu chí mạnh nhất và yếu nhất của mã trong nhóm."""
    s = {k: dong.get(f"s_{k}") for k in NHAN_TO if pd.notna(dong.get(f"s_{k}"))}
    if not s:
        return ""
    manh, yeu = max(s, key=s.get), min(s, key=s.get)
    ten = {k: TEN_NHAN_TO[k].split(" (")[0] for k in s}
    return f"Mạnh nhất: {ten[manh]} ({s[manh]:.0f} điểm); yếu nhất: {ten[yeu]} ({s[yeu]:.0f} điểm)."


def them_hang_nganh(bx: pd.DataFrame, nganh: pd.Series) -> pd.DataFrame:
    """Hạng trong ngành ICB (chỉ giữa các mã có điểm cùng ngành, trong cùng nhóm) và số mã có điểm của ngành."""
    bx = bx.copy()
    bx["nganh"] = nganh.reindex(bx.index).fillna("Chưa phân ngành").values
    bx["hang_nganh"] = bx.groupby("nganh")["diem"].rank(ascending=False, method="min")
    bx["so_ma_nganh"] = bx.groupby("nganh")["diem"].transform("count")
    return bx


def tong_hop_nganh(bx: pd.DataFrame) -> pd.DataFrame:
    """Tầng 1 trang Chấm điểm: mỗi ngành một dòng - điểm trung bình ngành, mã nổi bật nhất (điểm tổng cao nhất) và
    điểm từng tiêu chí của mã đó, số mã có điểm / tổng số mã. Xếp theo điểm trung bình ngành (ngành mạnh lên đầu)."""
    co = bx.dropna(subset=["diem"])
    if co.empty:
        return pd.DataFrame()
    dong = []
    for nganh, g in co.groupby("nganh"):
        top = g.sort_values("diem", ascending=False).iloc[0]
        dong.append({"nganh": nganh, "diem_tb": g["diem"].mean(), "ma": top.name, "diem": top["diem"],
                     **{f"s_{k}": top[f"s_{k}"] for k in NHAN_TO},
                     "so_ma_co_diem": len(g), "so_ma": int((bx["nganh"] == nganh).sum())})
    return pd.DataFrame(dong).sort_values("diem_tb", ascending=False).reset_index(drop=True)
