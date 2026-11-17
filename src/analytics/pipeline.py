"""Gom các bước: đọc CSDL -> nhân tố -> điểm -> backtest. Dùng chung cho script và web."""
import pandas as pd

from src import config
from src.data import storage
from src.finance.factors import tao_bang, tinh_nhan_to
from src.finance.scoring import tinh_diem


def doc_du_lieu(conn) -> dict:
    stock = storage.doc_bang(conn, "stock_daily")
    market = storage.doc_bang(conn, "market_daily").sort_values("trading_date")
    index = storage.doc_bang(conn, "index_daily").sort_values("trading_date")
    universe = storage.doc_bang(conn, "universe")
    # Chỉ xếp hạng các mã thuộc rổ hiện tại
    if not universe.empty:
        stock = stock[stock["symbol"].isin(universe["symbol"])]
    lich = sorted(market["trading_date"].unique())
    return {"stock": stock, "market": market, "index": index, "universe": universe, "lich": lich}


def tinh_toan(du_lieu: dict, trong_so: dict, nguong_adtv: float = config.NGUONG_ADTV_TOI_THIEU) -> dict:
    bang = tao_bang(du_lieu["stock"], du_lieu["lich"])
    nt = tinh_nhan_to(bang)
    kq = tinh_diem(nt, trong_so, nguong_adtv)
    chi_so = du_lieu["index"].set_index("trading_date")["close"]
    return {"bang": bang, "nt": nt, "kq": kq, "chi_so": chi_so}
