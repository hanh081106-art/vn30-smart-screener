"""Lớp kết nối SSI FastConnect API v3.

Nhiệm vụ:
- Lấy access token từ API Key + API Secret (chỉ quyền dữ liệu, không OTP, không giao dịch).
- Tự lấy lại token khi hết hạn.
- Giới hạn tần suất gọi (không gửi yêu cầu dày đặc).
- Thử lại khi mất kết nối / máy chủ bận; dừng hẳn khi bị chặn (403).
- Ghi log mọi lỗi để xác định nguyên nhân.
"""
import logging
from datetime import datetime, timedelta, timezone
import os
import time

import requests
from dotenv import load_dotenv

from src import config

log = logging.getLogger("ssi_api")


class SSIAPIError(Exception):
    """API trả lỗi (sai tham số, sai định dạng, hết số lần thử...)."""


class SSIBlockedError(SSIAPIError):
    """Bị tường lửa SSI chặn (HTTP 403). Không thử lại để tránh bị khóa IP."""


def trich_du_lieu(body):
    """Chuẩn hóa phản hồi của SSI về một danh sách các dòng (list[dict]).

    SSI trả về nhiều dạng khác nhau (đã kiểm chứng bằng phản hồi thật):
      - {"code":200, "msg":"", "data":[...]}      (securitiesSummary)
      - {"code":204, "msg":"No Content"}          (ngày nghỉ / không có dữ liệu)
      - [ {...}, {...} ]                          (indexSummary, securitiesByBoard)
      - {"code":400213, "msg":"Invalid Date..."}  (lỗi tham số)
    """
    if body is None:
        return []
    if isinstance(body, list):
        return body
    if not isinstance(body, dict):
        raise SSIAPIError(f"Phản hồi không đúng dạng: {type(body)}")
    ma = body.get("code")
    if ma == 204:
        return []
    if ma is not None and ma != 200:
        raise SSIAPIError(f"SSI báo lỗi code={ma}: {body.get('msg')}")
    du_lieu = body.get("data")
    if du_lieu is None:
        return []
    if isinstance(du_lieu, dict):
        return [du_lieu]
    return list(du_lieu)


