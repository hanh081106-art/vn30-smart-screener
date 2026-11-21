"""Smart Screener HOSE - giao diện web (Streamlit).

Chạy:  streamlit run app.py      (hoặc bấm đúp CHAY_WEB.bat)
- Phạm vi: cổ phiếu phổ thông HOSE, chia 2 nhóm chấm điểm RIÊNG: VN30 và HOSE ngoài VN30.
- 7 trang: Tổng quan · Bảng giá · Chấm điểm & lọc · Dự báo & rủi ro · Kiểm chứng · Phương pháp & dữ liệu · Tài khoản.
- Mọi trang tự cập nhật (3 giây/lần), không cần bấm tải lại. Riêng Tổng quan đứng yên tại mốc kết thúc phiên gần
  nhất (cuối phiên sáng 11:30 / cuối ngày 15:00) và tự chuyển khi qua mốc mới.
- Mọi bằng chứng được tính lại từ dữ liệu mới nhất, không chép số từ báo cáo.
"""
import contextlib
import html
import os
import shutil

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv

from src import config
from src.analytics import backtest as bt
from src.analytics import evidence as ev
from src.analytics import kiem_dinh as kd
from src.analytics.data_quality import bao_cao_chat_luong
from src.analytics.market_state import nhan_dinh
from src.analytics.pipeline import doc_du_lieu, tinh_co_ban, tinh_nhom
from src.app import auth
from src.app import bo_nho
from src.app import ui

bo_nho.THU_MUC_DIA = config.THU_MUC_DATA
from src.app.services import DichVuNen, gio_vn, trong_gio_giao_dich
from src.data import storage
from src.data.intraday import DB_INTRADAY, dung_bang_phut_tu_du_lieu_cu, ket_noi_intraday
from src.finance import moc_phien
from src.finance import realtime as rt
from src.finance.factors import NHAN_TO, TEN_NHAN_TO
from src.finance.scoring import bang_xep_hang, giai_thich, them_hang_nganh

st.set_page_config(page_title="Smart Screener · HOSE", page_icon="📊", layout="wide",
                   initial_sidebar_state="collapsed")
load_dotenv()
st.markdown(ui.CSS, unsafe_allow_html=True)

S1, S2, S3 = ui.SERIES
TEN_NGAN = {k: TEN_NHAN_TO[k].split(" (")[0] for k in NHAN_TO}
NGAY_CHOT_H1 = "2026-11-17"   # chốt sớm do giới hạn nguồn lực, quyết định trước khi xem kết quả (docs/dieu_chinh_H1.md)
KHOANG = {"1 tháng": 21, "3 tháng": 63, "6 tháng": 126, "1 năm": 250, "Tất cả": 10_000}
TOAN_BO = config.MA_TOAN_BO
NHOM = config.NHOM_XEP_HANG                      # {"VN30": "VN30", "NGOAI_VN30": "HOSE ngoài VN30"}
CHU_KY_LAM_MOI = 3                               # giây: mọi trang tự cập nhật
PHIEN_BAN_MO_HINH = "hose-2nhom-4tieuchi-1"               # đổi khi đổi cách tính -> không dùng lại kết quả đã lưu của bản cũ
TRANG = ["Tổng quan", "Bảng giá", "Chấm điểm & lọc", "Dự báo & rủi ro", "Kiểm chứng", "Phương pháp & dữ liệu",
         "Tài khoản & cài đặt"]
DO_TRE = ("Độ trễ: giá khớp, sổ lệnh, khối ngoại (SSI đẩy trực tiếp) khoảng 3–5 giây; chỉ số VNINDEX, VN30 tới khoảng "
          "1 phút; phần lịch sử cập nhật vài phút sau 15:00.")


# ======================= Tiện ích =======================
def ve(fig, cao=None):
    fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      margin=dict(l=8, r=8, t=36, b=8), hovermode="x unified", font=dict(size=12, color="#cbd5e1"),
                      legend=dict(orientation="h", y=1.1, x=0, bgcolor="rgba(0,0,0,0)"),
                      title=dict(font=dict(size=13, color="#e5e7eb")), **({"height": cao} if cao else {}))
    fig.update_xaxes(showgrid=False, linecolor="#2a3142")
    fig.update_yaxes(gridcolor="#1f2633", zerolinecolor="#3a4255")
    try:
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    except TypeError:
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})


def bang(df, chon_ma_key=None, **kw):
    """Bảng dữ liệu. Nếu chon_ma_key: cho phép chọn 1 dòng -> trả về mã được chọn (cột 'Mã')."""
    if chon_ma_key:
        try:
            ev_ = st.dataframe(df, width="stretch", hide_index=True, on_select="rerun",
                               selection_mode="single-row", key=chon_ma_key, **kw)
            dong = ev_.selection.rows if ev_ is not None and hasattr(ev_, "selection") else []
            return df.iloc[dong[0]]["Mã"] if dong else None
        except TypeError:
            pass
    try:
        st.dataframe(df, width="stretch", hide_index=True, **kw)
    except TypeError:
        st.dataframe(df, use_container_width=True, hide_index=True, **kw)
    return None


def pct(x, so=2):
    return "—" if x is None or pd.isna(x) else f"{x * 100:+.{so}f}%"


def html_md(s):
    st.markdown(s, unsafe_allow_html=True)


def thoi_gian_file(p):
    return os.path.getmtime(p) if os.path.exists(p) else 0


@st.cache_resource
def _phien_ban_on_dinh():
    return {"gia_tri": None, "mtime": None}


def dau_van_tay_du_lieu():
    """Dấu vân tay NỘI DUNG dữ liệu ngày (số dòng, phiên mới nhất, tổng giá đóng cửa và khối lượng, số mã). Ghi đè dòng
    cũ bằng đúng số liệu cũ (luồng cập nhật lấy lại 7 ngày gần nhất) không đổi dấu vân tay -> không phải tính lại."""
    import sqlite3
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    try:
        a = conn.execute("SELECT COUNT(*), MAX(trading_date), ROUND(TOTAL(close)), ROUND(TOTAL(match_volume)) "
                         "FROM stock_daily").fetchone()
        b = conn.execute("SELECT COUNT(*) FROM universe").fetchone()
        try:                                 # giá tham chiếu/trần/sàn của phiên mới (masterdata) cũng là dữ liệu mới
            b = (f"{b[0]}-{conn.execute('SELECT COUNT(*), MAX(trading_date) FROM master_daily').fetchone()}",)
        except Exception:
            pass
    finally:
        conn.close()
    return f"{a[0]}|{a[1]}|{a[2]:.0f}|{a[3]:.0f}|{b[0]}|{PHIEN_BAN_MO_HINH}"


def phien_ban_du_lieu(dv):
    """Phiên bản dữ liệu ngày dùng làm khóa bộ nhớ đệm. Trong lúc luồng nền đang ghi dữ liệu (tệp đổi liên tục) giữ
    nguyên phiên bản cũ; khi lượt cập nhật XONG mới tính lại dấu vân tay nội dung. Nhờ vậy chuyển trang không phải tính
    lại điểm và kiểm định, số liệu không đổi giữa chừng, và bật lại web dùng lại được kết quả đã lưu trên đĩa."""
    h = _phien_ban_on_dinh()
    dang_ghi = dv is not None and dv.cap_nhat.get("trang_thai") == "đang cập nhật"
    mtime = thoi_gian_file(config.DB_PATH)
    if h["gia_tri"] is None or (not dang_ghi and mtime != h["mtime"]):
        h["gia_tri"], h["mtime"] = dau_van_tay_du_lieu(), mtime
    return h["gia_tri"]


def lam_nong_ket_qua(phien_ban):
    """Tính sẵn (luồng nền) nhân tố, điểm hai nhóm và các kiểm định của phiên bản dữ liệu này, để bấm sang trang
    Chấm điểm / Dự báo / Kiểm chứng không phải chờ."""
    bo_nho.lam_nong(phien_ban, [
        (tinh, (phien_ban, MAC_DINH, config.NGUONG_ADTV_VN30, "VN30")),
        (tinh, (phien_ban, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, "NGOAI_VN30")),
        (bang_chung, (phien_ban,)),
        (bang_chung_pham_vi, (phien_ban, "NGOAI_VN30")),
    ])


def cho_ket_qua(phien_ban, ten_trang):
    """Nếu kết quả kiểm định của trang chưa tính xong, báo rõ cho người xem trong lúc chờ."""
    can = [("bang_chung", (phien_ban,)), ("bang_chung_pham_vi", (phien_ban, "NGOAI_VN30"))]
    if ten_trang in ("Dự báo & rủi ro", "Kiểm chứng") and not all(bo_nho.da_co(t, *k) for t, k in can):
        return st.spinner("Đang chạy kiểm định cho dữ liệu mới nhất (chỉ lần đầu sau khi có dữ liệu mới, khoảng "
                          "1 phút; các lần sau mở ngay)…")
    return contextlib.nullcontext()


def bo_gio_nghi(fig):
    """Trục thời gian trong phiên: bỏ khoảng nghỉ trưa 11:30-13:00 và ngoài giờ, không vẽ đường nối giả."""
    fig.update_xaxes(rangebreaks=[dict(bounds=[11.5, 13], pattern="hour"), dict(bounds=[15, 9], pattern="hour")])
    return fig


def mau_dau(gia_tri):
    return np.where(np.asarray(gia_tri, dtype=float) >= 0, ui.TANG, ui.GIAM)


def chuyen_den_co_phieu(ma):
    """Liên kết giữa các trang: mở phần chi tiết mã (đầu trang Bảng giá) của mã được chọn."""
    st.session_state["_chuyen_trang"] = "Bảng giá"
    st.session_state["ma_chon"] = ma
    st.session_state["bg_ma"] = ma
    st.rerun()


# ======================= Dữ liệu ngày =======================
def dam_bao_co_du_lieu():
    if not config.DB_PATH.exists():
        mau_nen, mau = config.GOC / "data_sample" / "screener.db.gz", config.GOC / "data_sample" / "screener.db"
        config.THU_MUC_DATA.mkdir(exist_ok=True)
        if mau_nen.exists():
            import gzip
            with st.spinner("Lần chạy đầu: đang giải nén dữ liệu mẫu…"), gzip.open(mau_nen, "rb") as f_in, \
                    open(config.DB_PATH, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
        elif mau.exists():
            shutil.copy(mau, config.DB_PATH)
        else:
            st.error("Không tìm thấy dữ liệu (data/screener.db hoặc data_sample/screener.db). "
                     "Hãy chạy: python thu_thap_lich_su.py")
            st.stop()
    ban_luu_phien = config.GOC / "data_sample" / "trong_phien.db.gz"
    if not DB_INTRADAY.exists() and ban_luu_phien.exists():
        # Máy chưa từng ghi dữ liệu trong phiên: dùng bản lưu dữ liệu SSI của phiên gần nhất (sổ lệnh cuối, nến phút, chỉ số)
        import gzip
        config.THU_MUC_DATA.mkdir(exist_ok=True)
        with st.spinner("Lần chạy đầu: đang giải nén dữ liệu phiên gần nhất…"), gzip.open(ban_luu_phien, "rb") as f_in, \
                open(DB_INTRADAY, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out)


@st.cache_resource(show_spinner=False)
def don_du_lieu_ngoai_hose():
    """Một lần mỗi tiến trình: xóa dữ liệu HNX/UPCoM còn lại từ phiên bản trước (CSDL ngày và dữ liệu trong phiên)."""
    from src.data.chi_so import TEN_CHI_SO
    from src.data.intraday import chi_giu_ma
    conn = storage.ket_noi()
    try:
        xoa = storage.chi_giu_hose(conn)
        giu = storage.ma_hose(conn)
    finally:
        conn.close()
    if DB_INTRADAY.exists():
        conn_i = ket_noi_intraday()
        try:
            xoa += chi_giu_ma(conn_i, giu, TEN_CHI_SO)
        finally:
            conn_i.close()
    return xoa


@st.cache_resource(show_spinner=False)
def nhap_so_lenh_cuoi_phien(mtime_tep):
    """Sổ lệnh cuối phiên do máy chủ GitHub tự ghi mỗi ngày (data_sample/so_lenh_cuoi_phien.db.gz). Chỉ bổ sung mã/ngày
    mà máy này CHƯA có (dữ liệu tự ghi trên máy luôn được ưu tiên). Trả về ngày của tệp."""
    import gzip
    import sqlite3
    tep = config.GOC / "data_sample" / "so_lenh_cuoi_phien.db.gz"
    if not tep.exists():
        return None
    tam = config.THU_MUC_DATA / "so_lenh_cuoi_phien_tam.db"
    config.THU_MUC_DATA.mkdir(exist_ok=True)
    with gzip.open(tep, "rb") as f_in, open(tam, "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    conn = ket_noi_intraday(DB_INTRADAY)
    try:
        conn.execute(f"ATTACH DATABASE '{tam.as_posix()}' AS moi")
        ngay = conn.execute("SELECT MAX(substr(trading_time, 1, 10)) FROM moi.quote_latest").fetchone()[0]
        for bang in ("quote_latest", "room_latest"):
            cot = ",".join(r[1] for r in conn.execute(f"PRAGMA moi.table_info({bang})"))
            # bảng *_latest giữ 1 dòng/mã: chỉ thay khi bản trong tệp MỚI HƠN bản máy này đang có
            conn.execute(f"INSERT OR REPLACE INTO main.{bang} ({cot}) SELECT {cot} FROM moi.{bang} AS m "
                         f"WHERE NOT EXISTS (SELECT 1 FROM main.{bang} AS l WHERE l.symbol = m.symbol "
                         f"AND l.trading_time >= m.trading_time)")
        conn.commit()
        conn.execute("DETACH DATABASE moi")
    except sqlite3.Error:
        ngay = None
    finally:
        conn.close()
        tam.unlink(missing_ok=True)
    return ngay


# Các hàm nặng dùng bộ nhớ đệm riêng (bo_nho): trả về ĐÚNG đối tượng đã tính, không sao chép. Các trang chỉ đọc, không
# sửa các đối tượng này. Khóa là `phien_ban` (dấu vân tay nội dung dữ liệu ngày) nên chỉ tính lại khi có dữ liệu mới.
@bo_nho.nho(so_toi_da=8)
def tai_du_lieu(phien_ban, pham_vi=TOAN_BO):
    if pham_vi != TOAN_BO:                  # tách từ dữ liệu toàn sàn đã đọc, không đọc lại CSDL
        from src.analytics.pipeline import loc_theo_pham_vi
        return loc_theo_pham_vi(tai_du_lieu(phien_ban, TOAN_BO), pham_vi)
    conn = storage.ket_noi()
    du = doc_du_lieu(conn, pham_vi)
    du["log"] = storage.doc_bang(conn, "collection_log").tail(60)
    try:
        du["master"] = storage.doc_bang(conn, "master_daily")
    except Exception:                     # CSDL cũ chưa có bảng -> dùng trần/sàn tự tính
        du["master"] = pd.DataFrame(columns=["symbol", "trading_date", "ref_price", "ceiling", "floor"])
    conn.close()
    return du


@bo_nho.nho(so_toi_da=2)
def co_ban(phien_ban):
    """Nhân tố thô của mọi mã HOSE (tính một lần, các nhóm cắt ra từ đây)."""
    return tinh_co_ban(tai_du_lieu(phien_ban, TOAN_BO))


@bo_nho.nho(so_toi_da=12)
def tinh(phien_ban, trong_so_items, nguong_adtv, pham_vi="VN30"):
    """Điểm của một nhóm xếp hạng (VN30 hoặc NGOAI_VN30): chuẩn hóa chỉ trong nhóm. pham_vi=TOAN_BO: mọi mã HOSE
    (chỉ dùng cho phần mô tả chung như trạng thái thị trường, không dùng để xếp hạng)."""
    du = tai_du_lieu(phien_ban, pham_vi)
    return tinh_nhom(co_ban(phien_ban), du["danh_muc"]["symbol"], dict(trong_so_items), nguong_adtv)


MAC_DINH = tuple(config.BO_TRONG_SO["Cân bằng"].items())


@bo_nho.nho(so_toi_da=3, luu_dia=True)
def bang_chung(phien_ban):
    """V1, H2, H3 - nhóm VN30."""
    du = tai_du_lieu(phien_ban, "VN30")
    tt = tinh(phien_ban, MAC_DINH, config.NGUONG_ADTV_VN30, "VN30")
    lich, close = du["lich"], tt["bang"]["close"]
    ic_ky = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], close, lich)
    diem_h3, _ = kd.diem_thich_ung(tt["kq"]["z"], ic_ky, lich)
    return {"v1": ev.bang_chung_v1(close, tt["kq"]["diem"], tt["chi_so"], lich),
            "h2": ev.bang_chung_h2(tt["nt"], lich),
            "h3": bt.chay_backtest(close, diem_h3, tt["chi_so"], lich), "ic_nhan_to": ic_ky}


@bo_nho.nho(so_toi_da=3, luu_dia=True)
def bang_chung_pham_vi(phien_ban, pham_vi):
    """Áp NGUYÊN mô hình (trọng số Cân bằng, mọi tham số giữ nguyên) lên nhóm HOSE ngoài VN30 (H4a, H4b)."""
    du = tai_du_lieu(phien_ban, pham_vi)
    so_ma = du["stock"]["symbol"].nunique()
    if so_ma < 50:
        return {"du_du_lieu": False, "so_ma": so_ma}
    tt = tinh(phien_ban, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, pham_vi)
    kq = ev.bang_chung_h4(tt["nt"], tt["kq"]["diem"], tt["bang"]["close"], du["lich"], so_ma)
    if kq.get("du_du_lieu"):
        kq["ic_nhan_to"] = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], tt["bang"]["close"], du["lich"])
        kq["nguon"] = ev.phan_tich_nguon_h2(tt["nt"]["_ret"], du["lich"])
    return kq


def bang_chung_h4(phien_ban):
    return bang_chung_pham_vi(phien_ban, "NGOAI_VN30")


@st.cache_data(ttl=600, show_spinner="Đang kiểm định H1 trên dữ liệu sổ lệnh VN30…")
def bang_chung_h1(_khoa):
    if not DB_INTRADAY.exists():
        return {"so_ngay": 0, "so_moc": 0}
    conn = ket_noi_intraday()
    q = rt.doc_quotes(conn)
    conn.close()
    if not q.empty:   # H1 chỉ dùng dữ liệu đến hết ngày chốt; dữ liệu ghi sau đó (khi mở web) không đưa vào kiểm định
        q = q[q["ts"].dt.strftime("%Y-%m-%d") <= NGAY_CHOT_H1]
    return rt.kiem_dinh_h1(q)


# ======================= Dữ liệu trong phiên =======================
@st.cache_resource(show_spinner=False)
def chuyen_doi_du_lieu_cu():
    """Một lần mỗi tiến trình: dựng nến phút từ dữ liệu ghi bằng phiên bản cũ (nếu có)."""
    if DB_INTRADAY.exists():
        conn = ket_noi_intraday()
        dung_bang_phut_tu_du_lieu_cu(conn)
        conn.close()
    return True


def _ngay_trong_phien():
    if not DB_INTRADAY.exists():
        return None, None
    conn = ket_noi_intraday()
    return conn, rt.ngay_trong_phien_gan_nhat(conn)


@st.cache_data(ttl=2, show_spinner=False)
def trong_phien_moi_nhat(_khoa):
    """Trạng thái mới nhất mỗi mã (cho bảng giá): sổ lệnh, nến cuối, room."""
    conn, ngay = _ngay_trong_phien()
    if not ngay:
        return None
    kq = {"ngay": ngay, "quotes": rt.doc_so_lenh_moi_nhat(conn, ngay), "nen_cuoi": rt.doc_nen_cuoi_moi_ma(conn, ngay),
          "rooms": rt.doc_room_moi_nhat(conn, ngay)}
    conn.close()
    return kq


@st.cache_data(ttl=8, show_spinner=False)
def trong_phien_nen(_khoa):
    """Toàn bộ nến phút trong ngày (cho biểu đồ toàn thị trường)."""
    conn, ngay = _ngay_trong_phien()
    if not ngay:
        return None
    n = rt.doc_nen_phut(conn, ngay)
    conn.close()
    return {"ngay": ngay, "nen": n}


@st.cache_data(ttl=600, show_spinner=False)
def nguong_obi(_khoa):
    if not DB_INTRADAY.exists():
        return np.nan
    conn = ket_noi_intraday()
    v = rt.nguong_obi_thong_ke(conn)
    conn.close()
    return v


def tham_chieu_va_tran_san(du, ngay):
    """Giá tham chiếu/trần/sàn: masterdata của SSI nếu có; nếu không thì tự tính theo Quy chế giao dịch HOSE (ghi chú
    '≈'): tham chiếu = giá đóng cửa phiên trước, trần/sàn = tham chiếu ± 7% làm tròn theo bước giá.
    Ghi nhớ theo ngày trong chính đối tượng dữ liệu (các khu tự làm mới 3 giây/lần không phải tính lại)."""
    nho = du.setdefault("_tham_chieu", {})
    if ngay not in nho:
        nho[ngay] = _tinh_tham_chieu(du, ngay)
    return nho[ngay]


def _tinh_tham_chieu(du, ngay):
    s = du["stock"]
    truoc = s[s["trading_date"] < ngay].sort_values("trading_date").groupby("symbol").last()
    ref = truoc["close"].copy() if not truoc.empty else pd.Series(dtype=float)
    m = du["master"]
    nguon = "tính theo quy chế HOSE (đóng cửa phiên trước, biên độ ±7%) (≈)"
    tran_san = pd.DataFrame(columns=["ceil", "floor"])
    if not m.empty:
        mm = m[m["trading_date"] == ngay].set_index("symbol")
        if not mm.empty:
            ref = mm["ref_price"].combine_first(ref)
            tran_san = mm.rename(columns={"ceiling": "ceil"})[["ceil", "floor"]]
            nguon = "giá tham chiếu/trần/sàn chính thức từ SSI masterdata"
    return ref, tran_san, nguon


