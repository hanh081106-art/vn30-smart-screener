"""Smart Screener HOSE + HNX + UPCoM - giao diện web (Streamlit).

Chạy:  streamlit run app.py      (hoặc bấm đúp CHAY_WEB.bat)
- Phạm vi sản phẩm: toàn bộ cổ phiếu phổ thông HOSE + HNX + UPCoM; mọi trang dùng chung bộ lọc sàn / ngành / VN30 /
  danh mục theo dõi và liên kết sang trang Cổ phiếu.
- Phần TRONG PHIÊN (bảng giá, biểu đồ phút, sổ lệnh) tự làm mới vài giây một lần từ dữ liệu WebSocket.
- Phần mô hình NGÀY (bộ lọc, rủi ro, kiểm chứng) cập nhật sau mỗi phiên, vì được định nghĩa trên giá đóng cửa.
- Mọi bằng chứng được tính lại từ dữ liệu mới nhất mỗi lần mở, không chép số từ báo cáo.
"""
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
from src.analytics.pipeline import doc_du_lieu, tinh_toan
import contextlib

from src.app import auth
from src.app import bo_nho
from src.app import ui

bo_nho.THU_MUC_DIA = config.THU_MUC_DATA
from src.app.services import DichVuNen, gio_vn, trong_gio_giao_dich
from src.data import storage
from src.data.intraday import DB_INTRADAY, dung_bang_phut_tu_du_lieu_cu, ket_noi_intraday
from src.finance import realtime as rt
from src.finance.factors import NHAN_TO, TEN_NHAN_TO
from src.finance.scoring import bang_xep_hang, giai_thich, them_hang_nganh

st.set_page_config(page_title="Smart Screener · HOSE · HNX · UPCoM", page_icon="📊", layout="wide",
                   initial_sidebar_state="collapsed")
load_dotenv()
st.markdown(ui.CSS, unsafe_allow_html=True)

S1, S2, S3 = ui.SERIES
TEN_NGAN = {k: TEN_NHAN_TO[k].split(" (")[0] for k in NHAN_TO}
NGAY_CHOT_H1 = "2026-11-17"   # chốt sớm do giới hạn nguồn lực, quyết định trước khi xem kết quả (docs/dieu_chinh_H1.md)
KHOANG = {"1 tháng": 21, "3 tháng": 63, "6 tháng": 126, "1 năm": 250, "Tất cả": 10_000}
TOAN_BO = config.MA_TOAN_BO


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
    finally:
        conn.close()
    return f"{a[0]}|{a[1]}|{a[2]:.0f}|{a[3]:.0f}|{b[0]}"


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
    """Tính sẵn (luồng nền) điểm và các kiểm định của phiên bản dữ liệu này, để bấm sang trang Bộ lọc / Rủi ro /
    Kiểm chứng không phải chờ."""
    bo_nho.lam_nong(phien_ban, [
        (tinh, (phien_ban, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, TOAN_BO)),
        (bang_chung, (phien_ban,)),
        (bang_chung_pham_vi, (phien_ban, "NGOAI_VN30")),
        (bang_chung_pham_vi, (phien_ban, "UPCOM")),
        (bang_chung_pham_vi, (phien_ban, TOAN_BO)),
    ])


def cho_ket_qua(phien_ban, ten_trang):
    """Nếu kết quả kiểm định của trang chưa tính xong, báo rõ cho người xem trong lúc chờ."""
    can = [("bang_chung", (phien_ban,))] + [("bang_chung_pham_vi", (phien_ban, p)) for p in ("NGOAI_VN30", "UPCOM", TOAN_BO)]
    if ten_trang in ("Rủi ro", "Kiểm chứng") and not all(bo_nho.da_co(t, *k) for t, k in can):
        return st.spinner("Đang chạy kiểm định trên toàn thị trường cho dữ liệu mới nhất (chỉ lần đầu sau khi có dữ liệu "
                          "mới, khoảng 1–2 phút; các lần sau mở ngay)…")
    return contextlib.nullcontext()


def bo_gio_nghi(fig):
    """Trục thời gian trong phiên: bỏ khoảng nghỉ trưa 11:30-13:00 và ngoài giờ, không vẽ đường nối giả."""
    fig.update_xaxes(rangebreaks=[dict(bounds=[11.5, 13], pattern="hour"), dict(bounds=[15, 9], pattern="hour")])
    return fig


def mau_dau(gia_tri):
    return np.where(np.asarray(gia_tri, dtype=float) >= 0, ui.TANG, ui.GIAM)


def chuyen_den_co_phieu(ma):
    """Liên kết giữa các trang: mở trang Cổ phiếu của mã được chọn."""
    st.session_state["_chuyen_trang"] = "Cổ phiếu"
    st.session_state["ma_chon"] = ma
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


# Các hàm nặng dùng st.cache_resource: trả về ĐÚNG đối tượng đã tính (cache_data sao chép toàn bộ dữ liệu ở MỖI lần gọi,
# rất chậm với 1.500 mã x 387 phiên). Các trang chỉ đọc, không sửa các đối tượng này. Khóa là `phien_ban` (phiên bản dữ
# liệu ổn định, xem phien_ban_du_lieu) nên chỉ tính lại khi có dữ liệu ngày mới.
@bo_nho.nho(so_toi_da=8)
def tai_du_lieu(phien_ban, pham_vi=TOAN_BO):
    if pham_vi != TOAN_BO:                  # tách từ dữ liệu toàn thị trường đã đọc, không đọc lại CSDL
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


@bo_nho.nho(so_toi_da=12)
def tinh(phien_ban, trong_so_items, nguong_adtv, pham_vi=TOAN_BO):
    return tinh_toan(tai_du_lieu(phien_ban, pham_vi), dict(trong_so_items), nguong_adtv)


MAC_DINH = tuple(config.BO_TRONG_SO["Cân bằng"].items())


@bo_nho.nho(so_toi_da=3, luu_dia=True)
def bang_chung(phien_ban):
    """V1, H2, H3 - phạm vi VN30 như đã đăng ký trước."""
    du = tai_du_lieu(phien_ban, "VN30")
    tt = tinh(phien_ban, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, "VN30")
    lich, close = du["lich"], tt["bang"]["close"]
    ic_ky = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], close, lich)
    diem_h3, _ = kd.diem_thich_ung(tt["kq"]["z"], ic_ky, lich)
    return {"v1": ev.bang_chung_v1(close, tt["kq"]["diem"], tt["chi_so"], lich),
            "h2": ev.bang_chung_h2(tt["nt"], lich),
            "h3": bt.chay_backtest(close, diem_h3, tt["chi_so"], lich), "ic_nhan_to": ic_ky}


@bo_nho.nho(so_toi_da=9, luu_dia=True)
def bang_chung_pham_vi(phien_ban, pham_vi):
    """Áp NGUYÊN mô hình (trọng số Cân bằng, mọi tham số giữ nguyên) lên một phạm vi mã: TOAN_BO (toàn thị trường,
    đúng điểm số trang Bộ lọc hiển thị) hoặc NGOAI_VN30 (H4 đã lập kế hoạch trước). Điểm z tính trong chính phạm vi."""
    du = tai_du_lieu(phien_ban, pham_vi)
    so_ma = du["stock"]["symbol"].nunique()
    if so_ma < 50:
        return {"du_du_lieu": False, "so_ma": so_ma}
    tt = tinh(phien_ban, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, pham_vi)
    kq = ev.bang_chung_h4(tt["nt"], tt["kq"]["diem"], tt["bang"]["close"], du["lich"], so_ma)
    if kq.get("du_du_lieu") and pham_vi == TOAN_BO:
        kq["ic_nhan_to"] = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], tt["bang"]["close"], du["lich"])
        kq["nguon"] = ev.phan_tich_nguon_h2(tt["nt"]["_ret"], du["lich"])
    return kq


def bang_chung_h4(_mtime):
    return bang_chung_pham_vi(_mtime, "NGOAI_VN30")


def bang_chung_toan_bo(_mtime):
    return bang_chung_pham_vi(_mtime, TOAN_BO)


def bang_chung_upcom(_mtime):
    """H5 (đăng ký trước 17/11/2026, docs/ke_hoach_kiem_dinh_H5_UPCOM.md): mô hình trên riêng các mã UPCoM."""
    return bang_chung_pham_vi(_mtime, "UPCOM")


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
    """Giá tham chiếu: masterdata của SSI nếu có; nếu không thì tự tính theo quy chế từng sàn (ghi chú '≈'):
    HOSE, HNX: giá đóng cửa phiên trước. UPCoM: giá BÌNH QUÂN GIA QUYỀN khớp lệnh phiên trước, làm tròn bước giá 100 đ."""
    s = du["stock"]
    truoc = s[s["trading_date"] < ngay].sort_values("trading_date").groupby("symbol").last()
    ref = truoc["close"].copy() if not truoc.empty else pd.Series(dtype=float)
    upcom = set(du["danh_muc"].loc[du["danh_muc"]["board"] == "UPCOM", "symbol"])
    if upcom and "average" in truoc:
        tb = truoc.loc[truoc.index.isin(upcom), "average"].dropna()
        tb = (tb / 100).round() * 100
        ref.loc[tb.index] = tb.where(tb > 0, ref.loc[tb.index])
    m = du["master"]
    nguon = ("tính theo quy chế sàn (HOSE/HNX: đóng cửa phiên trước; UPCoM: bình quân phiên trước), trần/sàn theo "
             "biên độ và bước giá của sàn (≈)")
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
    ss.setdefault("loc", {"san": "Tất cả", "nganh": [], "nhom": "Toàn thị trường", "thanh_khoan": "Mọi mức", "theo_doi": False})
    ss.setdefault("key", os.getenv("SSI_API_KEY", ""))
    ss.setdefault("secret", os.getenv("SSI_API_SECRET", ""))
    ss.setdefault("lan_cap_nhat_da_thay", 0)


@st.cache_resource(show_spinner=False)
def dich_vu(key, secret):
    dv = DichVuNen(key, secret, os.getenv("SSI_CLIENT_ID", ""))
    dv.bat_dau()
    return dv


def trong_so_hien_tai():
    cd = st.session_state["cai_dat"]
    return cd["tuy_chinh"] if cd["bo_trong_so"] == "Tùy chỉnh" else config.BO_TRONG_SO[cd["bo_trong_so"]]


