"""Kiểm thử bộ ghi dữ liệu trong phiên. Thông điệp mô phỏng có cùng cấu trúc với thông điệp
THẬT nhận được ngày 17/11/2026 (FPT, HPG)."""
import time
from dataclasses import dataclass, field

from src.data.intraday import BoGhi, chuan_hoa_thoi_gian, ket_noi_intraday, phan_tich_thong_diep


@dataclass
class QuoteMessage:
    trading_time: str
    symbol: str
    bid_prices: list = field(default_factory=list)
    bid_volumes: list = field(default_factory=list)
    ask_prices: list = field(default_factory=list)
    ask_volumes: list = field(default_factory=list)


@dataclass
class TradeMessage:
    trading_time: str
    symbol: str
    price: float
    quantity: float
    side: str
    total_volume: float
    open: float = 0
    high: float = 0
    low: float = 0
    avg: float = 0


Q_FPT = QuoteMessage("2026/11/17 10:43:08", "FPT", [49350, 49300, 49250, 0], [88500, 181300, 102700, 0],
                     [49400, 49450, 49500, 0], [4000, 79000, 91200, 0])
T_HPG = TradeMessage("2026/11/17 10:43:11.136", "HPG", 20950, 300, "B", 4534200, 20950, 21000, 20900, 20929.47)


def test_thoi_gian_gio_viet_nam():
    assert chuan_hoa_thoi_gian("2026/11/17 10:43:08") == "2026-11-17T10:43:08.000+07:00"
    assert chuan_hoa_thoi_gian("2026/11/17 10:43:11.136") == "2026-11-17T10:43:11.136+07:00"


def test_phan_tich_quote_va_trade():
    bang, d = phan_tich_thong_diep(Q_FPT)
    assert bang == "quotes" and d["bid1"] == 49350 and d["askv1"] == 4000 and d["bidv3"] == 102700
    bang, d = phan_tich_thong_diep(T_HPG)
    assert bang == "trades" and d["side"] == "B" and d["total_volume"] == 4534200


def test_loai_thong_diep_bat_thuong():
    xau = QuoteMessage("2026/11/17 10:43:08", "FPT", [49500, 0, 0], [1, 0, 0], [49400, 0, 0], [1, 0, 0])
    assert phan_tich_thong_diep(xau) == (None, "gia_mua_>=_gia_ban")
    assert phan_tich_thong_diep(TradeMessage("2026/11/17 10:00:00", "HPG", 0, 100, "B", 1))[0] is None
    assert phan_tich_thong_diep({"method": "subscribe"}) == (None, "thong_diep_he_thong")


def test_bo_ghi_chong_trung_khi_ket_noi_lai():
    conn = ket_noi_intraday(":memory:")
    bg = BoGhi(conn)
    bg.bat_dau()
    for _ in range(3):                 # cùng một lệnh khớp gửi lại 3 lần (do kết nối lại)
        bg.nhan(T_HPG)
    bg.nhan(Q_FPT)
    bg.su_kien("connected")
    time.sleep(1.3)
    bg.dung()
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM stream_events").fetchone()[0] >= 1


