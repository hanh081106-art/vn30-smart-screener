"""Bộ nhớ đệm cho các phép tính nặng (điểm nhân tố, kiểm định) - thay cho st.cache_* ở các hàm nặng.

Vì sao không dùng st.cache_data/st.cache_resource:
- cache_data sao chép toàn bộ kết quả ở mỗi lần gọi (rất chậm với khoảng 400 mã x vài trăm phiên);
- các hàm cache của Streamlit gắn với phiên trình duyệt (hiện spinner...) nên không gọi an toàn từ luồng nền.
Ở đây: kết quả giữ trong bộ nhớ của tiến trình (dùng chung mọi người xem, không sao chép), mỗi khóa chỉ tính MỘT lần
kể cả khi nhiều luồng cùng gọi, có thể lưu xuống đĩa để khởi động lại web không phải tính lại. Khóa gồm "phiên bản dữ
liệu" (dấu vân tay nội dung CSDL), nên dữ liệu đổi thì tự tính lại, dữ liệu không đổi thì dùng lại.
Mô-đun được import một lần nên trạng thái tồn tại qua các lần Streamlit chạy lại app.py.
"""
import hashlib
import logging
import pickle
import threading
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

log = logging.getLogger("bo_nho")

_KHO = {}                     # tên hàm -> OrderedDict(khóa -> kết quả)
_KHOA_CHUNG = threading.Lock()
_KHOA_RIENG = {}              # (tên hàm, khóa) -> Lock: mỗi khóa chỉ tính một lần
THU_MUC_DIA = None            # đặt từ app: thư mục data/ (tệp bo_nho_*.db, đã nằm trong .gitignore)
TEP_TOC_DO = None             # đặt từ app: logs/toc_do.log - ghi các phép tính/lần vẽ chậm để đo trên máy thật


def ghi_toc_do(viec: str, giay: float, nguong: float = 1.0):
    """Ghi một dòng vào nhật ký tốc độ nếu việc mất từ `nguong` giây trở lên (không chứa dữ liệu cá nhân hay khóa)."""
    if TEP_TOC_DO is None or giay < nguong:
        return
    try:
        Path(TEP_TOC_DO).parent.mkdir(parents=True, exist_ok=True)
        with open(TEP_TOC_DO, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {giay:7.1f}s  {viec}  [{threading.current_thread().name}]\n")
    except Exception:                                  # nhật ký phụ, không để ảnh hưởng web
        pass


def _tep(ten, khoa) -> Path:
    h = hashlib.md5(repr(khoa).encode("utf-8")).hexdigest()[:16]
    # đuôi .db để khớp quy tắc 'data/*.db' trong .gitignore -> tệp đệm không bị commit lên GitHub
    return THU_MUC_DIA / f"bo_nho_{ten}_{h}.db"


def da_co(ten: str, *khoa) -> bool:
    """Kết quả cho khóa này đã sẵn sàng (trong bộ nhớ hoặc trên đĩa) chưa - để báo "đang tính" cho người xem."""
    with _KHOA_CHUNG:
        if khoa in _KHO.get(ten, {}):
            return True
    return THU_MUC_DIA is not None and _tep(ten, khoa).exists()


def nho(so_toi_da: int = 8, luu_dia: bool = False):
    def trang_tri(ham):
        ten = ham.__name__

        def bao(*khoa):
            with _KHOA_CHUNG:
                kho = _KHO.setdefault(ten, OrderedDict())
                if khoa in kho:
                    kho.move_to_end(khoa)
                    return kho[khoa]
                khoa_rieng = _KHOA_RIENG.setdefault((ten, khoa), threading.Lock())
            with khoa_rieng:
                with _KHOA_CHUNG:
                    if khoa in kho:
                        return kho[khoa]
                kq, da_doc = None, False
                bat_dau = time.time()
                tep = _tep(ten, khoa) if (luu_dia and THU_MUC_DIA is not None) else None
                if tep is not None and tep.exists():
                    try:
                        with open(tep, "rb") as f:
                            kq, da_doc = pickle.load(f), True
                    except Exception as e:            # tệp hỏng / khác phiên bản thư viện -> tính lại
                        log.warning("Bỏ tệp đệm %s: %s", tep.name, e)
                if da_doc:
                    ghi_toc_do(f"đọc tệp đệm {ten}", time.time() - bat_dau, 0.5)
                if not da_doc:
                    kq = ham(*khoa)
                    ghi_toc_do(f"tính {ten}", time.time() - bat_dau)
                    if tep is not None:
                        try:
                            THU_MUC_DIA.mkdir(parents=True, exist_ok=True)
                            with open(tep, "wb") as f:
                                pickle.dump(kq, f, protocol=pickle.HIGHEST_PROTOCOL)
                            cu = sorted(THU_MUC_DIA.glob(f"bo_nho_{ten}_*.db"), key=lambda p: p.stat().st_mtime)
                            for p in cu[:-so_toi_da]:                # chỉ giữ vài phiên bản gần nhất
                                p.unlink(missing_ok=True)
                        except Exception as e:
                            log.warning("Không lưu được tệp đệm %s: %s", tep.name, e)
                with _KHOA_CHUNG:
                    kho[khoa] = kq
                    while len(kho) > so_toi_da:
                        kho.popitem(last=False)
                    _KHOA_RIENG.pop((ten, khoa), None)
                return kq

        bao.__name__ = ten
        return bao
    return trang_tri


_DA_LAM_NONG = set()


def lam_nong(phien_ban, cac_viec: list):
    """Chạy trước (luồng nền) các phép tính nặng cho một phiên bản dữ liệu, mỗi phiên bản một lần."""
    with _KHOA_CHUNG:
        if phien_ban in _DA_LAM_NONG:
            return
        _DA_LAM_NONG.add(phien_ban)

    def chay():
        for ham, khoa in cac_viec:
            try:
                ham(*khoa)
            except Exception as e:                        # lỗi sẽ hiện lại khi trang tự gọi; không làm sập luồng
                log.warning("Tính trước %s lỗi: %s", getattr(ham, "__name__", ham), e)
    threading.Thread(target=chay, name="lam_nong", daemon=True).start()
