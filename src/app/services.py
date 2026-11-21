"""Dịch vụ chạy ngầm khi web mở (luồng riêng, không làm treo giao diện):

1. Cập nhật dữ liệu ngày: tải bổ sung các phiên còn thiếu (một lần khi khởi động, sau đó
   kiểm tra lại mỗi 30 phút; sau 15:05 tự lấy phiên vừa đóng cửa).
2. Luồng WebSocket: trong giờ giao dịch (08:55-15:00, thứ Hai-thứ Sáu) tự kết nối, nhận và LƯU nến phút, sổ lệnh,
   room ngoại của mọi cổ phiếu HOSE (VN30 thêm sổ lệnh từng giây); ngoài giờ tự ngắt; SDK tự kết nối lại khi rớt mạng.
3. Bảng chỉ số VNINDEX, VN30 (REST, mỗi 60 giây trong phiên) và nến 1 phút phiên sáng cho trang Tổng quan: sau 11:30,
   mã nào chưa có nến phiên sáng (web mở muộn) thì lấy lại qua REST để chốt số liệu cuối phiên sáng.
Trạng thái của từng dịch vụ được ghi vào dict để giao diện hiển thị (đang chạy / lỗi gì / lúc nào).
"""
import logging
import threading
import time
from datetime import datetime
from datetime import time as dtime

from src import config
from src.data import collector, storage
from src.data.cleaning import VN_TZ
from src.data.intraday import BoGhi, dang_ky_toan_san, ket_noi_intraday
from src.ssi_api.client import SSIAPIError, SSIClient

log = logging.getLogger("services")
GIO_MO_STREAM, GIO_DONG_STREAM = dtime(8, 55), dtime(15, 0)


def gio_vn() -> datetime:
    return datetime.now(VN_TZ).replace(tzinfo=None)


def trong_gio_giao_dich(t: datetime = None) -> bool:
    t = t or gio_vn()
    return t.weekday() < 5 and GIO_MO_STREAM <= t.time() < GIO_DONG_STREAM