def bo_loc_pham_vi(dm: pd.DataFrame, khoa: str) -> pd.DataFrame:
    """Bộ lọc dùng chung cho mọi trang (giá trị được giữ khi chuyển trang): sàn, ngành, nhóm chỉ số, thanh khoản,
    và mã đang theo dõi. Mặc định là TOÀN THỊ TRƯỜNG (mọi cổ phiếu HOSE + HNX + UPCoM)."""
    loc = st.session_state["loc"]
    c = st.columns([1, 2.6, 2.2, 1.8, 1.4])
    ds_san = ["Tất cả", *config.SAN_PHAN_TICH]
    loc["san"] = c[0].selectbox("Sàn", ds_san, index=ds_san.index(loc["san"]) if loc["san"] in ds_san else 0,
                                key=f"{khoa}_san")
    ds_nganh = sorted(dm["icb_name"].dropna().unique())
    loc["nganh"] = c[1].multiselect("Ngành (ICB)", ds_nganh, default=[n for n in loc["nganh"] if n in ds_nganh],
                                    placeholder="Tất cả các ngành", key=f"{khoa}_nganh")
    nhom = {"Toàn thị trường": None}
    for ma_nhom, (ten, *_) in config.NHOM_CHI_SO.items():
        cot = f"nhom_{ma_nhom}"
        if cot in dm and dm[cot].any():             # chỉ hiện nhóm đã tải được thành phần từ SSI
            nhom[ten] = cot
    if "la_vn30" in dm:
        nhom["Ngoài VN30 · cổ phiếu vừa và nhỏ"] = "~la_vn30"
    ds_nhom = list(nhom)
    loc["nhom"] = c[2].selectbox("Nhóm cổ phiếu", ds_nhom,
                                 index=ds_nhom.index(loc.get("nhom")) if loc.get("nhom") in ds_nhom else 0,
                                 key=f"{khoa}_nhom", help="Thành phần các rổ chỉ số lấy từ SSI. Nhóm nào chưa tải "
                                 "được từ SSI thì không hiện trong danh sách.")
    ds_tk = ["Mọi mức", "≥ 10 tỷ/phiên (đủ điều kiện xếp hạng)", "≥ 50 tỷ/phiên", "< 10 tỷ/phiên (ít thanh khoản)"]
    loc["thanh_khoan"] = c[3].selectbox("Thanh khoản bình quân 20 phiên", ds_tk,
                                        index=ds_tk.index(loc.get("thanh_khoan")) if loc.get("thanh_khoan") in ds_tk else 0,
                                        key=f"{khoa}_tk")
    so_td = len(st.session_state["cai_dat"]["theo_doi"])
    loc["theo_doi"] = c[4].checkbox(f"Mã tôi theo dõi ({so_td})", value=loc.get("theo_doi", False), key=f"{khoa}_td",
                                    help="Danh sách mã bạn tự chọn ở trang 'Tài khoản & cài đặt' (khách cũng dùng được; "
                                         "đăng nhập để lưu lại cho lần sau).")
    d = dm
    if loc["san"] != "Tất cả":
        d = d[d["board"] == loc["san"]]
    if loc["nganh"]:
        d = d[d["icb_name"].isin(loc["nganh"])]
    cot = nhom.get(loc["nhom"])
    if cot == "~la_vn30":
        d = d[~d["la_vn30"]]
    elif cot:
        d = d[d[cot]]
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
@st.fragment(run_every=5)
def thanh_trang_thai(du, dv):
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
            chi_tiet += f" · <span class='giam'>không cập nhật được dữ liệu ngày: {html.escape(cn['thong_bao'][:120])}</span>"
        elif cn["trang_thai"] == "đang cập nhật":
            chi_tiet += f" · {html.escape(cn['thong_bao'][:80])}"
        if sm["trang_thai"] in ("lỗi", "failed"):
            chi_tiet += f" · <span class='giam'>{html.escape(sm['thong_bao'][:120])}</span>"
        if dv.so_lan_cap_nhat_xong != st.session_state["lan_cap_nhat_da_thay"]:
            st.session_state["lan_cap_nhat_da_thay"] = dv.so_lan_cap_nhat_xong
            st.rerun()
    html_md(f'<div class="thanh-tren"><div><b>SMART SCREENER</b> &nbsp;·&nbsp; HOSE · HNX · UPCoM · {so_ma} cổ phiếu '
            f'&nbsp;·&nbsp; nguồn SSI FastConnect</div><div><span class="cham" style="background:{mau}"></span>'
            f'<b>{chu}</b> &nbsp;·&nbsp; {chi_tiet} &nbsp;·&nbsp; {gio} (giờ VN)</div></div>')


# ======================= Trang: Tổng quan =======================
# ======================= Bảng chỉ số (kiểu bảng điện) =======================
@st.cache_data(ttl=10, show_spinner=False)
def doc_chi_so(_khoa):
    from src.data.chi_so import doc_bang_chi_so
    if not DB_INTRADAY.exists():
        return {}
    conn = ket_noi_intraday(DB_INTRADAY)
    try:
        return doc_bang_chi_so(conn)
    finally:
        conn.close()


def dem_tang_giam(du, ten, san, ngay):
    """Số mã tăng / đứng / giảm của phiên `ngay`. Ưu tiên số chính thức của sàn (indexSummary); nếu chưa có thì đếm từ
    cổ phiếu phổ thông trong dữ liệu (giá cuối so với tham chiếu). HNX30 chưa có danh sách thành phần -> không đếm."""
    if san:
        m = du.get({"HOSE": "market", "HNX": "market_hnx", "UPCOM": "market_upcom"}[san], pd.DataFrame())
        r = m[m["trading_date"] == ngay] if not m.empty else m
        if not r.empty and pd.notna(r.iloc[-1]["advances"]) and \
                (r.iloc[-1][["advances", "declines", "unchanged"]].fillna(0).sum() > 0):   # HNX: SSI trả toàn 0
            r = r.iloc[-1]
            return int(r["advances"]), int(r["unchanged"]), int(r["declines"]), "sàn"
    dm = du["danh_muc"]
    chon = {"VNINDEX": dm["board"] == "HOSE", "HNXINDEX": dm["board"] == "HNX", "UPCOM": dm["board"] == "UPCOM",
            "VN30": dm["la_vn30"], "VNXALL": dm["board"].isin(["HOSE", "HNX"])}.get(ten)
    if chon is None:
        return None
    cac_ma = set(dm.loc[chon, "symbol"])
    s = du["stock"]
    hom = s[(s["trading_date"] == ngay) & s["symbol"].isin(cac_ma)].set_index("symbol")["close"]
    if hom.empty:
        tp = trong_phien_moi_nhat(thoi_gian_file(DB_INTRADAY)) if DB_INTRADAY.exists() else None
        if not tp or tp["ngay"] != ngay or tp["nen_cuoi"].empty:
            return None
        nc = tp["nen_cuoi"]
        hom = nc[nc["symbol"].isin(cac_ma)].set_index("symbol")["close"]
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    d = (hom - ref.reindex(hom.index)).dropna()
    return int((d > 0).sum()), int((d == 0).sum()), int((d < 0).sum()), "đếm"


@st.fragment(run_every=15)
def khu_bang_chi_so(du):
    from src.data.chi_so import CHI_SO, tom_tat_chi_so
    bang_cs = doc_chi_so(thoi_gian_file(DB_INTRADAY))
    if not bang_cs or all(v["ngay"].empty and v["phut"].empty for v in bang_cs.values()):
        html_md('<div class="the ghi-chu">Bảng chỉ số chưa có dữ liệu: web tự lấy từ SSI sau khi mở (cần key SSI), '
                'hoặc chạy <code>python bo_sung_nen_phut.py</code>.</div>')
        return
    cot = st.columns(len(CHI_SO))
    for (ten, san, _), c in zip(CHI_SO, cot):
        v = bang_cs.get(ten, {"ngay": pd.DataFrame(), "phut": pd.DataFrame()})
        t = tom_tat_chi_so(v["ngay"], v["phut"])
        with c:
            if not t:
                html_md(f'<div class="the-cs"><b>{ten}</b><div class="phu">chưa có dữ liệu từ SSI</div></div>')
                continue
            lop = ui.lop_dau(t["doi"])
            html_md(f'<div class="the-cs"><div class="cs-ten">{ten}</div>'
                    f'<div class="cs-diem {lop}">{t["diem"]:,.2f}</div>'
                    f'<div class="{lop}" style="font-size:12.5px">{t["doi"]:+,.2f} ({t["doi_pct"]:+.2f}%)</div></div>'
                    if pd.notna(t["doi"]) else
                    f'<div class="the-cs"><div class="cs-ten">{ten}</div><div class="cs-diem">{t["diem"]:,.2f}</div></div>')
            p = v["phut"]
            if not p.empty:
                mau = ui.TANG if (t["doi"] or 0) >= 0 else ui.GIAM
                fig = go.Figure(go.Scatter(x=p["ts"], y=p["close"], mode="lines", line=dict(color=mau, width=1.4),
                                           hovertemplate="%{x|%H:%M}: %{y:,.2f}<extra></extra>"))
                if pd.notna(t["tham_chieu"]):
                    fig.add_hline(y=t["tham_chieu"], line_dash="dot", line_color="#eab308", line_width=1)
                bo_gio_nghi(fig)
                fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                                  margin=dict(l=0, r=0, t=2, b=0), height=95, showlegend=False, hovermode="x")
                fig.update_xaxes(visible=False)
                fig.update_yaxes(visible=False)
                try:
                    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False, "staticPlot": False})
                except TypeError:
                    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
            dem = dem_tang_giam(du, ten, san, t["ngay"])
            kl = f'{t["kl"] / 1e6:,.1f} tr CP' if pd.notna(t["kl"]) else "—"
            gt = f'{t["gt"] / 1e9:,.0f} tỷ' if pd.notna(t["gt"]) else "—"
            dong_dem = (f'<span class="tang">↑{dem[0]}</span> <span class="tc">–{dem[1]}</span> '
                        f'<span class="giam">↓{dem[2]}</span>' if dem else '<span class="phu">—</span>')
            html_md(f'<div class="cs-chan">{kl} · {gt}<br>{dong_dem}<span class="phu"> · {t["ngay"][5:]}'
                    f'{" " + t["cuoi_phut"] if t["cuoi_phut"] else ""}</span></div>')
    st.caption("Chỉ số: nến ngày và nến 1 phút từ SSI (REST), trong giờ giao dịch tự lấy lại mỗi 60 giây (trễ tối đa ~1 phút); "
               "đường chấm vàng là tham chiếu (đóng cửa phiên trước). Số mã tăng/đứng/giảm: số chính thức của sàn nếu có, "
               "nếu không thì đếm trên cổ phiếu phổ thông trong dữ liệu; HNX30 chưa có danh sách thành phần nên không đếm.")


def dem_tu_co_phieu(du, san, ngay):
    """Đếm tăng/giảm/đứng, trần/sàn của cổ phiếu phổ thông một sàn trong phiên `ngay` từ dữ liệu ngày (giá đóng cửa so với
    tham chiếu theo quy chế sàn). Dùng khi SSI không trả số thống kê của sàn (vd HNX trả 0 cho mọi trường)."""
    dm = du["danh_muc"]
    cac_ma = set(dm.loc[dm["board"] == san, "symbol"])
    s = du["stock"]
    hom = s[(s["trading_date"] == ngay) & s["symbol"].isin(cac_ma)].set_index("symbol")["close"]
    if hom.empty:
        return None
    ref, tran_san, _ = tham_chieu_va_tran_san(du, ngay)
    d = (hom - ref.reindex(hom.index)).dropna()
    tran = tran_san["ceil"].reindex(hom.index) if "ceil" in tran_san else pd.Series(np.nan, index=hom.index)
    san_ = tran_san["floor"].reindex(hom.index) if "floor" in tran_san else pd.Series(np.nan, index=hom.index)
    for ma in hom.index[tran.isna() | san_.isna()]:       # thiếu masterdata -> tính theo biên độ, bước giá của sàn
        tran[ma], san_[ma] = rt.gia_tran_san(ref.get(ma, np.nan), san)
    return {"advances": int((d > 0).sum()), "declines": int((d < 0).sum()), "unchanged": int((d == 0).sum()),
            "ceiling_count": int((hom >= tran).sum()), "floor_count": int((hom <= san_).sum())}


