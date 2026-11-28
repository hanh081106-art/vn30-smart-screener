"""Cấu hình chung của dự án: đường dẫn, hằng số, cách ghi nhật ký (log)."""
import logging
from pathlib import Path

# Thư mục gốc của dự án (thư mục chứa src/)
GOC = Path(__file__).resolve().parent.parent

THU_MUC_DATA = GOC / "data"
DB_PATH = THU_MUC_DATA / "screener.db"   # cơ sở dữ liệu SQLite
THU_MUC_LOG = GOC / "logs"

# --- SSI FastConnect API v3 ---
SSI_BASE_URL = "https://api.ssi.com.vn/api/v3"
DINH_DANG_NGAY_API = "%Y/%m/%d"          # đã kiểm chứng bằng phản hồi thật: 2026/11/03
KHOANG_CACH_GOI_TOI_THIEU = 0.4          # giây giữa 2 lần gọi -> tối đa 2,5 yêu cầu/giây (tự chờ khi gặp 429)
SO_LAN_THU_LAI = 3
TIMEOUT_GIAY = 30

# --- Phạm vi dữ liệu ---
CHI_SO_MAC_DINH = "VN30"                 # rổ VN30: nhóm 1 của sản phẩm, và rổ ghi sổ lệnh từng giây (H1)
SAN_MAC_DINH = "HOSE"                    # sàn duy nhất của sản phẩm; chỉ số đại diện cả sàn là VNINDEX
SAN_PHAN_TICH = ("HOSE",)                # phạm vi sản phẩm: cổ phiếu phổ thông HOSE
MA_TOAN_BO = "TOAN_BO"                   # mã nhóm trong bảng universe cho toàn bộ cổ phiếu HOSE
# Hai nhóm chấm điểm và xếp hạng RIÊNG (không trộn): VN30 và HOSE ngoài VN30. "TOAN_BO" chỉ dùng để xem (bảng giá).
NHOM_XEP_HANG = {"VN30": "VN30", "NGOAI_VN30": "HOSE ngoài VN30"}
BIEN_DO = {"HOSE": 0.07}                 # biên độ dao động giá cổ phiếu HOSE (Quy chế giao dịch HOSE)
# Mốc chốt số liệu trang Tổng quan: hết phiên sáng (nghỉ trưa 11:30) và hết ngày (15:00, sau giao dịch thỏa thuận)
MOC_CHOT_SANG = (11, 30)
MOC_CHOT_NGAY = (15, 0)
NGAY_BAT_DAU_LICH_SU = "2025/05/01"      # khoảng 18 tháng lịch sử cho backtest
SO_NGAY_MOI_LAN_GOI = 140                # mỗi lần gọi <= 140 ngày lịch (<= 100 phiên = 1 trang 100 dòng)
SO_NGAY_LAY_LAI = 7                      # khi cập nhật hằng ngày, lấy lại 7 ngày gần nhất phòng dữ liệu đến muộn/sửa đổi