class SSIClient:
    def __init__(self, api_key: str, api_secret: str,
                 base_url: str = config.SSI_BASE_URL,
                 khoang_cach: float = config.KHOANG_CACH_GOI_TOI_THIEU):
        if not api_key or not api_secret:
            raise ValueError("Thiếu SSI_API_KEY hoặc SSI_API_SECRET. Kiểm tra file .env")
        self._api_key = api_key
        self._api_secret = api_secret
        self.base_url = base_url.rstrip("/")
        self.khoang_cach = khoang_cach
        self._token = None
        self._het_han = 0.0          # thời điểm token hết hạn (Unix, giây)
        self._lan_goi_cuoi = 0.0
        self.so_lan_goi = 0          # đếm số yêu cầu đã gửi (đưa vào báo cáo)
        self.session = requests.Session()

    # ---------- Xác thực ----------
    def _xac_thuc(self) -> None:
        self._cho_luot()
        res = self.session.post(
            f"{self.base_url}/auth/token",
            json={"apiKey": self._api_key, "apiSecret": self._api_secret},
            timeout=config.TIMEOUT_GIAY,
        )
        self.so_lan_goi += 1
        if res.status_code != 200:
            raise SSIAPIError(f"Lấy token thất bại, HTTP {res.status_code}: {res.text[:200]}")
        body = res.json()
        goc = body.get("data") if isinstance(body.get("data"), dict) else body
        self._token = goc.get("accessToken")
        if not self._token:
            raise SSIAPIError("Phản hồi không chứa accessToken")
        het_han = goc.get("expiresAt")
        try:
            het_han = float(het_han)
            if het_han > 1e12:          # phòng trường hợp trả về mili-giây
                het_han /= 1000
        except (TypeError, ValueError):
            het_han = time.time() + 15 * 60   # không rõ thì giả định 15 phút
        self._het_han = het_han
        log.info("Đã lấy access token mới")

    def _dam_bao_token(self) -> None:
        # Lấy token mới trước khi hết hạn 60 giây cho an toàn
        if self._token is None or time.time() > self._het_han - 60:
            self._xac_thuc()

    # ---------- Giới hạn tần suất ----------
    def _cho_luot(self) -> None:
        cho = self.khoang_cach - (time.time() - self._lan_goi_cuoi)
        if cho > 0:
            time.sleep(cho)
        self._lan_goi_cuoi = time.time()

    # ---------- Gọi GET có thử lại ----------
    def get(self, duong_dan: str, params: dict) -> list:
        loi_cuoi = None
        for lan in range(1, config.SO_LAN_THU_LAI + 1):
            self._dam_bao_token()
            self._cho_luot()
            try:
                res = self.session.get(
                    f"{self.base_url}{duong_dan}",
                    headers={"Authorization": f"Bearer {self._token}",
                             "Content-Type": "application/json"},
                    params=params, timeout=config.TIMEOUT_GIAY,
                )
                self.so_lan_goi += 1
            except (requests.ConnectionError, requests.Timeout) as e:
                loi_cuoi = e
                log.warning("Mất kết nối khi gọi %s (lần %d): %s", duong_dan, lan, e)
                time.sleep(2 ** lan)
                continue

            if res.status_code == 401:            # token hết hạn / không hợp lệ
                log.warning("Token không hợp lệ, lấy token mới (lần %d)", lan)
                self._token = None
                continue
            if res.status_code == 429:            # gọi quá nhanh
                cho = float(res.headers.get("Retry-After", 2 ** (lan + 1)))
                log.warning("Bị giới hạn tần suất (429), chờ %.0f giây", cho)
                time.sleep(cho)
                continue
            if res.status_code == 403:
                raise SSIBlockedError(f"Bị chặn (403) khi gọi {duong_dan} {params}. "
                                      "Kiểm tra đường dẫn/quyền của key, không thử lại.")
            if res.status_code >= 500:
                loi_cuoi = f"HTTP {res.status_code}"
                log.warning("Máy chủ SSI lỗi %s khi gọi %s (lần %d)", res.status_code, duong_dan, lan)
                time.sleep(2 ** lan)
                continue
            if res.status_code != 200:
                raise SSIAPIError(f"HTTP {res.status_code} khi gọi {duong_dan}: {res.text[:200]}")
            try:
                return trich_du_lieu(res.json())
            except ValueError:
                raise SSIAPIError(f"Phản hồi không phải JSON: {res.text[:200]}")
        raise SSIAPIError(f"Hết {config.SO_LAN_THU_LAI} lần thử khi gọi {duong_dan}: {loi_cuoi}")

    # ---------- Các nhóm API dùng trong dự án ----------
    def securities_summary(self, tu_ngay: str, den_ngay: str, symbol: str = None,
                           index: str = None, page_size: int = 100) -> list:
        """Dữ liệu tổng hợp theo ngày (giá, thanh khoản, cung-cầu, khối ngoại).
        Truyền đúng một trong hai: symbol (1 mã) hoặc index (cả rổ, ví dụ VN30).
        Tự lật trang cho đến khi hết dữ liệu."""
        if bool(symbol) == bool(index):
            raise ValueError("Cần truyền đúng một trong hai: symbol hoặc index")
        params = {"from": tu_ngay, "to": den_ngay, "pageSize": page_size}
        if symbol:
            params["symbol"] = symbol
        else:
            params["index"] = index
        tat_ca = []
        for trang in range(1, 101):              # chặn tối đa 100 trang, tránh vòng lặp vô hạn
            params["pageNumber"] = trang
            dong = self.get("/data/securitiesSummary", params)
            tat_ca.extend(dong)
            if len(dong) < page_size:
                break
        return tat_ca

    # Định dạng thời điểm thử lần lượt cho /data/ohlc (tài liệu ghi YYYY-MM-DD nhưng máy chủ trả 400213 "Invalid
    # Date/Timestamp Format" ngày 17/11/2026). Định dạng nào được chấp nhận sẽ được nhớ cho các lần gọi sau.
    DINH_DANG_OHLC = [
        # Định dạng trong SDK chính thức của SSI (vd from "2026/03/01 00:00:00", to "2026/03/27 23:59:59") -> thử đầu tiên
        ("YYYY/MM/DD HH:MM:SS", lambda d, cuoi: d.strftime("%Y/%m/%d") + (" 23:59:59" if cuoi else " 00:00:00")),
        ("YYYY-MM-DD", lambda d, cuoi: d.strftime("%Y-%m-%d")),
        ("YYYY-MM-DD HH:MM:SS", lambda d, cuoi: d.strftime("%Y-%m-%d") + (" 23:59:59" if cuoi else " 00:00:00")),
        ("YYYY-MM-DDTHH:MM:SS", lambda d, cuoi: d.strftime("%Y-%m-%d") + ("T23:59:59" if cuoi else "T00:00:00")),
        ("DD/MM/YYYY", lambda d, cuoi: d.strftime("%d/%m/%Y")),
        ("DD/MM/YYYY HH:MM:SS", lambda d, cuoi: d.strftime("%d/%m/%Y") + (" 23:59:59" if cuoi else " 00:00:00")),
        ("epoch giây", lambda d, cuoi: str(int((d + (timedelta(days=1) - timedelta(seconds=1) if cuoi else timedelta(0))
                                                  - timedelta(hours=7)).replace(tzinfo=timezone.utc).timestamp()))),
        ("epoch mili giây", lambda d, cuoi: str(int((d + (timedelta(days=1) - timedelta(seconds=1) if cuoi else timedelta(0))
                                                      - timedelta(hours=7)).replace(tzinfo=timezone.utc).timestamp()) * 1000)),
        ("YYYY/MM/DD", lambda d, cuoi: d.strftime("%Y/%m/%d")),
    ]
    _dinh_dang_ohlc_dung = None

    def ohlc(self, symbol: str, tu_ngay: str, den_ngay: str, khung: str = "1m", page_size: int = 1000) -> list:
        """Nến OHLCV (GET /data/ohlc; timeFrame 1m/3m/5m/15m/30m/1h/1d; dữ liệu trong ngày chỉ có 1 năm gần nhất).
        tu_ngay/den_ngay: 'YYYY-MM-DD' (giờ VN). Tự tìm định dạng thời điểm máy chủ chấp nhận; tự lật trang
        (tối đa 1.000 nến/trang theo SDK của SSI; máy chủ trả nến mới nhất trước -> phía đọc tự sắp xếp lại)."""
        tu = datetime.strptime(tu_ngay.replace("/", "-"), "%Y-%m-%d")
        den = datetime.strptime(den_ngay.replace("/", "-"), "%Y-%m-%d")
        cac_dd = ([d for d in self.DINH_DANG_OHLC if d[0] == SSIClient._dinh_dang_ohlc_dung]
                  if SSIClient._dinh_dang_ohlc_dung else self.DINH_DANG_OHLC)
        loi_cuoi = None
        for ten, ham in cac_dd:
            params = {"symbol": symbol, "from": ham(tu, False), "to": ham(den, True), "timeFrame": khung,
                      "pageSize": page_size}
            tat_ca = []
            try:
                for trang in range(1, 51):
                    params["pageIndex"] = trang
                    dong = self.get("/data/ohlc", params)
                    tat_ca.extend(dong)
                    if len(dong) < page_size:
                        break
            except SSIAPIError as e:
                if "400213" in str(e) and not SSIClient._dinh_dang_ohlc_dung:
                    log.info("ohlc: định dạng thời điểm '%s' bị từ chối, thử định dạng khác", ten)
                    loi_cuoi = e
                    continue
                raise
            if SSIClient._dinh_dang_ohlc_dung is None:
                SSIClient._dinh_dang_ohlc_dung = ten
                log.info("ohlc: máy chủ chấp nhận định dạng thời điểm '%s' (ví dụ from=%s)", ten, params["from"])
            return tat_ca
        raise SSIAPIError(f"Máy chủ SSI không chấp nhận định dạng thời điểm nào đã thử cho /data/ohlc. Lỗi cuối: {loi_cuoi}")

    def index_summary(self, board: str, ngay: str) -> list:
        """Tổng hợp thị trường của một sàn trong một ngày (chỉ số, độ rộng, khối ngoại)."""
        return self.get("/data/indexSummary", {"board": board, "tradingDate": ngay})

    def securities_by_board(self, board: str) -> list:
        """Danh sách mã chứng khoán trên một sàn (tên công ty, ngành ICB, số CP niêm yết)."""
        return self.get("/data/securitiesByBoard", {"board": board})


def tao_client_tu_env() -> SSIClient:
    """Đọc key từ file .env (không bao giờ ghi key trong mã nguồn)."""
    load_dotenv()
    return SSIClient(os.getenv("SSI_API_KEY"), os.getenv("SSI_API_SECRET"))
