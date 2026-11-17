"""Bộ ghi dữ liệu trong phiên từ WebSocket SSI -> data/intraday.db

Đáp ứng yêu cầu đề (Mục 4): "ít nhất 01 luồng WebSocket có lưu trữ dữ liệu".
- Nhận 3 loại thông điệp: sổ lệnh (quote), lệnh khớp (trade), room khối ngoại (room).
- Callback của SDK chạy ở luồng riêng -> chỉ đẩy vào hàng đợi; một luồng ghi riêng lưu
  xuống SQLite mỗi giây (không làm nghẽn luồng nhận dữ liệu).
- Kiểm tra thông điệp bất thường (giá <= 0, giá mua >= giá bán...) -> không lưu, đếm và ghi log.
- Chống trùng khi kết nối lại: khóa duy nhất cho mỗi lệnh khớp / mỗi giây sổ lệnh.
- Ghi lại mọi sự kiện kết nối / mất kết nối / kết nối lại vào bảng stream_events.
"""
import logging
import queue
import sqlite3
import threading
from datetime import datetime

from src import config
from src.data.cleaning import VN_TZ, gio_viet_nam_hien_tai

log = logging.getLogger("intraday")
DB_INTRADAY = config.THU_MUC_DATA / "intraday.db"
SO_MUC_GIA = 3

_COT_QUOTE = ([f"bid{i}" for i in range(1, 4)] + [f"bidv{i}" for i in range(1, 4)] +
              [f"ask{i}" for i in range(1, 4)] + [f"askv{i}" for i in range(1, 4)])

