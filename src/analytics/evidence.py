"""Bằng chứng hiển thị trên web - TÍNH LẠI từ dữ liệu mới nhất mỗi lần web mở,
không chép số từ báo cáo."""
import numpy as np
import pandas as pd

from src import config
from src.analytics import backtest as bt
from src.analytics import kiem_dinh as kd


def du_bao_rui_ro(nt: dict, mask: pd.DataFrame = None) -> pd.DataFrame:
    """Dự báo rủi ro tuần tới tại phiên mới nhất (EWMA λ=0,94, quy ra năm) và mức cảnh báo tương đối
    trong rổ: 1/3 cao nhất = Cao, 1/3 giữa = Trung bình, 1/3 thấp nhất = Thấp."""
    ewma = kd.ewma_vol(nt["_ret"])
    ngay = ewma.dropna(how="all").index[-1]
    s = (ewma.loc[ngay] * np.sqrt(config.SO_PHIEN_MOT_NAM)).dropna()
    df = pd.DataFrame({"rui_ro_du_bao_nam": s})
    df["vol20_nam"] = nt["rui_ro"].loc[ngay].reindex(df.index)
    hang = df["rui_ro_du_bao_nam"].rank(pct=True)
    df["muc"] = np.select([hang > 2 / 3, hang > 1 / 3], ["Cao", "Trung bình"], "Thấp")
    df = df.sort_values("rui_ro_du_bao_nam", ascending=False)
    df.attrs["ngay"] = ngay
    return df


def bang_chung_h2(nt: dict, lich: list) -> dict:
    vol20 = nt["rui_ro"] / np.sqrt(config.SO_PHIEN_MOT_NAM)
    h2 = kd.kiem_dinh_h2(nt["_ret"], vol20, lich)
    trong, ngoai = bt.chia_mau(h2)
    tk = bt.thong_ke_ic(ngoai["ic_ewma"])
    return {
        "chi_tiet": h2, "ngoai_mau": ngoai, "trong_mau": trong,
        "ic_ngoai_mau": tk["ic_tb"], "t_ngoai_mau": tk["t_stat"],
        "so_tuan_ngoai_mau": tk["so_ky"],
        "so_tuan_dung_chieu": int((ngoai["ic_ewma"] > 0).sum()),
        "trung_top5": ngoai["trung_top5_ewma"].mean(),
        "ngau_nhien_top5": (25 / ngoai["so_ma_ewma"]).mean(),
        "ic_trong_mau": bt.thong_ke_ic(trong["ic_ewma"])["ic_tb"],
        "nguon": phan_tich_nguon_h2(nt["_ret"], lich),
    }


def phan_tich_nguon_h2(ret: pd.DataFrame, lich: list, H: int = config.CHU_KY_TAI_CAN_BANG) -> dict:
    """PHÂN TÍCH BỔ SUNG (không phải giả thuyết đăng ký trước): khả năng dự báo rủi ro đến từ đâu?
    - IC của độ biến động DÀI HẠN (toàn bộ lịch sử đến t): phần do rủi ro tương đối giữa các mã bền vững.
    - IC của tỷ số EWMA / dài hạn với tỷ số thực tế / dài hạn: phần do biến động tập trung theo cụm thời gian
      (đã loại bỏ mức rủi ro riêng của từng mã)."""
    ewma = kd.ewma_vol(ret)
    dai_han = ret.expanding(min_periods=60).std()
    co = dai_han.dropna(how="all").index
    if len(co) == 0:
        return {}
    i = lich.index(co[0])
    ic_dh, ic_tl, ic_ew = [], [], []
    while i + H < len(lich):
        t = lich[i]
        w = ret.loc[lich[i + 1]:lich[i + H]]
        thuc = w.std().where(w.notna().sum() >= H - 1)
        ic_dh.append(bt.spearman(dai_han.loc[t], thuc))
        ic_ew.append(bt.spearman(ewma.loc[t], thuc))
        ic_tl.append(bt.spearman(ewma.loc[t] / dai_han.loc[t], thuc / dai_han.loc[t]))
        i += H
    tk = {k: bt.thong_ke_ic(pd.Series(v)) for k, v in [("ewma", ic_ew), ("dai_han", ic_dh), ("ty_le", ic_tl)]}
    return {"ic_ewma": tk["ewma"]["ic_tb"], "ic_dai_han": tk["dai_han"]["ic_tb"],
            "ic_cum": tk["ty_le"]["ic_tb"], "t_cum": tk["ty_le"]["t_stat"], "so_ky": tk["ewma"]["so_ky"]}


