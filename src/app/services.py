"""Dịch vụ chạy ngầm khi web mở (luồng riêng, không làm treo giao diện):

1. Cập nhật dữ liệu ngày: CHỈ khi cần - còn thiếu phiên đã đóng cửa gần nhất, hoặc chưa làm mới lần nào sau khi
   số liệu phiên đó chốt (17:00). Dữ liệu đã đủ (vd mở web cuối tuần, mở lại trong ngày) thì không tải gì. Gặp lỗi kết
   nối thì tự thử lại sau 10, 20, 40 giây rồi mỗi 60 giây (không gọi dồn dập để tránh bị SSI chặn).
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
config.ghi_log_ung_dung()   # nhật ký web: logs/web.log
GIO_MO_STREAM, GIO_DONG_STREAM = dtime(8, 55), dtime(15, 0)


def gio_vn() -> datetime:
    return datetime.now(VN_TZ).replace(tzinfo=None)


GIO_CHOT_SO_LIEU = dtime(17, 0)       # sau giờ này coi số liệu cuối ngày của SSI đã chốt (làm mới lần cuối)
GIO_COI_LA_NGHI = dtime(21, 0)        # đã thử sau giờ này mà SSI vẫn không có phiên -> coi là ngày nghỉ lễ
CHO_THU_LAI = (10, 20, 40, 60)        # giây chờ trước lần thử lại thứ 1, 2, 3, 4+ sau lỗi kết nối


def phien_du_kien(bay_gio: datetime):
    """Phiên đã đóng cửa gần nhất theo lịch (thứ Hai - thứ Sáu; ngày lễ không biết trước)."""
    from datetime import timedelta
    d = bay_gio.date()
    if not (d.weekday() < 5 and bay_gio.time() >= GIO_DONG_STREAM):
        d -= timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
    return d


def can_cap_nhat(bay_gio: datetime, phien_moi_nhat: str, lan_xong_cuoi: datetime) -> tuple:
    """(có cần tải dữ liệu ngày không, lý do). phien_moi_nhat: phiên mới nhất trong CSDL; lan_xong_cuoi: lần cập nhật
    thành công gần nhất (lưu trong CSDL nên giữ được qua các lần mở web)."""
    if not phien_moi_nhat:
        return True, "chưa có dữ liệu"
    pdk = phien_du_kien(bay_gio)
    moc_chot = datetime.combine(pdk, GIO_CHOT_SO_LIEU)
    if phien_moi_nhat >= pdk.isoformat():
        if lan_xong_cuoi and lan_xong_cuoi >= moc_chot:
            return False, f"dữ liệu đã đủ tới phiên {phien_moi_nhat}"
        if bay_gio >= moc_chot:
            return True, "làm mới một lần sau khi số liệu phiên chốt"
        return False, f"dữ liệu đã đủ tới phiên {phien_moi_nhat}"
    if lan_xong_cuoi and lan_xong_cuoi >= datetime.combine(pdk, GIO_COI_LA_NGHI):
        return False, f"SSI không có phiên {pdk.isoformat()} (ngày nghỉ); dữ liệu đến phiên {phien_moi_nhat}"
    if lan_xong_cuoi and (bay_gio - lan_xong_cuoi).total_seconds() < 600:
        return False, f"chờ SSI công bố phiên {pdk.isoformat()}"
    return True, f"thiếu phiên {pdk.isoformat()}"


def trong_gio_giao_dich(t: datetime = None) -> bool:
    t = t or gio_vn()
    return t.weekday() < 5 and GIO_MO_STREAM <= t.time() < GIO_DONG_STREAM


class DichVuNen:
    def __init__(self, api_key: str, api_secret: str, client_id: str = ""):
        self.api_key, self.api_secret, self.client_id = api_key, api_secret, client_id
        self.cap_nhat = {"trang_thai": "chưa chạy", "thong_bao": "", "luc": None, "phien_moi_nhat": None,
                         "du_lieu_du": False, "thu_lai_sau": None}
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
            storage.ghi_nhat_ky(conn, "cap_nhat_xong", 0, "OK", str(kq["phien_moi_nhat"]))
            self.cap_nhat.update(trang_thai="xong", luc=gio_vn(), phien_moi_nhat=kq["phien_moi_nhat"],
                                 du_lieu_du=(kq["phien_moi_nhat"] or "") >= phien_du_kien(gio_vn()).isoformat(),
                                 thong_bao=f"Đã cập nhật đến phiên {kq['phien_moi_nhat']} "
                                           f"({client.so_lan_goi} yêu cầu tới SSI)")
            self.so_lan_cap_nhat_xong += 1
            self._bo_sung_nen_phut(client, conn, kq["phien_moi_nhat"])
            self._kiem_tra_phien_thieu(client, conn)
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
            return False
        finally:
            conn.close()
        return True

    SO_PHIEN_BO_SUNG_NEN = 5

    def _bo_sung_nen_phut(self, client, conn, ngay):
        """Sau khi có dữ liệu ngày: lấy nến 1 phút (REST) cho các mã mà bộ ghi WebSocket chưa ghi được, cho phiên mới nhất
        VÀ các phiên gần đây còn thiếu (vd máy/web không chạy cả một ngày, như ngày 19/11). Ngày đã đủ thì bỏ qua ngay.
        Sau đó tóm tắt nửa phiên cho trang Dự báo. Lỗi ở bước này không ảnh hưởng dữ liệu ngày."""
        if not ngay:
            return
        try:
            from src.data.intraday import ket_noi_intraday
            from src.data.nen_phut_rest import bo_sung_nen_phut, ma_can_bo_sung
            cac_ngay = [r[0] for r in conn.execute(
                "SELECT DISTINCT trading_date FROM market_daily WHERE board = 'HOSE' AND trading_date <= ? "
                "ORDER BY trading_date DESC LIMIT ?", [ngay, self.SO_PHIEN_BO_SUNG_NEN])] or [ngay]
            conn_i = ket_noi_intraday()
            tong_ma, da_bo_sung = 0, []
            try:
                for d in sorted(cac_ngay):
                    gia = dict(conn.execute("SELECT symbol, close FROM stock_daily WHERE trading_date = ? "
                                            "AND match_volume > 0", [d]).fetchall())
                    can = ma_can_bo_sung(conn_i, d, sorted(gia))
                    if not can:
                        continue

                    def tien_do(i, n, d=d):
                        self.cap_nhat["thong_bao"] = f"Đang lấy nến 1 phút phiên {d} từ SSI: mã {i}/{n}"
                    kq = bo_sung_nen_phut(client, conn_i, d, can, gia, tien_do=tien_do)
                    tong_ma += kq["so_ma"]
                    da_bo_sung.append(d)
            finally:
                from src.finance.du_bao import cap_nhat_tu_nen_phut
                cap_nhat_tu_nen_phut(conn_i, so_ngay_gan_nhat=self.SO_PHIEN_BO_SUNG_NEN)   # tóm tắt nửa phiên
                conn_i.close()
            if da_bo_sung:
                self.cap_nhat["thong_bao"] = (f"Đã cập nhật đến phiên {ngay}; bổ sung nến 1 phút {tong_ma} lượt mã cho "
                                              f"{', '.join(da_bo_sung)} ({client.so_lan_goi} yêu cầu tới SSI)")
                self.so_lan_cap_nhat_xong += 1
        except Exception as e:                       # không để lỗi phụ làm hỏng luồng cập nhật chính
            log.warning("Bổ sung nến 1 phút lỗi: %s", e)
            self.cap_nhat["thong_bao"] += f" · không lấy được nến 1 phút: {str(e)[:120]}"

    def _kiem_tra_phien_thieu(self, client, conn):
        """Sau mỗi lần cập nhật: hỏi lại SSI các phiên mã không có dữ liệu trong 10 phiên gần nhất chưa kiểm tra
        (tải bù nếu SSI đã có, nếu không thì ghi nhận loại: không giao dịch / SSI thiếu số liệu). Lỗi không ảnh hưởng
        dữ liệu chính."""
        try:
            from src.data.phien_thieu import kiem_tra, lich_san
            lich = lich_san(conn)
            if len(lich) < 10:
                return
            def tien_do(i, n, ma, so):
                self.cap_nhat["thong_bao"] = f"Đang kiểm tra phiên không có dữ liệu: mã {i}/{n}"
            dem = kiem_tra(client, conn, chi_tu_ngay=lich[-10], tien_do=tien_do)
            if dem and sum(dem.values()):
                self.so_lan_cap_nhat_xong += 1
            self.cap_nhat["thong_bao"] = f"Đã cập nhật đến phiên {lich[-1]} ({client.so_lan_goi} yêu cầu tới SSI)"
        except Exception as e:
            log.warning("Kiểm tra phiên không có dữ liệu lỗi: %s", e)

    def _trang_thai_csdl(self):
        conn = storage.ket_noi()
        try:
            moi = storage.ngay_moi_nhat_gia(conn)
            r = conn.execute("SELECT MAX(run_at) FROM collection_log WHERE task = 'cap_nhat_xong' AND status = 'OK'"
                             ).fetchone()[0]
        finally:
            conn.close()
        lan = datetime.fromisoformat(r).replace(tzinfo=None) if r else None
        return moi, lan

    def _vong_cap_nhat(self):
        """Mỗi phút kiểm tra có CẦN tải dữ liệu ngày không (xem can_cap_nhat). Lỗi kết nối: thử lại sau 10, 20, 40 giây,
        rồi mỗi 60 giây. Mỗi ngày giao dịch từ 08:30 lấy giá tham chiếu/trần/sàn chính thức của phiên (một lần)."""
        so_lan_loi = 0
        while not self._dung.is_set():
            cho = 60
            try:
                moi, lan = self._trang_thai_csdl()
                bay_gio = gio_vn()
                can, ly_do = can_cap_nhat(bay_gio, moi, lan)
                du = (moi or "") >= phien_du_kien(bay_gio).isoformat()
                if so_lan_loi or can:
                    if self.chay_cap_nhat_mot_lan():
                        so_lan_loi = 0
                    else:
                        so_lan_loi += 1
                        cho = CHO_THU_LAI[min(so_lan_loi, len(CHO_THU_LAI)) - 1]
                        self.cap_nhat.update(du_lieu_du=du, thu_lai_sau=cho)
                else:
                    self.cap_nhat.update(trang_thai="đã đủ", thong_bao=ly_do[0].upper() + ly_do[1:],
                                         phien_moi_nhat=moi, du_lieu_du=du, thu_lai_sau=None)
                self._lay_gia_tham_chieu_hom_nay()
                if moi and not getattr(self, "_da_bo_sung_khoi_dong", False) and not trong_gio_giao_dich():
                    # mỗi lần web khởi động (ngoài giờ): bù nến 1 phút cho các phiên gần đây còn thiếu, kể cả khi dữ
                    # liệu ngày đã đủ - trước đây chỉ bù cho phiên mới nhất nên ngày web không chạy bị thiếu hẳn
                    self._da_bo_sung_khoi_dong = True
                    conn = storage.ket_noi()
                    try:
                        self._bo_sung_nen_phut(SSIClient(self.api_key, self.api_secret), conn, moi)
                    finally:
                        conn.close()
            except Exception as e:                       # không để luồng nền chết âm thầm
                log.exception("Vòng cập nhật lỗi: %s", e)
            self._dung.wait(cho)

    def _lay_gia_tham_chieu_hom_nay(self):
        """Giá tham chiếu/trần/sàn chính thức (masterdata) của phiên hôm nay, một lần từ 08:30 ngày giao dịch."""
        bay_gio = gio_vn()
        hom_nay = bay_gio.strftime("%Y-%m-%d")
        if bay_gio.weekday() >= 5 or bay_gio.time() < dtime(8, 30) or getattr(self, "_master_da_lay", None) == hom_nay:
            return
        conn = storage.ket_noi()
        try:
            if conn.execute("SELECT COUNT(*) FROM master_daily WHERE trading_date = ?", [hom_nay]).fetchone()[0] < 20:
                cac_ma = storage.doc_danh_sach_ma(conn, config.MA_TOAN_BO) or storage.doc_danh_sach_ma(conn)
                collector.thu_thap_master(SSIClient(self.api_key, self.api_secret), conn, cac_ma)
            self._master_da_lay = hom_nay
            self.so_lan_cap_nhat_xong += 1             # giao diện nạp lại để dùng giá tham chiếu chính thức
        except Exception as e:
            log.warning("Lấy giá tham chiếu hôm nay lỗi: %s", e)
        finally:
            conn.close()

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
            from src.finance.du_bao import cap_nhat_tu_nen_phut
            cap_nhat_tu_nen_phut(conn_i)              # tóm tắt phiên sáng cho dự báo phiên sáng hôm sau
            self._nen_sang_da_lay = hom_nay
            self.so_lan_cap_nhat_xong += 1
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