def adtv_truoc(tt, ngay):
    """ADTV20 tính đến phiên LIỀN TRƯỚC ngày đang xem (không lẫn chính phiên đó vào mức kỳ vọng)."""
    a = tt["nt"]["_adtv"]
    truoc = a[a.index < ngay]
    return truoc.iloc[-1] if len(truoc) else a.iloc[-1]


def la_hom_nay(ngay):
    return ngay == gio_vn().strftime("%Y-%m-%d")


# ======================= Phiên làm việc =======================
def khoi_tao_phien():
    ss = st.session_state
    ss.setdefault("nguoi_dung", None)
    ss.setdefault("da_vao", False)              # đã chọn Khách / Đăng nhập / Đăng ký ở màn hình chào chưa
    ss.setdefault("cai_dat", {"bo_trong_so": "Cân bằng", "tuy_chinh": dict(config.BO_TRONG_SO["Cân bằng"]),
                              "theo_doi": [], "nguong_adtv_ty": config.NGUONG_ADTV_TOI_THIEU / 1e9})
    ss.setdefault("loc", {"nganh": [], "nhom": "Toàn HOSE", "thanh_khoan": "Mọi mức", "theo_doi": False})
    ss.setdefault("key", os.getenv("SSI_API_KEY", ""))
    ss.setdefault("secret", os.getenv("SSI_API_SECRET", ""))
    ss.setdefault("lan_cap_nhat_da_thay", 0)


@st.cache_resource(show_spinner=False)
def dich_vu(key, secret):
    dv = DichVuNen(key, secret, os.getenv("SSI_CLIENT_ID", ""))
    dv.bat_dau()
    return dv


def trong_so_hien_tai():
    """Bộ trọng số 4 tiêu chí đang chọn (cài đặt cũ không còn hợp lệ, vd 'Phòng thủ', thì về 'Cân bằng')."""
    cd = st.session_state["cai_dat"]
    if cd.get("bo_trong_so") == "Tùy chỉnh":
        return {k: float(cd.get("tuy_chinh", {}).get(k, 1.0)) for k in NHAN_TO}
    if cd.get("bo_trong_so") not in config.BO_TRONG_SO:
        cd["bo_trong_so"] = "Cân bằng"
    return config.BO_TRONG_SO[cd["bo_trong_so"]]


def nguong_nhom(g, nguong_hose):
    """Ngưỡng thanh khoản để được xếp hạng: VN30 không lọc; HOSE ngoài VN30 theo cài đặt (mặc định 10 tỷ/phiên)."""
    return config.NGUONG_ADTV_VN30 if g == "VN30" else nguong_hose


NHOM_LOC = {"Toàn HOSE": None, "VN30": "VN30", "HOSE ngoài VN30": "NGOAI_VN30"}


def bo_loc_pham_vi(dm: pd.DataFrame, khoa: str, co_nhom: bool = True) -> pd.DataFrame:
    """Bộ lọc dùng chung (giá trị được giữ khi chuyển trang): nhóm (VN30 / HOSE ngoài VN30), ngành, thanh khoản, mã
    đang theo dõi."""
    loc = st.session_state["loc"]
    c = st.columns([1.6, 2.8, 2, 1.4] if co_nhom else [2.8, 2, 1.4])
    i = 0
    if co_nhom:
        ds_nhom = list(NHOM_LOC)
        loc["nhom"] = c[0].selectbox("Nhóm cổ phiếu", ds_nhom,
                                     index=ds_nhom.index(loc.get("nhom")) if loc.get("nhom") in ds_nhom else 0,
                                     key=f"{khoa}_nhom")
        i = 1
    ds_nganh = sorted(dm["icb_name"].dropna().unique())
    loc["nganh"] = c[i].multiselect("Ngành (ICB)", ds_nganh, default=[n for n in loc["nganh"] if n in ds_nganh],
                                    placeholder="Tất cả các ngành", key=f"{khoa}_nganh")
    ds_tk = ["Mọi mức", "≥ 10 tỷ/phiên (đủ điều kiện xếp hạng)", "≥ 50 tỷ/phiên", "< 10 tỷ/phiên (ít thanh khoản)"]
    loc["thanh_khoan"] = c[i + 1].selectbox("Thanh khoản bình quân 20 phiên", ds_tk,
                                            index=ds_tk.index(loc.get("thanh_khoan")) if loc.get("thanh_khoan") in ds_tk else 0,
                                            key=f"{khoa}_tk")
    so_td = len(st.session_state["cai_dat"]["theo_doi"])
    loc["theo_doi"] = c[i + 2].checkbox(f"Mã tôi theo dõi ({so_td})", value=loc.get("theo_doi", False), key=f"{khoa}_td",
                                        help="Danh sách mã bạn tự chọn ở trang 'Tài khoản & cài đặt' (khách cũng dùng "
                                             "được; đăng nhập để lưu lại cho lần sau).")
    d = dm
    if co_nhom and NHOM_LOC.get(loc["nhom"]) == "VN30":
        d = d[d["la_vn30"]]
    elif co_nhom and NHOM_LOC.get(loc["nhom"]) == "NGOAI_VN30":
        d = d[~d["la_vn30"]]
    if loc["nganh"]:
        d = d[d["icb_name"].isin(loc["nganh"])]
    if "adtv_ty" in d:
        if loc["thanh_khoan"].startswith("≥ 10"):
            d = d[d["adtv_ty"] >= config.NGUONG_ADTV_TOI_THIEU / 1e9]
        elif loc["thanh_khoan"].startswith("≥ 50"):
            d = d[d["adtv_ty"] >= 50]
        elif loc["thanh_khoan"].startswith("<"):
            d = d[d["adtv_ty"] < config.NGUONG_ADTV_TOI_THIEU / 1e9]
    if loc["theo_doi"]:
        d = d[d["symbol"].isin(st.session_state["cai_dat"]["theo_doi"])]
    return d


# ======================= Thanh trạng thái (tự làm mới) =======================
@st.fragment(run_every=CHU_KY_LAM_MOI)
def thanh_trang_thai(du, dv):
    """Thanh trên cùng. Mỗi 3 giây: cập nhật giờ, trạng thái kết nối; khi luồng nền tải xong dữ liệu ngày mới thì vẽ
    lại cả trang (mọi trang dùng dữ liệu mới, không cần bấm tải lại)."""
    phien = du["lich"][-1]
    gio = gio_vn().strftime("%H:%M:%S  %d/%m/%Y")
    so_ma = len(du["danh_muc"])
    if dv is None:
        mau, chu, chi_tiet = "#eab308", "Dữ liệu đã lưu", f"chưa kết nối SSI · dữ liệu ngày đến phiên {phien}"
    else:
        sm, cn = dv.stream, dv.cap_nhat
        bang_tt = {"connected": ("#22c55e", "Trực tiếp"), "reconnected": ("#22c55e", "Trực tiếp"),
                   "disconnected": ("#ef4444", "Mất kết nối, đang thử lại"), "failed": ("#ef4444", "Kết nối thất bại"),
                   "lỗi": ("#ef4444", "Lỗi kết nối"), "ngoài giờ giao dịch": ("#8b93a7", "Ngoài giờ giao dịch")}
        mau, chu = bang_tt.get(sm["trang_thai"], ("#8b93a7", sm["trang_thai"]))
        cuoi = dv.bo_ghi.lan_cuoi_nhan[11:19] if dv.bo_ghi and dv.bo_ghi.lan_cuoi_nhan else "—"
        chi_tiet = f"thông điệp cuối {cuoi} · dữ liệu ngày đến phiên {phien}"
        if cn["trang_thai"] == "lỗi":
            thu_lai = f", tự thử lại sau {cn['thu_lai_sau']} giây" if cn.get("thu_lai_sau") else ""
            if cn.get("du_lieu_du"):          # dữ liệu đã đủ tới phiên gần nhất: chỉ là chưa kết nối được, không phải lỗi số liệu
                chi_tiet += f" (đã đủ) · <span class='phu'>chưa kết nối được SSI{thu_lai}</span>"
            else:
                chi_tiet += (f" · <span class='giam'>chưa tải được phiên mới{thu_lai}: "
                             f"{html.escape(cn['thong_bao'][:100])}</span>")
        elif cn["trang_thai"] == "đang cập nhật":
            chi_tiet += f" · <span class='tc'>{html.escape(cn['thong_bao'][:80])}</span>"
        if sm["trang_thai"] in ("lỗi", "failed"):
            chi_tiet += f" · <span class='giam'>{html.escape(sm['thong_bao'][:120])}</span>"
        if dv.so_lan_cap_nhat_xong != st.session_state["lan_cap_nhat_da_thay"]:
            st.session_state["lan_cap_nhat_da_thay"] = dv.so_lan_cap_nhat_xong
            st.rerun()
    html_md(f'<div class="thanh-tren"><div><b>SMART SCREENER</b> &nbsp;·&nbsp; HOSE · {so_ma} cổ phiếu '
            f'&nbsp;·&nbsp; nguồn SSI FastConnect</div><div><span class="cham" style="background:{mau}"></span>'
            f'<b>{chu}</b> &nbsp;·&nbsp; {chi_tiet} &nbsp;·&nbsp; {gio} (giờ VN)</div></div>')


# ======================= Số liệu theo mốc / trạng thái từng mã =======================
@st.cache_data(ttl=CHU_KY_LAM_MOI, show_spinner=False)
def doc_chi_so(_khoa, ngay=None, den_phut=None):
    from src.data.chi_so import doc_bang_chi_so
    if not DB_INTRADAY.exists():
        return {}
    conn = ket_noi_intraday(DB_INTRADAY)
    try:
        return doc_bang_chi_so(conn, ngay, den_phut)
    finally:
        conn.close()


@st.cache_data(ttl=20, show_spinner=False)
def co_nen_phut(ngay, den_phut, so_ma_toi_thieu, _khoa):
    """Đã có đủ nến 1 phút của ngày `ngay` đến mốc `den_phut` để chốt số liệu chưa: chỉ số VNINDEX có nến tới sát mốc
    (trong vòng 15 phút) VÀ đủ số cổ phiếu có nến (>= 60% số mã có giao dịch ở phiên gần nhất)."""
    if not DB_INTRADAY.exists():
        return False
    conn = ket_noi_intraday()
    try:
        cs = conn.execute("SELECT MAX(minute) FROM index_minute WHERE ten = 'VNINDEX' AND minute >= ? AND minute <= ?",
                          [ngay, f"{ngay}T{den_phut}"]).fetchone()[0]
        so_ma = conn.execute("SELECT COUNT(DISTINCT symbol) FROM trade_minute WHERE minute >= ? AND minute <= ?",
                             [ngay, f"{ngay}T{den_phut}"]).fetchone()[0]
    finally:
        conn.close()
    gio, phut = map(int, den_phut.split(":"))
    sat_moc = f"{ngay}T{(gio * 60 + phut - 15) // 60:02d}:{(gio * 60 + phut - 15) % 60:02d}"
    return cs is not None and cs >= sat_moc and so_ma >= so_ma_toi_thieu


def moc_hien_tai(du):
    """Mốc chốt số liệu của trang Tổng quan tại thời điểm này (xem src/finance/moc_phien.py)."""
    s = du["stock"]
    cuoi = s[s["trading_date"] == du["lich"][-1]]
    so_hd = max(20, int(0.6 * (cuoi["match_volume"].fillna(0) > 0).sum()))
    khoa = int(thoi_gian_file(DB_INTRADAY) // 20)
    return moc_phien.xac_dinh_moc(gio_vn(), du["lich"], lambda n, d: co_nen_phut(n, d, so_hd, khoa))


@st.cache_data(ttl=CHU_KY_LAM_MOI, show_spinner=False)
def nen_cuoi_tai(ngay, den_phut, _khoa):
    if not DB_INTRADAY.exists():
        return pd.DataFrame()
    conn = ket_noi_intraday()
    try:
        return rt.doc_nen_cuoi_moi_ma(conn, ngay, den_phut)
    finally:
        conn.close()


def anh_thi_truong(du, ngay, den_phut=None, nguon="chinh_thuc"):
    """Trạng thái từng cổ phiếu HOSE tại một mốc: số liệu cuối ngày chính thức (nguon='chinh_thuc') hoặc nến 1 phút
    cuối cùng không muộn hơn `den_phut` (nguon='nen_phut'). Cột: gia, ref, doi, kl, gt, tran, san (+ fnet nếu chính thức)."""
    ref, tran_san, _ = tham_chieu_va_tran_san(du, ngay)
    if nguon == "chinh_thuc":
        s = du["stock"]
        return rt.anh_co_phieu_cuoi_ngay(s[s["trading_date"] == ngay], ref, tran_san)
    nc = nen_cuoi_tai(ngay, den_phut, thoi_gian_file(DB_INTRADAY))
    nc = nc[nc["symbol"].isin(set(du["danh_muc"]["symbol"]))] if not nc.empty else nc
    return rt.anh_co_phieu(nc, ref, tran_san)


def diem_chi_so(du, ten, ngay, den_phut, nguon, bang_cs):
    """Điểm, thay đổi và tham chiếu của VNINDEX/VN30 tại mốc. Cuối ngày chính thức: VNINDEX theo tổng hợp sàn của SSI,
    VN30 theo lịch sử chỉ số VN30 của SSI; giữa phiên: nến 1 phút cuối cùng trước mốc."""
    v = bang_cs.get(ten, {"ngay": pd.DataFrame(), "phut": pd.DataFrame()})
    p = v["phut"]
    if nguon == "chinh_thuc":
        lich_su = (du["market"].rename(columns={"index_value": "close"}) if ten == "VNINDEX"
                   else du["index"])[["trading_date", "close"]].dropna()
    else:
        lich_su = v["ngay"][["trading_date", "close"]] if not v["ngay"].empty else pd.DataFrame(columns=["trading_date", "close"])
        if ten == "VNINDEX" and not du["market"].empty:      # tham chiếu: đóng cửa chính thức phiên trước
            lich_su = du["market"].rename(columns={"index_value": "close"})[["trading_date", "close"]]
        elif ten == "VN30" and not du["index"].empty:
            lich_su = du["index"][["trading_date", "close"]]
    truoc = lich_su[lich_su["trading_date"] < ngay]
    tham_chieu = truoc["close"].iloc[-1] if not truoc.empty else np.nan
    if nguon == "chinh_thuc":
        hom = lich_su[lich_su["trading_date"] == ngay]
        diem = hom["close"].iloc[-1] if not hom.empty else (p["close"].iloc[-1] if not p.empty else np.nan)
    else:
        diem = p["close"].iloc[-1] if not p.empty else np.nan
    doi = diem - tham_chieu if pd.notna(diem) and pd.notna(tham_chieu) else np.nan
    return {"diem": diem, "tham_chieu": tham_chieu, "doi": doi,
            "doi_pct": doi / tham_chieu * 100 if pd.notna(doi) and tham_chieu else np.nan, "phut": p,
            "cuoi_phut": p["minute"].iloc[-1][11:16] if not p.empty else None}


def ve_the_chi_so(du, ten, cs, anh, ngay):
    """Một thẻ chỉ số kiểu bảng điện: điểm, thay đổi, biểu đồ trong ngày, KL/GT và số mã tăng/đứng/giảm."""
    if pd.isna(cs["diem"]):
        html_md(f'<div class="the-cs"><div class="cs-ten">{ten}</div><div class="phu">chưa có dữ liệu từ SSI</div></div>')
        return
    lop = ui.lop_dau(cs["doi"])
    phu = (f'<div class="{lop}" style="font-size:12.5px">{cs["doi"]:+,.2f} ({cs["doi_pct"]:+.2f}%)</div>'
           if pd.notna(cs["doi"]) else "")
    html_md(f'<div class="the-cs"><div class="cs-ten">{ten}</div><div class="cs-diem {lop}">{cs["diem"]:,.2f}</div>{phu}</div>')
    p = cs["phut"]
    if not p.empty:
        mau = ui.TANG if (cs["doi"] or 0) >= 0 else ui.GIAM
        fig = go.Figure(go.Scatter(x=p["ts"], y=p["close"], mode="lines", line=dict(color=mau, width=1.4),
                                   hovertemplate="%{x|%H:%M}: %{y:,.2f}<extra></extra>"))
        if pd.notna(cs["tham_chieu"]):
            fig.add_hline(y=cs["tham_chieu"], line_dash="dot", line_color="#eab308", line_width=1)
        bo_gio_nghi(fig)
        fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          margin=dict(l=0, r=0, t=2, b=0), height=95, showlegend=False, hovermode="x")
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
        try:
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        except TypeError:
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    nhom = anh if ten == "VNINDEX" else anh[anh.index.isin(set(du["danh_muc"].loc[du["danh_muc"]["la_vn30"], "symbol"]))]
    if nhom.empty:
        html_md('<div class="cs-chan"><span class="phu">chưa có số liệu cổ phiếu</span></div>')
        return
    d = rt.dem_tang_giam(nhom)
    html_md(f'<div class="cs-chan">{nhom["kl"].sum() / 1e6:,.1f} tr CP · {nhom["gt"].sum() / 1e9:,.0f} tỷ<br>'
            f'<span class="tang">↑{d["tang"]}</span> <span class="tc">–{d["dung"]}</span> <span class="giam">↓{d["giam"]}</span>'
            f'<span class="phu"> · {ngay[8:10]}/{ngay[5:7]}{" " + cs["cuoi_phut"] if cs["cuoi_phut"] else ""}</span></div>')


GHI_CHU_CHI_SO = ("Điểm chỉ số: SSI (nến 1 phút và số liệu cuối ngày). KL, GT và số mã tăng/đứng/giảm cộng trên các cổ "
                  "phiếu phổ thông HOSE (với VN30: 30 mã trong rổ), giá trị = khối lượng lũy kế × giá bình quân. Đường chấm "
                  "vàng là tham chiếu (đóng cửa phiên trước).")


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_bang_chi_so(du):
    """Thanh chỉ số REAL-TIME (trang Bảng giá): phiên mới nhất có dữ liệu."""
    from src.data.chi_so import TEN_CHI_SO
    khoa = thoi_gian_file(DB_INTRADAY)
    bang_cs = doc_chi_so(khoa)
    ngay_phut = max((v["phut"]["minute"].iloc[-1][:10] for v in bang_cs.values() if not v["phut"].empty), default=None)
    ngay = max(x for x in [ngay_phut, du["lich"][-1]] if x)
    nguon = "chinh_thuc" if ngay in du["lich"] else "nen_phut"
    if nguon == "chinh_thuc" and ngay_phut != ngay:
        bang_cs = doc_chi_so(khoa, ngay, "15:00")
    anh = anh_thi_truong(du, ngay, None, nguon)
    for ten, c in zip(TEN_CHI_SO, st.columns(len(TEN_CHI_SO))):
        with c:
            ve_the_chi_so(du, ten, diem_chi_so(du, ten, ngay, "15:00", nguon, bang_cs), anh, ngay)
    st.caption(GHI_CHU_CHI_SO + " Trong giờ giao dịch: điểm chỉ số trễ tối đa khoảng 1 phút, KL/GT/số mã trễ khoảng 3–5 giây.")


