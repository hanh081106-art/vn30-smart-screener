"""Gom các bước: đọc CSDL -> nhân tố -> điểm. Dùng chung cho script và web.

Phạm vi (pham_vi), chỉ cổ phiếu HOSE:
- "TOAN_BO"    : toàn bộ cổ phiếu HOSE (chỉ để xem, ví dụ bảng giá)
- "VN30"       : 30 mã VN30 - nhóm xếp hạng 1
- "NGOAI_VN30" : HOSE trừ VN30 - nhóm xếp hạng 2
Hai nhóm xếp hạng được chấm điểm RIÊNG (chuẩn hóa trong chính nhóm), không trộn với nhau.
Với CSDL cũ chỉ có VN30, "TOAN_BO" tự quay về VN30.
"""
import pandas as pd

from src import config
from src.data import storage
from src.finance.factors import tao_bang, tinh_nhan_to
from src.finance.scoring import tinh_diem


def danh_muc_ma(universe: pd.DataFrame) -> pd.DataFrame:
    """Một dòng mỗi mã HOSE: tên, ngành, có thuộc VN30 không."""
    if universe.empty:
        return pd.DataFrame(columns=["symbol", "company_name", "icb_name", "board", "la_vn30"])
    vn30 = set(universe.loc[universe["index_code"] == config.CHI_SO_MAC_DINH, "symbol"])
    toan_bo = universe[universe["index_code"] == config.MA_TOAN_BO]
    goc = toan_bo if not toan_bo.empty else universe[universe["index_code"] == config.CHI_SO_MAC_DINH]
    dm = goc.drop_duplicates("symbol")[["symbol", "company_name", "icb_name", "board"]].copy()
    dm["board"] = dm["board"].fillna(config.SAN_MAC_DINH)
    dm = dm[dm["board"] == config.SAN_MAC_DINH]            # CSDL của phiên bản cũ có thể còn mã HNX/UPCoM
    dm["icb_name"] = dm["icb_name"].fillna("Chưa phân ngành")
    dm["la_vn30"] = dm["symbol"].isin(vn30)
    return dm.sort_values("symbol").reset_index(drop=True)


def doc_du_lieu(conn, pham_vi: str = config.MA_TOAN_BO) -> dict:
    universe = storage.doc_bang(conn, "universe")
    dm = danh_muc_ma(universe)
    stock = storage.doc_bang(conn, "stock_daily")
    if not dm.empty:
        stock = stock[stock["symbol"].isin(set(dm["symbol"]))].reset_index(drop=True)
    market_all = storage.doc_bang(conn, "market_daily").sort_values("trading_date")
    index = storage.doc_bang(conn, "index_daily").sort_values("trading_date")
    market = market_all[market_all["board"] == config.SAN_MAC_DINH].reset_index(drop=True)
    lich = sorted(market["trading_date"].unique())
    if not dm.empty and not stock.empty:          # ADTV20 tại phiên mới nhất (tỷ đồng) - dùng cho bộ lọc thanh khoản
        gan_day = stock[stock["trading_date"].isin(lich[-20:])]
        adtv = gan_day.groupby("symbol")["match_value"].sum() / max(len(lich[-20:]), 1) / 1e9
        dm = dm.assign(adtv_ty=dm["symbol"].map(adtv).fillna(0.0))
    toan_bo = {"stock": stock, "market": market, "index": index, "universe": universe,
               "danh_muc": dm.reset_index(drop=True), "lich": lich, "pham_vi": config.MA_TOAN_BO}
    return loc_theo_pham_vi(toan_bo, pham_vi)


def loc_theo_pham_vi(toan_bo: dict, pham_vi: str) -> dict:
    """Tách dữ liệu một phạm vi từ dữ liệu toàn sàn đã đọc (không đọc lại CSDL): TOAN_BO, VN30, NGOAI_VN30."""
    if pham_vi == config.MA_TOAN_BO or toan_bo["danh_muc"].empty:
        return toan_bo
    dm = toan_bo["danh_muc"]
    if pham_vi == "VN30":
        dm = dm[dm["la_vn30"]]
    elif pham_vi == "NGOAI_VN30":
        dm = dm[~dm["la_vn30"]]
    else:
        raise ValueError(f"Phạm vi không hợp lệ: {pham_vi}")
    kq = dict(toan_bo)
    kq["danh_muc"] = dm.reset_index(drop=True)
    kq["stock"] = toan_bo["stock"][toan_bo["stock"]["symbol"].isin(dm["symbol"])]
    kq["pham_vi"] = pham_vi
    return kq


def tinh_co_ban(du_lieu: dict) -> dict:
    """Bảng ngày x mã và nhân tố THÔ của mọi mã trong `du_lieu`. Nhân tố tính riêng từng mã theo chuỗi thời gian
    của chính mã đó, nên tính một lần cho toàn sàn rồi cắt theo nhóm (cat_nhom) cho kết quả y hệt tính riêng từng
    nhóm - nhanh hơn nhiều. Chỉ bước chuẩn hóa điểm (theo mặt cắt) mới phụ thuộc nhóm."""
    bang = tao_bang(du_lieu["stock"], du_lieu["lich"])
    return {"bang": bang, "nt": tinh_nhan_to(bang), "chi_so": du_lieu["index"].set_index("trading_date")["close"]}


def cat_nhom(co_ban: dict, cac_ma) -> dict:
    tap = set(cac_ma)
    cot = [c for c in co_ban["bang"]["close"].columns if c in tap]
    return {"bang": {k: v[cot] for k, v in co_ban["bang"].items()},
            "nt": {k: v[cot] for k, v in co_ban["nt"].items()}, "chi_so": co_ban["chi_so"]}


def tinh_nhom(co_ban: dict, cac_ma, trong_so: dict, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> dict:
    """Điểm của MỘT nhóm xếp hạng (chuẩn hóa z chỉ trong nhóm). Cùng cấu trúc kết quả với tinh_toan."""
    g = cat_nhom(co_ban, cac_ma)
    g["kq"] = tinh_diem(g["nt"], trong_so, nguong_adtv)
    g["nguong_adtv"] = nguong_adtv
    return g


def tinh_toan(du_lieu: dict, trong_so: dict, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> dict:
    bang = tao_bang(du_lieu["stock"], du_lieu["lich"])
    nt = tinh_nhan_to(bang)
    kq = tinh_diem(nt, trong_so, nguong_adtv)
    chi_so = du_lieu["index"].set_index("trading_date")["close"]
    return {"bang": bang, "nt": nt, "kq": kq, "chi_so": chi_so, "nguong_adtv": nguong_adtv}
