"""Lớp kết nối SSI FastConnect API v3.

Nhiệm vụ:
- Lấy access token từ API Key + API Secret (chỉ quyền dữ liệu, không OTP, không giao dịch).
- Tự lấy lại token khi hết hạn.
- Giới hạn tần suất gọi (không gửi yêu cầu dày đặc).
- Thử lại khi mất kết nối / máy chủ bận; dừng hẳn khi bị chặn (403).
- Ghi log mọi lỗi để xác định nguyên nhân.
"""
import logging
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
