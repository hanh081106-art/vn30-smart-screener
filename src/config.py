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
KHOANG_CACH_GOI_TOI_THIEU = 0.5          # giây giữa 2 lần gọi -> tối đa 2 yêu cầu/giây
SO_LAN_THU_LAI = 3
TIMEOUT_GIAY = 30

# --- Phạm vi dữ liệu ---
CHI_SO_MAC_DINH = "VN30"                 # nhóm cổ phiếu được xếp hạng
SAN_MAC_DINH = "HOSE"                    # sàn dùng làm thị trường tham chiếu (VNINDEX)
NGAY_BAT_DAU_LICH_SU = "2025/05/01"      # khoảng 18 tháng lịch sử cho backtest
SO_NGAY_MOI_LAN_GOI = 90                 # chia khoảng thời gian dài thành từng đoạn 90 ngày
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