def bang_chung_v1(close, diem, chi_so, lich) -> dict:
    kq = bt.chay_backtest(close, diem, chi_so, lich)
    trong, ngoai = bt.chia_mau(kq)
    return {"chi_tiet": kq, "toan_ky": bt.tom_tat(kq), "trong_mau": bt.tom_tat(trong),
            "ngoai_mau": bt.tom_tat(ngoai)}


def bang_chung_h4(nt: dict, diem: pd.DataFrame, close: pd.DataFrame, lich: list, so_ma: int) -> dict:
    """H4 (đăng ký trước, docs/ke_hoach_kiem_dinh_H4.md): áp NGUYÊN mô hình lên các mã ngoài VN30.
    H4a: IC của điểm 5 nhân tố với lợi suất 5 phiên tới; mô tả thêm nhóm 20% cao nhất / thấp nhất.
    H4b: IC của EWMA với rủi ro thực tế 5 phiên tới; trùng nhóm 20% rủi ro nhất."""
    if so_ma < 50:
        return {"du_du_lieu": False, "so_ma": so_ma}
    kq = bt.chay_backtest(close, diem, pd.Series(dtype=float), lich, top_n=0.2)
    vol20 = nt["rui_ro"] / np.sqrt(config.SO_PHIEN_MOT_NAM)
    h2 = kd.kiem_dinh_h2(nt["_ret"], vol20, lich, so_top=0.2)
    if kq.empty and h2.empty:
        return {"du_du_lieu": False, "so_ma": so_ma}
    kq_rong = {"ic_tb": np.nan, "t_stat": np.nan, "so_ky": 0}
    a_du = len(kq) >= 10                     # quy tắc định trước: < 10 kỳ đủ điều kiện -> "không đủ dữ liệu"
    if not kq.empty:
        _, cuoi = bt.chia_mau(kq)
        tk_a, tk_a_cuoi = bt.thong_ke_ic(kq["ic"]), bt.thong_ke_ic(cuoi["ic"])
        chenh = kq["top"] - kq["bottom"]
        chenh_t = float(chenh.mean() / (chenh.std() / np.sqrt(len(chenh)))) if len(chenh) > 1 and chenh.std() > 0 else np.nan
    else:
        tk_a, tk_a_cuoi, chenh, chenh_t = kq_rong, kq_rong, pd.Series(dtype=float), np.nan
    if not h2.empty:
        dau, sau = bt.chia_mau(h2)
        tk_b_dau, tk_b_sau = bt.thong_ke_ic(dau["ic_ewma"]), bt.thong_ke_ic(sau["ic_ewma"])
    else:
        tk_b_dau = tk_b_sau = kq_rong
    return {
        "du_du_lieu": True, "so_ma": so_ma, "so_ma_tb_moi_ky": float(kq["so_ma"].mean()) if not kq.empty else 0.0,
        "a": tk_a, "a_cuoi": tk_a_cuoi, "a_du": a_du, "so_ky_a": len(kq),
        "a_dat": bool(a_du and tk_a["ic_tb"] > 0 and tk_a["t_stat"] >= 2),
        "chenh_nhom_tb": float(chenh.mean()) if len(chenh) else np.nan, "chenh_nhom_t": chenh_t,
        "nhom_cao_sau_phi_tb": float(kq["top_sau_phi"].mean()) if not kq.empty else np.nan,
        "ca_ro_tb": float(kq["ca_ro"].mean()) if not kq.empty else np.nan,
        "b_dau": tk_b_dau, "b_sau": tk_b_sau,
        "b_dat": bool(tk_b_dau["ic_tb"] > 0 and tk_b_dau["t_stat"] >= 2 and tk_b_sau["ic_tb"] > 0 and tk_b_sau["t_stat"] >= 2),
        "trung_nhom": float(h2["trung_top5_ewma"].mean()) if not h2.empty else np.nan,
        "co_nhom": float(h2["so_top_ewma"].mean()) if not h2.empty else np.nan,
        "ngau_nhien_nhom": float((h2["so_top_ewma"] ** 2 / h2["so_ma_ewma"]).mean()) if not h2.empty else np.nan,
        "chi_tiet_a": kq, "chi_tiet_b": h2,
    }
