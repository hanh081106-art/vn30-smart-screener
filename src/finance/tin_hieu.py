"""Các phép so sánh dùng chung (không có mô hình mới):
- Mới vào / vừa rời nhóm điểm cao (nhãn MỚI/RỜI ở trang Chấm điểm): nhóm 20% điểm cao nhất của từng nhóm (đúng nhóm trang Kiểm chứng dùng) hiện tại so với
  cuối phiên trước, theo hồ sơ khẩu vị đang chọn.
- Ngoài khoảng dự báo (trang Dự báo, phần nửa phiên đang diễn ra): biên độ thực tế của nửa phiên (so với giá gốc của dự báo) lớn hơn biên độ dự báo b̂.
"""
import numpy as np
import pandas as pd

TY_LE_TOP = 0.2
TEN_TC = {"dong_luong": "động lượng", "thanh_khoan": "thanh khoản", "cung_cau": "cung cầu", "khoi_ngoai": "khối ngoại"}


def top_cua_nhom(bx: pd.DataFrame, ty_le: float = TY_LE_TOP) -> list:
    """Nhóm 20% điểm cao nhất: k = 20% số mã được xếp hạng; chọn k mã điểm cao nhất trong các mã hợp hồ sơ."""
    co = bx[bx["diem"].notna()]
    if co.empty:
        return []
    k = max(1, int(round(len(co) * ty_le)))
    if "qua_ho_so" in co:
        co = co[co["qua_ho_so"].astype(bool)]
    return list(co.sort_values("diem", ascending=False).index[:k])


def so_sanh_top(cu, moi) -> tuple:
    """(mới vào, vừa rời) giữ thứ tự của danh sách."""
    cu, moi = list(cu), list(moi)
    return [m for m in moi if m not in set(cu)], [m for m in cu if m not in set(moi)]


def tieu_chi_manh_nhat(r: pd.Series) -> str:
    diem = {k: r.get(f"s_{k}") for k in TEN_TC if pd.notna(r.get(f"s_{k}"))}
    if not diem:
        return ""
    k = max(diem, key=diem.get)
    return f"{TEN_TC[k]} {diem[k]:.0f}"


def bien_do_thuc_te(cao_thap: pd.DataFrame, goc: pd.Series) -> pd.DataFrame:
    """lên = cao/gốc − 1, xuống = 1 − thấp/gốc, b = max(lên, xuống)."""
    d = cao_thap.join(goc.rename("goc"), how="inner")
    d = d[d["goc"] > 0]
    d["len"] = d["cao"] / d["goc"] - 1
    d["xuong"] = 1 - d["thap"] / d["goc"]
    d["b"] = d[["len", "xuong"]].max(axis=1)
    return d[["len", "xuong", "b"]]


def ngoai_khoang(bd: pd.DataFrame, b_hat: pd.Series) -> tuple:
    """(bảng mã đã vượt b̂ xếp theo mức vượt, tỷ lệ vượt, số mã có dự báo). bd có cột b (và len, xuong nếu có)."""
    d = bd.join(b_hat.rename("b_hat"), how="inner")
    d = d[d["b_hat"].notna() & (d["b_hat"] > 0)]
    if d.empty:
        return d.assign(vuot=pd.Series(dtype=float)), np.nan, 0
    d["vuot"] = d["b"] / d["b_hat"]
    v = d[d["b"] > d["b_hat"]].sort_values("vuot", ascending=False)
    return v, float((d["b"] > d["b_hat"]).mean()), len(d)
