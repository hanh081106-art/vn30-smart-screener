"""Bổ sung nến 1 phút từ REST (GET /data/ohlc?timeFrame=1m) cho các mã KHÔNG được bộ ghi WebSocket theo dõi.

Vì sao cần: WebSocket chỉ ghi được khi web đang mở trong giờ giao dịch. REST của SSI lưu nến 1 phút của 1 năm gần
nhất, nên sau phiên có thể lấy lại diễn biến trong phiên của mọi mã (biểu đồ giá, khối lượng theo phút).

Giới hạn (nêu rõ trên web): REST KHÔNG có sổ lệnh 3 bước giá và KHÔNG phân biệt bên mua/bán chủ động. Các cột đó
để trống (NULL), không tự điền. Dữ liệu WebSocket (nếu có) luôn được ưu tiên: chỉ thêm phút còn thiếu (INSERT OR IGNORE).
"""
import logging
import re
import numpy as np
import pandas as pd

from src.data.cleaning import sang_so

log = logging.getLogger("nen_phut_rest")

_KHOA_THOI_GIAN = ("tradingTime", "time", "tradingDateTime", "dateTime", "datetime", "timestamp", "tradingDate", "date")
_KHOA = {"open": ("open", "openPrice", "o"), "high": ("high", "highPrice", "h"), "low": ("low", "lowPrice", "l"),
         "close": ("close", "closePrice", "c"), "volume": ("volume", "vol", "v", "totalVolume"),
         "value": ("value", "val", "totalValue")}


def _lay(d: dict, cac_khoa):
    for k in cac_khoa:
        for kk in (k, k[0].upper() + k[1:]):
            if kk in d and d[kk] not in (None, ""):
                return d[kk]
    return None


def _thoi_gian_phut(d: dict) -> str | None:
    """'YYYY-MM-DDTHH:MM' (giờ VN) từ một nến; None nếu không có phần giờ phút (không đoán)."""
    ngay = gio = None
    for k in _KHOA_THOI_GIAN:
        v = d.get(k) if k in d else d.get(k[0].upper() + k[1:])
        if v in (None, ""):
            continue
        s = str(v).strip()
        if re.fullmatch(r"\d{10,13}", s):                       # epoch giây/mili giây
            t = int(s) / (1000 if len(s) == 13 else 1)
            dt = pd.Timestamp(t, unit="s", tz="UTC").tz_convert("Asia/Ho_Chi_Minh")
            return dt.strftime("%Y-%m-%dT%H:%M")
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", s) or re.search(r"(\d{2})[-/](\d{2})[-/](\d{4})", s)
        if m and ngay is None:
            a, b, c = m.groups()
            ngay = f"{a}-{b}-{c}" if len(a) == 4 else f"{c}-{b}-{a}"
        h = re.search(r"(\d{1,2}):(\d{2})", s)
        if h and gio is None:
            gio = f"{int(h.group(1)):02d}:{h.group(2)}"
    if ngay and gio:
        return f"{ngay}T{gio}"
    return None


def phan_tich_nen(cac_dong: list, gia_dong_cua_ngay: float = None, quy_doi: bool = True,
                  giu_gia_tri: bool = False) -> pd.DataFrame:
    """Danh sách nến thô -> bảng theo cấu trúc trade_minute. Đơn vị giá: nếu SSI trả theo nghìn đồng (vd '13.60')
    thì quy về đồng, xác định bằng cách so với giá đóng cửa ngày (đồng) của chính mã đó; không có thì dùng ngưỡng 1.000."""
    dong = []
    for d in cac_dong:
        phut = _thoi_gian_phut(d)
        if phut is None:
            continue
        r = {"minute": phut, **{k: sang_so(_lay(d, v)) for k, v in _KHOA.items()}}
        if r["close"] is None or r["close"] <= 0:
            continue
        dong.append(r)
    if not dong:
        return pd.DataFrame()
    n = pd.DataFrame(dong).drop_duplicates("minute", keep="last").sort_values("minute").reset_index(drop=True)
    gia_cuoi = n["close"].median()
    if not quy_doi:                                            # chỉ số: điểm, không quy đổi đơn vị
        he_so = 1.0
    elif gia_dong_cua_ngay and gia_dong_cua_ngay > 0:
        he_so = 1000.0 if abs(gia_cuoi * 1000 / gia_dong_cua_ngay - 1) < abs(gia_cuoi / gia_dong_cua_ngay - 1) else 1.0
    else:
        he_so = 1000.0 if n["close"].median() < 1000 else 1.0
    for c in ("open", "high", "low", "close"):
        n[c] = n[c] * he_so
    n["volume"] = n["volume"].fillna(0)
    n["total_volume"] = n["volume"].cumsum()
    # Giá bình quân lũy kế xấp xỉ bằng giá đóng cửa từng phút x KL (đơn vị trường 'value' của REST chưa được kiểm chứng
    # nên không dùng). Số liệu GT khớp cuối ngày chính thức vẫn lấy từ securitiesSummary.
    n["avg"] = ((n["volume"] * n["close"]).cumsum() / n["total_volume"]).where(n["total_volume"] > 0)
    n["day_high"] = n["high"].fillna(n["close"]).cummax()
    n["day_low"] = n["low"].fillna(n["close"]).cummin()
    n["buy_volume"] = np.nan                                   # REST không phân biệt bên chủ động
    n["sell_volume"] = np.nan
    n["last_qty"] = np.nan
    n["last_time"] = None
    return n if giu_gia_tri else n.drop(columns=["value"])