_COT_QUOTE_SQL = ", ".join(c + " REAL" for c in _COT_QUOTE)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS quotes (
    symbol TEXT NOT NULL, trading_time TEXT NOT NULL, recv_time TEXT,
    {_COT_QUOTE_SQL},
    PRIMARY KEY (symbol, trading_time)          -- giữ trạng thái sổ lệnh cuối cùng của mỗi giây
);
CREATE TABLE IF NOT EXISTS trades (
    symbol TEXT NOT NULL, trading_time TEXT NOT NULL, recv_time TEXT,
    price REAL, quantity REAL, side TEXT, total_volume REAL,
    open REAL, high REAL, low REAL, avg REAL,
    UNIQUE (symbol, trading_time, total_volume) -- tổng KL lũy kế là duy nhất cho mỗi lệnh khớp
);
CREATE TABLE IF NOT EXISTS rooms (
    symbol TEXT NOT NULL, trading_time TEXT NOT NULL, recv_time TEXT,
    total_room REAL, current_room REAL, buy_quantity REAL, buy_value REAL,
    sell_quantity REAL, sell_value REAL,
    PRIMARY KEY (symbol, trading_time)
);
CREATE TABLE IF NOT EXISTS stream_events (
    recv_time TEXT, event TEXT, detail TEXT
);
"""


def ket_noi_intraday(duong_dan=None) -> sqlite3.Connection:
    duong_dan = duong_dan or DB_INTRADAY
    if str(duong_dan) != ":memory:":
        config.THU_MUC_DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(duong_dan), check_same_thread=False, timeout=30)
    conn.executescript(SCHEMA)
    return conn


def chuan_hoa_thoi_gian(s) -> str | None:
    """'2026/11/17 10:43:08.986' -> '2026-11-17T10:43:08.986+07:00' (giờ VN)."""
    if not s:
        return None
    s = str(s).strip()
    for dd in ("%Y/%m/%d %H:%M:%S.%f", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            t = datetime.strptime(s, dd).replace(tzinfo=VN_TZ)
            return t.isoformat(timespec="milliseconds")
        except ValueError:
            continue
    return None


def _so(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def phan_tich_thong_diep(msg, recv_time: str = None):
    """Chuyển 1 thông điệp của SDK thành (tên bảng, dict) hoặc (None, lý do bỏ qua)."""
    recv_time = recv_time or gio_viet_nam_hien_tai()
    loai = type(msg).__name__
    if isinstance(msg, dict):
        return None, "thong_diep_he_thong"
    symbol = (getattr(msg, "symbol", "") or "").upper()
    tt = chuan_hoa_thoi_gian(getattr(msg, "trading_time", None))
    if not symbol or not tt:
        return None, "thieu_ma_hoac_thoi_gian"

    if loai == "QuoteMessage":
        bp = list(getattr(msg, "bid_prices", []) or [])[:SO_MUC_GIA]
        bv = list(getattr(msg, "bid_volumes", []) or [])[:SO_MUC_GIA]
        ap = list(getattr(msg, "ask_prices", []) or [])[:SO_MUC_GIA]
        av = list(getattr(msg, "ask_volumes", []) or [])[:SO_MUC_GIA]
        if len(bp) < SO_MUC_GIA or len(ap) < SO_MUC_GIA:
            return None, "so_lenh_thieu_muc"
        b1, a1 = _so(bp[0]), _so(ap[0])
        # giá mua tốt nhất phải < giá bán tốt nhất (0 = chưa có lệnh ở mức đó, vẫn giữ)
        if b1 and a1 and b1 >= a1:
            return None, "gia_mua_>=_gia_ban"
        dong = {"symbol": symbol, "trading_time": tt, "recv_time": recv_time}
        for i in range(SO_MUC_GIA):
            dong[f"bid{i + 1}"], dong[f"bidv{i + 1}"] = _so(bp[i]), _so(bv[i])
            dong[f"ask{i + 1}"], dong[f"askv{i + 1}"] = _so(ap[i]), _so(av[i])
        if any(v is not None and v < 0 for k, v in dong.items() if k.startswith(("bidv", "askv"))):
            return None, "khoi_luong_am"
        return "quotes", dong

    if loai == "TradeMessage":
        gia, kl = _so(getattr(msg, "price", None)), _so(getattr(msg, "quantity", None))
        if not gia or gia <= 0 or kl is None or kl <= 0:
            return None, "lenh_khop_khong_hop_le"
        return "trades", {"symbol": symbol, "trading_time": tt, "recv_time": recv_time,
                          "price": gia, "quantity": kl, "side": getattr(msg, "side", None),
                          "total_volume": _so(getattr(msg, "total_volume", None)),
                          "open": _so(getattr(msg, "open", None)), "high": _so(getattr(msg, "high", None)),
                          "low": _so(getattr(msg, "low", None)), "avg": _so(getattr(msg, "avg", None))}

    if loai == "ForeignRoomMessage":
        return "rooms", {"symbol": symbol, "trading_time": tt, "recv_time": recv_time,
                         "total_room": _so(getattr(msg, "total_room", None)),
                         "current_room": _so(getattr(msg, "current_room", None)),
                         "buy_quantity": _so(getattr(msg, "buy_quantity", None)),
                         "buy_value": _so(getattr(msg, "buy_value", None)),
                         "sell_quantity": _so(getattr(msg, "sell_quantity", None)),
                         "sell_value": _so(getattr(msg, "sell_value", None))}
    return None, f"loai_khac:{loai}"


class BoGhi:
    """Nhận thông điệp (từ luồng của SDK) và ghi xuống SQLite theo lô mỗi giây."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.hang_doi = queue.Queue()
        self.dem = {"quotes": 0, "trades": 0, "rooms": 0, "bo_qua": 0}
        self.ly_do_bo_qua = {}
        self.lan_cuoi_nhan = None
        self._dung = threading.Event()
        self._luong = threading.Thread(target=self._vong_ghi, daemon=True)

    def bat_dau(self):
        self._luong.start()

    def nhan(self, msg):
        bang, dong = phan_tich_thong_diep(msg)
        if bang is None:
            if dong != "thong_diep_he_thong":
                self.dem["bo_qua"] += 1
                self.ly_do_bo_qua[dong] = self.ly_do_bo_qua.get(dong, 0) + 1
            return
        self.lan_cuoi_nhan = dong["recv_time"]
        self.hang_doi.put((bang, dong))

    def su_kien(self, ten: str, chi_tiet: str = ""):
        self.hang_doi.put(("stream_events", {"recv_time": gio_viet_nam_hien_tai(),
                                             "event": ten, "detail": chi_tiet[:500]}))

    def _ghi_lo(self):
        lo = {}
        while True:
            try:
                bang, dong = self.hang_doi.get_nowait()
            except queue.Empty:
                break
            lo.setdefault(bang, []).append(dong)
        for bang, cac_dong in lo.items():
            cot = list(cac_dong[0].keys())
            lenh = "INSERT OR REPLACE" if bang in ("quotes", "rooms") else "INSERT OR IGNORE"
            if bang == "stream_events":
                lenh = "INSERT"
            self.conn.executemany(
                f"{lenh} INTO {bang} ({', '.join(cot)}) VALUES ({', '.join('?' * len(cot))})",
                [tuple(d[c] for c in cot) for d in cac_dong])
            if bang in self.dem:
                self.dem[bang] += len(cac_dong)
        if lo:
            self.conn.commit()

    def _vong_ghi(self):
        while not self._dung.is_set():
            try:
                self._ghi_lo()
            except Exception as e:                       # không để luồng ghi chết âm thầm
                log.exception("Lỗi khi ghi dữ liệu trong phiên: %s", e)
            self._dung.wait(1.0)
        self._ghi_lo()

    def dung(self):
        self._dung.set()
        self._luong.join(timeout=5)
