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
CHI_SO_MAC_DINH = "VN30"                 # rổ dùng cho H1 (sổ lệnh từng giây) và các kiểm định V1-H3 đã đăng ký
SAN_MAC_DINH = "HOSE"                    # sàn dùng làm thị trường tham chiếu (VNINDEX)
SAN_PHAN_TICH = ("HOSE", "HNX", "UPCOM")  # phạm vi sản phẩm: toàn bộ cổ phiếu phổ thông 3 sàn
SAN_KIEM_DINH_H4 = ("HOSE", "HNX")       # phạm vi H4 ĐÃ ĐĂNG KÝ TRƯỚC (không gồm UPCoM) - không đổi
# Nhóm chỉ số dùng làm bộ lọc trên web (thành phần lấy từ securitiesByBoard?index=...). Mỗi nhóm có khoảng số mã
# hợp lệ: nếu API bỏ qua tham số index và trả cả sàn thì số mã vượt khoảng -> loại, không lưu nhầm.
NHOM_CHI_SO = {
    "VN30": ("VN30 · 30 mã vốn hóa lớn, thanh khoản cao nhất HOSE", 20, 40),
    "VN100": ("VN100 · VN30 + Midcap", 70, 130),
    "VNMID": ("VN Midcap · vốn hóa vừa", 30, 120),
    "VNSML": ("VN Smallcap · vốn hóa nhỏ", 30, 300),
    "HNX30": ("HNX30 · 30 mã lớn nhất HNX", 20, 40),
}
MA_TOAN_BO = "TOAN_BO"                   # mã nhóm trong bảng universe cho toàn bộ HOSE + HNX + UPCoM
BIEN_DO = {"HOSE": 0.07, "HNX": 0.10, "UPCOM": 0.15}   # biên độ dao động giá theo sàn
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

# --- Tham số phương pháp tài chính (giải thích trong báo cáo mục 5) ---
CUA_SO_DONG_LUONG = 20      # ~1 tháng giao dịch: động lượng & độ biến động
CUA_SO_THANH_KHOAN = 20     # ADTV20: giá trị giao dịch bình quân 20 phiên
CUA_SO_KHOI_NGOAI = 10      # dòng tiền khối ngoại tích lũy 2 tuần
CUA_SO_CUNG_CAU = 5         # mất cân bằng đặt mua/bán bình quân 1 tuần
TY_LE_PHIEN_TOI_THIEU = 0.75  # cửa sổ phải có >= 75% số phiên mới tính (vd 15/20)
NGUONG_ADTV_TOI_THIEU = 10e9  # loại mã có ADTV20 < 10 tỷ đồng (thanh khoản không đủ)
GIOI_HAN_Z = 3.0            # cắt điểm z ở ±3 để 1 giá trị cực đoan không chi phối xếp hạng
SO_MA_TOI_THIEU_XEP_HANG = 10  # cần >= 10 mã đủ dữ liệu mới chuẩn hóa được theo mặt cắt
NGUONG_HET_ROOM = 0.02      # room ngoại còn lại < 2% tổng room -> cảnh báo "gần hết room"
SO_PHIEN_MOT_NAM = 250

# Bộ trọng số (người dùng chọn trên web). Mặc định "Cân bằng" = trọng số bằng nhau.
BO_TRONG_SO = {
    "Cân bằng":        {"dong_luong": 1.0, "thanh_khoan": 1.0, "khoi_ngoai": 1.0, "cung_cau": 1.0, "rui_ro": 1.0},
    "Động lượng":      {"dong_luong": 2.0, "thanh_khoan": 1.0, "khoi_ngoai": 1.0, "cung_cau": 1.0, "rui_ro": 0.5},
    "Phòng thủ":       {"dong_luong": 1.0, "thanh_khoan": 1.5, "khoi_ngoai": 1.0, "cung_cau": 0.5, "rui_ro": 2.0},
    "Theo dòng tiền":  {"dong_luong": 1.0, "thanh_khoan": 1.0, "khoi_ngoai": 2.0, "cung_cau": 1.5, "rui_ro": 0.5},
}

# --- Tham số backtest ---
CHU_KY_TAI_CAN_BANG = 5     # xếp hạng lại mỗi 5 phiên (~1 tuần), đo lợi suất 5 phiên kế tiếp
SO_MA_DANH_MUC = 5          # nhóm Top 5 / Bottom 5
PHI_MUA = 0.0015            # phí môi giới 0,15%
PHI_BAN = 0.0025            # phí 0,15% + thuế bán 0,1%
TY_LE_TRONG_MAU = 2 / 3     # 2/3 đầu: trong mẫu; 1/3 sau: ngoài mẫu