class DichVuNen:
    def __init__(self, api_key: str, api_secret: str, client_id: str = ""):
        self.api_key, self.api_secret, self.client_id = api_key, api_secret, client_id
        self.cap_nhat = {"trang_thai": "chưa chạy", "thong_bao": "", "luc": None, "phien_moi_nhat": None}
        self.stream = {"trang_thai": "chưa chạy", "thong_bao": "", "luc": None, "so_lan_ket_noi_lai": 0}
        self.chi_so = {"trang_thai": "chưa chạy", "thong_bao": "", "luc": None}
        self._nen_sang_da_lay = None              # ngày đã lấy bù nến phiên sáng (một lần mỗi ngày)
        self._dang_lay_nen_sang = False
        self.bo_ghi = None
        self.so_lan_cap_nhat_xong = 0          # giao diện dùng để biết khi nào cần tải lại dữ liệu
        self._dung = threading.Event()
        self._luong = []

    # ---------- khởi động ----------
    def bat_dau(self):
        for ham in (self._vong_cap_nhat, self._vong_stream, self._vong_chi_so):
            t = threading.Thread(target=ham, daemon=True)
            t.start()
            self._luong.append(t)

    def dung(self):
        self._dung.set()

    # ---------- 1. cập nhật dữ liệu ngày ----------
    def chay_cap_nhat_mot_lan(self):
        self.cap_nhat.update(trang_thai="đang cập nhật", thong_bao="Đang tải các phiên còn thiếu từ SSI…",
                             luc=gio_vn())
        conn = storage.ket_noi()
        try:
            client = SSIClient(self.api_key, self.api_secret)
            def tien_do(i, n):
                self.cap_nhat["thong_bao"] = f"Đang cập nhật dữ liệu ngày: mã {i}/{n}"
            kq = collector.cap_nhat_tang_dan(client, conn, tien_do=tien_do)
            self.cap_nhat.update(trang_thai="xong", luc=gio_vn(), phien_moi_nhat=kq["phien_moi_nhat"],
                                 thong_bao=f"Đã cập nhật đến phiên {kq['phien_moi_nhat']} "
                                           f"({client.so_lan_goi} yêu cầu tới SSI)")
            self.so_lan_cap_nhat_xong += 1
            self._bo_sung_nen_phut(client, conn, kq["phien_moi_nhat"])
        except (SSIAPIError, ValueError, OSError) as e:
            log.error("Cập nhật dữ liệu ngày lỗi: %s", e)
            if isinstance(e, OSError):
                tb = "Không kết nối được tới máy chủ SSI (kiểm tra mạng Internet). Chi tiết: " + str(e)[:150]
            elif "401" in str(e) or "token" in str(e).lower():
                tb = "Key SSI không hợp lệ hoặc đã hết hạn. Chi tiết: " + str(e)[:150]
            else:
                tb = str(e)[:300]
            self.cap_nhat.update(trang_thai="lỗi", luc=gio_vn(), thong_bao=tb)
            storage.ghi_nhat_ky(conn, "web_cap_nhat", 0, "LOI", str(e))
        finally:
            conn.close()

    def _bo_sung_nen_phut(self, client, conn, ngay):
        """Sau khi có dữ liệu ngày của phiên mới nhất: lấy nến 1 phút (REST) cho các mã mà bộ ghi WebSocket chưa ghi
        được (web không mở trong phiên, hoặc mở muộn). Lỗi ở bước này không ảnh hưởng dữ liệu ngày."""
        if not ngay:
            return
        try:
            from src.data.intraday import ket_noi_intraday
            from src.data.nen_phut_rest import bo_sung_nen_phut, ma_can_bo_sung
            gia = dict(conn.execute("SELECT symbol, close FROM stock_daily WHERE trading_date = ? AND match_volume > 0",
                                    [ngay]).fetchall())
            conn_i = ket_noi_intraday()
            try:
                can = ma_can_bo_sung(conn_i, ngay, sorted(gia))
                if not can:
                    return
                def tien_do(i, n):
                    self.cap_nhat["thong_bao"] = f"Đang lấy nến 1 phút phiên {ngay} từ SSI: mã {i}/{n}"
                kq = bo_sung_nen_phut(client, conn_i, ngay, can, gia, tien_do=tien_do)
            finally:
                conn_i.close()
            self.cap_nhat["thong_bao"] = (f"Đã cập nhật đến phiên {ngay}; bổ sung nến 1 phút cho {kq['so_ma']} mã "
                                          f"({client.so_lan_goi} yêu cầu tới SSI)")
            self.so_lan_cap_nhat_xong += 1
        except Exception as e:                       # không để lỗi phụ làm hỏng luồng cập nhật chính
            log.warning("Bổ sung nến 1 phút lỗi: %s", e)
            self.cap_nhat["thong_bao"] += f" · không lấy được nến 1 phút: {str(e)[:120]}"

    def _vong_cap_nhat(self):
        """Chạy khi mới mở web. Sau đó, mỗi ngày làm việc từ 15:05 đến 19:00, cứ 30 phút kiểm tra:
        nếu cơ sở dữ liệu CHƯA có phiên hôm nay (SSI có thể công bố muộn) thì tải lại; có rồi thì thôi."""
        da_chay_lan_dau = False
        while not self._dung.is_set():
            bay_gio = gio_vn()
            hom_nay = bay_gio.strftime("%Y-%m-%d")
            sau_dong_cua = bay_gio.weekday() < 5 and dtime(15, 5) <= bay_gio.time() <= dtime(19, 0)
            thieu_phien_hom_nay = (self.cap_nhat.get("phien_moi_nhat") or "") < hom_nay
            if not da_chay_lan_dau or (sau_dong_cua and thieu_phien_hom_nay):
                self.chay_cap_nhat_mot_lan()
                da_chay_lan_dau = True
            self._dung.wait(1800)

    def _bo_sung_nen_sang(self, client):
        """Sau 11:30 ngày giao dịch: lấy nến 1 phút PHIÊN SÁNG (REST) cho các mã chưa có (web mở muộn hoặc không mở
        trong phiên sáng), để trang Tổng quan chốt được số liệu cuối phiên sáng. Một lần mỗi ngày; không đánh dấu
        'đã lấy cả ngày' nên sau 15:00 vẫn lấy bổ sung phiên chiều."""
        bay_gio = gio_vn()
        hom_nay = bay_gio.strftime("%Y-%m-%d")
        if bay_gio.weekday() >= 5 or bay_gio.time() < dtime(11, 31) or self._nen_sang_da_lay == hom_nay:
            return
        from src.data.nen_phut_rest import bo_sung_nen_phut, ma_can_bo_sung
        conn_ngay = storage.ket_noi()
        cac_ma = storage.doc_danh_sach_ma(conn_ngay, config.MA_TOAN_BO) or storage.doc_danh_sach_ma(conn_ngay)
        gia = dict(conn_ngay.execute("SELECT symbol, close FROM stock_daily WHERE trading_date = "
                                     "(SELECT MAX(trading_date) FROM stock_daily)").fetchall())
        conn_ngay.close()
        conn_i = ket_noi_intraday()
        try:
            can = ma_can_bo_sung(conn_i, hom_nay, cac_ma, den_phut="11:30")
            if can:
                self.chi_so["thong_bao"] = f"Đang lấy nến phiên sáng {hom_nay} cho {len(can)} mã"
                bo_sung_nen_phut(client, conn_i, hom_nay, can, gia, den_phut="11:30")
            self._nen_sang_da_lay = hom_nay
        finally:
            conn_i.close()

    def _bo_sung_nen_sang_an_toan(self, client):
        try:
            self._bo_sung_nen_sang(client)
        except Exception as e:                       # không để lỗi phụ làm hỏng các luồng khác
            log.warning("Lấy nến phiên sáng lỗi: %s", e)
        finally:
            self._dang_lay_nen_sang = False

    # ---------- 3. Bảng chỉ số (REST, mỗi 60 giây trong phiên) ----------
    def _vong_chi_so(self):
        """Nến ngày + nến 1 phút của VNINDEX và VN30. Trong giờ giao dịch gọi lại mỗi 60 giây; ngoài giờ cập nhật
        mỗi 15 phút để có trạng thái cuối phiên. Sau 11:30 lấy bù nến phiên sáng của cổ phiếu (một lần mỗi ngày)."""
        from datetime import timedelta
        from src.data.chi_so import cap_nhat_chi_so
        from src.data.intraday import ket_noi_intraday
        lan = 0
        while not self._dung.is_set():
            bay_gio = gio_vn()
            trong_phien = bay_gio.weekday() < 5 and dtime(9, 0) <= bay_gio.time() <= dtime(15, 10)
            if bay_gio.weekday() < 5 and bay_gio.time() >= dtime(9, 0):
                ngay_phut = bay_gio.strftime("%Y-%m-%d")
            else:
                d = bay_gio.date() - timedelta(days=1)
                while d.weekday() >= 5:
                    d -= timedelta(days=1)
                ngay_phut = d.isoformat()
            tu = (datetime.strptime(ngay_phut, "%Y-%m-%d") - timedelta(days=30)).strftime("%Y-%m-%d")
            try:
                client = SSIClient(self.api_key, self.api_secret)
                conn = ket_noi_intraday()
                try:
                    kq = cap_nhat_chi_so(client, conn, ngay_phut, tu, ngay_phut, lay_ngay=(lan % 10 == 0))
                    # ngày nghỉ lễ: không có nến phút hôm nay -> lấy phiên gần nhất có dữ liệu
                    if not trong_phien and all(str(v) == "0 nến phút" or "không" in str(v) for v in kq.values()):
                        moi = self.cap_nhat.get("phien_moi_nhat")
                        if moi and moi != ngay_phut:
                            kq = cap_nhat_chi_so(client, conn, moi, tu, moi, lay_ngay=False)
                finally:
                    conn.close()
                self.chi_so.update(trang_thai="đã cập nhật", luc=gio_vn(),
                                   thong_bao=" · ".join(f"{k}: {v}" for k, v in kq.items()))
                if not self._dang_lay_nen_sang:   # luồng riêng: không làm chậm vòng cập nhật chỉ số
                    self._dang_lay_nen_sang = True
                    threading.Thread(target=self._bo_sung_nen_sang_an_toan, args=(client,), daemon=True).start()
            except Exception as e:
                log.warning("Bảng chỉ số lỗi: %s", e)
                self.chi_so.update(trang_thai="lỗi", luc=gio_vn(), thong_bao=str(e)[:200])
            lan += 1
            self._dung.wait(60 if trong_phien else 900)

    # ---------- 2. WebSocket ----------
    def _vong_stream(self):
        while not self._dung.is_set():
            if not trong_gio_giao_dich():
                self.stream.update(trang_thai="ngoài giờ giao dịch",
                                   thong_bao="Tự kết nối lúc 08:55 các ngày thứ Hai - thứ Sáu")
                self._dung.wait(60)
                continue
            try:
                self._chay_mot_phien_stream()
            except Exception as e:             # lỗi bất kỳ: ghi lại, chờ 30 giây rồi thử lại
                log.exception("WebSocket lỗi: %s", e)
                tb = ("Chưa cài thư viện ssi-sdk (chạy lại CHAY_WEB.bat)" if isinstance(e, ImportError)
                      else repr(e)[:300])
                self.stream.update(trang_thai="lỗi", luc=gio_vn(), thong_bao=tb + " - tự thử lại sau 30 giây")
                if self.bo_ghi:
                    self.bo_ghi.su_kien("error", repr(e))
                self._dung.wait(30)

    def _chay_mot_phien_stream(self):
        from ssi_sdk import Auth, Config, Stream      # chỉ cần khi có kết nối trực tiếp

        conn_ngay = storage.ket_noi()
        vn30 = storage.doc_danh_sach_ma(conn_ngay)
        toan_bo = storage.doc_danh_sach_ma(conn_ngay, config.MA_TOAN_BO) or vn30
        conn_ngay.close()
        if not vn30:
            raise RuntimeError("Chưa có danh sách VN30 trong cơ sở dữ liệu")
        conn = ket_noi_intraday()
        self.bo_ghi = BoGhi(conn, ma_chi_tiet=vn30, ma_hop_le=toan_bo)
        self.bo_ghi.bat_dau()

        def khi_doi_ket_noi(ev):
            trang_thai = str(getattr(ev, "state", ev))
            if trang_thai == "reconnected":
                self.stream["so_lan_ket_noi_lai"] += 1
            self.stream.update(trang_thai=trang_thai, luc=gio_vn(), thong_bao=str(ev)[:200])
            self.bo_ghi.su_kien(trang_thai, str(ev))

        cfg = Config(client_id=self.client_id, api_key=self.api_key, api_secret=self.api_secret)
        try:
            with Auth(cfg) as auth:
                auth.authenticate()
                with Stream(auth) as stream:
                    s = stream.streaming
                    s.on_data = self.bo_ghi.nhan
                    s.on_connection = khi_doi_ket_noi
                    s.connect()
                    dang_ky_toan_san(s, toan_bo, self.bo_ghi.su_kien)
                    while trong_gio_giao_dich() and not self._dung.is_set():
                        time.sleep(2)
        finally:
            self.bo_ghi.su_kien("stop", str(self.bo_ghi.dem))
            self.bo_ghi.dung()
            conn.close()
            self.stream.update(trang_thai="đã ngắt", luc=gio_vn(), thong_bao="Kết thúc phiên ghi")
