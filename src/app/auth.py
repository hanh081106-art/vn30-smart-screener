"""Đăng ký / đăng nhập (mức nguyên mẫu) và lưu cài đặt người dùng (hồ sơ đầu tư, Danh mục của tôi).

- Mật khẩu băm bằng PBKDF2-HMAC-SHA256, 200.000 vòng, salt ngẫu nhiên 16 byte cho mỗi tài khoản.
- So sánh bằng hmac.compare_digest (chống tấn công đo thời gian).
- Không có tài khoản/mật khẩu mặc định nào trong mã nguồn.
- KHÔNG lưu key SSI vào tài khoản.
- Quên mật khẩu: MÃ KHÔI PHỤC (recovery code) cấp một lần khi đăng ký, người dùng tự cất (NIST SP 800-63B-4 công nhận
  mã khôi phục là cách khôi phục tài khoản hợp lệ). Mã 16 ký tự ngẫu nhiên (80 bit), chỉ lưu bản băm như mật khẩu, dùng
  xong là hết hiệu lực và được cấp mã mới. Không cần email.
- Chống dò mật khẩu / mã khôi phục: nhập sai liên tiếp từ lần thứ 3 thì phải chờ, thời gian chờ tăng dần (lần 3: 30 giây,
  lần 4: 50 giây, mỗi lần sau +20 giây). Nhập đúng thì xóa bộ đếm. Đếm riêng cho đăng nhập và cho mã khôi phục.
Giới hạn (nêu trong báo cáo): dữ liệu người dùng là file SQLite cục bộ (data/users.db). Trên Streamlit Community
Cloud ổ đĩa không bền: tài khoản mất khi máy chủ khởi động lại - chưa đạt chuẩn hệ thống thật.
"""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from datetime import datetime, timedelta

from src import config
from src.data.cleaning import gio_viet_nam_hien_tai

