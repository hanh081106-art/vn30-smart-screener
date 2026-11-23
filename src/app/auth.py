"""Đăng ký / đăng nhập (mức nguyên mẫu, chạy trên máy cá nhân) và lưu cài đặt người dùng.

- Mật khẩu băm bằng PBKDF2-HMAC-SHA256, 200.000 vòng, salt ngẫu nhiên 16 byte cho mỗi tài khoản.
- So sánh bằng hmac.compare_digest (chống tấn công đo thời gian).
- Không có tài khoản/mật khẩu mặc định nào trong mã nguồn.
- KHÔNG lưu key SSI vào tài khoản.
- Quên mật khẩu: MÃ KHÔI PHỤC (recovery code) cấp một lần khi đăng ký, người dùng tự cất (NIST SP 800-63B-4 công nhận
  mã khôi phục là cách khôi phục tài khoản hợp lệ). Mã 16 ký tự ngẫu nhiên (80 bit), chỉ lưu bản băm như mật khẩu, dùng
  xong là hết hiệu lực và được cấp mã mới. Nhập sai mã quá 5 lần thì khóa khôi phục 15 phút. Không cần email.
Giới hạn (nêu trong báo cáo): không giới hạn số lần đăng nhập sai, dữ liệu người dùng là file SQLite cục bộ - chưa đạt
chuẩn hệ thống thật.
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
    conn.execute("CREATE TABLE IF NOT EXISTS recovery_attempts (username TEXT PRIMARY KEY, so_lan INTEGER, tu_luc TEXT)")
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
SO_LAN_SAI_TOI_DA = 5
KHOA_PHUT = 15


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


def _dang_bi_khoa(conn, ten: str, bay_gio: datetime):
    r = conn.execute("SELECT so_lan, tu_luc FROM recovery_attempts WHERE username = ?", (ten,)).fetchone()
    if not r:
        return None
    so_lan, tu_luc = r
    het = datetime.fromisoformat(tu_luc) + timedelta(minutes=KHOA_PHUT)
    if bay_gio >= het:
        conn.execute("DELETE FROM recovery_attempts WHERE username = ?", (ten,))
        conn.commit()
        return None
    return het if so_lan >= SO_LAN_SAI_TOI_DA else None


def khoi_phuc_mat_khau(conn, ten: str, ma: str, mat_khau_moi: str, bay_gio: datetime = None) -> tuple:
    """Đặt mật khẩu mới bằng mã khôi phục. Trả về (thành công?, thông báo, mã khôi phục mới hoặc None).
    Thông báo lỗi giống nhau dù sai tên hay sai mã (không để lộ tên đăng nhập nào tồn tại)."""
    ten = (ten or "").strip()
    bay_gio = bay_gio or datetime.now()
    het = _dang_bi_khoa(conn, ten, bay_gio)
    if het:
        return False, f"Nhập sai quá {SO_LAN_SAI_TOI_DA} lần. Thử lại sau {het:%H:%M}.", None
    if len(mat_khau_moi or "") < 6:
        return False, "Mật khẩu mới cần ít nhất 6 ký tự.", None
    r = conn.execute("SELECT recovery_salt, recovery_hash FROM users WHERE username = ?", (ten,)).fetchone()
    dung = bool(r and r[0] and r[1]) and hmac.compare_digest(_bam(_chuan_ma(ma), bytes.fromhex(r[0])), r[1])
    if not (r and r[0]):
        _bam(_chuan_ma(ma), b"0" * 16)                   # tốn thời gian như nhau
    if not dung:
        cu = conn.execute("SELECT so_lan, tu_luc FROM recovery_attempts WHERE username = ?", (ten,)).fetchone()
        if cu:
            conn.execute("UPDATE recovery_attempts SET so_lan = so_lan + 1 WHERE username = ?", (ten,))
        else:
            conn.execute("INSERT INTO recovery_attempts VALUES (?, 1, ?)", (ten, bay_gio.isoformat()))
        conn.commit()
        return False, "Tên đăng nhập hoặc mã khôi phục không đúng.", None
    salt = secrets.token_bytes(16)
    conn.execute("UPDATE users SET salt = ?, password_hash = ? WHERE username = ?",
                 (salt.hex(), _bam(mat_khau_moi, salt), ten))
    conn.execute("DELETE FROM recovery_attempts WHERE username = ?", (ten,))
    conn.commit()
    return True, "Đã đặt mật khẩu mới.", tao_ma_khoi_phuc(conn, ten)   # mã cũ dùng rồi -> cấp mã mới