def kpi_san(m, ten_chi_so, du=None, san=None):
    if m.empty:
        return [ui.kpi(ten_chi_so, "—", "chưa có dữ liệu")]
    c = m.iloc[-1].copy()
    nguon = ""
    tong = sum(float(c.get(k) or 0) for k in ("advances", "declines", "unchanged"))
    if tong == 0 and du is not None and san:            # SSI không trả thống kê sàn -> tự đếm, ghi rõ nguồn
        dem = dem_tu_co_phieu(du, san, c["trading_date"])
        if dem:
            for k, v in dem.items():
                c[k] = v
            nguon = " · đếm từ cổ phiếu phổ thông"
    return [
        ui.kpi(f"{ten_chi_so} · {c['trading_date']}", f"{c['index_value']:,.2f}", f"{c['index_change_pct']:+.2f}%",
               ui.lop_dau(c["index_change_pct"])),
        ui.kpi(f"Tăng / Giảm / Đứng ({ten_chi_so.split('-')[0]}) · {c['trading_date'][5:]}",
               f"<span class='tang'>{c['advances']:.0f}</span> / <span class='giam'>{c['declines']:.0f}</span> / "
               f"<span class='tc'>{c['unchanged']:.0f}</span>",
               f"trần {c['ceiling_count']:.0f} · sàn {c['floor_count']:.0f}{nguon}"),
    ]


def trang_tong_quan(du, tt, tt_mac_dinh):
    st.markdown("## Tổng quan thị trường")
    khu_bang_chi_so(du)
    st.caption("Dành cho nhà đầu tư cá nhân sàng lọc và theo dõi toàn bộ cổ phiếu HOSE, HNX và UPCoM. "
               "Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.")
    m, mh, idx = du["market"], du["market_hnx"], du["index"]
    if len(m) < 50:
        st.warning("Chưa đủ dữ liệu tổng hợp thị trường (cần tối thiểu 50 phiên).")
        return
    c = m.iloc[-1]
    tb20 = m["match_value"].tail(21).iloc[:-1].mean()
    vn30_doi = idx["close"].iloc[-1] / idx["close"].iloc[-2] - 1 if len(idx) >= 2 else np.nan
    ngoai_hnx = mh.iloc[-1]["foreign_net_value"] if not mh.empty else 0
    mu = du.get("market_upcom", pd.DataFrame())
    ngoai_upcom = mu.iloc[-1]["foreign_net_value"] if not mu.empty else 0
    html_md(ui.hang_kpi(kpi_san(m, "VNINDEX", du, "HOSE") + kpi_san(mh, "HNX-INDEX", du, "HNX") + [
        ui.kpi("VN30", f"{idx['close'].iloc[-1]:,.2f}" if len(idx) else "—", pct(vn30_doi), ui.lop_dau(vn30_doi)),
        ui.kpi("Khối ngoại ròng 3 sàn", f"{(c['foreign_net_value'] + (ngoai_hnx or 0) + (ngoai_upcom or 0)) / 1e9:+,.0f} tỷ",
               f"HOSE {c['foreign_net_value'] / 1e9:+,.0f} · HNX {(ngoai_hnx or 0) / 1e9:+,.0f} · "
               f"UPCoM {(ngoai_upcom or 0) / 1e9:+,.0f}",
               ui.lop_dau(c["foreign_net_value"] + (ngoai_hnx or 0) + (ngoai_upcom or 0))),
        ui.kpi("Giá trị khớp lệnh HOSE", f"{c['match_value'] / 1e9:,.0f} tỷ",
               f"{(c['match_value'] / tb20 - 1) * 100:+.0f}% so với TB 20 phiên"),
    ]))

    trai, phai = st.columns([5, 7])
    with trai:
        nd = nhan_dinh(m, tt["bang"]["close"], tt["nt"]["_ret"])
        lop = {"Tích cực": "tang", "Tiêu cực": "giam", "Trung tính": "tc"}[nd["ket_luan"]]
        rr = nd["rui_ro_ro"]
        muc_rr = ("biến động mạnh" if rr["phan_vi"] >= 70 else "bình thường" if rr["phan_vi"] > 30 else "khá yên")
        html_md(f'<div class="the"><div class="tieu-de">Trạng thái thị trường · phiên {nd["ngay"]}</div>'
                f'<span class="nhan-trang-thai {lop}">{nd["ket_luan"]}</span> '
                f'<span class="phu">&nbsp;điểm {nd["diem"]:+d} / 4</span>'
                f'{ui.bang_tin_hieu_html(nd["tin_hieu"])}'
                f'<div style="margin-top:8px;font-size:13.5px"><span class="phu">Thanh khoản HOSE:</span> '
                f'{html.escape(nd["thanh_khoan"])}<br><span class="phu">Rủi ro chung thị trường:</span> biến động dự báo '
                f'bình quân {rr["gia_tri"] * 100:.1f}%/năm, cao hơn {rr["phan_vi"]:.0f}% số phiên lịch sử ({muc_rr}).</div>'
                f'<div class="ghi-chu" style="margin-top:8px">Xu hướng, độ rộng, khối ngoại tính trên sàn HOSE; tỷ lệ cổ '
                f'phiếu trên đường TB 20 phiên và rủi ro tính trên toàn bộ HOSE + HNX + UPCoM. Mỗi tín hiệu +1 / −1 / 0; tổng ≥ +2 '
                f'là Tích cực, ≤ −2 là Tiêu cực; độ rộng tính điểm khi cao hơn 60% hoặc thấp hơn 40% số phiên lịch sử. '
                f'Đây là mô tả trạng thái, không phải dự báo.</div></div>')
        rr_bang = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
        bx = bang_xep_hang(tt["nt"], tt["kq"], du["lich"][-1], tt.get("nguong_adtv", config.NGUONG_ADTV_TOI_THIEU))
        dong_rr = " &nbsp; ".join(f"<b>{m_}</b> {v * 100:.0f}%" for m_, v in rr_bang["rui_ro_du_bao_nam"].head(6).items())
        dong_bx = " &nbsp; ".join(f"<b>{m_}</b> {v:+.2f}" for m_, v in bx["diem"].dropna().head(6).items())
        html_md(f'<div class="the"><div class="tieu-de">Rủi ro dự báo cao nhất tuần tới (toàn thị trường)</div>{dong_rr}'
                f'<div class="ghi-chu">Biến động năm hóa (EWMA), trong các mã có dữ liệu. Chi tiết ở trang Rủi ro.</div></div>'
                f'<div class="the"><div class="tieu-de">Điểm đa nhân tố cao nhất (toàn thị trường)</div>{dong_bx}'
                f'<div class="ghi-chu">Chỉ xếp hạng mã có ADTV20 ≥ ngưỡng thanh khoản. Mô tả trạng thái, không dự báo '
                f'lợi suất. Chi tiết ở trang Bộ lọc.</div></div>')
    with phai:
        khu_thi_truong_trong_phien(du, tt)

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
        fig.update_layout(title="VNINDEX và đường trung bình")
        ve(fig, 320)
    with b:
        if not mh.empty:
            mhh = mh[mh["trading_date"].isin(mm["trading_date"])]
            fig = go.Figure(go.Scatter(x=mhh["trading_date"], y=mhh["index_value"], mode="lines", name="HNX-Index",
                                       line=dict(color=S1, width=2), hovertemplate="%{x}: %{y:,.2f}<extra></extra>"))
            fig.update_layout(title="HNX-Index")
            ve(fig, 320)
    a, b = st.columns(2)
    with a:
        gt = mm["foreign_net_value"] / 1e9
        fig = go.Figure(go.Bar(x=mm["trading_date"], y=gt, marker_color=mau_dau(gt), name="Khối ngoại ròng",
                               hovertemplate="%{x}: %{y:+,.0f} tỷ<extra></extra>"))
        fig.update_layout(title="Khối ngoại mua ròng HOSE (tỷ đồng)")
        ve(fig, 280)
    with b:
        fig = go.Figure()
        fig.add_trace(go.Bar(x=mm["trading_date"], y=mm["rong"], name="Tăng trừ giảm", marker_color=mau_dau(mm["rong"]),
                             opacity=0.6, hovertemplate="%{x}: %{y:+.0f} mã<extra></extra>"))
        fig.add_trace(go.Scatter(x=mm["trading_date"], y=mm["rong_tb5"], mode="lines", name="Trung bình 5 phiên",
                                 line=dict(color="#cbd5e1", width=1.6), hovertemplate="TB 5 phiên: %{y:+.0f}<extra></extra>"))
        fig.update_layout(title="Độ rộng HOSE: số mã tăng trừ số mã giảm")
        ve(fig, 280)


@st.fragment(run_every=10)
def khu_thi_truong_trong_phien(du, tt):
    tp = trong_phien_nen(thoi_gian_file(DB_INTRADAY))
    if tp is None or tp["nen"].empty:
        html_md('<div class="the"><div class="tieu-de">Diễn biến trong phiên</div>Chưa có dữ liệu trong phiên. '
                'Khi kết nối SSI, web tự nhận dữ liệu toàn sàn từ 08:55 đến 15:00 các ngày giao dịch.</div>')
        return
    ngay, nen = tp["ngay"], tp["nen"]
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    gia, _ = rt.gia_theo_phut(nen)
    v = rt.thi_truong_trong_phien(gia, ref)
    nhan = "hôm nay" if la_hom_nay(ngay) else f"phiên {ngay} (phiên gần nhất có dữ liệu)"
    cuoi = v.iloc[-1]
    gia_cuoi = gia.iloc[-1]
    doi = (gia_cuoi / ref.reindex(gia_cuoi.index) - 1).dropna()
    html_md(ui.hang_kpi([
        ui.kpi(f"Bình quân giản đơn toàn thị trường · {nhan}", f"{cuoi['binh_quan_pct']:+.2f}%",
               f"cập nhật {v.index[-1].strftime('%H:%M')}", ui.lop_dau(cuoi["binh_quan_pct"])),
        ui.kpi("Cổ phiếu tăng / giảm / đứng", f"<span class='tang'>{cuoi['so_tang']:.0f}</span> / "
               f"<span class='giam'>{cuoi['so_giam']:.0f}</span> / <span class='tc'>{cuoi['so_dung']:.0f}</span>",
               f"trên {cuoi['so_ma_co_gia']:.0f} mã đã có giao dịch"),
        ui.kpi("Tăng mạnh nhất", " ".join(f"{m_}" for m_ in doi.nlargest(3).index),
               " · ".join(f"{x * 100:+.1f}%" for x in doi.nlargest(3)), "tang"),
        ui.kpi("Giảm mạnh nhất", " ".join(f"{m_}" for m_ in doi.nsmallest(3).index),
               " · ".join(f"{x * 100:+.1f}%" for x in doi.nsmallest(3)), "giam"),
    ]))
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=v.index, y=v["so_tang"], mode="lines", name="Số mã tăng", line=dict(color=ui.TANG, width=1.8),
                             hovertemplate="%{x|%H:%M}: %{y:.0f} mã tăng<extra></extra>"))
    fig.add_trace(go.Scatter(x=v.index, y=v["so_giam"], mode="lines", name="Số mã giảm", line=dict(color=ui.GIAM, width=1.8),
                             hovertemplate="%{y:.0f} mã giảm<extra></extra>"))
    fig.update_layout(title="Độ rộng toàn thị trường trong phiên (theo phút)")
    bo_gio_nghi(fig)
    ve(fig, 240)
    tk = rt.nhip_thanh_khoan_luy_ke(nen, adtv_truoc(tt, ngay))
    if not tk.empty:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=tk.index, y=tk["thuc_te_ty"], mode="lines", name="Thực tế",
                                 line=dict(color=S1, width=2), hovertemplate="Thực tế: %{y:,.0f} tỷ<extra></extra>"))
        fig.add_trace(go.Scatter(x=tk.index, y=tk["ky_vong_ty"], mode="lines", name="Kỳ vọng (ADTV20 × thời gian đã qua)",
                                 line=dict(color="#8b93a7", width=1.4, dash="dash"),
                                 hovertemplate="Kỳ vọng: %{y:,.0f} tỷ<extra></extra>"))
        fig.update_layout(title="Giá trị khớp lũy kế toàn thị trường (tỷ đồng)")
        bo_gio_nghi(fig)
        ve(fig, 220)
    st.caption("Bình quân giản đơn các mã đã có giao dịch, không phải chỉ số chính thức (dùng trọng số vốn hóa). Giá giữ "
               "nguyên tới lần khớp tiếp theo. Mức kỳ vọng giả định thanh khoản phân bổ đều theo thời gian; thực tế thường "
               "cao hơn đầu và cuối phiên. Giá trị lũy kế dùng khối lượng lũy kế do sở gửi kèm mỗi lệnh khớp.")