DB_USERS = config.THU_MUC_DATA / "users.db"
SO_VONG = 200_000
MAU_TEN = re.compile(r"^[A-Za-z0-9_]{3,30}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT,
    settings TEXT DEFAULT '{}'
);
"""


def ket_noi_users(duong_dan=None) -> sqlite3.Connection:
    duong_dan = duong_dan or DB_USERS
    if str(duong_dan) != ":memory:":
        config.THU_MUC_DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(duong_dan), check_same_thread=False, timeout=30)
    conn.executescript(SCHEMA)
    cot = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    for c in ("recovery_salt", "recovery_hash"):        # CSDL cũ: thêm cột mã khôi phục
        if c not in cot:
            conn.execute(f"ALTER TABLE users ADD COLUMN {c} TEXT")
    conn.execute("CREATE TABLE IF NOT EXISTS failed_attempts (username TEXT, loai TEXT, so_lan INTEGER, lan_cuoi TEXT, "
                 "PRIMARY KEY (username, loai))")
    conn.commit()
    return conn


def _bam(mat_khau: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", mat_khau.encode("utf-8"), salt, SO_VONG).hex()


def dang_ky(conn, ten: str, mat_khau: str) -> tuple:
    """Trả về (thành công?, thông báo)."""
    ten = (ten or "").strip()
    if not MAU_TEN.match(ten):
        return False, "Tên đăng nhập 3-30 ký tự, chỉ gồm chữ không dấu, số và dấu gạch dưới."
    if len(mat_khau or "") < 6:
        return False, "Mật khẩu cần ít nhất 6 ký tự."
    if conn.execute("SELECT 1 FROM users WHERE lower(username) = lower(?)", (ten,)).fetchone():
        return False, "Tên đăng nhập đã tồn tại."
    salt = secrets.token_bytes(16)
    conn.execute("INSERT INTO users (username, salt, password_hash, created_at) VALUES (?,?,?,?)",
                 (ten, salt.hex(), _bam(mat_khau, salt), gio_viet_nam_hien_tai()))
    conn.commit()
    return True, "Đăng ký thành công. Bạn đã được đăng nhập."


def dang_nhap(conn, ten: str, mat_khau: str) -> bool:
    r = conn.execute("SELECT salt, password_hash FROM users WHERE username = ?", ((ten or "").strip(),)).fetchone()
    if not r:
        _bam(mat_khau or "", b"0" * 16)          # tốn thời gian như nhau dù tài khoản không tồn tại
        return False
    return hmac.compare_digest(_bam(mat_khau or "", bytes.fromhex(r[0])), r[1])


def thu_dang_nhap(conn, ten: str, mat_khau: str, bay_gio: datetime = None) -> tuple:
    """Đăng nhập có giới hạn nhập sai. Trả về (thành công?, thông báo lỗi hoặc "")."""
    ten = (ten or "").strip()
    bay_gio = bay_gio or datetime.now()
    cho = so_giay_phai_cho(conn, ten, "dang_nhap", bay_gio)
    if cho:
        return False, f"Nhập sai nhiều lần. Vui lòng thử lại sau {cho} giây."
    if dang_nhap(conn, ten, mat_khau):
        _xoa_sai(conn, ten, "dang_nhap")
        return True, ""
    cho = _ghi_sai(conn, ten, "dang_nhap", bay_gio)
    return False, "Sai tên đăng nhập hoặc mật khẩu." + (f" Vui lòng thử lại sau {cho} giây." if cho else "")


def doc_cai_dat(conn, ten: str) -> dict:
    r = conn.execute("SELECT settings FROM users WHERE username = ?", (ten,)).fetchone()
    try:
        return json.loads(r[0]) if r and r[0] else {}
    except json.JSONDecodeError:
        return {}


def luu_cai_dat(conn, ten: str, cai_dat: dict) -> None:
    conn.execute("UPDATE users SET settings = ? WHERE username = ?",
                 (json.dumps(cai_dat, ensure_ascii=False), ten))
    conn.commit()


def doi_mat_khau(conn, ten: str, mat_khau_cu: str, mat_khau_moi: str) -> tuple:
    """Đổi mật khẩu khi biết mật khẩu cũ. Trả về (thành công?, thông báo). Mỗi lần đổi tạo salt mới."""
    if not dang_nhap(conn, ten, mat_khau_cu):
        return False, "Mật khẩu hiện tại không đúng."
    if len(mat_khau_moi or "") < 6:
        return False, "Mật khẩu mới cần ít nhất 6 ký tự."
    salt = secrets.token_bytes(16)
    conn.execute("UPDATE users SET salt = ?, password_hash = ? WHERE username = ?",
                 (salt.hex(), _bam(mat_khau_moi, salt), ten))
    conn.commit()
    return True, "Đã đổi mật khẩu."


def xoa_tai_khoan(conn, ten: str, mat_khau: str) -> tuple:
    """Xóa tài khoản và mọi cài đặt đã lưu (cần nhập đúng mật khẩu)."""
    if not dang_nhap(conn, ten, mat_khau):
        return False, "Mật khẩu không đúng."
    conn.execute("DELETE FROM users WHERE username = ?", (ten,))
    conn.commit()
    return True, "Đã xóa tài khoản."


# ---------------- Mã khôi phục (quên mật khẩu) ----------------
BANG_KY_TU = "ABCDEFGHJKMNPQRSTVWXYZ23456789"   # bỏ I, L, O, U, 0, 1 cho khỏi nhầm khi chép tay
SO_LAN_SAI_BAT_DAU_CHO = 3   # từ lần sai thứ 3 thì phải chờ
GIAY_CHO_DAU = 30            # lần sai thứ 3: 30 giây
GIAY_CHO_THEM = 20           # mỗi lần sai tiếp theo: +20 giây (lần 4: 50, lần 5: 70, ...)


def _chuan_ma(ma: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (ma or "").upper())


def tao_ma_khoi_phuc(conn, ten: str) -> str:
    """Cấp mã khôi phục MỚI cho tài khoản (mã cũ hết hiệu lực). Trả về mã dạng XXXX-XXXX-XXXX-XXXX để hiện MỘT lần."""
    ma = "".join(secrets.choice(BANG_KY_TU) for _ in range(16))
    salt = secrets.token_bytes(16)
    conn.execute("UPDATE users SET recovery_salt = ?, recovery_hash = ? WHERE username = ?",
                 (salt.hex(), _bam(ma, salt), ten))
    conn.commit()
    return "-".join(ma[i:i + 4] for i in range(0, 16, 4))


def co_ma_khoi_phuc(conn, ten: str) -> bool:
    r = conn.execute("SELECT recovery_hash FROM users WHERE username = ?", (ten,)).fetchone()
    return bool(r and r[0])


def thoi_gian_cho(so_lan_sai: int) -> int:
    """Số giây phải chờ sau `so_lan_sai` lần nhập sai liên tiếp (0 nếu chưa tới ngưỡng)."""
    if so_lan_sai < SO_LAN_SAI_BAT_DAU_CHO:
        return 0
    return GIAY_CHO_DAU + GIAY_CHO_THEM * (so_lan_sai - SO_LAN_SAI_BAT_DAU_CHO)


def so_giay_phai_cho(conn, ten: str, loai: str, bay_gio: datetime) -> int:
    """Còn phải chờ bao nhiêu giây (làm tròn lên) mới được thử tiếp; 0 nếu được thử ngay."""
    r = conn.execute("SELECT so_lan, lan_cuoi FROM failed_attempts WHERE username = ? AND loai = ?",
                     (ten, loai)).fetchone()
    if not r:
        return 0
    het = datetime.fromisoformat(r[1]) + timedelta(seconds=thoi_gian_cho(r[0]))
    con = (het - bay_gio).total_seconds()
    return int(con) + (con % 1 > 0) if con > 0 else 0


def _ghi_sai(conn, ten: str, loai: str, bay_gio: datetime) -> int:
    """Ghi thêm một lần sai; trả về số giây phải chờ trước lần thử tiếp."""
    conn.execute("INSERT INTO failed_attempts VALUES (?, ?, 1, ?) ON CONFLICT(username, loai) "
                 "DO UPDATE SET so_lan = so_lan + 1, lan_cuoi = excluded.lan_cuoi", (ten, loai, bay_gio.isoformat()))
    conn.commit()
    return so_giay_phai_cho(conn, ten, loai, bay_gio)


def _xoa_sai(conn, ten: str, loai: str) -> None:
    conn.execute("DELETE FROM failed_attempts WHERE username = ? AND loai = ?", (ten, loai))
    conn.commit()


def khoi_phuc_mat_khau(conn, ten: str, ma: str, mat_khau_moi: str, bay_gio: datetime = None) -> tuple:
    """Đặt mật khẩu mới bằng mã khôi phục. Trả về (thành công?, thông báo, mã khôi phục mới hoặc None).
    Thông báo lỗi giống nhau dù sai tên hay sai mã (không để lộ tên đăng nhập nào tồn tại)."""
    ten = (ten or "").strip()
    bay_gio = bay_gio or datetime.now()
    cho = so_giay_phai_cho(conn, ten, "khoi_phuc", bay_gio)
    if cho:
        return False, f"Nhập sai nhiều lần. Vui lòng thử lại sau {cho} giây.", None
    if len(mat_khau_moi or "") < 6:
        return False, "Mật khẩu mới cần ít nhất 6 ký tự.", None
    r = conn.execute("SELECT recovery_salt, recovery_hash FROM users WHERE username = ?", (ten,)).fetchone()
    dung = bool(r and r[0] and r[1]) and hmac.compare_digest(_bam(_chuan_ma(ma), bytes.fromhex(r[0])), r[1])
    if not (r and r[0]):
        _bam(_chuan_ma(ma), b"0" * 16)                   # tốn thời gian như nhau
    if not dung:
        cho = _ghi_sai(conn, ten, "khoi_phuc", bay_gio)
        return False, ("Tên đăng nhập hoặc mã khôi phục không đúng."
                       + (f" Vui lòng thử lại sau {cho} giây." if cho else "")), None
    salt = secrets.token_bytes(16)
    conn.execute("UPDATE users SET salt = ?, password_hash = ? WHERE username = ?",
                 (salt.hex(), _bam(mat_khau_moi, salt), ten))
    conn.commit()
    _xoa_sai(conn, ten, "khoi_phuc")
    _xoa_sai(conn, ten, "dang_nhap")
    return True, "Đã đặt mật khẩu mới.", tao_ma_khoi_phuc(conn, ten)   # mã cũ dùng rồi -> cấp mã mới