# ======================= Trang: Tổng quan (đứng yên theo mốc phiên) =======================
@st.fragment(run_every=CHU_KY_LAM_MOI)
def canh_chuyen_moc(du, khoa):
    """Mỗi 3 giây kiểm tra mốc: qua 11:30 / 15:00, hoặc vừa có đủ dữ liệu của mốc mới -> vẽ lại trang Tổng quan."""
    moi = moc_hien_tai(du)
    if moi["khoa"] != khoa:
        st.rerun()
    con = moi["ke_tiep"] - gio_vn()
    phut = int(con.total_seconds() // 60)
    nhan = moi["ke_tiep"].strftime("%H:%M %d/%m")
    html_md(f'<div class="ghi-chu">Tự chuyển sang mốc tiếp theo lúc {nhan}'
            f'{f" (còn {phut // 60} giờ {phut % 60} phút)" if 0 <= phut < 24 * 60 else ""}; không cần tải lại trang.</div>')


def trang_tong_quan(du, tt_hose):
    moc = moc_hien_tai(du)
    st.markdown("## Tổng quan thị trường")
    if moc["ngay"] is None:
        st.warning(moc["ghi_chu"])
        return
    ngay, den, nguon = moc["ngay"], moc["den_phut"], moc["nguon"]
    html_md(f'<div class="the" style="padding:10px 14px"><b>{moc["nhan"]}</b>'
            f'<span class="phu"> · trang này đứng yên tại mốc kết thúc phiên gần nhất; số liệu chạy liên tục xem ở '
            f'trang Bảng giá.</span></div>')
    if moc["ghi_chu"]:
        st.info(moc["ghi_chu"])
    canh_chuyen_moc(du, moc["khoa"])

    from src.data.chi_so import TEN_CHI_SO
    bang_cs = doc_chi_so(thoi_gian_file(DB_INTRADAY), ngay, den)
    anh = anh_thi_truong(du, ngay, den, nguon)
    for ten, c in zip(TEN_CHI_SO, st.columns(len(TEN_CHI_SO))):
        with c:
            ve_the_chi_so(du, ten, diem_chi_so(du, ten, ngay, den, nguon, bang_cs), anh, ngay)
    st.caption(GHI_CHU_CHI_SO)

    # ---- Hàng chỉ số nhanh của HOSE tại mốc ----
    if anh.empty:
        st.warning(f"Chưa có số liệu cổ phiếu tại mốc {moc['nhan'].lower()}.")
        return
    d = rt.dem_tang_giam(anh)
    s = du["stock"]
    lich_truoc = [x for x in du["lich"] if x < ngay]
    gt_ngay = s[s["trading_date"].isin(lich_truoc[-20:])].groupby("trading_date")["match_value"].sum()
    tb20 = gt_ngay.mean() if len(gt_ngay) else np.nan
    gt = anh["gt"].sum()
    if moc["loai"] == "sang":
        ty_le = rt.ty_le_thoi_gian_da_qua(pd.Timestamp(f"{ngay} {den}").to_pydatetime())
        so_sanh = f"{(gt / (tb20 * ty_le) - 1) * 100:+.0f}% so với mức thường thấy tới 11:30" if pd.notna(tb20) and ty_le else ""
    else:
        so_sanh = f"{(gt / tb20 - 1) * 100:+.0f}% so với TB 20 phiên" if pd.notna(tb20) else ""
    if "fnet" in anh and anh["fnet"].notna().any():
        fnet = anh["fnet"].sum()
        the_ngoai = ui.kpi("Khối ngoại mua ròng (cổ phiếu HOSE)", f"{fnet / 1e9:+,.0f} tỷ", "", ui.lop_dau(fnet))
    else:
        the_ngoai = ui.kpi("Khối ngoại mua ròng", "—", "SSI không có số liệu khối ngoại tại mốc giữa phiên; có sau 15:00")
    html_md(ui.hang_kpi([
        ui.kpi("Tăng / Giảm / Đứng (cổ phiếu HOSE)",
               f"<span class='tang'>{d['tang']}</span> / <span class='giam'>{d['giam']}</span> / <span class='tc'>{d['dung']}</span>",
               f"trần {d['tran']} · sàn {d['san']} · trên {d['so_ma']} mã có giao dịch"),
        ui.kpi("Giá trị khớp lệnh (cổ phiếu HOSE)", f"{gt / 1e9:,.0f} tỷ", so_sanh),
        the_ngoai,
        ui.kpi("Tăng mạnh nhất", " ".join(anh["doi"].nlargest(3).index),
               " · ".join(f"{x * 100:+.1f}%" for x in anh["doi"].nlargest(3)), "tang"),
        ui.kpi("Giảm mạnh nhất", " ".join(anh["doi"].nsmallest(3).index),
               " · ".join(f"{x * 100:+.1f}%" for x in anh["doi"].nsmallest(3)), "giam"),
    ]))

    trai, phai = st.columns([5, 7])
    with trai:
        khu_trang_thai_thi_truong(du, tt_hose, ngay)
        khu_top_da(du, anh, ngay)
    with phai:
        khu_dien_bien_trong_ngay(du, ngay, den, tt_hose)
    khu_lich_su_thi_truong(du, ngay)


def khu_trang_thai_thi_truong(du, tt_hose, ngay):
    m = du["market"][du["market"]["trading_date"] <= ngay]
    if len(m) < 50:
        st.warning("Chưa đủ dữ liệu tổng hợp thị trường (cần tối thiểu 50 phiên).")
        return
    close = tt_hose["bang"]["close"].loc[:m["trading_date"].iloc[-1]]
    ret = tt_hose["nt"]["_ret"].loc[:m["trading_date"].iloc[-1]]
    nd = nhan_dinh(m, close, ret)
    lop = {"Tích cực": "tang", "Tiêu cực": "giam", "Trung tính": "tc"}[nd["ket_luan"]]
    rr = nd["rui_ro_ro"]
    muc_rr = ("biến động mạnh" if rr["phan_vi"] >= 70 else "bình thường" if rr["phan_vi"] > 30 else "khá yên")
    ghi = "" if nd["ngay"] == ngay else (f" Tính trên các phiên đã kết thúc (đến {nd['ngay']}), vì các tín hiệu này định "
                                         "nghĩa trên giá đóng cửa.")
    html_md(f'<div class="the"><div class="tieu-de">Trạng thái thị trường · phiên {nd["ngay"]}</div>'
            f'<span class="nhan-trang-thai {lop}">{nd["ket_luan"]}</span> '
            f'<span class="phu">&nbsp;điểm {nd["diem"]:+d} / 4</span>'
            f'{ui.bang_tin_hieu_html(nd["tin_hieu"])}'
            f'<div style="margin-top:8px;font-size:13.5px"><span class="phu">Thanh khoản HOSE:</span> '
            f'{html.escape(nd["thanh_khoan"])}<br><span class="phu">Rủi ro chung thị trường:</span> biến động dự báo '
            f'bình quân {rr["gia_tri"] * 100:.1f}%/năm, cao hơn {rr["phan_vi"]:.0f}% số phiên lịch sử ({muc_rr}).</div>'
            f'<div class="ghi-chu" style="margin-top:8px">Xu hướng, độ rộng, khối ngoại theo tổng hợp sàn HOSE của SSI; '
            f'tỷ lệ cổ phiếu trên đường TB 20 phiên và rủi ro tính trên mọi cổ phiếu HOSE. Mỗi tín hiệu +1 / −1 / 0; tổng '
            f'≥ +2 là Tích cực, ≤ −2 là Tiêu cực; độ rộng tính điểm khi cao hơn 60% hoặc thấp hơn 40% số phiên lịch sử. '
            f'Đây là mô tả trạng thái, không phải dự báo.{ghi}</div></div>')


SO_PHIEN_DA = 60                       # "đà" = lợi suất 60 phiên (~3 tháng), cùng cửa sổ với tiêu chí động lượng


def loi_suat_60_phien(du, anh, ngay):
    """Lợi suất 60 phiên tính đến mốc: giá tại mốc / giá đóng cửa 60 phiên trước - 1. Mã chưa đủ 60 phiên: không tính."""
    lich_truoc = [x for x in du["lich"] if x < ngay]       # phiên đã kết thúc trước ngày của mốc
    if len(lich_truoc) < SO_PHIEN_DA:
        return pd.Series(dtype=float)
    goc = lich_truoc[-SO_PHIEN_DA]                         # mốc là phiên thứ 60 tính từ phiên gốc
    s = du["stock"]
    gia_goc = s[s["trading_date"] == goc].set_index("symbol")["close"]
    return (anh["gia"] / gia_goc.reindex(anh.index) - 1).dropna()


def khu_top_da(du, anh, ngay):
    ls = loi_suat_60_phien(du, anh, ngay)
    nhom = st.radio("Nhóm", list(NHOM.values()), horizontal=True, key="tq_nhom_da", label_visibility="collapsed")
    dm = du["danh_muc"].set_index("symbol")
    if nhom == NHOM["VN30"]:
        ls = ls[ls.index.isin(dm.index[dm["la_vn30"]])]
    else:
        du_tk = dm.index[~dm["la_vn30"] & (dm.get("adtv_ty", 0) >= config.NGUONG_ADTV_TOI_THIEU / 1e9)]
        ls = ls[ls.index.isin(du_tk)]
    if ls.empty:
        html_md('<div class="the">Chưa đủ 60 phiên dữ liệu để tính đà tăng/giảm.</div>')
        return

    def dong(x):
        return "".join(f'<div style="display:flex;justify-content:space-between"><b>{m_}</b>'
                       f'<span class="{ui.lop_dau(v)}">{v * 100:+.1f}%</span></div>' for m_, v in x.items())
    html_md(f'<div class="the"><div class="tieu-de">Đà tăng / đà giảm · {nhom}</div>'
            f'<div style="display:grid;grid-template-columns:1fr 1fr;gap:18px">'
            f'<div><div class="phu" style="margin-bottom:4px">Top 5 đà tăng</div>{dong(ls.nlargest(5))}</div>'
            f'<div><div class="phu" style="margin-bottom:4px">Top 5 đà giảm</div>{dong(ls.nsmallest(5))}</div></div>'
            f'<div class="ghi-chu" style="margin-top:8px">Đà = lợi suất 60 phiên (khoảng 3 tháng) tính đến mốc, cùng cửa sổ '
            f'với tiêu chí động lượng; không phải % tăng/giảm trong ngày.'
            f'{" Chỉ gồm mã có thanh khoản bình quân 20 phiên ≥ 10 tỷ." if nhom != NHOM["VN30"] else ""}</div></div>')
    if st.button("Xem chi tiết ở trang Chấm điểm →", key="tq_xem_cd"):
        st.session_state["_chuyen_trang"] = "Chấm điểm & lọc"
        st.rerun()


@st.cache_data(ttl=60, show_spinner=False)
def nen_ngay_den_moc(ngay, den_phut, _khoa):
    if not DB_INTRADAY.exists():
        return pd.DataFrame()
    conn = ket_noi_intraday()
    try:
        n = rt.doc_nen_phut(conn, ngay)
    finally:
        conn.close()
    return n[n["minute"] <= f"{ngay}T{den_phut}"] if not n.empty else n


def khu_dien_bien_trong_ngay(du, ngay, den_phut, tt_hose):
    nen = nen_ngay_den_moc(ngay, den_phut, thoi_gian_file(DB_INTRADAY))
    if nen.empty:
        html_md(f'<div class="the"><div class="tieu-de">Diễn biến trong ngày {ngay}</div>Chưa có nến 1 phút của các cổ '
                'phiếu cho ngày này (web tự lấy từ SSI khi kết nối).</div>')
        return
    nen = nen[nen["symbol"].isin(set(du["danh_muc"]["symbol"]))]
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    gia, _ = rt.gia_theo_phut(nen)
    v = rt.thi_truong_trong_phien(gia, ref)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=v.index, y=v["so_tang"], mode="lines", name="Số mã tăng", line=dict(color=ui.TANG, width=1.8),
                             hovertemplate="%{x|%H:%M}: %{y:.0f} mã tăng<extra></extra>"))
    fig.add_trace(go.Scatter(x=v.index, y=v["so_giam"], mode="lines", name="Số mã giảm", line=dict(color=ui.GIAM, width=1.8),
                             hovertemplate="%{y:.0f} mã giảm<extra></extra>"))
    fig.update_layout(title=f"Độ rộng trong ngày {ngay} đến {den_phut} (theo phút)")
    bo_gio_nghi(fig)
    ve(fig, 240)
    a = tt_hose["nt"]["_adtv"]
    tk = rt.nhip_thanh_khoan_luy_ke(nen, a[a.index < ngay].iloc[-1] if (a.index < ngay).any() else a.iloc[-1])
    if not tk.empty:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=tk.index, y=tk["thuc_te_ty"], mode="lines", name="Thực tế",
                                 line=dict(color=S1, width=2), hovertemplate="Thực tế: %{y:,.0f} tỷ<extra></extra>"))
        fig.add_trace(go.Scatter(x=tk.index, y=tk["ky_vong_ty"], mode="lines", name="Mức thường thấy (ADTV20 × thời gian đã qua)",
                                 line=dict(color="#8b93a7", width=1.4, dash="dash"),
                                 hovertemplate="Mức thường thấy: %{y:,.0f} tỷ<extra></extra>"))
        fig.update_layout(title="Giá trị khớp lũy kế các cổ phiếu HOSE (tỷ đồng)")
        bo_gio_nghi(fig)
        ve(fig, 220)
    st.caption("Giá giữ nguyên tới lần khớp tiếp theo. Mức thường thấy giả định thanh khoản phân bổ đều theo thời gian; "
               "thực tế thường cao hơn đầu và cuối phiên.")


def khu_lich_su_thi_truong(du, ngay):
    m = du["market"][du["market"]["trading_date"] <= ngay]
    if len(m) < 20:
        return
    khoang = st.radio("Khoảng thời gian", list(KHOANG), index=2, horizontal=True, key="kh_tq")
    m = m.assign(ma20=m["index_value"].rolling(20).mean(), ma50=m["index_value"].rolling(50).mean(),
                 rong=m["advances"] - m["declines"])
    m["rong_tb5"] = m["rong"].rolling(5).mean()
    mm = m.tail(KHOANG[khoang])
    a, b = st.columns(2)
    with a:
        fig = go.Figure()
        for cot, ten, mau, w in [("index_value", "VNINDEX", S1, 2), ("ma20", "TB 20 phiên", S2, 1.3),
                                 ("ma50", "TB 50 phiên", S3, 1.3)]:
            fig.add_trace(go.Scatter(x=mm["trading_date"], y=mm[cot], mode="lines", name=ten, line=dict(color=mau, width=w),
                                     hovertemplate=ten + ": %{y:,.2f}<extra></extra>"))
        fig.update_layout(title="VNINDEX và đường trung bình (đóng cửa)")
        ve(fig, 300)
    with b:
        idx = du["index"][du["index"]["trading_date"].isin(mm["trading_date"])]
        if not idx.empty:
            fig = go.Figure(go.Scatter(x=idx["trading_date"], y=idx["close"], mode="lines", name="VN30",
                                       line=dict(color=S1, width=2), hovertemplate="%{x}: %{y:,.2f}<extra></extra>"))
            fig.update_layout(title="VN30 (đóng cửa)")
            ve(fig, 300)
    a, b = st.columns(2)
    with a:
        gt = mm["foreign_net_value"] / 1e9
        fig = go.Figure(go.Bar(x=mm["trading_date"], y=gt, marker_color=mau_dau(gt), name="Khối ngoại ròng",
                               hovertemplate="%{x}: %{y:+,.0f} tỷ<extra></extra>"))
        fig.update_layout(title="Khối ngoại mua ròng HOSE (tỷ đồng, tổng hợp sàn của SSI)")
        ve(fig, 280)
    with b:
        fig = go.Figure()
        fig.add_trace(go.Bar(x=mm["trading_date"], y=mm["rong"], name="Tăng trừ giảm", marker_color=mau_dau(mm["rong"]),
                             opacity=0.6, hovertemplate="%{x}: %{y:+.0f} mã<extra></extra>"))
        fig.add_trace(go.Scatter(x=mm["trading_date"], y=mm["rong_tb5"], mode="lines", name="Trung bình 5 phiên",
                                 line=dict(color="#cbd5e1", width=1.6), hovertemplate="TB 5 phiên: %{y:+.0f}<extra></extra>"))
        fig.update_layout(title="Độ rộng HOSE: số mã tăng trừ số mã giảm (SSI)")
        ve(fig, 280)


# ======================= Trang: Bảng giá (real-time) =======================
def nhom_cua_ma(du, ma):
    dm = du["danh_muc"].set_index("symbol")
    return "VN30" if ma in dm.index and dm.loc[ma, "la_vn30"] else "NGOAI_VN30"


def trang_bang_gia(du, tt_nhom):
    st.markdown("## Bảng giá")
    khu_bang_chi_so(du)
    # ---- Chi tiết một mã: đặt TRÊN bảng giá cho dễ xem ----
    dm = du["danh_muc"].set_index("symbol")
    cac_ma = list(dm.index)
    ds = ["— Chọn mã để xem chi tiết —"] + cac_ma
    ss = st.session_state
    if ss.pop("_xoa_bg_ma", False):
        ss.pop("bg_ma", None)
    if ss.get("bg_ma") not in ds:
        ss["bg_ma"] = ss.get("ma_chon") if ss.get("ma_chon") in ds else ds[0]
    c = st.columns([2.2, 5])
    ma = c[0].selectbox("Xem chi tiết mã", ds, key="bg_ma",
                        format_func=lambda x: x if x not in dm.index else
                        f"{x} · {'VN30' if dm.loc[x, 'la_vn30'] else 'HOSE'} · {dm.loc[x, 'icb_name']}")
    if ma in dm.index:
        st.session_state["ma_chon"] = ma
        with st.container(border=True):
            if c[1].button("Đóng phần chi tiết", key="bg_dong"):
                ss["ma_chon"], ss["_xoa_bg_ma"] = None, True
                st.rerun()
            khu_chi_tiet_ma(du, ma, tt_nhom[nhom_cua_ma(du, ma)])
    else:
        st.session_state["ma_chon"] = None
    # ---- Bộ lọc và bảng giá ----
    d = bo_loc_pham_vi(du["danh_muc"], "bg")
    c = st.columns([1.4, 1, 3])
    sap_xep = c[0].selectbox("Sắp xếp", ["Giá trị khớp (cao → thấp)", "% thay đổi (cao → thấp)",
                                         "% thay đổi (thấp → cao)", "OBI (cao → thấp)", "Mã (A → Z)"], key="bg_sx")
    so_dong = c[1].selectbox("Số dòng", [30, 50, 100, 200, "Tất cả"], index=1, key="bg_sd")
    html_md('<div class="chu-giai">Đơn vị giá: nghìn đồng · '
            '<span class="tang">xanh lá</span> tăng · <span class="giam">đỏ</span> giảm · '
            '<span class="tc">vàng</span> tham chiếu · <span class="tran">tím</span> trần · <span class="san">xanh lam</span> sàn · '
            '<b>OBI</b> = (KL đặt mua 3 bước − KL đặt bán 3 bước) / tổng, từ −1 (áp lực bán) đến +1 (áp lực mua) · '
            '<b>Nhịp TK</b> = giá trị đã khớp ÷ (ADTV20 × tỷ lệ thời gian giao dịch đã qua), &gt; 1 là sôi động hơn '
            'bình thường · <b>*</b> chưa có sổ lệnh của mã trong phiên</div>')
    khu_bang_gia(du, tt_nhom, list(d["symbol"]), sap_xep, so_dong)


def adtv_truoc_hose(tt_nhom, ngay):
    return pd.concat([adtv_truoc(t, ngay) for t in tt_nhom.values()])


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_bang_gia(du, tt_nhom, cac_ma, sap_xep, so_dong):
    if not cac_ma:
        st.info("Không có mã nào khớp bộ lọc.")
        return
    tp = trong_phien_moi_nhat(thoi_gian_file(DB_INTRADAY)) if DB_INTRADAY.exists() else None
    ngay_cuoi_ngay = du["stock"]["trading_date"].max() if not du["stock"].empty else None
    rong = pd.DataFrame()
    if tp is None or (ngay_cuoi_ngay and tp["ngay"] < ngay_cuoi_ngay):
        # Không có dữ liệu trong phiên cho phiên mới nhất -> bảng giá theo số liệu cuối ngày của phiên đó
        if not ngay_cuoi_ngay:
            st.info("Chưa có dữ liệu. Khi kết nối SSI, bảng giá tự cập nhật từ 08:55 các ngày giao dịch.")
            return
        tp = {"ngay": ngay_cuoi_ngay, "quotes": rong, "nen_cuoi": rong, "rooms": rong}
    ngay = tp["ngay"]
    s_ = du["stock"]
    cuoi_ngay = s_[s_["trading_date"] == ngay].set_index("symbol")
    ref, tran_san, nguon = tham_chieu_va_tran_san(du, ngay)
    thoi_diem = gio_vn() if la_hom_nay(ngay) else pd.Timestamp(ngay + " 15:00").to_pydatetime()
    san_cua_ma = {m_: "HOSE" for m_ in cac_ma}
    df = rt.bang_gia(tp["quotes"], tp["nen_cuoi"], tp["rooms"], ref, tran_san, adtv_truoc_hose(tt_nhom, ngay),
                     thoi_diem, cac_ma, san_cua_ma, cuoi_ngay=cuoi_ngay)
    khoa_sx = {"Giá trị khớp (cao → thấp)": ("gt_khop_ty", False), "% thay đổi (cao → thấp)": ("chg_pct", False),
               "% thay đổi (thấp → cao)": ("chg_pct", True), "OBI (cao → thấp)": ("obi", False), "Mã (A → Z)": ("symbol", True)}
    cot, tang = khoa_sx[sap_xep]
    if cot in df:
        df = df.sort_values(cot, ascending=tang, na_position="last")
    tong = len(df)
    df_day = df
    if so_dong != "Tất cả":
        df = df.head(int(so_dong))
    moc = [x for x in [tp["quotes"]["ts"].max() if not tp["quotes"].empty else None,
                       tp["nen_cuoi"]["ts"].max() if not tp["nen_cuoi"].empty else None] if x is not None]
    moi_nhat = max(moc) if moc else None
    if la_hom_nay(ngay) and moi_nhat is not None:
        trang_thai = f"cập nhật {moi_nhat.strftime('%H:%M:%S')}"
        if trong_gio_giao_dich() and (gio_vn() - moi_nhat.to_pydatetime()).total_seconds() > 120:
            st.error("Dữ liệu trong phiên đã ngừng cập nhật hơn 2 phút. Bảng dưới đây không phản ánh trạng thái hiện tại.")
    else:
        trang_thai = f"phiên {ngay} (phiên gần nhất có dữ liệu)"
    so_co_gia = int(df_day["price"].notna().sum()) if "price" in df_day else 0
    so_sl = so_co_gia - int(df_day["khong_so_lenh"].sum()) if "khong_so_lenh" in df_day else 0
    html_md(f'<div class="ghi-chu" style="margin-bottom:4px">{trang_thai} · hiển thị {len(df)}/{tong} mã · '
            f'{so_co_gia} mã có giao dịch, trong đó {so_sl} mã có sổ lệnh · tham chiếu: {nguon} · làm mới mỗi '
            f'{CHU_KY_LAM_MOI} giây (trễ khoảng 3–5 giây so với sàn)</div>')
    html_md(ui.bang_gia_html(df))
    if so_co_gia > so_sl:
        st.caption("(*) Không có sổ lệnh 3 bước giá cho mã này. Sổ lệnh chỉ nhận được trực tiếp qua WebSocket khi web đang mở "
                   "trong giờ giao dịch; SSI không cung cấp sổ lệnh của phiên đã qua qua REST, nên ô này để trống chứ không tự "
                   "điền. Giá, khối lượng, cao/thấp, khối ngoại vẫn là số liệu chính thức (nến 1 phút và tổng hợp cuối ngày của SSI).")