def cai_dat_log(ten_file: str = "thu_thap.log") -> None:
    """Ghi log ra cả màn hình và file logs/<ten_file> để truy vết lỗi."""
    THU_MUC_LOG.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.FileHandler(THU_MUC_LOG / ten_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


LOGGER_UNG_DUNG = ("services", "ssi_api", "collector", "intraday", "chi_so", "nen_phut_rest", "phien_thieu", "bo_nho")


def ghi_log_ung_dung(ten_file: str = "web.log") -> None:
    """Khi chạy web: ghi nhật ký của các lớp kết nối/thu thập ra logs/<ten_file> (kèm thời điểm, mức, nguồn) để xác
    định nguyên nhân khi mất kết nối hoặc API trả lỗi. Chỉ thêm FileHandler vào logger của ứng dụng, không đụng
    logger gốc của Streamlit; gọi nhiều lần cũng chỉ gắn một lần."""
    THU_MUC_LOG.mkdir(parents=True, exist_ok=True)
    duong_dan = str((THU_MUC_LOG / ten_file).resolve())
    dinh_dang = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S")
    for ten in LOGGER_UNG_DUNG:
        lg = logging.getLogger(ten)
        lg.setLevel(logging.INFO)
        if not any(isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", "") == duong_dan for h in lg.handlers):
            h = logging.FileHandler(duong_dan, encoding="utf-8")
            h.setFormatter(dinh_dang)
            lg.addHandler(h)


# --- Tham số phương pháp tài chính (giải thích trong báo cáo mục 5) ---
CUA_SO_DONG_LUONG = 60      # ~3 tháng giao dịch: động lượng (khung 3-12 tháng, Jegadeesh & Titman 1993)
CUA_SO_BIEN_DONG = 20       # độ biến động 20 phiên (trang Dự báo & rủi ro)
CUA_SO_THANH_KHOAN = 20     # ADTV20: giá trị giao dịch bình quân 20 phiên
CUA_SO_KHOI_NGOAI = 10      # dòng tiền khối ngoại tích lũy 2 tuần
CUA_SO_CUNG_CAU = 5         # mất cân bằng đặt mua/bán bình quân 1 tuần
TY_LE_PHIEN_TOI_THIEU = 0.75  # cửa sổ phải có >= 75% số phiên mới tính (vd 15/20)
NGUONG_ADTV_TOI_THIEU = 10e9  # loại mã có ADTV20 < 10 tỷ đồng (thanh khoản không đủ)
SO_MA_TOI_THIEU_XEP_HANG = 10  # cần >= 10 mã đủ dữ liệu mới chuẩn hóa được theo mặt cắt
NGUONG_HET_ROOM = 0.02      # room ngoại còn lại < 2% tổng room -> cảnh báo "gần hết room"
SO_PHIEN_MOT_NAM = 250

# Bộ trọng số 4 tiêu chí (người dùng chọn trên web). Mặc định "Cân bằng" = chia đều (DeMiguel, Garlappi & Uppal 2009:
# ngoài mẫu, không mô hình tối ưu nào thắng đều đặn cách chia đều 1/N). Không tự tối ưu trọng số theo dữ liệu quá khứ.
# --- Hồ sơ đầu tư: mỗi hồ sơ = bộ trọng số 4 tiêu chí + giới hạn rủi ro dự báo (nửa phiên kế tiếp) ---
# Mức nhấn 2 (gấp đôi một tiêu chí) là QUY ƯỚC THIẾT KẾ, không tối ưu theo dữ liệu quá khứ.
# Thận trọng nhấn thanh khoản (dễ mua bán, chi phí thấp - Amihud 2002); Cân bằng trọng số đều (DeMiguel, Garlappi &
# Uppal 2009); Chủ động nhấn động lượng (Jegadeesh & Titman 1993). Ngưỡng thanh khoản xếp hạng chung cho mọi hồ sơ.
BO_TRONG_SO = {
    "Thận trọng": {"dong_luong": 1.0, "thanh_khoan": 2.0, "cung_cau": 1.0, "khoi_ngoai": 1.0},
    "Cân bằng":   {"dong_luong": 1.0, "thanh_khoan": 1.0, "cung_cau": 1.0, "khoi_ngoai": 1.0},
    "Chủ động":   {"dong_luong": 2.0, "thanh_khoan": 1.0, "cung_cau": 1.0, "khoi_ngoai": 1.0},
}
GIOI_HAN_RUI_RO = {"tat_ca": "Mọi mức rủi ro", "loai_cao": "Loại mức Cao", "chi_thap": "Chỉ mức Thấp"}
HO_SO = {
    "Thận trọng": {"rui_ro": "loai_cao",
                   "y_tuong": "Ưu tiên mã dễ mua bán, tránh mã dự báo dao động mạnh ở nửa phiên tới."},
    "Cân bằng":   {"rui_ro": "tat_ca",
                   "y_tuong": "Bốn tiêu chí như nhau, không giới hạn rủi ro. Đây là cấu hình phần kiểm chứng dùng để "
                              "kiểm định."},
    "Chủ động":   {"rui_ro": "tat_ca",
                   "y_tuong": "Ưu tiên mã có xu hướng giá mạnh, chấp nhận dao động lớn."},
}
HO_SO_MAC_DINH = "Cân bằng"
NGUONG_ADTV_VN30 = 0.0      # VN30: không lọc thanh khoản (cả 30 mã đều thanh khoản cao)

# --- Tham số backtest ---
CHU_KY_TAI_CAN_BANG = 5     # xếp hạng lại mỗi 5 phiên (~1 tuần), đo lợi suất 5 phiên kế tiếp
SO_MA_DANH_MUC = 5          # nhóm Top 5 / Bottom 5
PHI_MUA = 0.0015            # phí môi giới 0,15%
PHI_BAN = 0.0025            # phí 0,15% + thuế bán 0,1%
TY_LE_TRONG_MAU = 2 / 3     # 2/3 đầu: trong mẫu; 1/3 sau: ngoài mẫu
