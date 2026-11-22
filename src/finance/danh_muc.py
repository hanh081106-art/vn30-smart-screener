"""Danh mục của tôi: soi các mã người dùng đang nắm giữ hoặc theo dõi bằng CHÍNH bộ lọc của web.

Không có mô hình mới. Mỗi mã dùng lại: điểm và hạng trong nhóm (4 tiêu chí, theo hồ sơ đang chọn), mức rủi ro dự báo
nửa phiên tới (mô hình biên độ đã kiểm chứng), thanh khoản bình quân 20 phiên (tiêu chí thanh khoản), ngành ICB.
- Giá trị nắm giữ so với thanh khoản bình quân: giá trị nắm giữ / giá trị giao dịch bình quân 20 phiên (không cần giả
  định mỗi phiên bán được bao nhiêu).
- Dao động dự kiến bằng tiền: Σ giá trị_i × b̂_i. Cộng thẳng như vậy là giả định các mã dao động cùng chiều, nên đây là
  mức thận trọng (cận trên), không phải dự báo lãi/lỗ.
"""
import numpy as np
import pandas as pd


def chuan_hoa_danh_muc(ds) -> list:
    """[{ma, so_luong}]: mã viết hoa, không trùng (giữ lần nhập cuối), số lượng nguyên dương hoặc None (chỉ theo dõi)."""
    kq = {}
    for d in ds or []:
        if isinstance(d, str):
            d = {"ma": d, "so_luong": None}
        ma = str(d.get("ma", "")).strip().upper()
        if not ma:
            continue
        sl = d.get("so_luong")
        try:
            sl = int(sl) if sl is not None and float(sl) > 0 else None
        except (TypeError, ValueError):
            sl = None
        kq[ma] = sl
    return [{"ma": m, "so_luong": s} for m, s in kq.items()]


def bang_danh_muc(ds: list, bx_theo_nhom: dict, nhom_cua_ma: pd.Series, nganh: pd.Series) -> pd.DataFrame:
    """Một dòng mỗi mã trong danh mục. bx_theo_nhom: {nhóm: bảng xếp hạng có cột gia, diem, hang, rui_ro, b_hat,
    qua_ho_so, adtv20_ty}."""
    dong = []
    for d in chuan_hoa_danh_muc(ds):
        ma, sl = d["ma"], d["so_luong"]
        g = nhom_cua_ma.get(ma)
        bx = bx_theo_nhom.get(g)
        r = bx.loc[ma] if bx is not None and ma in bx.index else None
        lay = (lambda c: r[c] if r is not None and c in r.index else np.nan)
        gia = lay("gia")
        gia_tri = sl * gia if sl and pd.notna(gia) else np.nan
        adtv = lay("adtv20_ty") * 1e9 if pd.notna(lay("adtv20_ty")) else np.nan
        b_hat = lay("b_hat")
        so_xep = int(bx["diem"].notna().sum()) if bx is not None else 0
        muc = lay("rui_ro")
        dong.append({
            "ma": ma, "nhom": g, "nganh": nganh.get(ma, ""), "so_luong": sl, "gia": gia, "gia_tri": gia_tri,
            "diem": lay("diem"), "hang": lay("hang"), "so_xep": so_xep,
            "rui_ro": None if (muc is None or (isinstance(muc, float) and pd.isna(muc))) else muc,
            "b_hat": b_hat, "qua_ho_so": bool(lay("qua_ho_so")) if r is not None else False,
            "ghi_chu": lay("ghi_chu") if r is not None else "không thuộc nhóm nào trên HOSE",
            "ty_le_adtv": gia_tri / adtv if pd.notna(gia_tri) and pd.notna(adtv) and adtv > 0 else np.nan,
            "dao_dong_tien": gia_tri * b_hat if pd.notna(gia_tri) and pd.notna(b_hat) else np.nan,
        })
    return pd.DataFrame(dong, columns=["ma", "nhom", "nganh", "so_luong", "gia", "gia_tri", "diem", "hang", "so_xep",
                                       "rui_ro", "b_hat", "qua_ho_so", "ghi_chu", "ty_le_adtv",
                                       "dao_dong_tien"])


def tong_hop_danh_muc(df: pd.DataFrame) -> dict:
    """Chỉ tính trên các mã đang nắm giữ (có số lượng và có giá)."""
    giu = df[df["gia_tri"].notna()]
    tong = float(giu["gia_tri"].sum()) if not giu.empty else 0.0
    co_db = giu[giu["dao_dong_tien"].notna()]
    ty_trong = (giu.groupby("nganh")["gia_tri"].sum() / tong).sort_values(ascending=False) if tong > 0 else pd.Series(dtype=float)
    return {
        "so_ma": len(df), "so_giu": len(giu), "so_theo_doi": int(df["so_luong"].isna().sum()),
        "tong_gia_tri": tong,
        "dao_dong_tien": float(co_db["dao_dong_tien"].sum()) if not co_db.empty else np.nan,
        "dao_dong_pct": float(co_db["dao_dong_tien"].sum() / tong) if tong > 0 and not co_db.empty else np.nan,
        "so_thieu_du_bao": int(len(giu) - len(co_db)),
        "ty_trong_nganh": ty_trong,
        # vượt giới hạn = đã có dự báo và mức rủi ro vượt giới hạn; mã chưa có dự báo đếm riêng (chưa biết, không phải vượt)
        "so_khong_hop": int((~df["qua_ho_so"] & df["rui_ro"].notna()).sum()),
        "so_chua_ro": int(df["rui_ro"].isna().sum()),
    }
