"""Bộ ghi dữ liệu trong phiên từ WebSocket SSI -> data/intraday.db

Đáp ứng yêu cầu đề (Mục 4): "ít nhất 01 luồng WebSocket có lưu trữ dữ liệu".
Phạm vi: cổ phiếu phổ thông HOSE (subscribe_board HOSE, lọc bỏ chứng quyền/ETF). Để dung lượng hợp lý:
- MỌI mã: nến 1 phút (trade_minute), sổ lệnh cuối mỗi phút (quote_minute), trạng thái mới nhất
  (quote_latest, room_latest) - đủ cho bảng giá và biểu đồ phút.
- Rổ VN30: thêm sổ lệnh từng giây (quotes), từng lệnh khớp (trades), room (rooms) - phục vụ kiểm định H1
  đã đăng ký trước.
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

import pandas as pd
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
CREATE TABLE IF NOT EXISTS quote_latest (
    symbol TEXT PRIMARY KEY, trading_time TEXT, recv_time TEXT,
    {_COT_QUOTE_SQL}
);
CREATE TABLE IF NOT EXISTS quote_minute (
    symbol TEXT NOT NULL, minute TEXT NOT NULL, trading_time TEXT,
    {_COT_QUOTE_SQL},
    PRIMARY KEY (symbol, minute)                -- trạng thái sổ lệnh cuối cùng của mỗi phút
);
CREATE TABLE IF NOT EXISTS trade_minute (
    symbol TEXT NOT NULL, minute TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL,
    volume REAL, buy_volume REAL, sell_volume REAL,      -- KL khớp trong phút; bên mua/bán chủ động
    total_volume REAL, avg REAL, day_high REAL, day_low REAL, last_qty REAL, last_time TEXT,
    PRIMARY KEY (symbol, minute)
);
CREATE TABLE IF NOT EXISTS room_latest (
    symbol TEXT PRIMARY KEY, trading_time TEXT,
    total_room REAL, current_room REAL, buy_quantity REAL, buy_value REAL, sell_quantity REAL, sell_value REAL
);
CREATE TABLE IF NOT EXISTS stream_events (
    recv_time TEXT, event TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_trade_minute_phut ON trade_minute (minute);   -- đọc theo ngày / mốc giờ cho nhanh
"""


def ket_noi_intraday(duong_dan=None) -> sqlite3.Connection:
    duong_dan = duong_dan or DB_INTRADAY
    if str(duong_dan) != ":memory:":
        config.THU_MUC_DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(duong_dan), check_same_thread=False, timeout=30)
    conn.executescript(SCHEMA)
    from src.data.chi_so import tao_bang as tao_bang_chi_so   # bảng chỉ số (nến ngày/phút lấy qua REST)
    tao_bang_chi_so(conn)
    from src.finance.du_bao import tao_bang as tao_bang_nua_phien   # tóm tắt nửa phiên (dự báo biên độ)
    tao_bang_nua_phien(conn)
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


def _lay_so(msg, *ten):
    """Số đầu tiên đọc được trong các tên thuộc tính gợi ý."""
    for t in ten:
        v = _so(getattr(msg, t, None))
        if v is not None:
            return v
    return None


def mo_ta_thong_diep(msg) -> str:
    """Tên lớp và các thuộc tính của một thông điệp (để chẩn đoán khi định dạng của thư viện SSI khác dự kiến)."""
    ten = sorted(k for k in dir(msg) if not k.startswith("_") and not callable(getattr(msg, k, None)))
    return f"{type(msg).__name__}: {', '.join(ten)[:400]}"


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

    if "room" in loai.lower():          # ForeignRoomMessage / RoomMessage... (tên lớp tùy phiên bản thư viện SSI)
        dong = {"symbol": symbol, "trading_time": tt, "recv_time": recv_time,
                "total_room": _lay_so(msg, "total_room", "total_foreign_room", "totalRoom"),
                "current_room": _lay_so(msg, "current_room", "remain_room", "currentRoom", "remain_foreign_room"),
                "buy_quantity": _lay_so(msg, "buy_quantity", "buy_volume", "foreign_buy_volume", "buyVol"),
                "buy_value": _lay_so(msg, "buy_value", "foreign_buy_value", "buyVal"),
                "sell_quantity": _lay_so(msg, "sell_quantity", "sell_volume", "foreign_sell_volume", "sellVol"),
                "sell_value": _lay_so(msg, "sell_value", "foreign_sell_value", "sellVal")}
        if all(dong[k] is None for k in ("total_room", "current_room", "buy_quantity", "sell_quantity")):
            return None, "room_khong_doc_duoc_truong"
        return "rooms", dong
    return None, f"loai_khac:{loai}"