def ma_can_bo_sung(conn_i, ngay: str, cac_ma: list, den_phut: str = None) -> list:
    """Mã còn thiếu nến phút của ngày `ngay`.
    - Cả ngày (den_phut=None): thiếu nếu chưa có nến từ đầu phiên (<= 09:20) HOẶC chưa có nến cuối phiên (>= 14:29),
      ví dụ chỉ mới có nến phiên sáng. Mã đã lấy cả ngày qua REST (bảng nen_rest_da_lay) thì không lấy lại - tránh gọi
      mãi các mã ít giao dịch.
    - Đến một mốc giữa phiên (den_phut='11:30'): thiếu nếu chưa có nến từ đầu phiên."""
    conn_i.execute("CREATE TABLE IF NOT EXISTS nen_rest_da_lay (symbol TEXT, ngay TEXT, PRIMARY KEY (symbol, ngay))")
    da_lay = {r[0] for r in conn_i.execute("SELECT symbol FROM nen_rest_da_lay WHERE ngay = ?", [ngay])}
    cac_ma = [m for m in cac_ma if m not in da_lay]
    co = pd.read_sql_query("SELECT symbol, MIN(minute) AS dau, MAX(minute) AS cuoi FROM trade_minute "
                           "WHERE minute >= ? AND minute < ? GROUP BY symbol", conn_i, params=[ngay, ngay + "T99"])
    du = co["dau"] <= ngay + "T09:20"
    if den_phut is None:
        du &= co["cuoi"] >= ngay + "T14:29"
    du = set(co.loc[du, "symbol"])
    return [m for m in cac_ma if m not in du]


def bo_sung_nen_phut(client, conn_i, ngay: str, cac_ma: list, gia_dong_cua: dict = None, tien_do=None,
                     in_mau: bool = False, den_phut: str = None) -> dict:
    """Lấy nến 1 phút ngày `ngay` (YYYY-MM-DD) cho các mã, ghi vào trade_minute (không ghi đè dữ liệu WebSocket).
    den_phut (vd '11:30'): chỉ lấy đến mốc đó và KHÔNG đánh dấu 'đã lấy cả ngày' (sau phiên sẽ lấy bổ sung phần còn lại)."""
    from src.ssi_api.client import SSIAPIError, SSIBlockedError
    gia_dong_cua = gia_dong_cua or {}
    kq = {"so_ma": 0, "so_nen": 0, "khong_co": 0, "loi": 0, "khong_doc_duoc": 0}
    cot = ["symbol", "minute", "open", "high", "low", "close", "volume", "buy_volume", "sell_volume",
           "total_volume", "avg", "day_high", "day_low", "last_qty", "last_time"]
    for i, ma in enumerate(cac_ma, 1):
        if tien_do:
            tien_do(i, len(cac_ma))
        try:
            tho = client.ohlc(ma, ngay, ngay, "1m")
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            kq["loi"] += 1
            log.warning("%s: lỗi lấy nến 1 phút: %s", ma, str(e)[:160])
            if kq["loi"] >= 5 and kq["so_ma"] == 0:
                raise SSIAPIError(f"Liên tiếp lỗi khi lấy nến 1 phút, dừng lại. Lỗi cuối: {e}")
            continue
        if in_mau and i == 1:
            print(f"[mẫu dữ liệu thô của {ma}] {len(tho)} nến; 2 nến đầu: {tho[:2]}")
        if not tho:
            kq["khong_co"] += 1
            continue
        n = phan_tich_nen(tho, gia_dong_cua.get(ma))
        if n.empty:
            kq["khong_doc_duoc"] += 1
            log.warning("%s: %d nến nhưng không đọc được thời điểm theo phút (mẫu: %s) -> không lưu", ma, len(tho), tho[0])
            continue
        n = n[n["minute"].str[:10] == ngay]
        if den_phut:
            n = n[n["minute"] <= f"{ngay}T{den_phut}"]
        n.insert(0, "symbol", ma)
        conn_i.executemany(f"INSERT OR IGNORE INTO trade_minute ({','.join(cot)}) VALUES ({','.join('?' * len(cot))})",
                           [tuple(None if (isinstance(v, float) and np.isnan(v)) else v for v in r)
                            for r in n[cot].itertuples(index=False)])
        if not den_phut:
            conn_i.execute("CREATE TABLE IF NOT EXISTS nen_rest_da_lay (symbol TEXT, ngay TEXT, PRIMARY KEY (symbol, ngay))")
            conn_i.execute("INSERT OR IGNORE INTO nen_rest_da_lay VALUES (?, ?)", [ma, ngay])
        conn_i.commit()
        kq["so_ma"] += 1
        kq["so_nen"] += len(n)
        if i % 50 == 0:
            log.info("Nến 1 phút: %d/%d mã", i, len(cac_ma))
    return kq