# ======================= Trang: Bảng giá =======================
def trang_bang_gia(du, tt):
    st.markdown("## Bảng giá")
    khu_bang_chi_so(du)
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
    khu_bang_gia(du, tt, list(d["symbol"]), dict(zip(du["danh_muc"]["symbol"], du["danh_muc"]["board"])), sap_xep, so_dong)
    a, b = st.columns([2, 5])
    ma = a.selectbox("Xem chi tiết mã", list(d["symbol"]) or ["—"], key="bg_ma")
    if b.button("Mở trang Cổ phiếu", key="bg_mo") and ma != "—":
        chuyen_den_co_phieu(ma)


@st.fragment(run_every=3)
def khu_bang_gia(du, tt, cac_ma, san_cua_ma, sap_xep, so_dong):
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
    df = rt.bang_gia(tp["quotes"], tp["nen_cuoi"], tp["rooms"], ref, tran_san, adtv_truoc(tt, ngay), thoi_diem,
                     cac_ma, san_cua_ma, cuoi_ngay=cuoi_ngay)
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
            f'{so_co_gia} mã có giao dịch, trong đó {so_sl} mã có sổ lệnh · tham chiếu: {nguon} · làm mới mỗi 3 giây</div>')
    html_md(ui.bang_gia_html(df))
    if so_co_gia > so_sl:
        st.caption("(*) Không có sổ lệnh 3 bước giá cho mã này. Sổ lệnh chỉ nhận được trực tiếp qua WebSocket khi web đang mở "
                   "trong giờ giao dịch; SSI không cung cấp sổ lệnh của phiên đã qua qua REST, nên ô này để trống chứ không tự "
                   "điền. Giá, khối lượng, cao/thấp, khối ngoại vẫn là số liệu chính thức (nến 1 phút và tổng hợp cuối ngày của SSI).")


# ======================= Trang: Chi tiết cổ phiếu =======================
def trang_chi_tiet(du, tt, tt_mac_dinh):
    dm = du["danh_muc"].set_index("symbol")
    cac_ma = list(dm.index)
    ma_mac_dinh = (st.session_state.get("ma_chon") or st.query_params.get("ma")
                   or (st.session_state["cai_dat"]["theo_doi"] or [None])[0] or ("FPT" if "FPT" in cac_ma else cac_ma[0]))
    nhan = {m_: f"{m_} · {dm.loc[m_, 'board']} · {dm.loc[m_, 'icb_name']}" for m_ in cac_ma}
    trai, phai = st.columns([2, 4])
    with trai:
        ma = st.selectbox("Mã cổ phiếu", cac_ma, index=cac_ma.index(ma_mac_dinh) if ma_mac_dinh in cac_ma else 0,
                          format_func=lambda x: nhan[x])
    st.session_state["ma_chon"] = ma
    st.query_params["ma"] = ma
    with phai:
        html_md(f'<div style="padding-top:28px"><b style="font-size:20px">{ma}</b> &nbsp; '
                f'{html.escape(str(dm.loc[ma, "company_name"] or ""))} &nbsp; '
                f'<span class="phu">· {html.escape(str(dm.loc[ma, "icb_name"]))} · {dm.loc[ma, "board"]}'
                f'{"".join(" · " + g for g in config.NHOM_CHI_SO if dm.loc[ma].get("nhom_" + g, False))}</span></div>')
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
    bx = them_hang_nganh(bang_xep_hang(tt["nt"], tt["kq"], ngay, tt.get("nguong_adtv", config.NGUONG_ADTV_TOI_THIEU)), du["danh_muc"].set_index("symbol")["icb_name"])
    rr = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
    cuoi, truoc = s.iloc[-1], s.iloc[-2] if len(s) > 1 else s.iloc[-1]
    ref_ma = tham_chieu_va_tran_san(du, cuoi["trading_date"])[0].get(ma, np.nan)
    doi = cuoi["close"] / ref_ma - 1 if pd.notna(ref_ma) and ref_ma else cuoi["close"] / truoc["close"] - 1  # so với tham chiếu
    room = bx.loc[ma, "room_con_lai"] if ma in bx.index else np.nan
    the = [ui.kpi(f"Đóng cửa · {cuoi['trading_date']}", f"{cuoi['close'] / 1000:,.2f}", pct(doi), ui.lop_dau(doi)),
           ui.kpi("GT khớp phiên", f"{cuoi['match_value'] / 1e9:,.1f} tỷ",
                  f"ADTV20 {bx.loc[ma, 'adtv20_ty']:,.1f} tỷ" if ma in bx.index and pd.notna(bx.loc[ma, 'adtv20_ty']) else ""),
           ui.kpi("Room ngoại còn lại", "—" if pd.isna(room) else f"{room * 100:.1f}%")]
    if ma in rr.index:
        lop_rr = {"Cao": "giam", "Trung bình": "tc", "Thấp": "tang"}[rr.loc[ma, "muc"]]
        the.append(ui.kpi("Rủi ro dự báo tuần tới", f"{rr.loc[ma, 'rui_ro_du_bao_nam'] * 100:.1f}%/năm",
                          f"mức {rr.loc[ma, 'muc'].lower()} so với toàn thị trường", lop_rr))
    if ma in bx.index and pd.notna(bx.loc[ma, "diem"]):
        the.append(ui.kpi("Hạng đa nhân tố", f"{bx.loc[ma, 'hang']:.0f} / {bx['diem'].notna().sum()}",
                          f"hạng {bx.loc[ma, 'hang_nganh']:.0f}/{bx.loc[ma, 'so_ma_nganh']:.0f} trong ngành · điểm {bx.loc[ma, 'diem']:+.2f}"))
    html_md(ui.hang_kpi(the))
    if ma in bx.index and bx.loc[ma, "ghi_chu"]:
        st.warning(bx.loc[ma, "ghi_chu"])

    khu_mot_ma_trong_phien(du, ma)

    st.markdown("#### Dữ liệu theo ngày")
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
            z = [dong[f"z_{k}"] for k in NHAN_TO]
            fig = go.Figure(go.Bar(x=z, y=[TEN_NGAN[k] for k in NHAN_TO], orientation="h",
                                   marker_color=[ui.TANG if (v or 0) >= 0 else ui.GIAM for v in z],
                                   hovertemplate="%{y}: z = %{x:+.2f}<extra></extra>"))
            fig.add_vline(x=0, line_color="#3a4255")
            fig.update_layout(title=f"Điểm z 5 nhân tố so với toàn thị trường (phiên {ngay})", xaxis=dict(range=[-3.2, 3.2]),
                              hovermode="closest")
            ve(fig, 300)
            st.caption(giai_thich(dong))
    khu_lich_su_dai(ma, s)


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
               "liệu đã lập kế hoạch trước (từ 05/2025) để kết quả kiểm định không bị thay đổi sau khi đã công bố.")


@st.cache_data(ttl=6 * 3600, show_spinner="Đang lấy lịch sử giá dài hạn từ SSI…")
def lich_su_dai(ma, _key, _secret, ngay_cap_nhat, gia_tham_khao):
    """Nến ngày dài hạn của một mã từ SSI (/data/ohlc, timeFrame 1d), lấy khi người dùng mở mã. Chỉ để HIỂN THỊ:
    các mô hình và kiểm định vẫn dùng giai đoạn dữ liệu đã đăng ký (từ 05/2025)."""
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


@st.fragment(run_every=5)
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


