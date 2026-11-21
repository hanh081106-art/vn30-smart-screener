"""Mốc chốt số liệu của trang Tổng quan.

Trang Tổng quan không chạy theo từng giây mà ĐỨNG YÊN tại mốc kết thúc phiên gần nhất, rồi tự chuyển khi qua mốc mới:
- Trước 11:30 ngày giao dịch D (và cả cuối tuần): số liệu cuối ngày giao dịch trước đó.
- Từ 11:30 đến trước 15:00 ngày D: số liệu cuối phiên sáng D (sàn nghỉ trưa 11:30-13:00).
- Từ 15:00 ngày D: số liệu cuối ngày D (15:00 là lúc hết giao dịch thỏa thuận theo Quy chế giao dịch HOSE).

Mốc "mục tiêu" chỉ phụ thuộc giờ. Mốc "hiển thị" còn phụ thuộc dữ liệu đã có: chưa có dữ liệu của mốc mục tiêu (ngày
nghỉ lễ, hoặc đang tải từ SSI) thì lùi về mốc gần nhất CÓ dữ liệu và ghi rõ lý do - không lấy số của lúc khác để lấp.
"""
from datetime import date, datetime, time, timedelta

from src import config

GIO_CHOT_SANG = time(*config.MOC_CHOT_SANG)
GIO_CHOT_NGAY = time(*config.MOC_CHOT_NGAY)


def ngay_lam_viec_truoc(d: date) -> date:
    d = d - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def ngay_lam_viec_sau(d: date) -> date:
    d = d + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def moc_muc_tieu(bay_gio: datetime) -> tuple:
    """(ngày 'YYYY-MM-DD', loại 'sang' | 'ngay') mà trang Tổng quan nên hiển thị tại thời điểm `bay_gio` (giờ VN)."""
    d = bay_gio.date()
    if d.weekday() < 5:
        if bay_gio.time() >= GIO_CHOT_NGAY:
            return d.isoformat(), "ngay"
        if bay_gio.time() >= GIO_CHOT_SANG:
            return d.isoformat(), "sang"
    return ngay_lam_viec_truoc(d).isoformat(), "ngay"


def moc_ke_tiep(bay_gio: datetime) -> datetime:
    """Thời điểm trang Tổng quan sẽ tự chuyển sang mốc mới."""
    d = bay_gio.date()
    if d.weekday() < 5:
        if bay_gio.time() < GIO_CHOT_SANG:
            return datetime.combine(d, GIO_CHOT_SANG)
        if bay_gio.time() < GIO_CHOT_NGAY:
            return datetime.combine(d, GIO_CHOT_NGAY)
    return datetime.combine(ngay_lam_viec_sau(d), GIO_CHOT_SANG)


def _dd(ngay: str) -> str:
    return f"{ngay[8:10]}/{ngay[5:7]}/{ngay[:4]}"


def xac_dinh_moc(bay_gio: datetime, cac_ngay_chinh_thuc: list, co_nen_phut) -> dict:
    """Mốc hiển thị.

    cac_ngay_chinh_thuc: các phiên đã có số liệu cuối ngày chính thức (tổng hợp sàn của SSI).
    co_nen_phut(ngay, den_phut) -> bool: đã có nến 1 phút của ngày đó đến mốc giờ đó chưa.

    Trả về dict: ngay, loai ('sang' | 'ngay'), den_phut ('11:30' | '15:00'), nguon ('chinh_thuc' | 'nen_phut'),
    nhan (dòng mô tả hiển thị), ghi_chu (lý do lùi mốc, nếu có), muc_tieu, ke_tiep (datetime), khoa (đổi khi cần vẽ lại).
    """
    ngay_mt, loai_mt = moc_muc_tieu(bay_gio)
    chinh_thuc = sorted(cac_ngay_chinh_thuc)
    ke_tiep = moc_ke_tiep(bay_gio)
    ghi_chu = ""
    kq = None
    if loai_mt == "ngay":
        if ngay_mt in chinh_thuc:
            kq = {"ngay": ngay_mt, "loai": "ngay", "nguon": "chinh_thuc"}
        elif co_nen_phut(ngay_mt, "15:00"):
            kq = {"ngay": ngay_mt, "loai": "ngay", "nguon": "nen_phut"}
            ghi_chu = (f"Số liệu tổng hợp chính thức cuối ngày {_dd(ngay_mt)} của SSI chưa có (thường có sau 15:05); tạm "
                       "tính từ nến 1 phút, tự thay bằng số chính thức khi tải xong.")
    elif co_nen_phut(ngay_mt, "11:30"):
        kq = {"ngay": ngay_mt, "loai": "sang", "nguon": "nen_phut"}
    if kq is None:                                     # chưa có dữ liệu của mốc mục tiêu -> phiên chính thức gần nhất
        truoc = [x for x in chinh_thuc if x < ngay_mt] if loai_mt == "sang" else [x for x in chinh_thuc if x <= ngay_mt]
        if not truoc:
            truoc = chinh_thuc[-1:]
        if not truoc:
            return {"ngay": None, "loai": None, "den_phut": None, "nguon": None, "muc_tieu": (ngay_mt, loai_mt),
                    "nhan": "Chưa có dữ liệu", "ghi_chu": "Cơ sở dữ liệu chưa có phiên nào.", "ke_tiep": ke_tiep,
                    "khoa": ("rong",)}
        kq = {"ngay": truoc[-1], "loai": "ngay", "nguon": "chinh_thuc"}
        hom_nay = bay_gio.date().isoformat()
        if loai_mt == "sang":
            ghi_chu = (f"Chưa có số liệu cuối phiên sáng {_dd(ngay_mt)} (web đang lấy nến 1 phút từ SSI, hoặc hôm nay "
                       "sàn nghỉ). Đang hiển thị cuối ngày giao dịch gần nhất.")
        elif ngay_mt == hom_nay or ngay_mt > truoc[-1]:
            ghi_chu = (f"Chưa có dữ liệu ngày {_dd(ngay_mt)} (đang tải từ SSI, hoặc hôm đó sàn nghỉ). Đang hiển thị "
                       "ngày giao dịch gần nhất có dữ liệu.")
    kq["den_phut"] = "11:30" if kq["loai"] == "sang" else "15:00"
    ten = "cuối phiên sáng" if kq["loai"] == "sang" else "cuối ngày"
    kq["nhan"] = f"Số liệu chốt {ten} {_dd(kq['ngay'])} ({kq['den_phut']})"
    kq.update(ghi_chu=ghi_chu, muc_tieu=(ngay_mt, loai_mt), ke_tiep=ke_tiep,
              khoa=(kq["ngay"], kq["loai"], kq["nguon"]))
    return kq