# ======================= Chi tiết một mã (đầu trang Bảng giá) =======================
def khu_chi_tiet_ma(du, ma, tt):
    dm = du["danh_muc"].set_index("symbol")
    nhom = "VN30" if dm.loc[ma, "la_vn30"] else "HOSE ngoài VN30"
    html_md(f'<div><b style="font-size:20px">{ma}</b> &nbsp; {html.escape(str(dm.loc[ma, "company_name"] or ""))} &nbsp; '
            f'<span class="phu">· {html.escape(str(dm.loc[ma, "icb_name"]))} · nhóm {nhom}</span></div>')
    td = st.session_state["cai_dat"]["theo_doi"]
    if ma in td:
        if st.button(f"Bỏ {ma} khỏi danh sách theo dõi", key="bo_td"):
            td.remove(ma)
            st.rerun()
    elif st.button(f"Thêm {ma} vào danh sách theo dõi", key="them_td"):
        td.append(ma)
        st.rerun()
    s = du["stock"][du["stock"]["symbol"] == ma].sort_values("trading_date")
    if s.empty:
        st.warning("Chưa có dữ liệu ngày của mã này (có thể chưa tải lịch sử).")
        return
    ngay = du["lich"][-1]
    g = "VN30" if dm.loc[ma, "la_vn30"] else "NGOAI_VN30"
    bx, nhan_diem, _ = xep_hang_nhom(du, tt, g, trong_so_hien_tai(), tt.get("nguong_adtv", config.NGUONG_ADTV_TOI_THIEU))
    rr = ev.du_bao_rui_ro(tt["nt"])
    cuoi, truoc = s.iloc[-1], s.iloc[-2] if len(s) > 1 else s.iloc[-1]
    ref_ma = tham_chieu_va_tran_san(du, cuoi["trading_date"])[0].get(ma, np.nan)
    doi = cuoi["close"] / ref_ma - 1 if pd.notna(ref_ma) and ref_ma else cuoi["close"] / truoc["close"] - 1
    room = bx.loc[ma, "room_con_lai"] if ma in bx.index else np.nan
    the = [ui.kpi(f"Đóng cửa · {cuoi['trading_date']}", f"{cuoi['close'] / 1000:,.2f}", pct(doi), ui.lop_dau(doi)),
           ui.kpi("GT khớp phiên", f"{cuoi['match_value'] / 1e9:,.1f} tỷ",
                  f"ADTV20 {bx.loc[ma, 'adtv20_ty']:,.1f} tỷ" if ma in bx.index and pd.notna(bx.loc[ma, 'adtv20_ty']) else ""),
           ui.kpi("Room ngoại còn lại", "—" if pd.isna(room) else f"{room * 100:.1f}%")]
    if ma in rr.index:
        lop_rr = {"Cao": "giam", "Trung bình": "tc", "Thấp": "tang"}[rr.loc[ma, "muc"]]
        the.append(ui.kpi("Rủi ro dự báo tuần tới", f"{rr.loc[ma, 'rui_ro_du_bao_nam'] * 100:.1f}%/năm",
                          f"mức {rr.loc[ma, 'muc'].lower()} trong nhóm {nhom}", lop_rr))
    if ma in bx.index and pd.notna(bx.loc[ma, "diem"]):
        the.append(ui.kpi(f"Điểm 4 tiêu chí · nhóm {nhom}", f"{bx.loc[ma, 'diem']:.0f} / 100",
                          f"hạng {bx.loc[ma, 'hang']:.0f}/{bx['diem'].notna().sum()} trong nhóm · "
                          f"{bx.loc[ma, 'hang_nganh']:.0f}/{bx.loc[ma, 'so_ma_nganh']:.0f} trong ngành"))
    html_md(ui.hang_kpi(the))
    if ma in bx.index and bx.loc[ma, "ghi_chu"]:
        st.warning(bx.loc[ma, "ghi_chu"])
    khu_mot_ma_trong_phien(du, ma)
    with st.expander("Biểu đồ theo ngày, điểm từng tiêu chí và lịch sử giá dài hạn"):
        khu_mot_ma_theo_ngay(ma, s, bx, ngay, nhom)
        khu_lich_su_dai(ma, s)


def khu_mot_ma_theo_ngay(ma, s, bx, ngay, nhom):
    khoang = st.radio("Khoảng thời gian", list(KHOANG), index=2, horizontal=True, key="kh_ct")
    s = s.assign(tb20=s["close"].rolling(20, min_periods=15).mean(),
                 fnet=(s["foreign_buy_value"] - s["foreign_sell_value"]) / 1e9)
    ss = s.tail(KHOANG[khoang])
    a, b = st.columns(2)
    with a:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=ss["trading_date"], y=ss["close"] / 1000, mode="lines", name="Đóng cửa",
                                 line=dict(color=S1, width=2), hovertemplate="%{x}: %{y:,.2f}<extra></extra>"))
        fig.add_trace(go.Scatter(x=ss["trading_date"], y=ss["tb20"] / 1000, mode="lines", name="TB 20 phiên",
                                 line=dict(color=S2, width=1.3), hovertemplate="TB20: %{y:,.2f}<extra></extra>"))
        fig.update_layout(title="Giá đóng cửa đã điều chỉnh (nghìn đồng)")
        ve(fig, 300)
    with b:
        fig = go.Figure(go.Bar(x=ss["trading_date"], y=ss["match_value"] / 1e9, marker_color=S1,
                               hovertemplate="%{x}: %{y:,.1f} tỷ<extra></extra>"))
        fig.update_layout(title="Giá trị khớp lệnh (tỷ đồng)")
        ve(fig, 300)
    a, b = st.columns(2)
    with a:
        fig = go.Figure(go.Bar(x=ss["trading_date"], y=ss["fnet"], marker_color=mau_dau(ss["fnet"].fillna(0)),
                               hovertemplate="%{x}: %{y:+,.1f} tỷ<extra></extra>"))
        fig.update_layout(title="Khối ngoại mua ròng (tỷ đồng; trống = SSI không có dữ liệu)")
        ve(fig, 300)
    with b:
        if ma in bx.index:
            dong = bx.loc[ma]
            v = [dong[f"s_{k}"] for k in NHAN_TO]
            fig = go.Figure(go.Bar(x=v, y=[TEN_NGAN[k] for k in NHAN_TO], orientation="h",
                                   marker_color=[ui.TANG if (x or 0) >= 67 else ui.GIAM if (x or 0) < 34 else ui.THAM_CHIEU
                                                 for x in v],
                                   hovertemplate="%{y}: %{x:.0f} điểm<extra></extra>"))
            fig.add_vline(x=50, line_color="#3a4255", line_dash="dot")
            fig.update_layout(title=f"Điểm từng tiêu chí (0–100) trong nhóm {nhom}", xaxis=dict(range=[0, 100]),
                              hovermode="closest")
            ve(fig, 300)
            st.caption(giai_thich(dong) + " Chi tiết cách chấm: trang Chấm điểm & lọc.")


def khu_lich_su_dai(ma, s):
    st.markdown("#### Lịch sử giá dài hạn")
    ss_ = st.session_state
    if not (ss_.get("key") and ss_.get("secret")):
        st.info("Cần key SSI (file .env hoặc trang Tài khoản & cài đặt) để lấy lịch sử dài hạn từ SSI.")
        return
    gia_tk = s["close"].iloc[-1] if not s.empty else None
    kq = lich_su_dai(ma, ss_["key"], ss_["secret"], gio_vn().strftime("%Y-%m-%d"), gia_tk)
    if "loi" in kq:
        st.warning(f"Không lấy được lịch sử dài hạn của {ma}: {kq['loi']}")
        return
    n = kq["nen"]
    chon = st.radio("Khoảng", ["1 năm", "3 năm", "5 năm", "Toàn bộ"], index=1, horizontal=True, key="ls_dai")
    so_nam = {"1 năm": 1, "3 năm": 3, "5 năm": 5, "Toàn bộ": 100}[chon]
    moc = (pd.Timestamp(n["trading_date"].iloc[-1]) - pd.DateOffset(years=so_nam)).strftime("%Y-%m-%d")
    nn = n[n["trading_date"] >= moc]
    fig = go.Figure(go.Candlestick(x=nn["trading_date"], open=nn["open"] / 1000, high=nn["high"] / 1000,
                                   low=nn["low"] / 1000, close=nn["close"] / 1000, increasing_line_color=ui.TANG,
                                   decreasing_line_color=ui.GIAM, name=ma))
    fig.update_layout(title=f"{ma}: nến ngày (nghìn đồng)", xaxis_rangeslider_visible=False)
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    ve(fig, 340)
    fig = go.Figure(go.Bar(x=nn["trading_date"], y=nn["volume"] / 1e6, marker_color=S2,
                           hovertemplate="%{x}: %{y:,.2f} triệu cp<extra></extra>"))
    fig.update_layout(title="Khối lượng (triệu cổ phiếu)")
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    ve(fig, 180)
    st.caption(f"Nguồn: nến ngày của SSI (/data/ohlc), {len(n):,} phiên từ {n['trading_date'].iloc[0]} đến "
               f"{n['trading_date'].iloc[-1]}. Chỉ để tra cứu: các mô hình xếp hạng, rủi ro và kiểm định dùng giai đoạn dữ "
               "liệu cố định (từ 05/2025) để kết quả kiểm định tái lập được.")