# ======================= Trang: Bộ lọc =======================
def trang_bo_loc(du, tt):
    st.markdown("## Bộ lọc đa nhân tố")
    st.info("Bảng mô tả trạng thái hiện tại theo 5 nhân tố, cập nhật sau mỗi phiên; điểm z so với TOÀN BỘ cổ phiếu đủ điều "
            "kiện thanh khoản trên cả 3 sàn. Kiểm định cho thấy điểm tổng hợp không dự báo được lợi suất tuần sau (xem kết "
            "quả cập nhật ở trang Kiểm chứng). Dùng để sàng lọc và hiểu cổ phiếu, không dùng như tín hiệu mua/bán.")
    d = bo_loc_pham_vi(du["danh_muc"], "bl")
    if (d["board"] == "UPCOM").any():          # quy tắc định trước trong kế hoạch H5
        h5 = bang_chung_upcom(st.session_state.get("_phien_ban") or thoi_gian_file(config.DB_PATH))
        if not h5.get("du_du_lieu") or not h5.get("a_du"):
            st.caption("Mã UPCoM: chưa đủ dữ liệu để kiểm chứng khả năng dự báo của điểm số trên UPCoM (kế hoạch H5).")
        elif not h5.get("a_dat"):
            st.caption("Mã UPCoM: chưa kiểm chứng được khả năng dự báo của điểm số trên UPCoM (H5a không đạt, xem trang "
                       "Kiểm chứng). Điểm của mã UPCoM chỉ mang tính mô tả.")
    lich_co_diem = [x for x in du["lich"] if tt["kq"]["diem"].loc[x].notna().any()]
    ngay = st.select_slider("Phiên", options=lich_co_diem, value=lich_co_diem[-1])
    dm = du["danh_muc"].set_index("symbol")
    bx = them_hang_nganh(bang_xep_hang(tt["nt"], tt["kq"], ngay, tt.get("nguong_adtv", config.NGUONG_ADTV_TOI_THIEU)), dm["icb_name"])
    chi_co_diem = st.checkbox("Chỉ hiện mã đủ điều kiện xếp hạng", value=True, key="bl_cd")
    bx = bx[bx.index.isin(d["symbol"])]
    if chi_co_diem:
        bx = bx[bx["diem"].notna()]
    hien = pd.DataFrame({
        "Hạng TT": bx["hang"].values, "Hạng ngành": [f"{h:.0f}/{n:.0f}" if pd.notna(h) else "" for h, n in
                                                     zip(bx["hang_nganh"], bx["so_ma_nganh"])],
        "Mã": bx.index, "Sàn": dm.reindex(bx.index)["board"].values, "Ngành": bx["nganh"].values,
        "Điểm": bx["diem"].round(2).values,
        **{TEN_NGAN[k]: bx[f"z_{k}"].round(2).values for k in NHAN_TO},
        "LS 20 phiên": (bx["loi_suat_20p"] * 100).values, "ADTV20 (tỷ)": bx["adtv20_ty"].values,
        "Room ngoại còn": (bx["room_con_lai"] * 100).values, "Ghi chú": bx["ghi_chu"].values})
    st.caption(f"{len(hien)} mã · bộ trọng số: {st.session_state['cai_dat']['bo_trong_so']} · Hạng TT là hạng trên toàn "
               "thị trường; Hạng ngành là hạng giữa các mã cùng ngành ICB. Nhân tố rủi ro đã đổi dấu (biến động thấp được "
               "điểm cao). Chọn một dòng để mở trang Cổ phiếu.")
    chon = bang(hien, chon_ma_key="bl_bang", column_config={
        "Điểm": st.column_config.ProgressColumn(min_value=-2, max_value=2, format="%.2f"),
        "LS 20 phiên": st.column_config.NumberColumn(format="%.1f%%"),
        "ADTV20 (tỷ)": st.column_config.NumberColumn(format="%.1f"),
        "Room ngoại còn": st.column_config.NumberColumn(format="%.0f%%")})
    if chon:
        chuyen_den_co_phieu(chon)
    a, b = st.columns(2)
    with a:
        dd = bx["diem"].dropna().sort_values()
        dd = pd.concat([dd.head(15), dd.tail(15)]).drop_duplicates() if len(dd) > 30 else dd
        dd = dd.sort_values()
        fig = go.Figure(go.Bar(x=dd.values, y=dd.index, orientation="h", marker_color=mau_dau(dd.values),
                               hovertemplate="%{y}: điểm %{x:+.2f}<extra></extra>"))
        fig.add_vline(x=0, line_color="#3a4255")
        fig.update_layout(title=f"Điểm tổng hợp phiên {ngay}" + (" (15 cao nhất và 15 thấp nhất)" if len(bx["diem"].dropna()) > 30 else ""),
                          hovermode="closest", yaxis=dict(type="category"))
        ve(fig, max(420, 18 * len(dd)))
    with b:
        theo_nganh = bx.dropna(subset=["diem"]).groupby("nganh")["diem"].agg(["median", "count"])
        theo_nganh = theo_nganh[theo_nganh["count"] >= 3].sort_values("median")
        if not theo_nganh.empty:
            fig = go.Figure(go.Bar(x=theo_nganh["median"], y=theo_nganh.index, orientation="h",
                                   marker_color=mau_dau(theo_nganh["median"]),
                                   customdata=theo_nganh["count"],
                                   hovertemplate="%{y}: trung vị %{x:+.2f} (%{customdata} mã)<extra></extra>"))
            fig.add_vline(x=0, line_color="#3a4255")
            fig.update_layout(title="Trung vị điểm theo ngành (ngành có ≥ 3 mã đủ điều kiện)", hovermode="closest",
                              yaxis=dict(type="category"))
            ve(fig, max(420, 18 * len(theo_nganh)))
    with st.expander("Định nghĩa 5 nhân tố"):
        st.markdown("""
| Nhân tố | Công thức | Ý nghĩa |
|---|---|---|
| Động lượng điều chỉnh rủi ro | Lợi suất 20 phiên ÷ (độ lệch chuẩn ngày × √20) | Xu hướng giá đã loại trừ yếu tố biến động mạnh |
| Thanh khoản | log(giá trị giao dịch bình quân 20 phiên) | Dễ mua/bán, chi phí tác động giá thấp |
| Dòng tiền khối ngoại | Mua ròng bình quân 10 phiên ÷ ADTV20 | Tỷ trọng giao dịch khối ngoại hấp thụ ròng |
| Mất cân bằng cung cầu | (KL đặt mua − KL đặt bán) ÷ tổng, trung bình 5 phiên | Áp lực mua so với bán |
| Rủi ro | Độ lệch chuẩn lợi suất 20 phiên × √250 | Biến động thấp được điểm cao |
""")


# ======================= Trang: Rủi ro =======================
def trang_rui_ro(du, tt, bc, h4, tb, h5=None):
    st.markdown("## Cảnh báo rủi ro tuần tới")
    st.caption("Dự báo mức biến động giá tuần tới của mọi cổ phiếu HOSE, HNX, UPCoM bằng EWMA (λ = 0,94, chuẩn RiskMetrics), "
               "cập nhật sau mỗi phiên. Rủi ro dự báo được vì hai lý do: mức rủi ro tương đối giữa các mã khá bền vững, và "
               "biến động tập trung theo cụm (giai đoạn dao động mạnh thường kéo dài). Cảnh báo cho biết giá sẽ dao động mạnh, "
               "không cho biết giá tăng hay giảm.")
    h2 = bc["h2"]
    the = []
    if tb.get("du_du_lieu"):
        the += [ui.kpi("Toàn thị trường · IC 1/3 thời gian gần nhất", f"{tb['b_sau']['ic_tb']:+.3f}",
                       f"t = {tb['b_sau']['t_stat']:.1f} · {tb['so_ma']} mã"),
                ui.kpi("Trúng nhóm 20% rủi ro nhất mỗi tuần", f"{tb['trung_nhom']:.1f} / {tb['co_nhom']:.0f} mã",
                       f"chọn ngẫu nhiên: {tb['ngau_nhien_nhom']:.1f}")]
    the += [ui.kpi("Riêng VN30 · IC giai đoạn độc lập", f"{h2['ic_ngoai_mau']:+.3f}", f"t = {h2['t_ngoai_mau']:.1f}")]
    if h4.get("du_du_lieu"):
        the += [ui.kpi("HOSE + HNX ngoài VN30 · IC 1/3 cuối", f"{h4['b_sau']['ic_tb']:+.3f}", f"t = {h4['b_sau']['t_stat']:.1f}")]
    if h5 and h5.get("du_du_lieu") and pd.notna(h5["b_sau"]["ic_tb"]):
        the += [ui.kpi("Riêng UPCoM · IC 1/3 cuối", f"{h5['b_sau']['ic_tb']:+.3f}", f"t = {h5['b_sau']['t_stat']:.1f}")]
    html_md('<div class="the"><div class="tieu-de">Độ tin cậy đã kiểm chứng (tính lại trên dữ liệu mới nhất)</div>'
            + ui.hang_kpi(the)
            + '<div class="ghi-chu">IC là mức độ thứ tự rủi ro dự báo khớp với thứ tự biến động thực tế 5 phiên sau (từ −1 đến +1). '
              'Chi tiết cách kiểm tra: trang Kiểm chứng, mục 2.</div></div>')
    d = bo_loc_pham_vi(du["danh_muc"], "rr")
    rr = ev.du_bao_rui_ro(tt["nt"])
    dm = du["danh_muc"].set_index("symbol")
    rr = rr[rr.index.isin(d["symbol"])]
    df = pd.DataFrame({"Mã": rr.index, "Sàn": dm.reindex(rr.index)["board"].values,
                       "Ngành": dm.reindex(rr.index)["icb_name"].values, "Mức cảnh báo": rr["muc"].values,
                       "Rủi ro dự báo (năm hóa)": (rr["rui_ro_du_bao_nam"] * 100).values,
                       "Biến động 20 phiên qua (năm hóa)": (rr["vol20_nam"] * 100).values})
    st.markdown(f"Dự báo cho tuần sau phiên **{rr.attrs.get('ngay', du['lich'][-1])}**. Mức cảnh báo là tương đối so với "
                "toàn thị trường (1/3 cao nhất là Cao). Chọn một dòng để mở trang Cổ phiếu.")
    a, b = st.columns([6, 5])
    with a:
        chon = bang(df, chon_ma_key="rr_bang", column_config={
            "Rủi ro dự báo (năm hóa)": st.column_config.NumberColumn(format="%.1f%%"),
            "Biến động 20 phiên qua (năm hóa)": st.column_config.NumberColumn(format="%.1f%%")})
        if chon:
            chuyen_den_co_phieu(chon)
    with b:
        rs = rr.sort_values("rui_ro_du_bao_nam").tail(30)
        mau = {"Cao": ui.GIAM, "Trung bình": ui.THAM_CHIEU, "Thấp": ui.TANG}
        fig = go.Figure(go.Bar(x=rs["rui_ro_du_bao_nam"] * 100, y=rs.index, orientation="h",
                               marker_color=[mau[m_] for m_ in rs["muc"]],
                               hovertemplate="%{y}: %{x:.1f}%/năm<extra></extra>"))
        fig.update_layout(title="30 mã rủi ro dự báo cao nhất trong bộ lọc (%/năm)", hovermode="closest",
                          yaxis=dict(type="category"))
        ve(fig, max(420, 18 * len(rs)))
    st.caption("Độ chính xác theo từng tuần: xem trang Kiểm chứng, mục 2.")


# ======================= Trang: Kiểm chứng =======================
NGUONG_BONFERRONI = 2.69         # 7 giả thuyết (H1, H2, H3, H4a, H4b, H5a, H5b), α = 0,05/7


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


