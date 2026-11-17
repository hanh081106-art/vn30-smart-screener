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
    }


def bang_chung_v1(close, diem, chi_so, lich) -> dict:
    kq = bt.chay_backtest(close, diem, chi_so, lich)
    trong, ngoai = bt.chia_mau(kq)
    return {"chi_tiet": kq, "toan_ky": bt.tom_tat(kq), "trong_mau": bt.tom_tat(trong),
            "ngoai_mau": bt.tom_tat(ngoai)}