@st.cache_data(ttl=6 * 3600, show_spinner="Đang lấy lịch sử giá dài hạn từ SSI…")
def lich_su_dai(ma, _key, _secret, ngay_cap_nhat, gia_tham_khao):
    """Nến ngày dài hạn của một mã từ SSI (/data/ohlc, timeFrame 1d), lấy khi người dùng mở mã. Chỉ để HIỂN THỊ:
    các mô hình và kiểm định vẫn dùng giai đoạn dữ liệu cố định (từ 05/2025)."""
    from src.data.chi_so import phan_tich_nen_ngay
    from src.ssi_api.client import SSIAPIError, SSIClient
    try:
        tho = SSIClient(_key, _secret).ohlc(ma, "2000-01-01", ngay_cap_nhat, "1d")
    except SSIAPIError as e:
        return {"loi": str(e)[:200]}
    n = phan_tich_nen_ngay(tho)
    if n.empty:
        return {"loi": "SSI không trả dữ liệu nến ngày cho mã này"}
    if gia_tham_khao and n["close"].iloc[-1] * 1000 / gia_tham_khao < 2 and n["close"].median() < 1000:
        for c_ in ("open", "high", "low", "close"):         # giá theo nghìn đồng -> quy về đồng
            n[c_] = n[c_] * 1000
    return {"nen": n}


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_mot_ma_trong_phien(du, ma):
    st.markdown("#### Trong phiên")
    conn, ngay = _ngay_trong_phien()
    if not ngay:
        st.info("Chưa có dữ liệu trong phiên.")
        return
    nen = rt.doc_nen_phut(conn, ngay, ma)
    q = rt.doc_so_lenh_theo_phut(conn, ngay, ma)
    ql = rt.doc_so_lenh_moi_nhat(conn, ngay)
    conn.close()
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    r = ref.get(ma, np.nan)
    if nen.empty and q.empty:
        s_ = du["stock"]
        cn = s_[(s_["symbol"] == ma) & (s_["trading_date"] == ngay)]
        if not cn.empty:
            st.info(f"Chưa có nến 1 phút của {ma} phiên {ngay}. Web tự lấy lại nến 1 phút của mọi mã từ SSI sau 15:05 "
                    "(hoặc chạy: python bo_sung_nen_phut.py). Số liệu cuối ngày chính thức vẫn có ở các ô phía trên và biểu đồ "
                    "theo ngày bên dưới.")
        else:
            st.info(f"Chưa có giao dịch của {ma} trong phiên {ngay}.")
        return
    nhan = "hôm nay" if la_hom_nay(ngay) else f"phiên {ngay}"
    a, b, c = st.columns([5, 4, 3])
    with a:
        if not nen.empty:
            n_ = nen.sort_values("ts")
            fig = go.Figure(go.Scatter(x=n_["ts"], y=n_["close"] / 1000, mode="lines", line=dict(color=S1, width=2),
                                       hovertemplate="%{x|%H:%M}: %{y:,.2f}<extra></extra>", name="Giá khớp"))
            if pd.notna(r):
                fig.add_hline(y=r / 1000, line_color=ui.THAM_CHIEU, line_dash="dot", line_width=1,
                              annotation_text="Tham chiếu", annotation_font_color=ui.THAM_CHIEU)
            fig.update_layout(title=f"{ma}: giá khớp cuối mỗi phút ({nhan})")
            bo_gio_nghi(fig)
            ve(fig, 250)
            if n_["buy_volume"].isna().all():
                fig = go.Figure(go.Bar(x=n_["ts"], y=n_["volume"], name="Khối lượng", marker_color=S2,
                                       hovertemplate="%{x|%H:%M}: %{y:,.0f} cp<extra></extra>"))
                fig.update_layout(title="Khối lượng khớp mỗi phút (cổ phiếu)")
                bo_gio_nghi(fig)
                ve(fig, 190)
                st.caption("Nến 1 phút lấy lại từ SSI sau phiên: không có phân tách bên mua/bán chủ động và sổ lệnh "
                           "(chỉ có khi web ghi trực tiếp qua WebSocket trong phiên).")
            else:
                fig = go.Figure()
                fig.add_trace(go.Bar(x=n_["ts"], y=n_["buy_volume"], name="Mua chủ động", marker_color=ui.TANG,
                                     hovertemplate="%{x|%H:%M}: mua %{y:,.0f}<extra></extra>"))
                fig.add_trace(go.Bar(x=n_["ts"], y=n_["sell_volume"], name="Bán chủ động", marker_color=ui.GIAM,
                                     hovertemplate="bán %{y:,.0f}<extra></extra>"))
                fig.update_layout(title="Khối lượng khớp mỗi phút theo bên chủ động (cổ phiếu)", barmode="stack")
                bo_gio_nghi(fig)
                ve(fig, 190)
    with b:
        if not q.empty:
            fig = go.Figure(go.Bar(x=q["ts"], y=q["obi"], marker_color=mau_dau(q["obi"].fillna(0)),
                                   hovertemplate="%{x|%H:%M}: OBI %{y:+.2f}<extra></extra>"))
            fig.update_layout(title="Mất cân bằng sổ lệnh 3 bước giá (OBI), cuối mỗi phút", yaxis=dict(range=[-1, 1]))
            bo_gio_nghi(fig)
            ve(fig, 250)
            nguong = nguong_obi(thoi_gian_file(DB_INTRADAY) // 600)
            obi_cuoi = q["obi"].iloc[-1]
            if pd.notna(nguong) and pd.notna(obi_cuoi) and abs(obi_cuoi) >= nguong:
                st.warning(f"OBI hiện tại {obi_cuoi:+.2f} vượt ngưỡng {nguong:.2f} (phân vị 80% lịch sử): áp lực "
                           f"{'mua' if obi_cuoi > 0 else 'bán'} mạnh bất thường trên sổ lệnh.")
        if not nen.empty:
            mua, ban = nen["buy_volume"].sum(), nen["sell_volume"].sum()
            if mua + ban > 0:
                st.caption(f"Tỷ lệ khối lượng do bên mua chủ động khớp (trong khoảng đã ghi): {mua / (mua + ban) * 100:.0f}%.")
    with c:
        sl = rt.so_lenh_mot_ma(ql, ma)
        if not sl.empty:
            sl = sl.sort_values("gia", ascending=False)
            fig = go.Figure(go.Bar(x=sl["kl"], y=[f"{g / 1000:,.2f}" for g in sl["gia"]], orientation="h",
                                   marker_color=[ui.TANG if b_ == "Mua" else ui.GIAM for b_ in sl["ben"]],
                                   hovertemplate="Giá %{y}: %{x:,.0f} cp<extra></extra>"))
            fig.update_layout(title="Sổ lệnh 3 bước giá (xanh: mua, đỏ: bán)", yaxis=dict(type="category"),
                              hovermode="closest")
            ve(fig, 250)


# ======================= Trang: Chấm điểm & lọc =======================
TEN_TC = {"dong_luong": "Động lượng", "thanh_khoan": "Thanh khoản", "cung_cau": "Cung cầu", "khoi_ngoai": "Khối ngoại"}
Y_NGHIA_TC = {
    "dong_luong": "Giá đang đi lên hay đi xuống trong khoảng 3 tháng gần nhất.",
    "thanh_khoan": "Mua bán có dễ không: giá trị giao dịch càng lớn, lệnh càng ít làm xê dịch giá. Đây là tiêu chí khả "
                   "năng giao dịch, không phải tín hiệu sinh lời.",
    "cung_cau": "Bên đặt mua hay bên đặt bán áp đảo trong 5 phiên gần nhất.",
    "khoi_ngoai": "Nhà đầu tư nước ngoài đang mua ròng hay bán ròng, so với thanh khoản của chính mã.",
}


@st.cache_data(ttl=2, show_spinner=False)
def gia_trong_phien(_khoa):
    """Giá khớp mới nhất và khối ngoại mua ròng (giá trị) trong ngày của mọi mã, cho điểm tạm tính trong phiên."""
    tp = trong_phien_moi_nhat(_khoa) if DB_INTRADAY.exists() else None
    if not tp or tp["nen_cuoi"].empty:
        return None
    nc = tp["nen_cuoi"].set_index("symbol")
    r = tp["rooms"]
    fnet = (r.set_index("symbol")["buy_value"] - r.set_index("symbol")["sell_value"]) if not r.empty else None
    return {"ngay": tp["ngay"], "gia": nc["close"], "luc": nc["ts"].max(), "fnet": fnet}


def gia_hien_tai(du):
    """(giá hiện tại, giá tham chiếu, ngày, nhãn thời điểm, có phải phiên đang diễn ra). Phiên đang diễn ra = có nến
    phút của một ngày CHƯA có số liệu cuối ngày chính thức. Mã chưa khớp lệnh hôm nay giữ giá tham chiếu."""
    live = gia_trong_phien(thoi_gian_file(DB_INTRADAY))
    s = du["stock"]
    if live and live["ngay"] > du["lich"][-1]:
        ref, _, _ = tham_chieu_va_tran_san(du, live["ngay"])
        gia = live["gia"].combine_first(ref)
        return gia, ref, live["ngay"], live["luc"].strftime("%H:%M:%S"), True, live
    ngay = du["lich"][-1]
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    return s[s["trading_date"] == ngay].set_index("symbol")["close"], ref, ngay, "15:00", False, None


def xep_hang_nhom(du, tt, g, ws, nguong):
    """Bảng xếp hạng một nhóm: điểm TẠM TÍNH nếu phiên đang diễn ra (giá và khối ngoại trực tiếp), ngược lại điểm chốt
    phiên gần nhất. Trả về (bảng, nhãn thời điểm, có phải tạm tính)."""
    from src.finance.factors import nhan_to_trong_phien
    from src.finance.scoring import diem_mot_phien
    gia, ref, ngay, luc, dang_phien, live = gia_hien_tai(du)
    dm = du["danh_muc"].set_index("symbol")
    ngay_cuoi = du["lich"][-1]
    if dang_phien:
        fnet = live["fnet"]
        if fnet is not None:
            fnet = fnet.reindex(tt["bang"]["close"].columns).fillna(0.0)   # không có thông điệp = không giao dịch
        nt_mot = nhan_to_trong_phien(tt["bang"], tt["nt"], gia, fnet)
        kq_mot = diem_mot_phien(nt_mot, ws, nguong)
        bx = bang_xep_hang(tt["nt"], tt["kq"], ngay_cuoi, nguong, mot_phien=(nt_mot, kq_mot))
        dang_mo = la_hom_nay(ngay) and gio_vn().time() < moc_phien.GIO_CHOT_NGAY
        nhan = ((f"Điểm tạm tính lúc {luc} ngày {ngay[8:10]}/{ngay[5:7]} (phiên chưa đóng cửa), chốt sau 15:00" if dang_mo
                 else f"Điểm tạm tính theo giá cuối ngày {ngay[8:10]}/{ngay[5:7]}, tự thay bằng điểm chính thức khi tải "
                      "xong số liệu cuối ngày của SSI")
                + ("" if fnet is not None else "; khối ngoại của ngày này chưa có, đang dùng số của phiên trước"))
    else:
        bx = bang_xep_hang(tt["nt"], tt["kq"], ngay_cuoi, nguong)
        nhan = f"Điểm chốt phiên {ngay[8:10]}/{ngay[5:7]}/{ngay[:4]}"
    bx = them_hang_nganh(bx, dm["icb_name"])
    bx["gia"] = gia.reindex(bx.index)
    bx["doi"] = bx["gia"] / ref.reindex(bx.index) - 1
    return bx, nhan, dang_phien


def o_diem(v):
    if pd.isna(v):
        return '<span class="phu">—</span>'
    lop = "tang" if v >= 67 else ("giam" if v < 34 else "tc")
    return f'<span class="{lop}" style="font-weight:600">{v:.0f}</span>'


def o_gia(gia, doi):
    if pd.isna(gia):
        return '<span class="phu">—</span>'
    lop = ui.lop_dau(doi) if pd.notna(doi) else ""
    return f'<span class="{lop}">{gia / 1000:,.2f}</span>'


def o_doi(doi):
    return '<span class="phu">—</span>' if pd.isna(doi) else f'<span class="{ui.lop_dau(doi)}">{doi * 100:+.2f}%</span>'


def di_den(**xem):
    st.session_state["cd_xem"] = xem
    st.rerun(scope="fragment")


def trang_cham_diem(du, tt_nhom, phien_ban):
    st.markdown("## Chấm điểm & lọc")
    cd = st.session_state["cai_dat"]
    trong_so_hien_tai()
    c = st.columns([1.6, 1.6, 4])
    ds = list(config.BO_TRONG_SO) + (["Tùy chỉnh"] if cd["bo_trong_so"] == "Tùy chỉnh" else [])
    bts = c[0].selectbox("Bộ trọng số", ds, index=ds.index(cd["bo_trong_so"]), key="cd_bts",
                         help="Cân bằng: 4 tiêu chí như nhau. Động lượng: nhân đôi động lượng. Theo dòng tiền: tăng khối "
                              "ngoại và cung cầu. Tự chỉnh từng trọng số ở trang Tài khoản & cài đặt.")
    nguong = c[1].number_input("Ngưỡng thanh khoản nhóm HOSE (tỷ/phiên)", 0.0, 500.0, float(cd["nguong_adtv_ty"]), 5.0,
                               key="cd_nguong", help="Mã HOSE ngoài VN30 có thanh khoản bình quân 20 phiên dưới ngưỡng "
                                                     "không được xếp hạng. Nhóm VN30 không lọc.")
    if bts != cd["bo_trong_so"] or nguong != cd["nguong_adtv_ty"]:
        cd["bo_trong_so"], cd["nguong_adtv_ty"] = bts, nguong
        st.rerun()
    khu_do_tin_cay(phien_ban)
    with st.expander("Cách chấm điểm: 4 tiêu chí, thang 0–100"):
        st.markdown(
            "| Tiêu chí | Đo cái gì | Cách tính |\n|---|---|---|\n"
            "| Động lượng | Xu hướng giá khoảng 3 tháng | Lợi suất 60 phiên (Jegadeesh & Titman, 1993: động lượng ở khung "
            "3–12 tháng) |\n"
            "| Thanh khoản | Khả năng mua bán | Giá trị giao dịch bình quân 20 phiên, phiên không khớp tính 0 |\n"
            "| Cung cầu | Bên mua hay bên bán áp đảo | (KL đặt mua − KL đặt bán) / tổng, bình quân 5 phiên (Chordia, "
            "Roll & Subrahmanyam, 2002) |\n"
            "| Khối ngoại | Nước ngoài mua hay bán ròng | Mua ròng bình quân 10 phiên / thanh khoản (Vo, 2017) |\n\n"
            "Mỗi tiêu chí được **xếp hạng trong nhóm** rồi đổi ra **0–100** (mã tốt nhất nhóm 100, kém nhất 0). Điểm tổng "
            "là trung bình có trọng số của 4 điểm, cũng đổi ra thứ hạng 0–100 trong nhóm. **VN30 và HOSE ngoài VN30 chấm "
            "riêng**, không so mã nhỏ với mã lớn. Trong phiên, điểm **tạm tính** từ giá và khối ngoại trực tiếp (động "
            "lượng, khối ngoại thay đổi; thanh khoản và cung cầu theo phiên đã xong vì số liệu đặt lệnh cả ngày chỉ có "
            "sau phiên); chốt sau 15:00.")
    ws = tuple(trong_so_hien_tai().items())
    khu_cham_diem(du, tt_nhom, dict(ws), cd["nguong_adtv_ty"] * 1e9, phien_ban)


def khu_do_tin_cay(phien_ban):
    """Nhãn độ tin cậy lấy từ trang Kiểm chứng (điểm cao có thật sự đi kèm lợi suất cao hơn không)."""
    if not (bo_nho.da_co("bang_chung", phien_ban) and bo_nho.da_co("bang_chung_pham_vi", phien_ban, "NGOAI_VN30")):
        html_md('<div class="ghi-chu">Độ tin cậy: đang tính kiểm định cho dữ liệu mới nhất…</div>')
        return
    bc, h4 = bang_chung(phien_ban), bang_chung_h4(phien_ban)
    v1 = bc["v1"]["ngoai_mau"].attrs["ic"]
    dong = [("VN30", v1["ic_tb"], v1["t_stat"])]
    if h4.get("du_du_lieu"):
        dong.append(("HOSE ngoài VN30", h4["a"]["ic_tb"], h4["a"]["t_stat"]))
    phan = []
    for ten, ic, t in dong:
        muc = ("cao" if pd.notna(t) and ic > 0 and t >= NGUONG_BONFERRONI else
               "thấp" if not (pd.notna(t) and ic > 0 and t >= 2) else "trung bình")
        phan.append(f"<b>{ten}</b>: <span class='{ {'cao': 'tang', 'trung bình': 'tc', 'thấp': 'giam'}[muc]}'>{muc}</span> "
                    f"(IC {ic:+.3f}, t = {t:+.2f})")
    html_md('<div class="the" style="padding:8px 14px"><span class="phu">Độ tin cậy của điểm số (điểm cao có đi kèm '
            'lợi suất tuần sau cao hơn không, kiểm tra trên dữ liệu thật):</span> ' + " · ".join(phan) +
            '<div class="ghi-chu">Thấp nghĩa là điểm dùng để sàng lọc theo đặc điểm, chưa chứng minh được là chọn mã '
            'lời hơn. Chi tiết ở trang Kiểm chứng, mục 4.</div></div>')


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_cham_diem(du, tt_nhom, ws, nguong_hose, phien_ban):
    xem = st.session_state.setdefault("cd_xem", {"cap": 1})
    bang = {}
    for g in NHOM:
        bang[g] = xep_hang_nhom(du, tt_nhom[g], g, ws, nguong_nhom(g, nguong_hose))
    nhan, dang_phien = bang["VN30"][1], bang["VN30"][2]
    html_md(f'<div class="ghi-chu" style="margin:4px 0 8px">{"<b>" + nhan + "</b>" if dang_phien else nhan} · '
            f'tự cập nhật mỗi {CHU_KY_LAM_MOI} giây (giá trễ khoảng 3–5 giây so với sàn)</div>')
    # ---- đường dẫn quay lại ----
    if xem["cap"] > 1:
        c = st.columns([1.6, 0.15, 2.4, 0.15, 1.2, 6], vertical_alignment="center")
        with c[0]:
            if st.button("Tổng hợp theo ngành", key="lk_bc_tong"):
                di_den(cap=1)
        if xem.get("nganh"):
            c[1].markdown("›")
            with c[2]:
                if st.button(xem["nganh"], key="lk_bc_nganh"):
                    di_den(cap=2, nhom=xem["nhom"], nganh=xem["nganh"])
        if xem["cap"] == 3:
            c[3].markdown("›")
            c[4].markdown(f"**{xem['ma']}**")
    if xem["cap"] == 1:
        for g, ten in NHOM.items():
            tang_1_nhom(g, ten, *bang[g][:1], nguong_nhom(g, nguong_hose), phien_ban)
    elif xem["cap"] == 2:
        tang_2_nganh(xem["nhom"], xem["nganh"], bang[xem["nhom"]][0])
    else:
        tang_3_ma(du, xem["nhom"], xem["ma"], bang[xem["nhom"]][0], tt_nhom[xem["nhom"]], phien_ban, xem.get("nganh"))


def ghi_chu_nhom(g, phien_ban):
    """Ghi chú riêng từng nhóm: tiêu chí nào không có tác dụng ở nhóm này (theo kiểm định từng tiêu chí) và cảnh báo
    từ tài liệu về động lượng ở mã ít giao dịch."""
    gc = []
    ic = None
    if g == "VN30" and bo_nho.da_co("bang_chung", phien_ban):
        ic = bang_chung(phien_ban)["ic_nhan_to"]
    elif g == "NGOAI_VN30" and bo_nho.da_co("bang_chung_pham_vi", phien_ban, "NGOAI_VN30"):
        ic = bang_chung_h4(phien_ban).get("ic_nhan_to")
    if ic is not None and not ic.empty:
        yeu = []
        for k in NHAN_TO:
            tk = bt.thong_ke_ic(ic[k])
            if not (pd.notna(tk["t_stat"]) and tk["ic_tb"] > 0 and tk["t_stat"] >= 2):
                yeu.append(f"{TEN_TC[k].lower()} (IC {tk['ic_tb']:+.3f}, t = {tk['t_stat']:+.2f})")
        if yeu:
            gc.append("Kiểm định trên dữ liệu thật: ở nhóm này, " + ", ".join(yeu) +
                      " chưa cho thấy mã điểm cao có lợi suất 5 phiên sau cao hơn.")
    if g == "NGOAI_VN30":
        gc.append("Lưu ý từ tài liệu: với mã ít giao dịch, đà tăng/giảm ngắn hạn dễ đảo chiều (Medhat & Schmeling, 2022), "
                  "nên điểm động lượng ở nhóm này cần đọc thận trọng hơn VN30.")
    return gc


def luoi(cac_o, rong, tieu_de=False):
    """Một dãy ô số liệu thẳng cột (một khối HTML thay vì nhiều phần tử, để bảng tự cập nhật 3 giây vẫn nhẹ)."""
    lop = "o-cd tieu-de-cd" if tieu_de else "o-cd"
    o_ = "".join(f'<div style="text-align:{can}">{noi_dung}</div>' for noi_dung, can in cac_o)
    return f'<div class="{lop}" style="display:grid;grid-template-columns:{" ".join(f"{w}fr" for w in rong)};gap:6px">{o_}</div>'


COT_1 = [2.4, 1.0, 1.0, 7.4]                 # ngành | điểm TB ngành | mã nổi bật | các ô số liệu
O_1 = [0.9, 0.9, 0.8, 0.95, 0.95, 0.95, 0.95, 0.7]
SO_NGANH_MAC_DINH = 15


def tang_1_nhom(g, ten, bx, nguong, phien_ban):
    from src.finance.scoring import tong_hop_nganh
    th = tong_hop_nganh(bx)
    so_loai = int(bx["diem"].isna().sum())
    st.markdown(f"#### {ten}")
    if th.empty:
        st.warning(f"Nhóm {ten}: chưa đủ dữ liệu để chấm điểm (cần ≥ {config.SO_MA_TOI_THIEU_XEP_HANG} mã đủ điều kiện).")
        return
    het = st.session_state.get(f"cd_het_{g}", False)
    hien = th if het or len(th) <= SO_NGANH_MAC_DINH else th.head(SO_NGANH_MAC_DINH)
    with st.container(key=f"bang_cd_{g}"):
        c = st.columns(COT_1, vertical_alignment="center")
        c[0].markdown(luoi([("Ngành", "left")], [1], True), unsafe_allow_html=True)
        c[1].markdown(luoi([("Điểm TB ngành", "right")], [1], True), unsafe_allow_html=True)
        c[2].markdown(luoi([("Mã nổi bật", "left")], [1], True), unsafe_allow_html=True)
        c[3].markdown(luoi([("Giá", "right"), ("+/- %", "right"), ("Điểm", "right"),
                            *[(TEN_TC[k], "right") for k in NHAN_TO], ("Số mã", "right")], O_1, True),
                      unsafe_allow_html=True)
        for i, r in hien.iterrows():
            dong = bx.loc[r["ma"]]
            c = st.columns(COT_1, vertical_alignment="center")
            with c[0]:
                if st.button(r["nganh"], key=f"lk_ng_{g}_{i}", help="Xem mọi mã của ngành này"):
                    di_den(cap=2, nhom=g, nganh=r["nganh"])
            c[1].markdown(luoi([(o_diem(r["diem_tb"]), "right")], [1]), unsafe_allow_html=True)
            with c[2]:
                if st.button(r["ma"], key=f"lk_ma_{g}_{i}", help="Xem chi tiết chấm điểm của mã này"):
                    di_den(cap=3, nhom=g, ma=r["ma"], nganh=r["nganh"])
            c[3].markdown(luoi([(o_gia(dong["gia"], dong["doi"]), "right"), (o_doi(dong["doi"]), "right"),
                                (o_diem(r["diem"]), "right"), *[(o_diem(r[f"s_{k}"]), "right") for k in NHAN_TO],
                                (f'{r["so_ma_co_diem"]}/{r["so_ma"]}', "right")], O_1), unsafe_allow_html=True)
    if len(th) > SO_NGANH_MAC_DINH:
        if st.button(("Thu gọn" if het else f"Hiện tất cả {len(th)} ngành"), key=f"lk_het_{g}"):
            st.session_state[f"cd_het_{g}"] = not het
            st.rerun(scope="fragment")
    gc = ["Ngành chỉ có 1 mã được chấm thì mã nổi bật chính là mã duy nhất (ghi 1/1). Bấm tên ngành để xem mọi mã, bấm "
          "mã để xem vì sao được điểm này. Ngành theo phân ngành ICB của SSI."]
    if g == "NGOAI_VN30" and so_loai:
        gc.append(f"{so_loai} mã không được xếp hạng (thanh khoản bình quân 20 phiên dưới {nguong / 1e9:,.0f} tỷ/phiên hoặc "
                  f"chưa đủ {config.CUA_SO_DONG_LUONG} phiên lịch sử); vẫn xem được khi bấm vào ngành.")
    gc += ghi_chu_nhom(g, phien_ban)
    html_md('<div class="ghi-chu" style="margin:4px 0 18px">' + "<br>".join(gc) + "</div>")


COT_2 = [1.0, 9.0]
O_2 = [0.9, 0.9, 0.8, 0.8, 0.85, 0.85, 0.85, 0.85, 1.0, 3.2]


def tang_2_nganh(g, nganh, bx):
    d = bx[bx["nganh"] == nganh].sort_values("diem", ascending=False, na_position="last")
    st.markdown(f"#### {nganh} · {NHOM[g]}")
    co = d["diem"].notna().sum()
    html_md(f'<div class="ghi-chu">{co} mã được chấm điểm / {len(d)} mã của ngành trong nhóm {NHOM[g]}. Hạng ngành là '
            f'hạng giữa các mã cùng ngành trong nhóm. Bấm mã để xem chi tiết.</div>')
    with st.container(key=f"bang_cd2_{g}"):
        c = st.columns(COT_2, vertical_alignment="center")
        c[0].markdown(luoi([("Mã", "left")], [1], True), unsafe_allow_html=True)
        c[1].markdown(luoi([("Giá", "right"), ("+/- %", "right"), ("Hạng ngành", "right"), ("Điểm", "right"),
                            *[(TEN_TC[k], "right") for k in NHAN_TO], ("Thanh khoản (tỷ)", "right"), ("Ghi chú", "left")],
                           O_2, True), unsafe_allow_html=True)
        for ma, r in d.iterrows():
            c = st.columns(COT_2, vertical_alignment="center")
            with c[0]:
                if st.button(ma, key=f"lk_ma2_{ma}"):
                    di_den(cap=3, nhom=g, ma=ma, nganh=nganh)
            c[1].markdown(luoi([
                (o_gia(r["gia"], r["doi"]), "right"), (o_doi(r["doi"]), "right"),
                (f'{r["hang_nganh"]:.0f}/{r["so_ma_nganh"]:.0f}' if pd.notna(r["hang_nganh"]) else "—", "right"),
                (o_diem(r["diem"]), "right"), *[(o_diem(r[f"s_{k}"]), "right") for k in NHAN_TO],
                (f'{r["adtv20_ty"]:,.1f}' if pd.notna(r["adtv20_ty"]) else "—", "right"),
                (f'<span class="phu">{html.escape(r["ghi_chu"])}</span>', "left")], O_2), unsafe_allow_html=True)


def mo_ta_gia_tri(k, v):
    """Giá trị gốc của một tiêu chí, viết thành câu dễ hiểu."""
    if pd.isna(v):
        return "chưa có dữ liệu"
    if k == "dong_luong":
        return f"giá {'tăng' if v >= 0 else 'giảm'} {abs(v) * 100:.1f}% trong {config.CUA_SO_DONG_LUONG} phiên"
    if k == "thanh_khoan":
        return f"bình quân {v / 1e9:,.1f} tỷ đồng/phiên (20 phiên)"
    if k == "cung_cau":
        return (f"khối lượng đặt mua {'nhiều' if v >= 0 else 'ít'} hơn đặt bán {abs(v) * 100:.1f}% "
                f"(bình quân {config.CUA_SO_CUNG_CAU} phiên)")
    return (f"khối ngoại {'mua' if v >= 0 else 'bán'} ròng bằng {abs(v) * 100:.2f}% thanh khoản mỗi phiên "
            f"(bình quân {config.CUA_SO_KHOI_NGOAI} phiên)")


def tang_3_ma(du, g, ma, bx, tt, phien_ban, nganh=None):
    dm = du["danh_muc"].set_index("symbol")
    if ma not in bx.index:
        st.warning(f"{ma} không thuộc nhóm {NHOM[g]}.")
        return
    r = bx.loc[ma]
    so_xep = int(bx["diem"].notna().sum())
    html_md(f'<div style="margin:6px 0"><b style="font-size:22px">{ma}</b> &nbsp; '
            f'{html.escape(str(dm.loc[ma, "company_name"] or ""))} &nbsp; <span class="phu">· {html.escape(r["nganh"])} · '
            f'nhóm {NHOM[g]}</span></div>')
    if pd.isna(r["diem"]):
        st.warning(f"{ma} chưa được xếp hạng: {r['ghi_chu']}.")
    the = [ui.kpi("Điểm tổng", f"{r['diem']:.0f} / 100" if pd.notna(r["diem"]) else "—",
                  f"hạng {r['hang']:.0f}/{so_xep} trong nhóm {NHOM[g]}" if pd.notna(r["diem"]) else "",
                  ui.lop_dau(r["diem"] - 50) if pd.notna(r["diem"]) else ""),
           ui.kpi("Hạng trong ngành", f"{r['hang_nganh']:.0f} / {r['so_ma_nganh']:.0f}" if pd.notna(r["hang_nganh"]) else "—",
                  html.escape(r["nganh"])),
           ui.kpi("Giá", o_gia(r["gia"], r["doi"]), o_doi(r["doi"]))]
    html_md(ui.hang_kpi(the))
    if pd.notna(r["diem"]) and r["ghi_chu"]:
        st.caption(r["ghi_chu"])
    ws = trong_so_hien_tai()
    tong_w = sum(ws.values())
    o_tc = []
    for k in NHAN_TO:
        sk = r[f"s_{k}"]
        hang = f"hạng {r[f'hang_{k}']:.0f}/{int(bx[f's_{k}'].notna().sum())}" if pd.notna(sk) else "không tính"
        o_tc.append(f'<div class="kpi"><div class="nhan">{TEN_TC[k]} · trọng số {ws[k] / tong_w * 100:.0f}%</div>'
                    f'<div class="gt">{o_diem(sk)}<span class="phu" style="font-size:13px"> / 100 · {hang}</span></div>'
                    f'<div class="phu-de">{mo_ta_gia_tri(k, r[f"tho_{k}"])}</div>'
                    f'<div class="phu-de phu" style="margin-top:4px">{Y_NGHIA_TC[k]}</div></div>')
    html_md('<div class="kpi-hang" style="grid-template-columns:repeat(auto-fit,minmax(230px,1fr))">' + "".join(o_tc) + "</div>")
    st.caption(f"Cách đọc: điểm 0–100 là thứ hạng trong nhóm {NHOM[g]} ({so_xep} mã được xếp hạng), 100 là tốt nhất nhóm. "
               + giai_thich(r))
    a, b = st.columns([5, 6])
    with a:
        vals = [r[f"s_{k}"] for k in NHAN_TO]
        fig = go.Figure(go.Bar(x=vals, y=[TEN_TC[k] for k in NHAN_TO], orientation="h",
                               marker_color=[ui.TANG if (v or 0) >= 67 else ui.GIAM if (v or 0) < 34 else ui.THAM_CHIEU
                                             for v in vals],
                               hovertemplate="%{y}: %{x:.0f} điểm<extra></extra>"))
        fig.add_vline(x=50, line_color="#3a4255", line_dash="dot")
        fig.update_layout(title="Điểm từng tiêu chí (0–100, trong nhóm)", xaxis=dict(range=[0, 100]), hovermode="closest")
        ve(fig, 260)
    with b:
        s = du["stock"][du["stock"]["symbol"] == ma].sort_values("trading_date").tail(130)
        if not s.empty:
            fig = go.Figure(go.Scatter(x=s["trading_date"], y=s["close"] / 1000, mode="lines", line=dict(color=S1, width=2),
                                       hovertemplate="%{x}: %{y:,.2f}<extra></extra>", name="Đóng cửa"))
            if len(s) > config.CUA_SO_DONG_LUONG:
                goc = s["trading_date"].iloc[-config.CUA_SO_DONG_LUONG]
                fig.add_vline(x=goc, line_color="#8b93a7", line_dash="dot")
                fig.add_annotation(x=goc, y=1, yref="paper", text="mốc 60 phiên", showarrow=False,
                                   font=dict(size=11, color="#8b93a7"), xanchor="left")
            fig.update_layout(title="Giá đóng cửa đã điều chỉnh (nghìn đồng)")
            ve(fig, 260)
    c = st.columns([1.6, 1.6, 5])
    td = st.session_state["cai_dat"]["theo_doi"]
    with c[0]:
        if ma in td:
            if st.button(f"Bỏ {ma} khỏi theo dõi", key="cd_bo_td"):
                td.remove(ma)
                st.rerun(scope="fragment")
        elif st.button(f"Theo dõi {ma}", key="cd_them_td"):
            td.append(ma)
            st.rerun(scope="fragment")
    with c[1]:
        if st.button("Xem giá và sổ lệnh →", key="cd_sang_bg"):
            chuyen_den_co_phieu(ma)


# ======================= Trang: Dự báo & rủi ro =======================
TEN_BUOI = {"sang": "phiên sáng", "chieu": "phiên chiều"}
SO_NGAY_TOI_THIEU_DU_BAO = 60          # cần khoảng 60 ngày tóm tắt nửa phiên để hiệu chỉnh k và đánh giá


@st.cache_data(ttl=60, show_spinner=False)
def khoa_nua_phien(_khoa):
    if not DB_INTRADAY.exists():
        return (0, None)
    conn = ket_noi_intraday()
    try:
        return tuple(conn.execute("SELECT COUNT(*), MAX(ngay) FROM nua_phien").fetchone())
    finally:
        conn.close()


@bo_nho.nho(so_toi_da=2)
def mo_hinh_bien_do(phien_ban, khoa_np):
    """Tóm tắt nửa phiên -> biên độ thực tế, σ̂ EWMA, hệ số k (hiệu chỉnh trên 2/3 thời gian đầu) và đánh giá trên 1/3
    thời gian sau, riêng cho VN30, HOSE ngoài VN30 (mã đủ thanh khoản tại từng ngày) và VNINDEX."""
    from src.finance import du_bao as db
    if not DB_INTRADAY.exists():
        return {"du": False, "so_ngay": 0}
    conn = ket_noi_intraday()
    try:
        db.cap_nhat_tu_nen_phut(conn)
        np_df = db.doc_nua_phien(conn)
    finally:
        conn.close()
    so_ngay = np_df.loc[np_df["symbol"] != "VNINDEX", "ngay"].nunique() if not np_df.empty else 0
    if so_ngay < SO_NGAY_TOI_THIEU_DU_BAO:
        return {"du": False, "so_ngay": so_ngay}
    du = tai_du_lieu(phien_ban, TOAN_BO)
    dm = du["danh_muc"].set_index("symbol")
    bb, ke_tiep = db.them_sigma(db.bang_bien_do(np_df))
    a = co_ban(phien_ban)["nt"]["_adtv"]
    adtv = a.reindex(sorted(set(a.index) | set(bb["ngay"]))).shift(1)   # thanh khoản tính đến phiên trước
    adtv_dai = adtv.stack().rename("adtv").reset_index().rename(columns={"trading_date": "ngay", "symbol": "symbol"})
    adtv_dai.columns = ["ngay", "symbol", "adtv"]
    bb = bb.merge(adtv_dai, on=["ngay", "symbol"], how="left")
    ranh = db.chia_hai_phan(bb["ngay"])
    nhom_bb = {"VN30": bb[bb["symbol"].isin(dm.index[dm["la_vn30"]])],
               "NGOAI_VN30": bb[bb["symbol"].isin(dm.index[~dm["la_vn30"]]) & (bb["adtv"] >= config.NGUONG_ADTV_TOI_THIEU)],
               "VNINDEX": bb[bb["symbol"] == "VNINDEX"]}
    kq = {"du": True, "so_ngay": so_ngay, "ranh_gioi": ranh, "ke_tiep": ke_tiep, "tu": np_df["ngay"].min(),
          "den": np_df["ngay"].max(), "bb": bb}
    for g, d in nhom_bb.items():
        k = db.hieu_chinh_k(d, ranh) if g != "VNINDEX" else _k_chi_so(d, ranh)
        kq[g] = {"k": k, "danh_gia": db.danh_gia(d, k, ranh)}
    return kq


def _k_chi_so(d, ranh):
    """VNINDEX chỉ có một chuỗi (khoảng 160 nửa phiên mỗi loại ở phần hiệu chỉnh) nên không đặt ngưỡng 30 quan sát gộp."""
    from src.finance.du_bao import TY_LE_TRUNG
    k = {}
    for buoi in ("sang", "chieu"):
        x = d[(d["buoi"] == buoi) & (d["ngay"] <= ranh) & d["sigma"].gt(0)]
        k[buoi] = float((x["b"] / x["sigma"]).quantile(TY_LE_TRUNG)) if len(x) >= 20 else np.nan
    return k


def gia_goc_du_bao(du, mt):
    """Giá gốc của dự báo: giá hiện tại (đang chạy), giá cuối phiên sáng (chốt 11:30) hoặc giá đóng cửa (chốt 15:00)."""
    live = gia_trong_phien(thoi_gian_file(DB_INTRADAY))
    s = du["stock"]
    dong_cua = s[s["trading_date"] == du["lich"][-1]].set_index("symbol")["close"]
    hom_nay = gio_vn().strftime("%Y-%m-%d")
    if mt["goc_tu"] == "hien_tai" and live and live["ngay"] == hom_nay:
        ref, _, _ = tham_chieu_va_tran_san(du, hom_nay)
        return live["gia"].combine_first(ref), f"giá hiện tại ({live['luc'].strftime('%H:%M:%S')})"
    if mt["goc_tu"] == "cuoi_sang":
        nc = nen_cuoi_tai(hom_nay, "11:30", thoi_gian_file(DB_INTRADAY))
        if not nc.empty:
            ref, _, _ = tham_chieu_va_tran_san(du, hom_nay)
            return nc.set_index("symbol")["close"].combine_first(ref), "giá cuối phiên sáng (11:30)"
    if live and live["ngay"] > du["lich"][-1] and (live["ngay"] < hom_nay or gio_vn().time() >= moc_phien.GIO_CHOT_NGAY):
        return live["gia"].combine_first(dong_cua), f"giá đóng cửa {live['ngay'][8:10]}/{live['ngay'][5:7]}"
    ng = du["lich"][-1]
    return dong_cua, f"giá đóng cửa {ng[8:10]}/{ng[5:7]}"


def goc_chi_so(du, mt):
    bang_cs = doc_chi_so(thoi_gian_file(DB_INTRADAY))
    p = bang_cs.get("VNINDEX", {}).get("phut", pd.DataFrame())
    hom_nay = gio_vn().strftime("%Y-%m-%d")
    if mt["goc_tu"] in ("hien_tai", "cuoi_sang") and not p.empty and p["minute"].iloc[-1][:10] == hom_nay:
        p = p[p["minute"] <= f"{hom_nay}T11:30"] if mt["goc_tu"] == "cuoi_sang" else p
        if not p.empty:
            return float(p["close"].iloc[-1])
    if not p.empty and p["minute"].iloc[-1][:10] > du["lich"][-1]:
        return float(p["close"].iloc[-1])
    return float(du["market"]["index_value"].iloc[-1])


def trang_du_bao(du, tt_nhom, bc, h4, phien_ban):
    st.markdown("## Dự báo & rủi ro")
    st.caption("Dự báo **mức dao động** của nửa phiên tới cho từng mã và VNINDEX: trong phiên sáng dự báo phiên chiều, "
               "trong phiên chiều dự báo phiên sáng hôm sau. **Không dự báo giá tăng hay giảm**: kiểm định trên dữ liệu "
               "thật cho thấy hướng giá không dự báo được đáng tin cậy (trang Kiểm chứng).")
    khoa_np = khoa_nua_phien(thoi_gian_file(DB_INTRADAY) // 60)
    mh = mo_hinh_bien_do(phien_ban, khoa_np)
    d = bo_loc_pham_vi(du["danh_muc"], "rr", co_nhom=False)
    muc_loc = st.multiselect("Mức rủi ro", ["Cao", "Trung bình", "Thấp"], default=[], placeholder="Mọi mức", key="db_muc")
    khu_du_bao(du, tt_nhom, mh, list(d["symbol"]), muc_loc)
    if mh.get("du"):
        khu_doi_chieu(mh)
    khu_rui_ro_5_phien(du, tt_nhom, bc, h4, d)


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_du_bao(du, tt_nhom, mh, cac_ma_loc, muc_loc):
    from src.finance import du_bao as db
    mt = db.muc_tieu(gio_vn(), moc_phien.ngay_lam_viec_sau)
    ngay = mt["ngay"]
    tieu_de = f"Đang dự báo {TEN_BUOI[mt['buoi']]} {ngay[8:10]}/{ngay[5:7]}"
    trang_thai = (f"cập nhật liên tục theo giá, chốt lúc {mt['chot_luc']}" if mt["dang_chay"]
                  else f"đã chốt lúc {mt['chot_luc']}")
    html_md(f'<div class="the" style="padding:10px 14px"><b>{tieu_de}</b> <span class="phu">· {trang_thai} · tự cập nhật '
            f'mỗi {CHU_KY_LAM_MOI} giây</span></div>')
    if not mh.get("du"):
        st.info(f"Chưa đủ lịch sử nửa phiên để dự báo (đang có {mh.get('so_ngay', 0)} ngày, cần khoảng "
                f"{SO_NGAY_TOI_THIEU_DU_BAO} ngày). Chạy một lần lệnh `python tai_nen_phut_lich_su.py` để tải nến 1 phút "
                "khoảng 1 năm từ SSI (chạy tiếp được nếu bị dừng). Sau đó web tự cập nhật mỗi ngày.")
        return
    buoi = mt["buoi"]
    goc, nhan_goc = gia_goc_du_bao(du, mt)
    # trần/sàn của phiên được dự báo: phiên chiều hôm nay theo tham chiếu hôm nay; phiên sáng hôm sau theo giá gốc
    if buoi == "chieu":
        ref, tran_san, _ = tham_chieu_va_tran_san(du, ngay)
    else:
        ref, tran_san = goc, pd.DataFrame(columns=["ceil", "floor"])
    tran = ref.map(lambda r: rt.gia_tran_san(r)[0])
    san = ref.map(lambda r: rt.gia_tran_san(r)[1])
    if not tran_san.empty:                              # giá trần/sàn chính thức (masterdata) nếu có
        tran = tran_san["ceil"].combine_first(tran)
        san = tran_san["floor"].combine_first(san)
    # ---- VNINDEX ----
    g_cs = goc_chi_so(du, mt)
    f_cs = db.du_bao_nua_phien(mh["ke_tiep"], mh["VNINDEX"]["k"], buoi, pd.Series({"VNINDEX": g_cs}), loai="chi_so")
    the = []
    if not f_cs.empty and pd.notna(f_cs["b_hat"].iloc[0]):
        r = f_cs.iloc[0]
        lop = {"Cao": "giam", "Trung bình": "tc", "Thấp": "tang"}[r["muc"]]
        the.append(ui.kpi(f"VNINDEX · {TEN_BUOI[buoi]} {ngay[8:10]}/{ngay[5:7]}", f"±{r['b_hat'] * 100:.2f}%",
                          f"khoảng {r['thap']:,.1f} – {r['cao']:,.1f} điểm · gốc {g_cs:,.2f}"))
        the.append(ui.kpi("Mức rủi ro VNINDEX", r["muc"], "thấp < ±0,5% · trung bình ±0,5–1,2% · cao > ±1,2%", lop))
    html_md(ui.hang_kpi(the))
    # ---- hai nhóm ----
    dm = du["danh_muc"].set_index("symbol")
    nguong = st.session_state["cai_dat"]["nguong_adtv_ty"] * 1e9
    for (g, ten), tab in zip(NHOM.items(), st.tabs([f"{v}" for v in NHOM.values()])):
        with tab:
            ds = dm.index[dm["la_vn30"]] if g == "VN30" else dm.index[~dm["la_vn30"]]
            if g == "NGOAI_VN30":
                a = tt_nhom[g]["nt"]["_adtv"].iloc[-1]
                ds = [m for m in ds if a.get(m, 0) >= nguong]
            ds = [m for m in ds if m in set(cac_ma_loc)]
            f = db.du_bao_nua_phien(mh["ke_tiep"], mh[g]["k"], buoi, goc.reindex(ds), tran, san)
            f = f[f["b_hat"].notna()]
            if muc_loc:
                f = f[f["muc"].isin(muc_loc)]
            f = f.sort_values("b_hat", ascending=False)
            bang(pd.DataFrame({
                "Mã": f.index, "Ngành": dm.reindex(f.index)["icb_name"].values,
                "Giá gốc": (f["goc"] / 1000).round(2).values,
                "Biên độ dự kiến (±%)": (f["b_hat"] * 100).round(2).values,
                "Khoảng giá": [f"{lo / 1000:,.2f} – {hi / 1000:,.2f}" for lo, hi in zip(f["thap"], f["cao"])],
                "Mức rủi ro": f["muc"].values}),
                column_config={"Biên độ dự kiến (±%)": st.column_config.NumberColumn(format="±%.2f%%"),
                               "Giá gốc": st.column_config.NumberColumn(format="%.2f")})
            st.caption(f"{len(f)} mã · giá gốc: {nhan_goc} · đơn vị giá: nghìn đồng · khoảng giá đã chặn trong trần/sàn "
                       f"±7% · mức rủi ro theo ngưỡng cố định: thấp dưới ±1%, trung bình ±1–2,5%, cao trên ±2,5%"
                       + ("" if g == "VN30" else f" · chỉ mã có thanh khoản bình quân 20 phiên ≥ {nguong / 1e9:,.0f} tỷ"))
    st.caption("Khoảng giá được thiết kế để giá thực tế của nửa phiên nằm trong khoảng khoảng 80% số lần; tỷ lệ trúng thật "
               "trên dữ liệu mô hình chưa thấy ở bảng đối chiếu bên dưới.")


def khu_doi_chieu(mh):
    st.markdown("#### Đối chiếu: dự báo đã chốt so với thực tế")
    dong = []
    for g, ten in [("VN30", "VN30"), ("NGOAI_VN30", "HOSE ngoài VN30"), ("VNINDEX", "VNINDEX")]:
        dg = mh[g]["danh_gia"]
        if not dg.get("du"):
            dong.append({"Nhóm": ten, "Trúng khoảng": "chưa đủ dữ liệu"})
            continue
        r = {"Nhóm": ten, "Số nửa phiên đánh giá": dg["so_quan_sat"], "Trúng khoảng": f"{dg['trung'] * 100:.1f}%",
             "Phiên sáng / chiều": f"{dg['trung_sang'] * 100:.0f}% / {dg['trung_chieu'] * 100:.0f}%",
             "Biên độ dự báo TB": f"±{dg['rong_tb'] * 100:.2f}%"}
        if g == "VNINDEX":
            tm = dg["tung_ma"].iloc[0]
            r["Kupiec (tỷ lệ trật đúng 20%)"] = f"p = {tm['p_kupiec']:.2f}"
            r["Christoffersen (không trật dồn)"] = f"p = {tm['p_christoffersen']:.2f}" if pd.notna(tm["p_christoffersen"]) else "—"
            r["Xếp hạng đúng (IC)"] = "—"
        else:
            r["Kupiec (tỷ lệ trật đúng 20%)"] = f"{dg['ty_le_qua_kupiec'] * 100:.0f}% số mã đạt"
            r["Christoffersen (không trật dồn)"] = (f"{dg['ty_le_qua_christoffersen'] * 100:.0f}% số mã đạt"
                                                   if pd.notna(dg["ty_le_qua_christoffersen"]) else "—")
            r["Xếp hạng đúng (IC)"] = f"{dg['ic_tb']:+.2f} (t = {dg['ic_t']:.1f})" if pd.notna(dg["ic_tb"]) else "—"
        dong.append(r)
    bang(pd.DataFrame(dong))
    dg0 = mh["VN30"]["danh_gia"]
    st.caption(f"Hệ số k hiệu chỉnh trên dữ liệu đến {mh['ranh_gioi']}; đánh giá trên các nửa phiên sau đó (mô hình chưa "
               f"thấy) đến {mh['den']}. Kupiec (1995) kiểm tra tỷ lệ trật có đúng 20% không; Christoffersen (1998) kiểm tra "
               "các lần trật có dồn liên tiếp không; 'đạt' là không bác bỏ ở mức 5%. IC: mã được dự báo dao động mạnh hơn có "
               "thật sự dao động mạnh hơn không (−1 đến +1)." if dg0.get("du") else "")
    # nhật ký các nửa phiên gần nhất
    ds = []
    for g, ten in [("VN30", "VN30"), ("NGOAI_VN30", "HOSE ngoài VN30")]:
        dg = mh[g]["danh_gia"]
        if dg.get("du"):
            gd = dg["gan_day"].assign(nhom=ten)
            ds.append(gd)
    if ds:
        gd = pd.concat(ds)
        gd["thu_tu"] = gd["ngay"] + gd["buoi"].map({"sang": "0", "chieu": "1"})
        bang_gd = gd.pivot_table(index=["thu_tu", "ngay", "buoi"], columns="nhom", values="trung").sort_index(ascending=False).head(10)
        bang_gd = (bang_gd * 100).round(0).astype("Int64").astype(str) + "%"
        bang_gd = bang_gd.reset_index().drop(columns="thu_tu")
        bang_gd["buoi"] = bang_gd["buoi"].map(TEN_BUOI)
        cs = mh["VNINDEX"]["danh_gia"]
        if cs.get("du"):
            ct = cs["chi_tiet"].set_index(["ngay", "buoi"])
            bang_gd["VNINDEX"] = [("trúng" if not ct.loc[(n, b_), "trat"] else "trật") if (n, b_) in ct.index else "—"
                                  for n, b_ in zip(bang_gd["ngay"], bang_gd["buoi"].map({v: k for k, v in TEN_BUOI.items()}))]
        st.markdown("**10 nửa phiên gần nhất: tỷ lệ mã có giá nằm trong khoảng dự báo đã chốt**")
        bang(bang_gd.rename(columns={"ngay": "Ngày", "buoi": "Buổi"}))


def khu_rui_ro_5_phien(du, tt_nhom, bc, h4, d):
    with st.expander("Rủi ro 5 phiên tới (độ biến động EWMA theo ngày) và độ tin cậy"):
        h2 = bc["h2"]
        the = [ui.kpi("VN30 · IC giai đoạn kiểm tra độc lập", f"{h2['ic_ngoai_mau']:+.3f}", f"t = {h2['t_ngoai_mau']:.1f}")]
        if h4.get("du_du_lieu"):
            the += [ui.kpi("HOSE ngoài VN30 · IC 1/3 cuối", f"{h4['b_sau']['ic_tb']:+.3f}", f"t = {h4['b_sau']['t_stat']:.1f}")]
        html_md(ui.hang_kpi(the))
        dm = du["danh_muc"].set_index("symbol")
        for (g, ten), tab in zip(NHOM.items(), st.tabs(list(NHOM.values()))):
            with tab:
                rr = ev.du_bao_rui_ro(tt_nhom[g]["nt"])
                rr = rr[rr.index.isin(d["symbol"])]
                n20 = max(1, int(round(len(rr) * 0.2)))
                bang(pd.DataFrame({"Mã": rr.index, "Ngành": dm.reindex(rr.index)["icb_name"].values,
                                   "Rủi ro dự báo 5 phiên tới (%/năm)": (rr["rui_ro_du_bao_nam"] * 100).round(1).values,
                                   "Biến động 20 phiên qua (%/năm)": (rr["vol20_nam"] * 100).round(1).values,
                                   "Nhóm 20% rủi ro nhất": ["✓" if i < n20 else "" for i in range(len(rr))]}))
                st.caption(f"Dự báo sau phiên {rr.attrs.get('ngay', du['lich'][-1])}, EWMA λ = 0,94 (RiskMetrics 1996).")


# ======================= Trang: Kiểm chứng =======================
NGUONG_BONFERRONI = 2.69         # hiệu chỉnh Bonferroni α = 0,05/7 (giữ ngưỡng nghiêm hơn mức cần cho 6 phép thử hiện có)


def muc_bang_chung(ic, t, dieu_kien=True):
    """Kết luận theo tiêu chí đặt trước, diễn đạt cho nhà đầu tư."""
    if ic is None or t is None or pd.isna(ic) or pd.isna(t):
        return "Chưa đủ dữ liệu"
    if not (dieu_kien and ic > 0 and t >= 2):
        return "Không đạt"
    return "Đạt · bằng chứng mạnh" if t >= NGUONG_BONFERRONI else "Đạt · bằng chứng yếu"


def _so_ic(tk):
    return "—" if tk is None or pd.isna(tk.get("ic_tb", np.nan)) else f"{tk['ic_tb']:+.3f}"


def _so_t(tk):
    return "—" if tk is None or pd.isna(tk.get("t_stat", np.nan)) else f"{tk['t_stat']:+.2f}"


def _bang_backtest(kq, nhom_20: bool):
    tk = bt.tom_tat(kq)
    if nhom_20:
        tk = tk.rename(index={"Top 5 (sau phí)": "Nhóm 20% điểm cao nhất (sau phí)", "Top 5 (trước phí)": "Nhóm 20% điểm cao nhất (trước phí)",
                              "Bottom 5": "Nhóm 20% điểm thấp nhất", "Bình quân cả rổ": "Bình quân các mã đủ điều kiện"})
    tk = tk[tk["so_ky"] > 0] if "so_ky" in tk else tk.dropna(how="all")
    tk = tk[["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sharpe", "sut_giam_toi_da"]].dropna(how="all").copy()
    for c_ in ["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sut_giam_toi_da"]:
        tk[c_] = tk[c_].map(pct)
    tk["sharpe"] = tk["sharpe"].map(lambda x: "—" if pd.isna(x) else f"{x:.2f}")
    return tk.rename(columns={"tong_loi_suat": "Tổng lợi suất", "loi_suat_nam_hoa": "Năm hóa", "bien_dong_nam_hoa": "Biến động năm hóa",
                              "sharpe": "Sharpe (rf = 0)", "sut_giam_toi_da": "Sụt giảm tối đa"}).reset_index(names="Danh mục")


def trang_kiem_chung(du, bc, h4):
    st.markdown("## Kiểm chứng: các công cụ trên web có đáng tin không?")
    html_md('<div class="the"><div class="ghi-chu" style="font-size:14px;line-height:1.6">'
            "Mỗi công cụ trên web được thử lại trên dữ liệu thật của các cổ phiếu HOSE từ 05/2025 đến phiên mới nhất, đúng như "
            "cách nhà đầu tư dùng: tại mỗi thời điểm chỉ dùng thông tin đã có, rồi so với điều xảy ra sau đó. Phương pháp cố "
            "định trước, đánh giá trên phần dữ liệu mô hình chưa thấy; kết quả không đạt cũng được công bố. "
            f"Kết quả tính đến phiên <b>{du['lich'][-1]}</b>, tự cập nhật sau mỗi phiên.</div></div>")
    with st.expander("Cách đọc các con số"):
        st.markdown(
            "- **IC (hệ số thông tin)**: mức độ thứ tự dự báo khớp với thứ tự thực tế, từ −1 đến +1. Ví dụ IC của cảnh báo "
            "rủi ro = +0,5 nghĩa là mã bị dự báo rủi ro hơn thì thực tế phần lớn cũng biến động mạnh hơn. Với dự báo lợi suất "
            "cổ phiếu, IC 0,03–0,05 đã được coi là có giá trị nếu ổn định.\n"
            "- **t**: độ tin cậy thống kê của IC trung bình. t ≥ 2 là ngưỡng thông thường (khả năng do may rủi dưới 5%).\n"
            "- **Bằng chứng mạnh / yếu**: vì làm nhiều phép kiểm định cùng lúc, khả năng có ít nhất một kết quả 'đạt' do may rủi tăng lên. "
            f"Ngưỡng nghiêm ngặt (hiệu chỉnh Bonferroni) là t ≥ {NGUONG_BONFERRONI}: đạt ngưỡng này là bằng chứng mạnh; chỉ đạt "
            "t ≥ 2 là bằng chứng yếu.\n"
            "- **Giai đoạn kiểm tra độc lập (ngoài mẫu)**: phần dữ liệu không dùng khi thiết kế mô hình. Với nhóm HOSE ngoài "
            "VN30, toàn bộ dữ liệu là độc lập vì mô hình được thiết kế trên VN30 rồi áp nguyên sang.\n"
            "- **Hai nhóm kiểm tra riêng**: VN30 và HOSE ngoài VN30 được chấm điểm riêng trên web, nên cũng được kiểm tra riêng.")

    v1, h2, h3 = bc["v1"], bc["h2"], bc["h3"]
    h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY) // 600)
    an_h1 = gio_vn().strftime("%Y-%m-%d %H:%M") < NGAY_CHOT_H1 + " 15:00"
    du_h1 = h1.get("so_moc", 0) >= 30
    ic_v1_ngoai, ic_v1_toan = v1["ngoai_mau"].attrs["ic"], v1["toan_ky"].attrs["ic"]
    ic_h3 = bt.thong_ke_ic(h3["ic"]) if not h3.empty else {"ic_tb": np.nan, "t_stat": np.nan}
    co_h4 = h4.get("du_du_lieu", False)

    # ---- Kết luận từng câu hỏi ----
    kl1 = ("Công bố sau 15:00 ngày " + NGAY_CHOT_H1) if an_h1 else (
        muc_bang_chung(h1["ic_tb"], h1["t_stat"], h1.get("dat", False)) if du_h1 else "Chưa đủ dữ liệu")
    kl2_vn30 = muc_bang_chung(h2["ic_ngoai_mau"], h2["t_ngoai_mau"])
    kl2_ngoai = muc_bang_chung(min(h4["b_dau"]["ic_tb"], h4["b_sau"]["ic_tb"]),
                               min(h4["b_dau"]["t_stat"], h4["b_sau"]["t_stat"])) if co_h4 else "Chưa đủ dữ liệu"
    kl3 = muc_bang_chung(ic_h3["ic_tb"], ic_h3["t_stat"])
    kl4_vn30 = muc_bang_chung(ic_v1_ngoai["ic_tb"], ic_v1_ngoai["t_stat"])
    kl4_ngoai = muc_bang_chung(h4["a"]["ic_tb"], h4["a"]["t_stat"]) if co_h4 else "Chưa đủ dữ liệu"

    def gop(*kl):
        ten = ("VN30", "HOSE ngoài VN30")
        if all(k.startswith("Đạt · bằng chứng mạnh") for k in kl):
            return "Đạt · bằng chứng mạnh (cả 2 nhóm)"
        if all(k == "Không đạt" for k in kl):
            return "Không đạt"
        return "Khác nhau theo nhóm: " + " · ".join(f"{n} {k.lower()}" for n, k in zip(ten, kl))

    so_ma_tb = f"VN30 + {h4['so_ma']} mã HOSE ngoài VN30" if co_h4 else "VN30"
    tom_tat = [
        {"Câu hỏi": "1. Sổ lệnh trong phiên có báo trước giá 5 phút tới không?",
         "Phạm vi đã kiểm tra": f"30 mã VN30 · {h1.get('so_ngay', 0)} phiên trong phiên",
         "Kết luận": kl1, "Trên web dùng thế nào": "Cột OBI (Bảng giá) chỉ để xem áp lực mua/bán, không phải tín hiệu mua bán"},
        {"Câu hỏi": "2. Cảnh báo rủi ro tuần tới có đúng không?",
         "Phạm vi đã kiểm tra": so_ma_tb,
         "Kết luận": gop(kl2_vn30, kl2_ngoai),
         "Trên web dùng thế nào": "Trang Dự báo & rủi ro: dùng để giảm tỷ trọng mã bị cảnh báo cao"},
        {"Câu hỏi": "3. Tự điều chỉnh trọng số theo hiệu quả quá khứ có tốt hơn không?",
         "Phạm vi đã kiểm tra": "30 mã VN30", "Kết luận": kl3,
         "Trên web dùng thế nào": "Không dùng: web giữ bộ trọng số cố định do người dùng chọn" if kl3 == "Không đạt"
         else "Có thể cân nhắc dùng"},
        {"Câu hỏi": "4. Điểm xếp hạng có chọn được cổ phiếu tăng tốt hơn tuần sau không?",
         "Phạm vi đã kiểm tra": so_ma_tb,
         "Kết luận": gop(kl4_vn30, kl4_ngoai),
         "Trên web dùng thế nào": "Trang Chấm điểm & lọc: dùng để sàng lọc theo đặc điểm (thanh khoản, dòng tiền, rủi "
                                  "ro); chưa nên coi là dự báo tăng giá"},
    ]
    st.markdown("#### Tóm tắt")
    bang(pd.DataFrame(tom_tat))

    # ---------- 1. Sổ lệnh ----------
    st.markdown("### 1. Sổ lệnh trong phiên có báo trước giá 5 phút tới không?")
    st.markdown("**Cách kiểm tra.** Cứ 5 phút trong giờ khớp lệnh liên tục, đo độ lệch giữa khối lượng đặt mua và đặt bán ở 3 "
                "bước giá tốt nhất (OBI, từ −1 đến +1) của từng mã, rồi xem mã có OBI cao hơn thì giá 5 phút sau có tăng "
                "nhiều hơn không. Đạt khi IC > 0, t ≥ 2 và ít nhất 60% số phiên có IC dương.")
    if an_h1:
        st.info(f"Đang thu thập: {h1.get('so_ngay', 0)} phiên, {h1.get('so_moc', 0)} mốc 5 phút. Kết quả được che đến 15:00 "
                f"ngày {NGAY_CHOT_H1} để việc quyết định dừng thu thập không bị ảnh hưởng bởi kết quả.")
    else:
        if h1.get("so_moc", 0) > 0 and pd.notna(h1.get("ic_tb", np.nan)):
            html_md(ui.hang_kpi([
                ui.kpi("Phiên / mốc 5 phút hợp lệ", f"{h1['so_ngay']} / {h1['so_moc']}", "tối thiểu cần 30 mốc"),
                ui.kpi("IC trung bình", f"{h1['ic_tb']:+.3f}", f"t = {h1['t_stat']:+.2f}" if pd.notna(h1["t_stat"]) else ""),
                ui.kpi("OBI cao − OBI thấp (5 phút sau)", f"{h1['chenh_cao_thap_bps']:+.1f} bps",
                       f"nửa chênh lệch giá mua-bán: {h1['nua_spread_bps']:.1f} bps")]))
        if not du_h1:
            st.warning(f"Chỉ có {h1.get('so_moc', 0)} mốc 5 phút hợp lệ trong {h1.get('so_ngay', 0)} phiên, ít hơn mức tối thiểu "
                       "30 mốc đặt ra trước, nên **chưa đủ dữ liệu để kết luận**"
                       + ("; các số trên chỉ để tham khảo" if h1.get("so_moc", 0) > 0 else "") + ". Nguyên nhân: "
                       "dữ liệu sổ lệnh phải được ghi liên tục trong giờ giao dịch, và giai đoạn thu thập phải chốt sớm ngày "
                       f"{NGAY_CHOT_H1} (lý do ghi tại trang Phương pháp). Mốc nào không có sổ lệnh mới trong 60 giây bị loại.")
        else:
            st.caption("1 bps = 0,01%. Nếu chênh lệch giữa nhóm OBI cao và thấp nhỏ hơn nửa chênh lệch giá mua-bán, tín hiệu "
                       "không đủ bù chi phí khi giao dịch thật.")
    st.markdown("**Ý nghĩa cho nhà đầu tư.** Chưa có bằng chứng để dùng OBI làm tín hiệu mua bán ngắn hạn; cột OBI trên "
                "Bảng giá chỉ nên đọc như thông tin mô tả áp lực đặt lệnh tại thời điểm đó." if not (du_h1 and h1.get("dat"))
                else "**Ý nghĩa cho nhà đầu tư.** OBI có khả năng báo trước giá rất ngắn hạn, nhưng cần so với chi phí giao dịch.")

    # ---------- 2. Rủi ro ----------
    st.markdown("### 2. Cảnh báo rủi ro tuần tới có đúng không?")
    st.markdown("**Cách kiểm tra.** Mỗi tuần, dự báo mức biến động 5 phiên tới của từng mã bằng EWMA (λ = 0,94, chuẩn "
                "RiskMetrics), rồi so thứ tự dự báo với thứ tự biến động thực tế. Đạt khi IC > 0 và t ≥ 2 ở giai đoạn kiểm tra "
                "độc lập.")
    ct2 = h2["chi_tiet"]
    ngoai2 = ct2.iloc[len(h2["trong_mau"]):]
    dong2 = [{"Nhóm": "VN30 · 30 mã", "Giai đoạn": "1/3 cuối (độc lập)", "IC": f"{h2['ic_ngoai_mau']:+.3f}",
              "t": f"{h2['t_ngoai_mau']:+.1f}",
              "Trúng nhóm rủi ro nhất mỗi tuần": f"{ngoai2['trung_top5_ewma'].mean():.1f}/5 (ngẫu nhiên {h2['ngau_nhien_top5']:.1f})",
              "Kết luận": kl2_vn30}]
    if co_h4:
        dong2.append({"Nhóm": f"HOSE ngoài VN30 · {h4['so_ma']} mã", "Giai đoạn": "2/3 đầu · 1/3 cuối (toàn bộ độc lập)",
                      "IC": f"{h4['b_dau']['ic_tb']:+.3f} · {h4['b_sau']['ic_tb']:+.3f}",
                      "t": f"{h4['b_dau']['t_stat']:+.1f} · {h4['b_sau']['t_stat']:+.1f}",
                      "Trúng nhóm rủi ro nhất mỗi tuần": f"{h4['trung_nhom']:.1f}/{h4['co_nhom']:.0f} (ngẫu nhiên {h4['ngau_nhien_nhom']:.1f})",
                      "Kết luận": kl2_ngoai})
    bang(pd.DataFrame(dong2))
    st.caption("Nhóm rủi ro nhất: 5 mã với VN30, 20% số mã đủ điều kiện với nhóm HOSE ngoài VN30.")
    if co_h4:
        tb = h4
        ct = tb["chi_tiet_b"]
        fig = go.Figure(go.Bar(x=ct["ngay_tin_hieu"], y=ct["ic_ewma"], marker_color=S1,
                               hovertemplate="Tuần bắt đầu %{x}: IC = %{y:.2f}<extra></extra>"))
        fig.add_hline(y=0, line_color="#3a4255")
        fig.update_layout(title=f"Độ chính xác từng tuần · HOSE ngoài VN30 ({tb['so_ma']} mã): IC của cảnh báo rủi ro")
        ve(fig, 260)
        ty_le = tb["trung_nhom"] / tb["co_nhom"] if tb["co_nhom"] else np.nan
        ng = tb.get("nguon") or {}
        y_nghia = (f"**Ý nghĩa cho nhà đầu tư.** Trung bình mỗi tuần, trong nhóm 20% mã bị cảnh báo rủi ro cao nhất, khoảng "
                   f"{ty_le * 100:.0f}% đúng là nhóm biến động mạnh nhất tuần đó (chọn ngẫu nhiên chỉ khoảng 20%). Cảnh báo "
                   "rủi ro cho biết giá sẽ dao động mạnh, **không** cho biết giá tăng hay giảm; cách dùng hợp lý là giảm tỷ "
                   "trọng hoặc đặt mức cắt lỗ rộng hơn cho mã bị cảnh báo cao.")
        if ng:
            y_nghia += (f" Một phần độ chính xác đến từ việc mã nhỏ, ít thanh khoản vốn luôn biến động mạnh hơn (chỉ dùng mức "
                        f"biến động dài hạn của từng mã đã cho IC {ng['ic_dai_han']:+.2f}, EWMA đạt {ng['ic_ewma']:+.2f}); sau khi "
                        f"loại phần đó, EWMA vẫn bắt được giai đoạn một mã biến động mạnh bất thường (IC {ng['ic_cum']:+.2f}, "
                        f"t = {ng['t_cum']:.1f}).")
        st.markdown(y_nghia)

    # ---------- 3. Trọng số thích ứng ----------
    st.markdown("### 3. Tự điều chỉnh trọng số theo hiệu quả quá khứ có tốt hơn không?")
    st.markdown("**Cách kiểm tra.** Mỗi tuần, đặt trọng số từng tiêu chí bằng IC trung bình của tiêu chí đó trong 26 tuần đã kết "
                "thúc trước đó (chỉ dùng thông tin quá khứ), rồi đo IC của điểm số tạo ra. Đạt khi IC > 0 và t ≥ 2.")
    if not h3.empty:
        t3 = bt.tom_tat(h3)
        html_md(ui.hang_kpi([
            ui.kpi("Số tuần được đánh giá", f"{ic_h3.get('so_ky', len(h3))}"),
            ui.kpi("IC trung bình", f"{ic_h3['ic_tb']:+.3f}", f"t = {ic_h3['t_stat']:+.2f}"),
            ui.kpi("Top 5 sau phí (năm hóa)", pct(t3.loc["Top 5 (sau phí)", "loi_suat_nam_hoa"]),
                   f"bình quân VN30: {pct(t3.loc['Bình quân cả rổ', 'loi_suat_nam_hoa'])}"),
            ui.kpi("Kết luận", kl3)]))
    st.markdown("**Ý nghĩa cho nhà đầu tư.** " + (
        "Hiệu quả của các tiêu chí thay đổi liên tục nên 'chạy theo' tiêu chí vừa hiệu quả không giúp cải thiện kết quả. "
        "Vì vậy web không dùng cách này; bộ trọng số do người dùng chọn." if kl3 == "Không đạt"
        else "Trọng số thích ứng cho kết quả tốt hơn trọng số cố định trong giai đoạn kiểm tra."))
    st.caption("Phép kiểm tra này làm trên 30 mã VN30.")

    # ---------- 4. Điểm xếp hạng ----------
    st.markdown("### 4. Điểm xếp hạng có chọn được cổ phiếu tăng tốt hơn tuần sau không?")
    st.markdown("**Cách kiểm tra.** Tại đóng cửa phiên t, tính điểm 4 tiêu chí (động lượng 60 phiên, thanh khoản, cung cầu, "
                "khối ngoại; trọng số Cân bằng) riêng trong từng nhóm (nhóm HOSE ngoài VN30: chỉ mã có thanh khoản bình quân "
                "≥ 10 tỷ/phiên); mua ở giá đóng cửa phiên t+1, giữ 5 phiên; tính phí 0,15% mỗi chiều và thuế bán 0,1%. Đo IC "
                "giữa điểm và lợi suất 5 phiên tới. Đạt khi IC > 0 và t ≥ 2.")
    dong4 = [{"Nhóm": "VN30 · 30 mã", "IC toàn kỳ": _so_ic(ic_v1_toan), "t": _so_t(ic_v1_toan),
              "IC 1/3 cuối": f"{_so_ic(ic_v1_ngoai)} (t = {_so_t(ic_v1_ngoai)})",
              "Nhóm 20% điểm cao − thấp": "— (rổ 30 mã: so Top 5 với Bottom 5 ở biểu đồ)",
              "Kết luận": kl4_vn30 + " (xét 1/3 cuối)"}]
    if co_h4:
        dong4.append({"Nhóm": f"HOSE ngoài VN30 · {h4['so_ma']} mã, bình quân {h4['so_ma_tb_moi_ky']:.0f} mã đủ điều kiện",
                      "IC toàn kỳ": _so_ic(h4["a"]), "t": _so_t(h4["a"]), "IC 1/3 cuối": f"{_so_ic(h4['a_cuoi'])} (t = {_so_t(h4['a_cuoi'])})",
                      "Nhóm 20% điểm cao − thấp": f"{h4['chenh_nhom_tb'] * 100:+.2f}%/tuần (t = {h4['chenh_nhom_t']:+.2f})",
                      "Kết luận": kl4_ngoai + " (xét toàn kỳ)"})
    bang(pd.DataFrame(dong4))

    lua_chon = ["VN30 · 5 mã điểm cao nhất"] + (["HOSE ngoài VN30 · nhóm 20% điểm cao nhất"] if co_h4 else [])
    chon = st.radio("Mô phỏng đầu tư theo điểm số", lua_chon, horizontal=True, key="kc_bt")
    if chon.startswith("VN30"):
        kq, nhom_20 = v1["chi_tiet"], False
        duong = [("top_sau_phi", "5 mã điểm cao nhất (sau phí)", S1), ("ca_ro", "Bình quân 30 mã", S2),
                 ("chi_so_vn30", "Chỉ số VN30", S3)]
    else:
        kq, nhom_20 = h4["chi_tiet_a"], True
        duong = [("top_sau_phi", "Nhóm 20% điểm cao nhất (sau phí)", S1), ("ca_ro", "Bình quân các mã đủ điều kiện", S2),
                 ("bottom", "Nhóm 20% điểm thấp nhất", S3)]
    fig = go.Figure()
    for cot, ten, mau in duong:
        if cot in kq and kq[cot].notna().any():
            fig.add_trace(go.Scatter(x=kq["ngay_ra"], y=((1 + kq[cot].fillna(0)).cumprod() - 1) * 100, mode="lines", name=ten,
                                     line=dict(color=mau, width=2), hovertemplate=ten + ": %{y:+.1f}%<extra></extra>"))
    n_trong = len(bt.chia_mau(kq)[0])
    if n_trong < len(kq):
        fig.add_vrect(x0=kq["ngay_ra"].iloc[n_trong], x1=kq["ngay_ra"].iloc[-1], fillcolor="rgba(148,163,184,0.10)",
                      line_width=0, annotation_text="1/3 cuối")
    fig.update_layout(title="Lợi suất tích lũy (%)")
    ve(fig, 340)
    bang(_bang_backtest(kq, nhom_20))
    st.caption("Mô phỏng chỉ để minh họa. Kết luận dựa trên IC, không dựa trên một đường lợi suất tích lũy, vì chênh lệch lợi "
               "suất trong một giai đoạn có thể đến từ diễn biến chung của thị trường hoặc may rủi. Thiên lệch sống sót: chỉ gồm "
               "mã đang niêm yết.")

    icn_vn30 = bc["ic_nhan_to"]
    icn_h4 = h4.get("ic_nhan_to") if co_h4 else None
    dong_nt = []
    for k in NHAN_TO:
        r = {"Tiêu chí": TEN_NHAN_TO[k]}
        tk = bt.thong_ke_ic(icn_vn30[k])
        r["VN30 · IC"], r["VN30 · t"] = round(tk["ic_tb"], 3), round(tk["t_stat"], 2)
        if icn_h4 is not None:
            tk = bt.thong_ke_ic(icn_h4[k])
            r["HOSE ngoài VN30 · IC"], r["HOSE ngoài VN30 · t"] = round(tk["ic_tb"], 3), round(tk["t_stat"], 2)
        dong_nt.append(r)
    st.markdown("**Từng tiêu chí riêng lẻ, theo nhóm**")
    bang(pd.DataFrame(dong_nt))
    st.caption("Xét nhiều tiêu chí cùng lúc thì khả năng có ít nhất một |t| > 2 chỉ do may rủi khá cao, nên tiêu chí có |t| "
               "quanh 2 chỉ là gợi ý, không phải kết luận.")
    tom = []
    if co_h4:
        a_, ac_ = h4["a"], h4["a_cuoi"]
        if kl4_ngoai.startswith("Đạt"):
            tom.append(f"Trên nhóm HOSE ngoài VN30, điểm số có khả năng dự báo {'rõ' if kl4_ngoai.endswith('mạnh') else 'yếu'} "
                       f"(IC {a_['ic_tb']:+.3f}, t = {a_['t_stat']:+.2f}"
                       f"{', chưa đạt ngưỡng nghiêm ngặt' if a_['t_stat'] < NGUONG_BONFERRONI else ''})"
                       + (f" và yếu đi ở 1/3 thời gian cuối (t = {ac_['t_stat']:+.2f})" if ac_["t_stat"] < 2 else ""))
        else:
            tom.append(f"Trên nhóm HOSE ngoài VN30, điểm số không dự báo được lợi suất tuần sau (IC {a_['ic_tb']:+.3f}, "
                       f"t = {a_['t_stat']:+.2f})")
    tom.append(("trên VN30" if tom else "Trên VN30") + (" cũng" if tom and not kl4_ngoai.startswith("Đạt") else "")
               + f" {'không' if not kl4_vn30.startswith('Đạt') else 'có'} có khả năng dự báo ở giai đoạn kiểm tra độc lập "
               f"(IC {ic_v1_ngoai['ic_tb']:+.3f}, t = {ic_v1_ngoai['t_stat']:+.2f})")
    st.markdown("**Ý nghĩa cho nhà đầu tư.** " + "; ".join(tom) + ". Vì vậy điểm xếp hạng nên dùng để **sàng lọc** "
                "cổ phiếu theo các đặc điểm mong muốn (thanh khoản tốt, dòng tiền vào, rủi ro thấp), không nên dùng như một "
                "dự báo tăng giá. Một giải thích có thể (chưa được kiểm chứng): nhóm vốn hóa lớn được theo dõi nhiều nên thông tin "
                "phản ánh vào giá nhanh hơn.")


# ======================= Trang: Phương pháp & dữ liệu =======================
def trang_phuong_phap(du):
    st.markdown("## Phương pháp & dữ liệu")
    t1, t2 = st.tabs(["Phương pháp", "Tình trạng dữ liệu"])
    with t1:
        st.markdown("""
**Phạm vi:** cổ phiếu phổ thông niêm yết trên HOSE (không gồm ETF, chứng quyền, trái phiếu, phái sinh), chia hai nhóm **chấm điểm và xếp hạng riêng**: **VN30** (30 mã vốn hóa lớn, thanh khoản cao nhất) và **HOSE ngoài VN30**. Chỉ số đại diện cả sàn là VNINDEX.

**Nguồn dữ liệu:** SSI FastConnect API v3.
- REST: `securitiesSummary` (giá, thanh khoản, đặt mua/bán, khối ngoại từng mã; chỉ số VN30), `securitiesByBoard` (danh sách mã, ngành ICB), `indexSummary` (tổng hợp sàn HOSE: VNINDEX, độ rộng, khối ngoại ròng), `ohlc` (nến 1 phút của mọi mã và của VNINDEX, VN30; nến ngày dài hạn), `masterdata` (giá tham chiếu, trần, sàn).
- WebSocket toàn sàn HOSE (`subscribe_board`): nến 1 phút, sổ lệnh 3 bước giá, room ngoại của mọi cổ phiếu; riêng VN30 lưu thêm sổ lệnh từng giây (phục vụ kiểm định H1).
- Gọi API tối đa khoảng 2,5 yêu cầu/giây; tự chờ khi bị giới hạn tần suất (429); dừng hẳn khi bị chặn (403).
- Không cần mở máy liên tục: mỗi lần mở web, web tự tải bù mọi phiên còn thiếu từ SSI rồi chạy trực tiếp.

**Tự cập nhật và độ trễ** (mọi trang tự làm mới 3 giây/lần, không cần bấm tải lại)

| Dữ liệu | Nguồn | Độ trễ tối đa |
|---|---|---|
| Giá khớp, sổ lệnh 3 bước, khối lượng, khối ngoại | SSI đẩy trực tiếp (WebSocket), web vẽ lại mỗi 3 giây | khoảng 3–5 giây |
| Điểm chỉ số VNINDEX, VN30 và biểu đồ chỉ số | SSI REST, hỏi lại mỗi 60 giây trong phiên | khoảng 1 phút |
| Phần lịch sử (20 phiên, 1 năm) | Tải sau mỗi phiên | vài phút sau 15:00 |
| Trang Tổng quan | Đứng yên theo mốc phiên | chuyển mốc trong vòng vài phút sau 11:30 và 15:00 |

**Mốc chốt của trang Tổng quan** (giờ giao dịch theo Quy chế giao dịch HOSE: sáng 9:00–11:30, nghỉ trưa 11:30–13:00, chiều 13:00–14:45, giao dịch thỏa thuận đến 15:00):
- Trước 11:30 ngày giao dịch (và cuối tuần, ngày lễ): số liệu cuối ngày giao dịch trước.
- 11:30 đến trước 15:00: số liệu cuối phiên sáng. Nếu web không mở trong phiên sáng, web tự lấy lại nến 1 phút phiên sáng từ SSI. Khối ngoại tại mốc giữa phiên SSI không cung cấp nên để trống.
- Từ 15:00: số liệu cuối ngày (tạm tính từ nến 1 phút cho tới khi có số liệu tổng hợp chính thức của SSI).

**Múi giờ:** mọi thời điểm lưu và hiển thị theo giờ Việt Nam (UTC+7).

**Chấm điểm 4 tiêu chí** (đánh giá trạng thái hiện tại):

| Tiêu chí | Cách tính | Cơ sở |
|---|---|---|
| Động lượng | Lợi suất 60 phiên (khoảng 3 tháng) | Jegadeesh & Titman (1993): động lượng ở khung 3–12 tháng; khung 1 tháng dễ đảo chiều (Jegadeesh 1990). Với mã ít giao dịch, đà ngắn hạn dễ đảo chiều hơn (Medhat & Schmeling 2022) |
| Thanh khoản | Giá trị giao dịch bình quân 20 phiên, phiên không khớp tính 0 | Tiêu chí khả năng giao dịch, như cách HOSE sàng lọc thanh khoản khi chọn mã vào chỉ số; không phải tín hiệu sinh lời (mã kém thanh khoản thường có lợi suất kỳ vọng cao hơn, Amihud 2002) |
| Cung cầu | (KL đặt mua − KL đặt bán) / tổng, bình quân 5 phiên | Chordia, Roll & Subrahmanyam (2002) cho thấy chênh lệch lệnh mua bán ảnh hưởng tới lợi suất; bài báo đo lệnh đã khớp, web đo lệnh đặt nên chỉ là tham chiếu gần |
| Khối ngoại | Mua ròng bình quân 10 phiên / thanh khoản | Vo (2017): khối ngoại trên HOSE giao dịch theo xu hướng và có khả năng chọn thời điểm |

Mỗi tiêu chí xếp hạng **trong từng nhóm** (VN30 riêng, HOSE ngoài VN30 riêng) rồi đổi ra thang 0–100 (100 = tốt nhất nhóm); dùng thứ hạng nên một giá trị cực đoan không chi phối điểm và thang đo khác nhau giữa hai nhóm không gây lệch. Điểm tổng là trung bình có trọng số của 4 điểm, đổi lại ra thứ hạng 0–100 trong nhóm. Chỉ dùng dữ liệu đến phiên t (kiểm thử tự động "không nhìn trước tương lai"). Trọng số mặc định chia đều theo DeMiguel, Garlappi & Uppal (2009): trong 14 mô hình tối ưu được kiểm tra ngoài mẫu, không mô hình nào thắng đều đặn cách chia đều 1/N vì sai số ước lượng; web không tự tối ưu trọng số theo dữ liệu quá khứ. Trong phiên, điểm tạm tính từ giá và khối ngoại trực tiếp, chốt sau 15:00.

**Ngưỡng:** nhóm HOSE ngoài VN30 cần thanh khoản bình quân 20 phiên tối thiểu 10 tỷ đồng/phiên để được xếp hạng (người dùng chỉnh được; nhóm VN30 không lọc); cửa sổ phải có ≥ 75% số phiên mới tính tiêu chí; biên độ giá HOSE ±7%.

**Dự báo biên độ nửa phiên** (trang Dự báo & rủi ro): biên độ thực tế b = mức giá đi xa nhất khỏi giá gốc trong nửa phiên (giá gốc phiên chiều = giá cuối phiên sáng; phiên sáng = giá đóng cửa hôm trước, nên gồm cả khoảng nhảy giá qua đêm). Dự báo b̂ = k × σ̂, với σ̂² là EWMA (λ = 0,94, RiskMetrics) của b² các nửa phiên cùng loại trước đó; k chọn để 80% số nửa phiên của 2/3 thời gian đầu nằm trong khoảng, rồi đánh giá trên 1/3 thời gian sau bằng tỷ lệ trúng khoảng, kiểm định Kupiec (1995) và Christoffersen (1998). Khoảng giá chặn trong trần/sàn ±7%. Mức rủi ro theo ngưỡng cố định: cổ phiếu thấp dưới ±1%, trung bình ±1–2,5%, cao trên ±2,5%; VNINDEX thấp dưới ±0,5%, trung bình ±0,5–1,2%, cao trên ±1,2%. Không dự báo hướng giá.

**Rủi ro 5 phiên tới:** EWMA λ = 0,94 trên lợi suất ngày (RiskMetrics Technical Document, J.P. Morgan/Reuters, ấn bản 4, 1996).

**Tài liệu tham khảo**
- Jegadeesh, N. (1990). Evidence of predictable behavior of security returns. *Journal of Finance*, 45(3), 881–898.
- Jegadeesh, N. & Titman, S. (1993). Returns to buying winners and selling losers. *Journal of Finance*, 48(1), 65–91.
- Medhat, M. & Schmeling, M. (2022). Short-term momentum. *Review of Financial Studies*, 35(3), 1480–1526.
- Amihud, Y. (2002). Illiquidity and stock returns. *Journal of Financial Markets*, 5(1), 31–56.
- Chordia, T., Roll, R. & Subrahmanyam, A. (2002). Order imbalance, liquidity, and market returns. *Journal of Financial Economics*, 65(1), 111–130.
- Vo, X. V. (2017). Trading of foreign investors and stock returns in an emerging market – Evidence from Vietnam. *International Review of Financial Analysis*, 52, 88–93.
- DeMiguel, V., Garlappi, L. & Uppal, R. (2009). Optimal versus naive diversification. *Review of Financial Studies*, 22(5), 1915–1953.
- J.P. Morgan/Reuters (1996). *RiskMetrics – Technical Document*, 4th ed.
- Kupiec, P. (1995). Techniques for verifying the accuracy of risk measurement models. Federal Reserve FEDS 95-24.
- Christoffersen, P. (1998). Evaluating interval forecasts. *International Economic Review*, 39(4), 841–862.
- Harvey, C., Liu, Y. & Zhu, H. (2016). … and the cross-section of expected returns. *Review of Financial Studies*, 29(1), 5–68.
- Sở Giao dịch Chứng khoán TP.HCM: Quy chế giao dịch; Bộ nguyên tắc xây dựng và quản lý bộ chỉ số HOSE-Index.

**Không nên dùng sản phẩm để:** ra quyết định mua/bán (điểm tổng hợp chưa chứng minh được khả năng dự báo lợi suất); dự báo rủi ro tuyệt đối trong khủng hoảng (dữ liệu khoảng 18 tháng); giao dịch tần suất cao.

**Giới hạn:** thiên lệch sống sót (chỉ mã đang niêm yết); sổ lệnh 3 bước giá của phiên đã qua SSI không cung cấp qua REST (chỉ có khi web mở trong phiên); không có chỉ số chính thức cho riêng nhóm HOSE ngoài VN30; lãi suất phi rủi ro giả định bằng 0 khi tính Sharpe; đăng nhập ở mức nguyên mẫu.

**Bảo mật:** key SSI đọc từ `.env` (không đưa lên GitHub) hoặc nhập trên web (chỉ giữ trong bộ nhớ); chỉ cần quyền dữ liệu; không dùng Private Key; không có chức năng đặt lệnh. Mật khẩu người dùng băm PBKDF2 kèm salt.

*Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.*
""")
    with t2:
        khu_tinh_trang_du_lieu(du)


def khu_tinh_trang_du_lieu(du):
    st.caption("Nguyên tắc: không tự điền, không xóa dữ liệu bất thường để bảng trông đầy đủ. Dữ liệu thiếu để trống, "
               "bất thường được gắn cờ và công khai tại đây.")
    d = bo_loc_pham_vi(du["danh_muc"], "dl")
    cl = bao_cao_chat_luong(du["stock"][du["stock"]["symbol"].isin(d["symbol"])], du["lich"])
    dm = du["danh_muc"]
    html_md(ui.hang_kpi([ui.kpi("Số mã HOSE", f"{len(dm)}", f"VN30 {int(dm['la_vn30'].sum())} · ngoài VN30 "
                                                          f"{int((~dm['la_vn30']).sum())}"),
                         ui.kpi("Số mã có dữ liệu ngày", f"{du['stock']['symbol'].nunique()}"),
                         ui.kpi("Số phiên (lịch sàn)", f"{len(du['lich'])}"), ui.kpi("Phiên mới nhất", du["lich"][-1]),
                         ui.kpi("Phiên thiếu trong bộ lọc", f"{int(cl['Phiên thiếu (so với lịch sàn)'].sum()) if not cl.empty else 0}")]))
    bang(cl)
    st.markdown("""
**Bất thường đã phát hiện và cách xử lý**
- Giá lịch sử là giá đã điều chỉnh (có số lẻ) còn khối lượng/giá trị là số thực tế: lợi suất tính từ giá đóng cửa, thanh khoản tính bằng giá trị (VND).
- Room ngoại: tổng room bằng 0 hoặc room còn lại âm (khối ngoại sở hữu vượt giới hạn) → coi là hết room, có cảnh báo.
- Mã thiếu phiên liên tiếp: lợi suất phiên ngay sau khoảng trống để trống; phiên không khớp lệnh tính giá trị giao dịch bằng 0 khi tính thanh khoản bình quân.
- Mã niêm yết sau đầu kỳ: không chấm điểm khi chưa đủ số phiên tối thiểu.
- Tổng hợp sàn: giá trị mua/bán của khối ngoại luôn bằng 0 dù khối lượng > 0 → chỉ dùng giá trị ròng.
- Sự kiện quyền làm giá điều chỉnh đổi gốc: web tự phát hiện và tải lại cả chuỗi giá của mã đó.
- Thiên lệch sống sót: danh sách SSI chỉ gồm mã đang niêm yết.
""")
    st.markdown("#### Nhật ký thu thập dữ liệu ngày")
    bang(du["log"].sort_values("id", ascending=False))
    if DB_INTRADAY.exists():
        conn = ket_noi_intraday()
        dem = pd.read_sql_query("""SELECT substr(minute, 1, 10) AS ngay, COUNT(*) AS so_nen_phut,
                                   COUNT(DISTINCT symbol) AS so_ma FROM trade_minute GROUP BY 1 ORDER BY 1 DESC""", conn)
        dem_q = pd.read_sql_query("""SELECT substr(trading_time, 1, 10) AS ngay, COUNT(*) AS so_ban_ghi_so_lenh_tung_giay_VN30
                                     FROM quotes GROUP BY 1 ORDER BY 1 DESC""", conn)
        sk = pd.read_sql_query("SELECT * FROM stream_events ORDER BY rowid DESC LIMIT 40", conn)
        conn.close()
        st.markdown("#### Dữ liệu trong phiên đã ghi")
        bang(dem.merge(dem_q, on="ngay", how="outer").sort_values("ngay", ascending=False))
        st.markdown("#### Nhật ký kết nối WebSocket")
        bang(sk)


# ======================= Trang: Tài khoản & cài đặt =======================
def form_dang_nhap(conn_u, khoa: str) -> bool:
    ss = st.session_state
    with st.form(f"dang_nhap_{khoa}"):
        ten = st.text_input("Tên đăng nhập")
        mk = st.text_input("Mật khẩu", type="password")
        if st.form_submit_button("Đăng nhập", type="primary", use_container_width=True):
            if auth.dang_nhap(conn_u, ten, mk):
                ss["nguoi_dung"] = ten.strip()
                da_luu = auth.doc_cai_dat(conn_u, ss["nguoi_dung"])
                ss["cai_dat"].update({k: v for k, v in da_luu.items() if k in ss["cai_dat"]})
                return True
            st.error("Sai tên đăng nhập hoặc mật khẩu.")
    return False


def form_dang_ky(conn_u, khoa: str) -> bool:
    ss = st.session_state
    with st.form(f"dang_ky_{khoa}"):
        ten = st.text_input("Tên đăng nhập mới (3-30 ký tự, không dấu)")
        mk = st.text_input("Mật khẩu (tối thiểu 6 ký tự)", type="password")
        mk2 = st.text_input("Nhập lại mật khẩu", type="password")
        if st.form_submit_button("Tạo tài khoản", type="primary", use_container_width=True):
            if mk != mk2:
                st.error("Hai lần nhập mật khẩu không khớp.")
            else:
                ok, tb = auth.dang_ky(conn_u, ten, mk)
                if ok:
                    ss["nguoi_dung"] = ten.strip()
                    return True
                st.error(tb)
    return False


def trang_chao_mung():
    """Màn hình đầu tiên khi mở web: chọn Khách / Đăng nhập / Đăng ký. Khách xem ĐẦY ĐỦ mọi chức năng; tài khoản chỉ để
    lưu cài đặt cá nhân (bộ trọng số, danh sách theo dõi, ngưỡng thanh khoản)."""
    ss = st.session_state
    _, giua, _ = st.columns([1, 1.5, 1])
    with giua:
        html_md('<div style="text-align:center;margin-top:6vh">'
                '<div style="font-size:30px;font-weight:700;letter-spacing:.02em">SMART SCREENER</div>'
                '<div class="ghi-chu" style="font-size:14px;margin:6px 0 4px">Bộ lọc cổ phiếu thông minh · HOSE · dữ liệu SSI FastConnect'
                '</div>'
                '<div class="ghi-chu" style="font-size:12.5px;margin-bottom:22px">Công cụ phân tích học thuật, không phải '
                'khuyến nghị đầu tư.</div></div>')
        conn_u = auth.ket_noi_users()
        t_khach, t_dn, t_dk = st.tabs(["Chế độ Khách", "Đăng nhập", "Đăng ký"])
        with t_khach:
            st.markdown("Xem **đầy đủ mọi chức năng**: bảng giá, chấm điểm, dự báo, kiểm chứng. Cài đặt cá nhân của "
                        "Khách chỉ giữ đến khi đóng trình duyệt.")
            if st.button("Vào xem với chế độ Khách", type="primary", use_container_width=True, key="vao_khach"):
                ss["da_vao"] = True
                st.rerun()
        with t_dn:
            if form_dang_nhap(conn_u, "chao"):
                ss["da_vao"] = True
                st.rerun()
        with t_dk:
            st.caption("Tài khoản dùng để lưu bộ trọng số, danh sách theo dõi và ngưỡng thanh khoản cho lần sau. "
                       "Mật khẩu được băm (PBKDF2), lưu trên chính máy chạy web.")
            if form_dang_ky(conn_u, "chao"):
                ss["da_vao"] = True
                st.rerun()


def trang_tai_khoan(du):
    ss = st.session_state
    st.markdown("## Tài khoản và cài đặt")
    conn_u = auth.ket_noi_users()
    if ss["nguoi_dung"]:
        st.markdown(f"Đăng nhập: **{html.escape(ss['nguoi_dung'])}**")
        if st.button("Đăng xuất"):
            ss["nguoi_dung"] = None
            ss["da_vao"] = False                       # về màn hình chào
            st.rerun()
    else:
        st.markdown("Chế độ **Khách**: xem đầy đủ mọi chức năng. Đăng nhập để lưu cài đặt cá nhân.")
        with st.expander("Đăng nhập / Đăng ký", expanded=False):
            t1, t2 = st.tabs(["Đăng nhập", "Đăng ký"])
            with t1:
                if form_dang_nhap(conn_u, "tk"):
                    st.rerun()
            with t2:
                if form_dang_ky(conn_u, "tk"):
                    st.rerun()

    st.divider()
    st.markdown("**Cài đặt**")
    cd = ss["cai_dat"]
    lua_chon = list(config.BO_TRONG_SO) + ["Tùy chỉnh"]
    trong_so_hien_tai()                                  # chuẩn hóa cài đặt cũ không còn hợp lệ
    cd["bo_trong_so"] = st.selectbox("Bộ trọng số 4 tiêu chí chấm điểm", lua_chon, index=lua_chon.index(cd["bo_trong_so"]))
    if cd["bo_trong_so"] == "Tùy chỉnh":
        for k in NHAN_TO:
            cd["tuy_chinh"][k] = st.slider(TEN_NGAN[k], 0.0, 3.0, float(cd["tuy_chinh"].get(k, 1.0)), 0.5)
    cac_ma = list(du["danh_muc"]["symbol"])
    cd["theo_doi"] = st.multiselect("Danh mục theo dõi", cac_ma, default=[m for m in cd["theo_doi"] if m in cac_ma])
    cd["nguong_adtv_ty"] = st.number_input("Ngưỡng thanh khoản tối thiểu để xếp hạng (tỷ/phiên)", 0.0, 500.0,
                                           float(cd["nguong_adtv_ty"]), 5.0)
    if ss["nguoi_dung"]:
        if st.button("Lưu cài đặt vào tài khoản"):
            auth.luu_cai_dat(conn_u, ss["nguoi_dung"], cd)
            st.success("Đã lưu.")
    else:
        st.caption("Cài đặt của Khách mất khi đóng trình duyệt.")

    st.divider()
    st.markdown("**Kết nối SSI (dữ liệu trực tiếp)**")
    if os.getenv("SSI_API_KEY"):
        st.caption("Đang dùng key trong file .env trên máy này.")
    else:
        st.caption("Nhập API Key/Secret tạo tại developers.ssi.com.vn (chỉ cần quyền dữ liệu). "
                   "Key chỉ giữ trong bộ nhớ khi web đang mở, không lưu xuống ổ đĩa.")
        k = st.text_input("API Key", type="password", value=ss["key"])
        s = st.text_input("API Secret", type="password", value=ss["secret"])
        if st.button("Kết nối"):
            ss["key"], ss["secret"] = k.strip(), s.strip()
            st.rerun()


# ======================= Chạy =======================
def main():
    dam_bao_co_du_lieu()
    don_du_lieu_ngoai_hose()
    nhap_so_lenh_cuoi_phien(thoi_gian_file(config.GOC / "data_sample" / "so_lenh_cuoi_phien.db.gz"))
    khoi_tao_phien()
    chuyen_doi_du_lieu_cu()
    ss = st.session_state
    dv = dich_vu(ss["key"], ss["secret"]) if ss["key"] and ss["secret"] else None
    if not ss.get("da_vao"):
        trang_chao_mung()
        st.stop()
    mtime = phien_ban_du_lieu(dv)
    ss["_phien_ban"] = mtime
    lam_nong_ket_qua(mtime)
    du = tai_du_lieu(mtime, TOAN_BO)
    if not du["lich"]:
        st.error("Cơ sở dữ liệu chưa có phiên giao dịch nào.")
        st.stop()
    if "_chuyen_trang" in ss:                 # liên kết từ trang khác (chọn mã -> chi tiết mã ở trang Bảng giá)
        ss["trang_hien_tai"] = ss.pop("_chuyen_trang")
    tu_url = st.query_params.get("trang")
    # Thanh trạng thái + thanh điều hướng: vẽ TRƯỚC khi tính toán (hiện ngay) và cố định ở đầu màn hình khi cuộn (CSS).
    try:
        khung = st.container(key="thanh_dieu_huong")
    except TypeError:                       # Streamlit cũ chưa hỗ trợ key cho container
        khung = st.container()
    with khung:
        thanh_trang_thai(du, dv)
        if ss.get("trang_hien_tai") not in TRANG:
            ss["trang_hien_tai"] = tu_url if tu_url in TRANG else TRANG[0]
        trang = st.radio("Điều hướng", TRANG, horizontal=True, label_visibility="collapsed", key="trang_hien_tai")
    cd = ss["cai_dat"]
    ws = tuple(trong_so_hien_tai().items())
    tt_nhom = {g: tinh(mtime, ws, nguong_nhom(g, cd["nguong_adtv_ty"] * 1e9), g) for g in NHOM}
    trang_ds = {
        "Tổng quan": lambda: trang_tong_quan(du, tinh(mtime, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, TOAN_BO)),
        "Bảng giá": lambda: trang_bang_gia(du, tt_nhom),
        "Chấm điểm & lọc": lambda: trang_cham_diem(du, tt_nhom, mtime),
        "Dự báo & rủi ro": lambda: trang_du_bao(du, {g: tinh(mtime, MAC_DINH, nguong_nhom(g, config.NGUONG_ADTV_TOI_THIEU), g)
                                                     for g in NHOM},
                                                bang_chung(mtime), bang_chung_h4(mtime), mtime),
        "Kiểm chứng": lambda: trang_kiem_chung(du, bang_chung(mtime), bang_chung_h4(mtime)),
        "Phương pháp & dữ liệu": lambda: trang_phuong_phap(du),
        "Tài khoản & cài đặt": lambda: trang_tai_khoan(du),
    }
    st.query_params["trang"] = trang
    with cho_ket_qua(mtime, trang):
        trang_ds[trang]()
    html_md('<div class="ghi-chu" style="margin-top:24px;border-top:1px solid #232937;padding-top:8px">'
            'Smart Screener HOSE · Đồ án Gói phần mềm ứng dụng cho tài chính 1 · Dữ liệu: SSI FastConnect API · '
            f'{DO_TRE} · Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.</div>')


main()