def trang_kiem_chung(du, bc, h4, tb, h5):
    st.markdown("## Kiểm chứng: các công cụ trên web có đáng tin không?")
    html_md('<div class="the"><div class="ghi-chu" style="font-size:14px;line-height:1.6">'
            "Mỗi công cụ trên web được thử lại trên dữ liệu thật của các cổ phiếu HOSE, HNX, UPCoM từ 05/2025 đến phiên mới nhất, "
            "đúng như cách nhà đầu tư dùng: tại mỗi thời điểm chỉ dùng thông tin đã có, rồi so với điều xảy ra sau đó. "
            "Cách kiểm tra (dữ liệu nào, đo bằng gì, thế nào là đạt) được viết ra và lưu công khai lên GitHub "
            "<b>trước khi chạy</b>, nên không thể chỉnh sửa để kết quả đẹp hơn. Kết quả không đạt cũng được công bố. "
            "Mọi con số dưới đây được tính lại trên dữ liệu mới nhất mỗi khi mở web.</div></div>")
    with st.expander("Cách đọc các con số"):
        st.markdown(
            "- **IC (hệ số thông tin)**: mức độ thứ tự dự báo khớp với thứ tự thực tế, từ −1 đến +1. Ví dụ IC của cảnh báo "
            "rủi ro = +0,5 nghĩa là mã bị dự báo rủi ro hơn thì thực tế phần lớn cũng biến động mạnh hơn. Với dự báo lợi suất "
            "cổ phiếu, IC 0,03–0,05 đã được coi là có giá trị nếu ổn định.\n"
            "- **t**: độ tin cậy thống kê của IC trung bình. t ≥ 2 là ngưỡng thông thường (khả năng do may rủi dưới 5%).\n"
            "- **Bằng chứng mạnh / yếu**: vì làm 7 phép kiểm định cùng lúc, khả năng có ít nhất một kết quả 'đạt' do may rủi tăng lên. "
            f"Ngưỡng nghiêm ngặt (hiệu chỉnh Bonferroni) là t ≥ {NGUONG_BONFERRONI}: đạt ngưỡng này là bằng chứng mạnh; chỉ đạt "
            "t ≥ 2 là bằng chứng yếu.\n"
            "- **Giai đoạn kiểm tra độc lập (ngoài mẫu)**: phần dữ liệu không dùng khi thiết kế mô hình. Với các mã ngoài VN30, "
            "toàn bộ dữ liệu là độc lập vì mô hình được thiết kế trên VN30 rồi áp nguyên sang.\n"
            "- **Toàn thị trường (tổng hợp)**: áp mô hình lên toàn bộ mã HOSE, HNX, UPCoM cùng lúc, đúng như điểm số trang Bộ lọc "
            "và Rủi ro đang hiển thị. Các dòng 'VN30', 'Ngoài VN30 (HOSE + HNX)' và 'UPCoM' là các phép kiểm tra đã đặt kế "
            "hoạch trước; kết luận chính thức dựa trên các dòng này. Mỗi sàn được kiểm tra riêng vì quy chế giao dịch khác "
            "nhau (UPCoM: biên độ ±15%, giá tham chiếu là giá bình quân phiên trước, thanh khoản thấp hơn).")

    v1, h2, h3 = bc["v1"], bc["h2"], bc["h3"]
    h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY) // 600)
    an_h1 = gio_vn().strftime("%Y-%m-%d %H:%M") < NGAY_CHOT_H1 + " 15:00"
    du_h1 = h1.get("so_moc", 0) >= 30
    ic_v1_ngoai, ic_v1_toan = v1["ngoai_mau"].attrs["ic"], v1["toan_ky"].attrs["ic"]
    ic_h3 = bt.thong_ke_ic(h3["ic"]) if not h3.empty else {"ic_tb": np.nan, "t_stat": np.nan}
    co_h4, co_tb, co_h5 = h4.get("du_du_lieu", False), tb.get("du_du_lieu", False), h5.get("du_du_lieu", False)

    # ---- Kết luận từng câu hỏi (dựa trên các phép kiểm tra đã đặt kế hoạch trước) ----
    kl1 = ("Công bố sau 15:00 ngày " + NGAY_CHOT_H1) if an_h1 else (
        muc_bang_chung(h1["ic_tb"], h1["t_stat"], h1.get("dat", False)) if du_h1 else "Chưa đủ dữ liệu")
    kl2_vn30 = muc_bang_chung(h2["ic_ngoai_mau"], h2["t_ngoai_mau"])
    kl2_ngoai = muc_bang_chung(min(h4["b_dau"]["ic_tb"], h4["b_sau"]["ic_tb"]),
                               min(h4["b_dau"]["t_stat"], h4["b_sau"]["t_stat"])) if co_h4 else "Chưa đủ dữ liệu"
    kl2_upcom = muc_bang_chung(min(h5["b_dau"]["ic_tb"], h5["b_sau"]["ic_tb"]),
                               min(h5["b_dau"]["t_stat"], h5["b_sau"]["t_stat"])) if co_h5 else "Chưa đủ dữ liệu"
    kl3 = muc_bang_chung(ic_h3["ic_tb"], ic_h3["t_stat"])
    kl4_vn30 = muc_bang_chung(ic_v1_ngoai["ic_tb"], ic_v1_ngoai["t_stat"])
    kl4_ngoai = muc_bang_chung(h4["a"]["ic_tb"], h4["a"]["t_stat"]) if co_h4 else "Chưa đủ dữ liệu"
    kl4_upcom = (muc_bang_chung(h5["a"]["ic_tb"], h5["a"]["t_stat"]) if co_h5 and h5.get("a_du") else "Chưa đủ dữ liệu")

    def gop(*kl):
        ten = ("VN30", "HOSE + HNX ngoài VN30", "UPCoM")
        if all(k.startswith("Đạt · bằng chứng mạnh") for k in kl):
            return "Đạt · bằng chứng mạnh (cả 3 nhóm)"
        if all(k == "Không đạt" for k in kl):
            return "Không đạt"
        return "Khác nhau theo nhóm: " + " · ".join(f"{n} {k.lower()}" for n, k in zip(ten, kl))

    so_ma_tb = f"{tb['so_ma']} mã" if co_tb else "toàn thị trường"
    tom_tat = [
        {"Câu hỏi": "1. Sổ lệnh trong phiên có báo trước giá 5 phút tới không?",
         "Phạm vi đã kiểm tra": f"30 mã VN30 · {h1.get('so_ngay', 0)} phiên trong phiên",
         "Kết luận": kl1, "Trên web dùng thế nào": "Cột OBI (Bảng giá) chỉ để xem áp lực mua/bán, không phải tín hiệu mua bán"},
        {"Câu hỏi": "2. Cảnh báo rủi ro tuần tới có đúng không?",
         "Phạm vi đã kiểm tra": f"Toàn thị trường · {so_ma_tb}",
         "Kết luận": gop(kl2_vn30, kl2_ngoai, kl2_upcom),
         "Trên web dùng thế nào": "Trang Rủi ro: dùng để giảm tỷ trọng mã bị cảnh báo cao"},
        {"Câu hỏi": "3. Tự điều chỉnh trọng số theo hiệu quả quá khứ có tốt hơn không?",
         "Phạm vi đã kiểm tra": "30 mã VN30", "Kết luận": kl3,
         "Trên web dùng thế nào": "Không dùng: web giữ bộ trọng số cố định do người dùng chọn" if kl3 == "Không đạt"
         else "Có thể cân nhắc dùng"},
        {"Câu hỏi": "4. Điểm xếp hạng 5 nhân tố có chọn được cổ phiếu tăng tốt hơn tuần sau không?",
         "Phạm vi đã kiểm tra": f"Toàn thị trường · {so_ma_tb}",
         "Kết luận": gop(kl4_vn30, kl4_ngoai, kl4_upcom),
         "Trên web dùng thế nào": "Trang Bộ lọc: dùng để sàng lọc theo đặc điểm (thanh khoản, dòng tiền, rủi ro); "
                                  "chưa nên coi là dự báo tăng giá"},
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
    dong2 = []
    if co_tb:
        dong2.append({"Phạm vi": f"Toàn thị trường (tổng hợp) · {tb['so_ma']} mã", "Giai đoạn": "2/3 đầu · 1/3 cuối",
                      "IC": f"{tb['b_dau']['ic_tb']:+.3f} · {tb['b_sau']['ic_tb']:+.3f}",
                      "t": f"{tb['b_dau']['t_stat']:+.1f} · {tb['b_sau']['t_stat']:+.1f}",
                      "Trúng nhóm rủi ro nhất mỗi tuần": f"{tb['trung_nhom']:.1f}/{tb['co_nhom']:.0f} (ngẫu nhiên {tb['ngau_nhien_nhom']:.1f})",
                      "Kết luận": "Tham khảo (tổng hợp)"})
    dong2.append({"Phạm vi": "VN30 · 30 mã", "Giai đoạn": "1/3 cuối (độc lập)", "IC": f"{h2['ic_ngoai_mau']:+.3f}",
                  "t": f"{h2['t_ngoai_mau']:+.1f}",
                  "Trúng nhóm rủi ro nhất mỗi tuần": f"{ngoai2['trung_top5_ewma'].mean():.1f}/5 (ngẫu nhiên {h2['ngau_nhien_top5']:.1f})",
                  "Kết luận": kl2_vn30})
    if co_h4:
        dong2.append({"Phạm vi": f"HOSE + HNX ngoài VN30 · {h4['so_ma']} mã", "Giai đoạn": "2/3 đầu · 1/3 cuối (toàn bộ độc lập)",
                      "IC": f"{h4['b_dau']['ic_tb']:+.3f} · {h4['b_sau']['ic_tb']:+.3f}",
                      "t": f"{h4['b_dau']['t_stat']:+.1f} · {h4['b_sau']['t_stat']:+.1f}",
                      "Trúng nhóm rủi ro nhất mỗi tuần": f"{h4['trung_nhom']:.1f}/{h4['co_nhom']:.0f} (ngẫu nhiên {h4['ngau_nhien_nhom']:.1f})",
                      "Kết luận": kl2_ngoai})
    if co_h5:
        dong2.append({"Phạm vi": f"UPCoM · {h5['so_ma']} mã", "Giai đoạn": "2/3 đầu · 1/3 cuối (toàn bộ độc lập)",
                      "IC": f"{h5['b_dau']['ic_tb']:+.3f} · {h5['b_sau']['ic_tb']:+.3f}",
                      "t": f"{h5['b_dau']['t_stat']:+.1f} · {h5['b_sau']['t_stat']:+.1f}",
                      "Trúng nhóm rủi ro nhất mỗi tuần": f"{h5['trung_nhom']:.1f}/{h5['co_nhom']:.0f} (ngẫu nhiên {h5['ngau_nhien_nhom']:.1f})",
                      "Kết luận": kl2_upcom})
    else:
        dong2.append({"Phạm vi": "UPCoM", "Giai đoạn": "—", "IC": "—", "t": "—", "Trúng nhóm rủi ro nhất mỗi tuần": "—",
                      "Kết luận": "Chưa có dữ liệu lịch sử UPCoM"})
    bang(pd.DataFrame(dong2))
    st.caption("Nhóm rủi ro nhất: 5 mã với VN30, 20% số mã đủ điều kiện với phạm vi rộng hơn.")
    if co_tb:
        ct = tb["chi_tiet_b"]
        fig = go.Figure(go.Bar(x=ct["ngay_tin_hieu"], y=ct["ic_ewma"], marker_color=S1,
                               hovertemplate="Tuần bắt đầu %{x}: IC = %{y:.2f}<extra></extra>"))
        fig.add_hline(y=0, line_color="#3a4255")
        fig.update_layout(title=f"Độ chính xác từng tuần trên toàn thị trường ({tb['so_ma']} mã): IC của cảnh báo rủi ro")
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
    st.markdown("**Cách kiểm tra.** Mỗi tuần, đặt trọng số từng nhân tố bằng IC trung bình của nhân tố đó trong 26 tuần đã kết "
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
        "Hiệu quả của các nhân tố thay đổi liên tục nên 'chạy theo' nhân tố vừa hiệu quả không giúp cải thiện kết quả. "
        "Vì vậy web không dùng cách này; bộ trọng số do người dùng chọn ở trang Tài khoản & cài đặt." if kl3 == "Không đạt"
        else "Trọng số thích ứng cho kết quả tốt hơn trọng số cố định trong giai đoạn kiểm tra."))
    st.caption("Phép kiểm tra này chỉ làm trên 30 mã VN30 theo kế hoạch ban đầu.")

    # ---------- 4. Điểm xếp hạng ----------
    st.markdown("### 4. Điểm xếp hạng 5 nhân tố có chọn được cổ phiếu tăng tốt hơn tuần sau không?")
    st.markdown("**Cách kiểm tra.** Tại đóng cửa phiên t, tính điểm 5 nhân tố (động lượng, thanh khoản, dòng tiền khối ngoại, "
                "cung cầu đặt lệnh, rủi ro; trọng số Cân bằng) cho các mã có thanh khoản bình quân ≥ 10 tỷ/phiên; mua ở giá đóng "
                "cửa phiên t+1, giữ 5 phiên; tính phí 0,15% mỗi chiều và thuế bán 0,1%. Đo IC giữa điểm và lợi suất 5 phiên tới. "
                "Đạt khi IC > 0 và t ≥ 2.")
    dong4 = []
    if co_tb:
        dong4.append({"Phạm vi": f"Toàn thị trường (tổng hợp) · {tb['so_ma']} mã, bình quân {tb['so_ma_tb_moi_ky']:.0f} mã đủ điều kiện",
                      "IC toàn kỳ": _so_ic(tb["a"]), "t": _so_t(tb["a"]), "IC 1/3 cuối": f"{_so_ic(tb['a_cuoi'])} (t = {_so_t(tb['a_cuoi'])})",
                      "Nhóm 20% điểm cao − thấp": f"{tb['chenh_nhom_tb'] * 100:+.2f}%/tuần (t = {tb['chenh_nhom_t']:+.2f})",
                      "Kết luận": "Tham khảo (tổng hợp)"})
    dong4.append({"Phạm vi": "VN30 · 30 mã", "IC toàn kỳ": _so_ic(ic_v1_toan), "t": _so_t(ic_v1_toan),
                  "IC 1/3 cuối": f"{_so_ic(ic_v1_ngoai)} (t = {_so_t(ic_v1_ngoai)})",
                  "Nhóm 20% điểm cao − thấp": "— (rổ 30 mã: so Top 5 với Bottom 5 ở biểu đồ)",
                  "Kết luận": kl4_vn30 + " (xét 1/3 cuối)"})
    if co_h4:
        dong4.append({"Phạm vi": f"HOSE + HNX ngoài VN30 · {h4['so_ma']} mã, bình quân {h4['so_ma_tb_moi_ky']:.0f} mã đủ điều kiện",
                      "IC toàn kỳ": _so_ic(h4["a"]), "t": _so_t(h4["a"]), "IC 1/3 cuối": f"{_so_ic(h4['a_cuoi'])} (t = {_so_t(h4['a_cuoi'])})",
                      "Nhóm 20% điểm cao − thấp": f"{h4['chenh_nhom_tb'] * 100:+.2f}%/tuần (t = {h4['chenh_nhom_t']:+.2f})",
                      "Kết luận": kl4_ngoai + " (xét toàn kỳ)"})
    if co_h5:
        dong4.append({"Phạm vi": f"UPCoM · {h5['so_ma']} mã, bình quân {h5['so_ma_tb_moi_ky']:.0f} mã đủ điều kiện",
                      "IC toàn kỳ": _so_ic(h5["a"]), "t": _so_t(h5["a"]),
                      "IC 1/3 cuối": f"{_so_ic(h5['a_cuoi'])} (t = {_so_t(h5['a_cuoi'])})",
                      "Nhóm 20% điểm cao − thấp": (f"{h5['chenh_nhom_tb'] * 100:+.2f}%/tuần (t = {h5['chenh_nhom_t']:+.2f})"
                                                   if pd.notna(h5["chenh_nhom_tb"]) else "—"),
                      "Kết luận": kl4_upcom + ("" if h5.get("a_du") else f" ({h5.get('so_ky_a', 0)} kỳ, cần ≥ 10)")})
    else:
        dong4.append({"Phạm vi": "UPCoM", "IC toàn kỳ": "—", "t": "—", "IC 1/3 cuối": "—", "Nhóm 20% điểm cao − thấp": "—",
                      "Kết luận": "Chưa có dữ liệu lịch sử UPCoM"})
    bang(pd.DataFrame(dong4))
    if co_tb and co_h4:
        st.caption("Dòng 'Toàn thị trường' xếp hạng VN30 và các mã vừa, nhỏ chung một bảng, nên IC của nó gồm cả phần chênh lệch "
                   "giữa hai nhóm (ví dụ mã lớn và mã nhỏ có lợi suất khác nhau trong giai đoạn này), chứ không chỉ khả năng chọn "
                   "mã tốt trong cùng nhóm. Dòng này được tính sau khi đã có kết quả hai nhóm nên chỉ để tham khảo; kết luận dựa "
                   "trên hai dòng VN30 và Ngoài VN30, và trên kết quả ở 1/3 thời gian gần nhất.")

    lua_chon = (["Toàn thị trường · nhóm 20% điểm cao nhất"] if co_tb else []) + ["VN30 · 5 mã điểm cao nhất"] + \
               (["HOSE + HNX ngoài VN30 · nhóm 20% điểm cao nhất"] if co_h4 else []) + \
               (["UPCoM · nhóm 20% điểm cao nhất"] if co_h5 and h5.get("a_du") else [])
    chon = st.radio("Mô phỏng đầu tư theo điểm số", lua_chon, horizontal=True, key="kc_bt")
    if chon.startswith("VN30"):
        kq, nhom_20 = v1["chi_tiet"], False
        duong = [("top_sau_phi", "5 mã điểm cao nhất (sau phí)", S1), ("ca_ro", "Bình quân 30 mã", S2),
                 ("chi_so_vn30", "Chỉ số VN30", S3)]
    else:
        kq, nhom_20 = (tb if chon.startswith("Toàn") else h5 if chon.startswith("UPCoM") else h4)["chi_tiet_a"], True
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
    icn_tb = tb.get("ic_nhan_to") if co_tb else None
    dong_nt = []
    for k in NHAN_TO:
        r = {"Nhân tố": TEN_NHAN_TO[k]}
        if icn_tb is not None:
            tk = bt.thong_ke_ic(icn_tb[k])
            r["Toàn thị trường · IC"], r["Toàn thị trường · t"] = round(tk["ic_tb"], 3), round(tk["t_stat"], 2)
        tk = bt.thong_ke_ic(icn_vn30[k])
        r["VN30 · IC"], r["VN30 · t"] = round(tk["ic_tb"], 3), round(tk["t_stat"], 2)
        dong_nt.append(r)
    st.markdown("**Từng nhân tố riêng lẻ**")
    bang(pd.DataFrame(dong_nt))
    st.caption("Xét 5 nhân tố cùng lúc thì khả năng có ít nhất một |t| > 2 chỉ do may rủi khoảng 23%, nên nhân tố có |t| quanh 2 "
               "chỉ là gợi ý, không phải kết luận.")
    tom = []
    if co_h4:
        a_, ac_ = h4["a"], h4["a_cuoi"]
        if kl4_ngoai.startswith("Đạt"):
            tom.append(f"Trên các mã ngoài VN30, điểm số có khả năng dự báo {'rõ' if kl4_ngoai.endswith('mạnh') else 'yếu'} "
                       f"(IC {a_['ic_tb']:+.3f}, t = {a_['t_stat']:+.2f}"
                       f"{', chưa đạt ngưỡng nghiêm ngặt' if a_['t_stat'] < NGUONG_BONFERRONI else ''})"
                       + (f" và yếu đi ở 1/3 thời gian cuối (t = {ac_['t_stat']:+.2f})" if ac_["t_stat"] < 2 else ""))
        else:
            tom.append(f"Trên các mã ngoài VN30, điểm số không dự báo được lợi suất tuần sau (IC {a_['ic_tb']:+.3f}, "
                       f"t = {a_['t_stat']:+.2f})")
    tom.append(("trên VN30" if tom else "Trên VN30") + (" cũng" if tom and not kl4_ngoai.startswith("Đạt") else "")
               + f" {'không' if not kl4_vn30.startswith('Đạt') else 'có'} có khả năng dự báo ở giai đoạn kiểm tra độc lập "
               f"(IC {ic_v1_ngoai['ic_tb']:+.3f}, t = {ic_v1_ngoai['t_stat']:+.2f})")
    if co_h5:
        tom.append("trên UPCoM: " + (kl4_upcom.lower() if h5.get("a_du") else
                                     f"chưa đủ dữ liệu ({h5.get('so_ky_a', 0)} kỳ có ≥ 10 mã đủ thanh khoản, cần ≥ 10 kỳ)"))
    st.markdown("**Ý nghĩa cho nhà đầu tư.** " + "; ".join(tom) + ". Vì vậy điểm xếp hạng nên dùng để **sàng lọc** "
                "cổ phiếu theo các đặc điểm mong muốn (thanh khoản tốt, dòng tiền vào, rủi ro thấp), không nên dùng như một "
                "dự báo tăng giá. Một giải thích có thể (chưa được kiểm chứng): nhóm vốn hóa lớn được theo dõi nhiều nên thông tin "
                "phản ánh vào giá nhanh hơn.")
    st.caption("Bản kế hoạch kiểm tra gốc và các điều chỉnh: xem trang Phương pháp.")