def phut_cua(trading_time_iso: str) -> str:
    """'2026-11-17T10:43:08.986+07:00' -> '2026-11-17T10:43' (phút giờ VN)."""
    return trading_time_iso[:16]


class BoGhi:
    """Nhận thông điệp (luồng của SDK) và ghi xuống SQLite theo lô mỗi giây.

    ma_chi_tiet: tập mã được lưu chi tiết từng giây/từng lệnh (VN30, cho H1). Các mã còn lại chỉ lưu nến phút
    và trạng thái mới nhất. Chống trùng lệnh khớp khi kết nối lại: KL lũy kế (total_volume) của một mã chỉ tăng,
    nên lệnh có KL lũy kế <= mức đã ghi nhận là lệnh trùng và bị bỏ qua khi cộng vào nến phút."""

    def __init__(self, conn: sqlite3.Connection, ma_chi_tiet=None, ma_hop_le=None):
        self.conn = conn
        # ma_hop_le: chỉ ghi các mã này (cổ phiếu HOSE); None = ghi mọi mã nhận được
        self.ma_hop_le = set(ma_hop_le) if ma_hop_le else None
        self.ma_chi_tiet = set(ma_chi_tiet) if ma_chi_tiet is not None else None   # None = chi tiết cho mọi mã
        self.hang_doi = queue.Queue()
        self.dem = {"quotes": 0, "trades": 0, "rooms": 0, "nen_phut": 0, "bo_qua": 0}
        self.ly_do_bo_qua = {}
        self.lan_cuoi_nhan = None
        self._khoa = threading.Lock()
        self._quote_latest, self._quote_minute, self._room_latest, self._nen = {}, {}, {}, {}
        self._ban = {"quote_latest": set(), "quote_minute": set(), "room_latest": set(), "trade_minute": set()}
        self._kl_luy_ke = {}
        self._dung = threading.Event()
        self._luong = threading.Thread(target=self._vong_ghi, daemon=True)

    def bat_dau(self):
        self._luong.start()

    def _chi_tiet(self, ma):
        return self.ma_chi_tiet is None or ma in self.ma_chi_tiet

    def nhan(self, msg):
        bang, dong = phan_tich_thong_diep(msg)
        if bang is None:
            if dong != "thong_diep_he_thong":
                self.dem["bo_qua"] += 1
                self.ly_do_bo_qua[dong] = self.ly_do_bo_qua.get(dong, 0) + 1
                if self.ly_do_bo_qua[dong] == 1 and (dong.startswith("loai_khac") or dong.startswith("room_")):
                    self.su_kien("thong_diep_chua_doc", f"{dong} | {mo_ta_thong_diep(msg)}")   # ghi lại một lần
            return
        self.lan_cuoi_nhan = dong["recv_time"]
        ma, phut = dong["symbol"], phut_cua(dong["trading_time"])
        if self.ma_hop_le is not None and ma not in self.ma_hop_le:
            return                                       # chứng quyền, ETF... cùng sàn: không thuộc phạm vi
        with self._khoa:
            if bang == "quotes":
                self._quote_latest[ma] = dong
                self._ban["quote_latest"].add(ma)
                self._quote_minute[(ma, phut)] = {**{k: v for k, v in dong.items() if k != "recv_time"},
                                                  "minute": phut}
                self._ban["quote_minute"].add((ma, phut))
            elif bang == "rooms":
                self._room_latest[ma] = {k: v for k, v in dong.items() if k != "recv_time"}
                self._ban["room_latest"].add(ma)
            elif bang == "trades":
                self._cap_nhat_nen(ma, phut, dong)
        if self._chi_tiet(ma):
            self.hang_doi.put((bang, dong))

    def _cap_nhat_nen(self, ma, phut, d):
        tv = d.get("total_volume")
        if tv is not None:
            if tv <= self._kl_luy_ke.get(ma, -1):
                return                                   # lệnh trùng (gửi lại khi kết nối lại)
            self._kl_luy_ke[ma] = tv
        gia, kl = d["price"], d["quantity"]
        n = self._nen.get((ma, phut))
        if n is None:
            n = {"symbol": ma, "minute": phut, "open": gia, "high": gia, "low": gia, "close": gia,
                 "volume": 0.0, "buy_volume": 0.0, "sell_volume": 0.0}
            self._nen[(ma, phut)] = n
        n["high"], n["low"], n["close"] = max(n["high"], gia), min(n["low"], gia), gia
        n["volume"] += kl
        if d.get("side") == "B":
            n["buy_volume"] += kl
        elif d.get("side") == "S":
            n["sell_volume"] += kl
        n.update(total_volume=tv, avg=d.get("avg"), day_high=d.get("high"), day_low=d.get("low"),
                 last_qty=kl, last_time=d["trading_time"])
        self._ban["trade_minute"].add((ma, phut))

    def su_kien(self, ten: str, chi_tiet: str = ""):
        self.hang_doi.put(("stream_events", {"recv_time": gio_viet_nam_hien_tai(),
                                             "event": ten, "detail": chi_tiet[:500]}))

    def _ghi(self, bang, cac_dong, lenh):
        if not cac_dong:
            return
        cot = list(cac_dong[0].keys())
        self.conn.executemany(
            f"{lenh} INTO {bang} ({', '.join(cot)}) VALUES ({', '.join('?' * len(cot))})",
            [tuple(d.get(c) for c in cot) for d in cac_dong])

    def _ghi_lo(self):
        lo = {}
        while True:
            try:
                bang, dong = self.hang_doi.get_nowait()
            except queue.Empty:
                break
            lo.setdefault(bang, []).append(dong)
        with self._khoa:
            tong_hop = {
                "quote_latest": [self._quote_latest[k] for k in self._ban["quote_latest"]],
                "quote_minute": [self._quote_minute[k] for k in self._ban["quote_minute"]],
                "room_latest": [self._room_latest[k] for k in self._ban["room_latest"]],
                "trade_minute": [dict(self._nen[k]) for k in self._ban["trade_minute"]],
            }
            for k in self._ban:
                self._ban[k] = set()
            # dọn bộ nhớ: chỉ giữ nến / sổ lệnh của 3 phút gần nhất (phần cũ đã ghi xuống đĩa)
            if self._nen:
                moi_nhat = max(k[1] for k in self._nen)
                gioi_han = (pd.Timestamp(moi_nhat) - pd.Timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M")
                self._nen = {k: v for k, v in self._nen.items() if k[1] >= gioi_han}
                self._quote_minute = {k: v for k, v in self._quote_minute.items() if k[1] >= gioi_han}
        for bang, cac_dong in lo.items():
            lenh = {"quotes": "INSERT OR REPLACE", "rooms": "INSERT OR REPLACE",
                    "trades": "INSERT OR IGNORE", "stream_events": "INSERT"}[bang]
            self._ghi(bang, cac_dong, lenh)
            if bang in self.dem:
                self.dem[bang] += len(cac_dong)
        for bang, cac_dong in tong_hop.items():
            self._ghi(bang, cac_dong, "INSERT OR REPLACE")
        self.dem["nen_phut"] += len(tong_hop["trade_minute"])
        if lo or any(tong_hop.values()):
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


def dung_bang_phut_tu_du_lieu_cu(conn) -> int:
    """Dữ liệu ghi bằng phiên bản cũ (chỉ có quotes/trades của VN30): dựng nến phút và sổ lệnh cuối phút
    để giao diện mới hiển thị được. Chỉ dựng cho (mã, phút) chưa có trong bảng mới; không tạo dữ liệu mới."""
    t = pd.read_sql_query("""SELECT * FROM trades t WHERE NOT EXISTS (SELECT 1 FROM trade_minute m
                             WHERE m.symbol = t.symbol AND m.minute = substr(t.trading_time, 1, 16))""", conn)
    n = 0
    if not t.empty:
        t["minute"] = t["trading_time"].str[:16]
        t = t.sort_values(["symbol", "trading_time"])
        g = t.groupby(["symbol", "minute"])
        nen = pd.DataFrame({
            "open": g["price"].first(), "high": g["price"].max(), "low": g["price"].min(), "close": g["price"].last(),
            "volume": g["quantity"].sum(),
            "buy_volume": t[t["side"] == "B"].groupby(["symbol", "minute"])["quantity"].sum(),
            "sell_volume": t[t["side"] == "S"].groupby(["symbol", "minute"])["quantity"].sum(),
            "total_volume": g["total_volume"].last(), "avg": g["avg"].last(), "day_high": g["high"].last(),
            "day_low": g["low"].last(), "last_qty": g["quantity"].last(), "last_time": g["trading_time"].last(),
        }).fillna({"buy_volume": 0, "sell_volume": 0}).reset_index()
        nen.to_sql("trade_minute", conn, if_exists="append", index=False)
        n += len(nen)
    q = pd.read_sql_query("""SELECT * FROM quotes q WHERE NOT EXISTS (SELECT 1 FROM quote_minute m
                             WHERE m.symbol = q.symbol AND m.minute = substr(q.trading_time, 1, 16))""", conn)
    if not q.empty:
        q["minute"] = q["trading_time"].str[:16]
        cuoi = q.sort_values("trading_time").groupby(["symbol", "minute"]).tail(1)
        cuoi.drop(columns=["recv_time"]).to_sql("quote_minute", conn, if_exists="append", index=False)
        n += len(cuoi)
    conn.commit()
    return n


def dang_ky_toan_san(streaming, cac_ma_du_phong: list, ghi_su_kien=None) -> str:
    """Đăng ký nhận dữ liệu toàn sàn HOSE. Cách 1: subscribe_board (đã kiểm chứng 17/11/2026).
    Nếu lỗi: đăng ký theo danh sách mã, mỗi lần 100 mã."""
    import time as _t
    try:
        from ssi_sdk.enums import Board
        streaming.subscribe_board([Board.HOSE])
        cach = "subscribe_board HOSE"
    except Exception as e:                      # noqa: BLE001 - mọi lỗi đều chuyển sang cách dự phòng
        for i in range(0, len(cac_ma_du_phong), 100):
            streaming.subscribe_symbol(cac_ma_du_phong[i:i + 100])
            _t.sleep(0.3)
        cach = f"subscribe_symbol {len(cac_ma_du_phong)} mã (subscribe_board lỗi: {e!r})"
    if ghi_su_kien:
        ghi_su_kien("subscribe", cach)
    # Room khối ngoại không nằm trong gói "cả sàn": đăng ký riêng theo danh sách mã (mỗi lần 100 mã)
    ham = getattr(streaming, "subscribe_foreign_room", None) or getattr(streaming, "subscribe_symbol_room", None)
    if ham and cac_ma_du_phong:
        try:
            for i in range(0, len(cac_ma_du_phong), 100):
                ham(list(cac_ma_du_phong[i:i + 100]))
                _t.sleep(0.3)
            kq_room = f"{ham.__name__} {len(cac_ma_du_phong)} mã"
        except Exception as e:                  # noqa: BLE001 - không để lỗi room làm hỏng giá/sổ lệnh
            kq_room = f"lỗi đăng ký room: {e!r}"[:300]
    else:
        kq_room = "thư viện SSI không có hàm đăng ký room"
    if ghi_su_kien:
        ghi_su_kien("subscribe_room", kq_room)
    cach += f"; {kq_room}"
    return cach


def chi_giu_ma(conn, cac_ma, cac_chi_so) -> int:
    """Xóa dữ liệu trong phiên của mã/chỉ số ngoài phạm vi (HNX, UPCoM của phiên bản trước). Không làm gì nếu danh
    sách mã quá ngắn (chưa tải danh sách, tránh xóa nhầm)."""
    cac_ma = set(cac_ma or [])
    if len(cac_ma) < 20:
        return 0
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS _giu (symbol TEXT PRIMARY KEY)")
    conn.execute("DELETE FROM _giu")
    conn.executemany("INSERT OR IGNORE INTO _giu VALUES (?)", [(m,) for m in cac_ma])
    co_bang = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    xoa = 0
    for bang in ("quotes", "trades", "rooms", "quote_latest", "quote_minute", "trade_minute", "room_latest",
                 "nen_rest_da_lay"):
        if bang in co_bang:
            xoa += conn.execute(f"DELETE FROM {bang} WHERE symbol NOT IN (SELECT symbol FROM _giu)").rowcount
    if "nua_phien" in co_bang:                        # tóm tắt nửa phiên: giữ cổ phiếu HOSE và VNINDEX
        xoa += conn.execute("DELETE FROM nua_phien WHERE symbol NOT IN (SELECT symbol FROM _giu) "
                            "AND symbol NOT IN (" + ",".join("?" * len(cac_chi_so)) + ")", list(cac_chi_so)).rowcount
    ds = ",".join("?" * len(cac_chi_so))
    for bang in ("index_day", "index_minute", "chi_so_ma"):
        if bang in co_bang:
            xoa += conn.execute(f"DELETE FROM {bang} WHERE ten NOT IN ({ds})", list(cac_chi_so)).rowcount
    conn.commit()
    if xoa:
        conn.execute("VACUUM")
    return xoa
