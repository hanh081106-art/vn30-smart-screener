"""Gom các bước: đọc CSDL -> nhân tố -> điểm. Dùng chung cho script và web.

Phạm vi (pham_vi):
- "TOAN_BO"    : toàn bộ cổ phiếu HOSE + HNX + UPCoM (phạm vi của sản phẩm)
- "VN30"       : 30 mã VN30 (phạm vi của các kiểm định V1, H2, H3 đã đăng ký trước - giữ nguyên)
- "NGOAI_VN30" : HOSE + HNX trừ VN30 (phạm vi của kiểm định H4 đăng ký trước)
Với CSDL cũ chỉ có VN30, "TOAN_BO" tự quay về VN30.
"""
import pandas as pd

from src import config
from src.data import storage
from src.finance.factors import tao_bang, tinh_nhan_to
from src.finance.scoring import tinh_diem


def danh_muc_ma(universe: pd.DataFrame) -> pd.DataFrame:
    """Một dòng mỗi mã: tên, ngành, sàn, có thuộc VN30 không."""
    if universe.empty:
        return pd.DataFrame(columns=["symbol", "company_name", "icb_name", "board", "la_vn30"])
    vn30 = set(universe.loc[universe["index_code"] == config.CHI_SO_MAC_DINH, "symbol"])
    toan_bo = universe[universe["index_code"] == config.MA_TOAN_BO]
    goc = toan_bo if not toan_bo.empty else universe[universe["index_code"] == config.CHI_SO_MAC_DINH]
    dm = goc.drop_duplicates("symbol")[["symbol", "company_name", "icb_name", "board"]].copy()
    dm["board"] = dm["board"].fillna("HOSE")
    dm["icb_name"] = dm["icb_name"].fillna("Chưa phân ngành")
    dm["la_vn30"] = dm["symbol"].isin(vn30)
    for ma_nhom in config.NHOM_CHI_SO:            # cột nhom_VN30, nhom_VN100... (False nếu chưa tải được nhóm đó)
        dm[f"nhom_{ma_nhom}"] = dm["symbol"].isin(set(universe.loc[universe["index_code"] == ma_nhom, "symbol"]))
    # VN100 theo định nghĩa của HOSE = VN30 + VNMidcap. SSI không trả thành phần VN100 qua securitiesByBoard
    # (đã thử 17/11/2026: 0 mã) -> ghép từ hai rổ thành phần chính thức, chỉ khi cả hai đều có.
    if "VN100" in config.NHOM_CHI_SO and not dm["nhom_VN100"].any() and dm["nhom_VN30"].any() and dm.get("nhom_VNMID", pd.Series(False)).any():
        dm["nhom_VN100"] = dm["nhom_VN30"] | dm["nhom_VNMID"]
    return dm.sort_values("symbol").reset_index(drop=True)


def doc_du_lieu(conn, pham_vi: str = config.MA_TOAN_BO) -> dict:
    stock = storage.doc_bang(conn, "stock_daily")
    market_all = storage.doc_bang(conn, "market_daily").sort_values("trading_date")
    index = storage.doc_bang(conn, "index_daily").sort_values("trading_date")
    universe = storage.doc_bang(conn, "universe")
    dm = danh_muc_ma(universe)
    market = market_all[market_all["board"] == config.SAN_MAC_DINH].reset_index(drop=True)
    market_hnx = market_all[market_all["board"] == "HNX"].reset_index(drop=True)
    market_upcom = market_all[market_all["board"] == "UPCOM"].reset_index(drop=True)
    lich = sorted(market["trading_date"].unique())
    if not dm.empty and not stock.empty:          # ADTV20 tại phiên mới nhất (tỷ đồng) - dùng cho bộ lọc thanh khoản
        gan_day = stock[stock["trading_date"].isin(lich[-20:])]
        adtv = gan_day.groupby("symbol")["match_value"].sum() / max(len(lich[-20:]), 1) / 1e9
        dm = dm.assign(adtv_ty=dm["symbol"].map(adtv).fillna(0.0))
    toan_bo = {"stock": stock, "market": market, "market_hnx": market_hnx, "market_upcom": market_upcom,
               "index": index, "universe": universe, "danh_muc": dm.reset_index(drop=True), "lich": lich,
               "pham_vi": config.MA_TOAN_BO}
    return loc_theo_pham_vi(toan_bo, pham_vi)


def loc_theo_pham_vi(toan_bo: dict, pham_vi: str) -> dict:
    """Tách dữ liệu của một phạm vi từ dữ liệu toàn thị trường đã đọc (không đọc lại CSDL):
    - "TOAN_BO"   : toàn bộ cổ phiếu HOSE + HNX + UPCoM (phạm vi của sản phẩm)
    - "VN30"      : 30 mã VN30 (phạm vi V1-H3 đã đăng ký trước)
    - "NGOAI_VN30": HOSE + HNX trừ VN30 (H4 đã đăng ký trước, không gồm UPCoM)
    - "UPCOM"     : các mã UPCoM (H5 đã đăng ký trước)"""
    if pham_vi == config.MA_TOAN_BO or toan_bo["danh_muc"].empty:
        return toan_bo
    dm = toan_bo["danh_muc"]
    if pham_vi == "VN30":
        dm = dm[dm["la_vn30"]]
    elif pham_vi == "NGOAI_VN30":
        dm = dm[~dm["la_vn30"] & dm["board"].isin(config.SAN_KIEM_DINH_H4)]
    elif pham_vi == "UPCOM":
        dm = dm[dm["board"] == "UPCOM"]
    else:
        raise ValueError(f"Phạm vi không hợp lệ: {pham_vi}")
    kq = dict(toan_bo)
    kq["danh_muc"] = dm.reset_index(drop=True)
    kq["stock"] = toan_bo["stock"][toan_bo["stock"]["symbol"].isin(dm["symbol"])]
    kq["pham_vi"] = pham_vi
    return kq


def tinh_toan(du_lieu: dict, trong_so: dict, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> dict:
    bang = tao_bang(du_lieu["stock"], du_lieu["lich"])
    nt = tinh_nhan_to(bang)
    kq = tinh_diem(nt, trong_so, nguong_adtv)
    chi_so = du_lieu["index"].set_index("trading_date")["close"]
    return {"bang": bang, "nt": nt, "kq": kq, "chi_so": chi_so, "nguong_adtv": nguong_adtv}