def test_bo_ghi_chi_ghi_co_phieu_trong_pham_vi():
    """subscribe_board HOSE nhận cả chứng quyền/ETF: chỉ ghi các mã cổ phiếu trong danh sách."""
    conn = ket_noi_intraday(":memory:")
    bg = BoGhi(conn, ma_chi_tiet=set(), ma_hop_le={"HPG"})
    bg.nhan(TradeMessage("2026/11/17 10:43:01", "HPG", 20950, 300, "B", 4_534_200))
    bg.nhan(TradeMessage("2026/11/17 10:43:01", "CHPG2401", 1200, 300, "B", 5_000))
    bg._ghi_lo()
    assert [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM trade_minute")] == ["HPG"]


def test_nen_phut_va_chong_trung_theo_kl_luy_ke():
    conn = ket_noi_intraday(":memory:")
    bg = BoGhi(conn, ma_chi_tiet={"FPT"})
    t1 = TradeMessage("2026/11/17 10:43:01", "HPG", 20950, 300, "B", 4_534_200)
    t2 = TradeMessage("2026/11/17 10:43:30", "HPG", 21000, 100, "S", 4_534_300)
    t3 = TradeMessage("2026/11/17 10:44:05", "HPG", 20900, 200, "B", 4_534_500)
    for m in (t1, t2, t1, t3):            # t1 bị gửi lại (kết nối lại) -> không cộng 2 lần
        bg.nhan(m)
    bg._ghi_lo()
    n = conn.execute("SELECT open, high, low, close, volume, buy_volume, sell_volume, total_volume "
                     "FROM trade_minute WHERE symbol='HPG' AND minute='2026-11-17T10:43'").fetchone()
    assert n == (20950, 21000, 20950, 21000, 400, 300, 100, 4_534_300)
    assert conn.execute("SELECT volume FROM trade_minute WHERE minute='2026-11-17T10:44'").fetchone()[0] == 200
    # HPG không thuộc nhóm chi tiết -> không có trong bảng trades từng lệnh
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 0


@dataclass
class ForeignRoomMessage:
    trading_time: str
    symbol: str
    total_room: float
    current_room: float
    buy_quantity: float
    buy_value: float
    sell_quantity: float
    sell_value: float


def test_room_va_so_lenh_moi_nhat_cho_moi_ma():
    """Mã ngoài nhóm chi tiết vẫn có trạng thái mới nhất (sổ lệnh, room) và sổ lệnh cuối mỗi phút."""
    conn = ket_noi_intraday(":memory:")
    bg = BoGhi(conn, ma_chi_tiet=set())
    bg.nhan(ForeignRoomMessage("2026/11/17 10:43:00", "HPG", 4137052614, 2292789000, 667301, 13968320950, 750800, 15713070000))
    bg.nhan(Q_FPT)
    bg._ghi_lo()
    assert conn.execute("SELECT current_room FROM room_latest WHERE symbol='HPG'").fetchone()[0] == 2292789000
    assert conn.execute("SELECT bidv1 FROM quote_latest WHERE symbol='FPT'").fetchone()[0] == 88500
    assert conn.execute("SELECT minute FROM quote_minute WHERE symbol='FPT'").fetchone()[0] == "2026-11-17T10:43"
    assert conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 0          # không lưu chi tiết


def test_so_lenh_du_phong_tu_du_lieu_phien_ban_cu():
    """Dữ liệu ghi bằng phiên bản cũ (chỉ có quotes/trades): bảng giá vẫn có sổ lệnh cuối cùng của mã."""
    import pandas as pd
    from src.data.intraday import dung_bang_phut_tu_du_lieu_cu
    from src.finance import realtime as rt
    conn = ket_noi_intraday(":memory:")
    bg = BoGhi(conn)                       # ghi chi tiết như phiên bản cũ
    bg.nhan(Q_FPT)
    bg._ghi_lo()
    conn.execute("DELETE FROM quote_latest")
    conn.execute("DELETE FROM quote_minute")
    conn.commit()
    dung_bang_phut_tu_du_lieu_cu(conn)
    q = rt.doc_so_lenh_moi_nhat(conn, "2026-11-17")
    assert list(q["symbol"]) == ["FPT"] and q["bid1"].iloc[0] == 49350


def test_bang_gia_dien_so_lieu_cuoi_ngay_khi_khong_co_trong_phien():
    import pandas as pd
    from datetime import datetime
    from src.finance import realtime as rt
    rong = pd.DataFrame()
    cuoi = pd.DataFrame({"close": [13600.0], "match_volume": [7e6], "match_value": [95e9], "high": [13700.0],
                         "low": [13400.0], "foreign_buy_volume": [1000.0], "foreign_sell_volume": [500.0],
                         "foreign_room_remain": [-5.0], "foreign_room_total": [100.0]}, index=pd.Index(["CII"], name="symbol"))
    df = rt.bang_gia(rong, rong, rong, pd.Series({"CII": 13450.0, "ABC": 10000.0}), pd.DataFrame(columns=["ceil", "floor"]),
                     pd.Series({"CII": 168e9}), datetime(2026, 11, 17, 15), ["CII", "ABC"], {"CII": "HOSE", "ABC": "HNX"},
                     cuoi_ngay=cuoi).set_index("symbol")
    assert df.loc["CII", "nguon"] == "cuoi_ngay" and df.loc["CII", "price"] == 13600
    assert abs(df.loc["CII", "gt_khop_ty"] - 95) < 1e-9 and df.loc["CII", "room"] == 0     # room âm -> hết room
    assert pd.isna(df.loc["CII"].get("b1", float("nan")))                                     # không tự điền sổ lệnh
    assert df.loc["ABC", "nguon"] == "" and pd.isna(df.loc["ABC"].get("price", float("nan")))


def test_nen_phut_rest_khong_doan_gio_va_quy_doi_don_vi():
    from src.data.nen_phut_rest import phan_tich_nen
    n = phan_tich_nen([{"tradingDate": "2026-11-17 09:15:00", "open": "13.50", "high": "13.55", "low": "13.45",
                        "close": "13.50", "volume": "10000"}], 13600)
    assert n["minute"].iloc[0] == "2026-11-17T09:15" and n["close"].iloc[0] == 13500
    assert n["buy_volume"].isna().all()                                   # REST không có bên chủ động -> để trống
    assert phan_tich_nen([{"tradingDate": "2026-11-17", "close": "13.6"}], 13600).empty   # chỉ có ngày -> không đoán giờ


def test_bo_sung_nen_khong_ghi_de_websocket():
    import pandas as pd
    from src.data.nen_phut_rest import bo_sung_nen_phut, ma_can_bo_sung
    conn = ket_noi_intraday(":memory:")
    bg = BoGhi(conn)
    bg.nhan(T_HPG)
    bg._ghi_lo()
    assert ma_can_bo_sung(conn, "2026-11-17", ["HPG", "CII"]) == ["HPG", "CII"]    # HPG bắt đầu ghi lúc 10:43 -> thiếu

    class Client:
        def ohlc(self, ma, tu, den, khung):
            return [{"tradingDate": "2026-11-17 10:43:00", "close": "21.00", "volume": "1"},
                    {"tradingDate": "2026-11-17 09:15:00", "close": "20.90", "volume": "5"}]
    kq = bo_sung_nen_phut(Client(), conn, "2026-11-17", ["HPG"], {"HPG": 20950})
    assert kq["so_ma"] == 1
    gia = dict(conn.execute("SELECT minute, close FROM trade_minute WHERE symbol='HPG'").fetchall())
    assert gia["2026-11-17T10:43"] == 20950          # phút đã có từ WebSocket giữ nguyên
    assert gia["2026-11-17T09:15"] == 20900          # phút còn thiếu được bổ sung


def test_chi_so_nen_ngay_va_tom_tat():
    import pandas as pd
    from src.data.chi_so import phan_tich_nen_ngay, tom_tat_chi_so
    d = phan_tich_nen_ngay([{"tradingDate": "2026/11/17 00:00:00", "close": "1726.72", "volume": "636279717", "value": "14961453000000"},
                            {"tradingDate": "2026/11/14 00:00:00", "close": "1736.89", "volume": "1", "value": "1"}])
    assert list(d["trading_date"]) == ["2026-11-14", "2026-11-17"] and d["close"].iloc[-1] == 1726.72   # chỉ số: không quy đổi
    t = tom_tat_chi_so(d.assign(ten="VNINDEX"), pd.DataFrame())
    assert abs(t["doi"] - (1726.72 - 1736.89)) < 1e-9 and abs(t["gt"] / 1e9 - 14961.453) < 1e-6


def test_nhap_so_lenh_chi_thay_khi_moi_hon(tmp_path):
    """Logic nhập sổ lệnh cuối phiên: bản trong tệp chỉ thay bản trên máy khi mới hơn."""
    import sqlite3
    from src.data.intraday import ket_noi_intraday
    may = ket_noi_intraday(tmp_path / "may.db")
    tep = ket_noi_intraday(tmp_path / "tep.db")
    may.execute("INSERT INTO quote_latest (symbol, trading_time, bid1) VALUES ('AAA', '2026-11-18T14:45:00', 1)")
    may.execute("INSERT INTO quote_latest (symbol, trading_time, bid1) VALUES ('BBB', '2026-11-17T14:45:00', 1)")
    tep.execute("INSERT INTO quote_latest (symbol, trading_time, bid1) VALUES ('AAA', '2026-11-17T14:45:00', 2)")
    tep.execute("INSERT INTO quote_latest (symbol, trading_time, bid1) VALUES ('BBB', '2026-11-18T14:45:00', 2)")
    tep.execute("INSERT INTO quote_latest (symbol, trading_time, bid1) VALUES ('CCC', '2026-11-18T14:45:00', 2)")
    may.commit(); tep.commit(); tep.close()
    may.execute(f"ATTACH DATABASE '{(tmp_path / 'tep.db').as_posix()}' AS moi")
    may.execute("INSERT OR REPLACE INTO main.quote_latest (symbol, trading_time, bid1) SELECT symbol, trading_time, bid1 "
                "FROM moi.quote_latest AS m WHERE NOT EXISTS (SELECT 1 FROM main.quote_latest AS l "
                "WHERE l.symbol = m.symbol AND l.trading_time >= m.trading_time)")
    kq = dict(may.execute("SELECT symbol, bid1 FROM quote_latest").fetchall())
    assert kq == {"AAA": 1, "BBB": 2, "CCC": 2}


def test_room_ten_lop_khac_va_ten_truong_khac():
    """Thư viện SSI đặt tên lớp/thuộc tính room khác dự kiến vẫn đọc được; không đọc được thì bỏ qua có lý do."""
    from src.data.intraday import phan_tich_thong_diep

    class RoomMessage:
        symbol, trading_time = "FPT", "2026/11/23 09:40:00"
        total_room, remain_room, buy_volume, sell_volume = 100.0, 40.0, 1200.0, 300.0
    bang, d = phan_tich_thong_diep(RoomMessage())
    assert bang == "rooms" and d["current_room"] == 40.0 and d["buy_quantity"] == 1200.0 and d["sell_quantity"] == 300.0

    class ForeignRoomMessage:
        symbol, trading_time = "FPT", "2026/11/23 09:40:00"
        abc = 1
    assert phan_tich_thong_diep(ForeignRoomMessage()) == (None, "room_khong_doc_duoc_truong")


def test_dang_ky_room_rieng():
    from src.data.intraday import dang_ky_toan_san
    goi = []

    class S:
        def subscribe_board(self, b): goi.append(("board", b))
        def subscribe_symbol(self, ds): goi.append(("sym", len(ds)))
        def subscribe_foreign_room(self, ds): goi.append(("room", len(ds)))
    su_kien = []
    cach = dang_ky_toan_san(S(), [f"M{i}" for i in range(250)], lambda a, b: su_kien.append((a, b)))
    assert [g for g in goi if g[0] == "room"] == [("room", 100), ("room", 100), ("room", 50)]
    assert "subscribe_foreign_room 250 mã" in cach and su_kien[-1][0] == "subscribe_room"