# ======================= Trang: Dữ liệu =======================
def trang_chat_luong(du):
    st.markdown("## Chất lượng dữ liệu")
    st.caption("Nguyên tắc: không tự điền, không xóa dữ liệu bất thường để bảng trông đầy đủ. Dữ liệu thiếu để trống, "
               "bất thường được gắn cờ và công khai tại đây.")
    d = bo_loc_pham_vi(du["danh_muc"], "dl")
    cl = bao_cao_chat_luong(du["stock"][du["stock"]["symbol"].isin(d["symbol"])], du["lich"])
    so_san = du["danh_muc"]["board"].value_counts()
    html_md(ui.hang_kpi([ui.kpi("Số mã (toàn bộ)", f"{len(du['danh_muc'])}",
                                " · ".join(f"{k} {v}" for k, v in so_san.items())),
                         ui.kpi("Số mã có dữ liệu ngày", f"{du['stock']['symbol'].nunique()}"),
                         ui.kpi("Số phiên (lịch sàn)", f"{len(du['lich'])}"), ui.kpi("Phiên mới nhất", du["lich"][-1]),
                         ui.kpi("Phiên thiếu trong bộ lọc", f"{int(cl['Phiên thiếu (so với lịch sàn)'].sum()) if not cl.empty else 0}")]))
    bang(cl)
    st.markdown("""
**Bất thường đã phát hiện và cách xử lý**
- Giá lịch sử là giá đã điều chỉnh (có số lẻ) còn khối lượng/giá trị là số thực tế: lợi suất tính từ giá đóng cửa, thanh khoản tính bằng giá trị (VND).
- Room ngoại: tổng room bằng 0 hoặc room còn lại âm (khối ngoại sở hữu vượt giới hạn, ví dụ GVR từ 27/08/2026) → coi là hết room, có cảnh báo.
- Mã thiếu phiên liên tiếp (ví dụ MCH 18–24/12/2025 khi chuyển sàn): lợi suất phiên ngay sau khoảng trống để trống.
- Mã niêm yết sau đầu kỳ: không chấm điểm nhân tố khi chưa đủ số phiên tối thiểu.
- Tổng hợp sàn: giá trị mua/bán của khối ngoại luôn bằng 0 dù khối lượng > 0 → chỉ dùng giá trị ròng.
- Room ngoại vẫn được gửi trong giờ nghỉ trưa: trạng thái "ngừng cập nhật" dựa trên sổ lệnh và lệnh khớp, không dựa trên room.
- Thiên lệch sống sót: danh sách SSI chỉ gồm mã đang niêm yết. Không gồm UPCoM (thanh khoản thấp, biên độ ±15%).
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
        st.markdown("#### Dữ liệu trong phiên đã ghi (WebSocket)")
        bang(dem.merge(dem_q, on="ngay", how="outer").sort_values("ngay", ascending=False))
        st.markdown("#### Nhật ký kết nối WebSocket")
        bang(sk)


# ======================= Trang: Phương pháp =======================
def trang_phuong_phap():
    st.markdown("## Phương pháp và giới hạn")
    st.markdown("""
**Phạm vi:** toàn bộ cổ phiếu phổ thông HOSE, HNX và UPCoM (không gồm ETF, chứng quyền, trái phiếu, phái sinh). Phép kiểm định H4 đã lập kế hoạch trước giữ nguyên phạm vi HOSE + HNX; UPCoM chỉ có trong dòng 'Toàn thị trường (tổng hợp)' ở trang Kiểm chứng. Mọi trang dùng chung bộ lọc: sàn, ngành ICB, nhóm cổ phiếu (VN30, VN100, Midcap, Smallcap, HNX30, ngoài VN30 – thành phần lấy từ SSI), thanh khoản bình quân 20 phiên và danh sách mã theo dõi.

**Nguồn dữ liệu:** SSI FastConnect API v3.
- REST: `securitiesSummary` (giá, thanh khoản, đặt mua/bán, khối ngoại từng mã), `securitiesSummary?index=VN30` (chỉ số VN30), `securitiesByBoard` (danh sách mã, ngành), `indexSummary` (VNINDEX, HNX-Index, UPCoM-Index, độ rộng, khối ngoại ròng), `ohlc` (nến 1 phút của mọi mã và các chỉ số; nến ngày dài hạn trên trang Cổ phiếu), `masterdata` (giá tham chiếu, trần, sàn).
- WebSocket toàn sàn (`subscribe_board` HOSE + HNX + UPCoM): nến 1 phút, sổ lệnh cuối mỗi phút, trạng thái mới nhất cho mọi mã; riêng VN30 lưu thêm sổ lệnh từng giây và từng lệnh khớp (phục vụ kiểm định H1).
- Gọi API tối đa khoảng 2,5 yêu cầu/giây; tự chờ khi bị giới hạn tần suất (429); dừng hẳn khi bị chặn (403).

**Phần nào thời gian thực, phần nào cập nhật cuối phiên**
- Thời gian thực (tự làm mới 3–10 giây): bảng giá, độ rộng và bình quân toàn thị trường, giá và khối lượng theo phút, sổ lệnh, OBI, nhịp thanh khoản.
- Sau mỗi phiên: 5 nhân tố, điểm, hạng ngành, dự báo rủi ro, nhận định trạng thái, backtest và kiểm định. Các mô hình này định nghĩa trên giá đóng cửa; tính giữa phiên sẽ cho kết quả sai định nghĩa.

**Múi giờ:** mọi thời điểm lưu và hiển thị theo giờ Việt Nam (UTC+7).

**Nhân tố và điểm:** chuẩn hóa z theo mặt cắt từng phiên trên toàn bộ mã đủ điều kiện, cắt ở ±3 (để một giá trị cực đoan không chi phối xếp hạng); điểm là trung bình có trọng số; chỉ dùng dữ liệu đến phiên t (kiểm thử tự động "không nhìn trước tương lai"). Hạng ngành là hạng giữa các mã cùng ngành ICB.

**Cơ sở các ngưỡng:** ADTV20 tối thiểu 10 tỷ đồng/phiên tại chính phiên đó (ngưỡng nghiệp vụ: lệnh 1 tỷ đồng chỉ chiếm tối đa 10% giá trị giao dịch bình quân, hạn chế tác động giá; người dùng chỉnh được); cửa sổ phải có ≥ 75% số phiên mới tính nhân tố; mức cảnh báo rủi ro theo tam phân vị; nhận định thị trường và cảnh báo OBI dùng phân vị của chính lịch sử dữ liệu (độ rộng: 60%/40%; |OBI|: 80%). Biên độ giá HOSE ±7%, HNX ±10%, UPCoM ±15%.

**Dự báo rủi ro:** EWMA λ = 0,94 (RiskMetrics) trên lợi suất ngày, quy ra năm; mức cảnh báo là tương đối so với toàn thị trường.

**Không nên dùng sản phẩm để:** ra quyết định mua/bán (điểm tổng hợp không dự báo được lợi suất); dự báo rủi ro tuyệt đối trong khủng hoảng (dữ liệu khoảng 18 tháng); giao dịch tần suất cao.

**Giới hạn khác:** thiên lệch sống sót (chỉ mã đang niêm yết); lãi suất phi rủi ro giả định bằng 0 khi tính Sharpe; nhịp thanh khoản giả định phân bổ đều trong phiên; bình quân trong phiên là bình quân giản đơn, không phải chỉ số chính thức; đăng nhập ở mức nguyên mẫu.

**Bảo mật:** key SSI đọc từ `.env` (không đưa lên GitHub) hoặc nhập trên web (chỉ giữ trong bộ nhớ); chỉ cần quyền dữ liệu; không dùng Private Key; không có chức năng đặt lệnh. Mật khẩu người dùng băm PBKDF2 kèm salt.

*Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.*
""")
    st.markdown("### Kế hoạch kiểm tra đã công bố trước khi chạy")
    st.markdown("Để kết quả ở trang Kiểm chứng không bị chọn lọc cho đẹp, cách kiểm tra từng câu hỏi được viết thành văn bản và "
                "lưu lên GitHub trước khi xem kết quả (thời điểm lưu kiểm tra được qua lịch sử commit). Dưới đây là nguyên văn.")
    for ten_file, nhan in [("ke_hoach_kiem_dinh.md", "Kế hoạch câu hỏi 1–3 (H1–H3), lập 17/11/2026"),
                           ("ke_hoach_kiem_dinh_H4.md", "Kế hoạch kiểm tra trên các mã ngoài VN30 (H4), lập trước khi tải dữ liệu các mã này"),
                           ("ke_hoach_kiem_dinh_H5_UPCOM.md", "Kế hoạch kiểm tra trên các mã UPCoM (H5), lập trước khi tải dữ liệu UPCoM"),
                           ("dieu_chinh_H1.md", "Điều chỉnh: chốt sớm giai đoạn thu thập sổ lệnh (H1)")]:
        with st.expander(nhan):
            p = config.GOC / "docs" / ten_file
            st.markdown(p.read_text(encoding="utf-8") if p.exists() else "Không tìm thấy tệp.")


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
                '<div class="ghi-chu" style="font-size:14px;margin:6px 0 4px">Bộ lọc cổ phiếu thông minh · HOSE · HNX · UPCoM'
                ' · dữ liệu SSI FastConnect</div>'
                '<div class="ghi-chu" style="font-size:12.5px;margin-bottom:22px">Công cụ phân tích học thuật, không phải '
                'khuyến nghị đầu tư.</div></div>')
        conn_u = auth.ket_noi_users()
        t_khach, t_dn, t_dk = st.tabs(["Chế độ Khách", "Đăng nhập", "Đăng ký"])
        with t_khach:
            st.markdown("Xem **đầy đủ mọi chức năng**: bảng giá, chỉ số, bộ lọc, rủi ro, kiểm chứng. Cài đặt cá nhân của "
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
    cd["bo_trong_so"] = st.selectbox("Bộ trọng số nhân tố", lua_chon, index=lua_chon.index(cd["bo_trong_so"]))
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
    ten_trang = ["Tổng quan", "Bảng giá", "Cổ phiếu", "Bộ lọc", "Rủi ro", "Kiểm chứng", "Dữ liệu", "Phương pháp",
                 "Tài khoản & cài đặt"]
    if "_chuyen_trang" in ss:                 # liên kết từ trang khác (chọn mã -> trang Cổ phiếu)
        ss["trang_hien_tai"] = ss.pop("_chuyen_trang")
    tu_url = st.query_params.get("trang")
    # Thanh trạng thái + thanh điều hướng: vẽ TRƯỚC khi tính toán (hiện ngay) và cố định ở đầu màn hình khi cuộn (CSS).
    try:
        khung = st.container(key="thanh_dieu_huong")
    except TypeError:                       # Streamlit cũ chưa hỗ trợ key cho container
        khung = st.container()
    with khung:
        thanh_trang_thai(du, dv)
        trang = st.radio("Điều hướng", ten_trang, index=ten_trang.index(tu_url) if tu_url in ten_trang else 0,
                         horizontal=True, label_visibility="collapsed", key="trang_hien_tai")
    cd = ss["cai_dat"]
    tt = tinh(mtime, tuple(trong_so_hien_tai().items()), cd["nguong_adtv_ty"] * 1e9, TOAN_BO)
    tt_mac_dinh = tinh(mtime, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, TOAN_BO)
    trang_ds = {
        "Tổng quan": lambda: trang_tong_quan(du, tt, tt_mac_dinh),
        "Bảng giá": lambda: trang_bang_gia(du, tt),
        "Cổ phiếu": lambda: trang_chi_tiet(du, tt, tt_mac_dinh),
        "Bộ lọc": lambda: trang_bo_loc(du, tt),
        "Rủi ro": lambda: trang_rui_ro(du, tt_mac_dinh, bang_chung(mtime), bang_chung_h4(mtime), bang_chung_toan_bo(mtime), bang_chung_upcom(mtime)),
        "Kiểm chứng": lambda: trang_kiem_chung(du, bang_chung(mtime), bang_chung_h4(mtime), bang_chung_toan_bo(mtime), bang_chung_upcom(mtime)),
        "Dữ liệu": lambda: trang_chat_luong(du),
        "Phương pháp": trang_phuong_phap,
        "Tài khoản & cài đặt": lambda: trang_tai_khoan(du),
    }
    st.query_params["trang"] = trang
    with cho_ket_qua(mtime, trang):
        trang_ds[trang]()
    html_md('<div class="ghi-chu" style="margin-top:24px;border-top:1px solid #232937;padding-top:8px">'
            'Smart Screener HOSE · HNX · UPCoM · Đồ án Gói phần mềm ứng dụng cho tài chính 1 · Dữ liệu: SSI FastConnect API · '
            'Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.</div>')


main()
