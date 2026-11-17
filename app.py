"""Smart Screener HOSE + HNX - giao diện web (Streamlit).

Chạy:  streamlit run app.py      (hoặc bấm đúp CHAY_WEB.bat)
- Phạm vi sản phẩm: toàn bộ cổ phiếu phổ thông HOSE + HNX; mọi trang dùng chung bộ lọc sàn / ngành / VN30 /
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
from src.app import auth
from src.app import ui
from src.app.services import DichVuNen, gio_vn, trong_gio_giao_dich
from src.data import storage
from src.data.intraday import DB_INTRADAY, dung_bang_phut_tu_du_lieu_cu, ket_noi_intraday
from src.finance import realtime as rt
from src.finance.factors import NHAN_TO, TEN_NHAN_TO
from src.finance.scoring import bang_xep_hang, giai_thich, them_hang_nganh

st.set_page_config(page_title="Smart Screener HOSE + HNX", page_icon="📊", layout="wide",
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


@st.cache_data(show_spinner="Đang đọc dữ liệu…")
def tai_du_lieu(_mtime, pham_vi=TOAN_BO):
    conn = storage.ket_noi()
    du = doc_du_lieu(conn, pham_vi)
    du["log"] = storage.doc_bang(conn, "collection_log").tail(60)
    try:
        du["master"] = storage.doc_bang(conn, "master_daily")
    except Exception:                     # CSDL cũ chưa có bảng -> dùng trần/sàn tự tính
        du["master"] = pd.DataFrame(columns=["symbol", "trading_date", "ref_price", "ceiling", "floor"])
    conn.close()
    return du


@st.cache_data(show_spinner="Đang tính nhân tố và điểm…")
def tinh(_mtime, trong_so_items, nguong_adtv, pham_vi=TOAN_BO):
    return tinh_toan(tai_du_lieu(_mtime, pham_vi), dict(trong_so_items), nguong_adtv)


MAC_DINH = tuple(config.BO_TRONG_SO["Cân bằng"].items())


@st.cache_data(show_spinner="Đang chạy kiểm chứng trên dữ liệu mới nhất…")
def bang_chung(_mtime):
    """V1, H2, H3 - phạm vi VN30 như đã đăng ký trước."""
    du = tai_du_lieu(_mtime, "VN30")
    tt = tinh(_mtime, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, "VN30")
    lich, close = du["lich"], tt["bang"]["close"]
    ic_ky = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], close, lich)
    diem_h3, _ = kd.diem_thich_ung(tt["kq"]["z"], ic_ky, lich)
    return {"v1": ev.bang_chung_v1(close, tt["kq"]["diem"], tt["chi_so"], lich),
            "h2": ev.bang_chung_h2(tt["nt"], lich),
            "h3": bt.chay_backtest(close, diem_h3, tt["chi_so"], lich), "ic_nhan_to": ic_ky}


@st.cache_data(show_spinner="Đang chạy kiểm định H4 trên các mã ngoài VN30…")
def bang_chung_h4(_mtime):
    du = tai_du_lieu(_mtime, "NGOAI_VN30")
    so_ma = du["stock"]["symbol"].nunique()
    if so_ma < 50:
        return {"du_du_lieu": False, "so_ma": so_ma}
    tt = tinh(_mtime, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, "NGOAI_VN30")
    return ev.bang_chung_h4(tt["nt"], tt["kq"]["diem"], tt["bang"]["close"], du["lich"], so_ma)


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
    """Giá tham chiếu: masterdata của SSI nếu có, ngược lại giá đóng cửa phiên trước (ghi chú '≈')."""
    s = du["stock"]
    ref = s[s["trading_date"] < ngay].sort_values("trading_date").groupby("symbol")["close"].last()
    m = du["master"]
    nguon = "tính từ giá đóng cửa phiên trước, trần/sàn theo biên độ và bước giá của sàn (≈)"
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
    ss.setdefault("cai_dat", {"bo_trong_so": "Cân bằng", "tuy_chinh": dict(config.BO_TRONG_SO["Cân bằng"]),
                              "theo_doi": [], "nguong_adtv_ty": config.NGUONG_ADTV_TOI_THIEU / 1e9})
    ss.setdefault("loc", {"san": "Tất cả", "nganh": [], "vn30": False, "theo_doi": False})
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
    """Bộ lọc dùng chung cho mọi trang: sàn, ngành, VN30, danh mục theo dõi. Giá trị được giữ khi chuyển trang."""
    loc = st.session_state["loc"]
    c = st.columns([1.2, 3.4, 1, 1.3])
    ds_san = ["Tất cả", *config.SAN_PHAN_TICH]
    loc["san"] = c[0].selectbox("Sàn", ds_san, index=ds_san.index(loc["san"]) if loc["san"] in ds_san else 0,
                                key=f"{khoa}_san")
    ds_nganh = sorted(dm["icb_name"].dropna().unique())
    loc["nganh"] = c[1].multiselect("Ngành (ICB)", ds_nganh, default=[n for n in loc["nganh"] if n in ds_nganh],
                                    placeholder="Tất cả các ngành", key=f"{khoa}_nganh")
    loc["vn30"] = c[2].checkbox("Chỉ VN30", value=loc["vn30"], key=f"{khoa}_vn30")
    loc["theo_doi"] = c[3].checkbox("Chỉ danh mục theo dõi", value=loc["theo_doi"], key=f"{khoa}_td")
    d = dm
    if loc["san"] != "Tất cả":
        d = d[d["board"] == loc["san"]]
    if loc["nganh"]:
        d = d[d["icb_name"].isin(loc["nganh"])]
    if loc["vn30"]:
        d = d[d["la_vn30"]]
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
    html_md(f'<div class="thanh-tren"><div><b>SMART SCREENER</b> &nbsp;·&nbsp; HOSE + HNX · {so_ma} cổ phiếu '
            f'&nbsp;·&nbsp; nguồn SSI FastConnect</div><div><span class="cham" style="background:{mau}"></span>'
            f'<b>{chu}</b> &nbsp;·&nbsp; {chi_tiet} &nbsp;·&nbsp; {gio} (giờ VN)</div></div>')


# ======================= Trang: Tổng quan =======================
def kpi_san(m, ten_chi_so):
    if m.empty:
        return [ui.kpi(ten_chi_so, "—", "chưa có dữ liệu")]
    c = m.iloc[-1]
    return [
        ui.kpi(f"{ten_chi_so} · {c['trading_date']}", f"{c['index_value']:,.2f}", f"{c['index_change_pct']:+.2f}%",
               ui.lop_dau(c["index_change_pct"])),
        ui.kpi(f"Tăng / Giảm / Đứng ({ten_chi_so.split('-')[0]})",
               f"<span class='tang'>{c['advances']:.0f}</span> / <span class='giam'>{c['declines']:.0f}</span> / "
               f"<span class='tc'>{c['unchanged']:.0f}</span>", f"trần {c['ceiling_count']:.0f} · sàn {c['floor_count']:.0f}"),
    ]


def trang_tong_quan(du, tt, tt_mac_dinh):
    st.markdown("## Tổng quan thị trường")
    st.caption("Dành cho nhà đầu tư cá nhân sàng lọc và theo dõi toàn bộ cổ phiếu HOSE + HNX. "
               "Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.")
    m, mh, idx = du["market"], du["market_hnx"], du["index"]
    if len(m) < 50:
        st.warning("Chưa đủ dữ liệu tổng hợp thị trường (cần tối thiểu 50 phiên).")
        return
    c = m.iloc[-1]
    tb20 = m["match_value"].tail(21).iloc[:-1].mean()
    vn30_doi = idx["close"].iloc[-1] / idx["close"].iloc[-2] - 1 if len(idx) >= 2 else np.nan
    ngoai_hnx = mh.iloc[-1]["foreign_net_value"] if not mh.empty else 0
    html_md(ui.hang_kpi(kpi_san(m, "VNINDEX") + kpi_san(mh, "HNX-INDEX") + [
        ui.kpi("VN30", f"{idx['close'].iloc[-1]:,.2f}" if len(idx) else "—", pct(vn30_doi), ui.lop_dau(vn30_doi)),
        ui.kpi("Khối ngoại ròng HOSE + HNX", f"{(c['foreign_net_value'] + (ngoai_hnx or 0)) / 1e9:+,.0f} tỷ",
               f"HOSE {c['foreign_net_value'] / 1e9:+,.0f} · HNX {(ngoai_hnx or 0) / 1e9:+,.0f}",
               ui.lop_dau(c["foreign_net_value"] + (ngoai_hnx or 0))),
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
                f'phiếu trên đường TB 20 phiên và rủi ro tính trên toàn bộ HOSE + HNX. Mỗi tín hiệu +1 / −1 / 0; tổng ≥ +2 '
                f'là Tích cực, ≤ −2 là Tiêu cực; độ rộng tính điểm khi cao hơn 60% hoặc thấp hơn 40% số phiên lịch sử. '
                f'Đây là mô tả trạng thái, không phải dự báo.</div></div>')
        rr_bang = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
        bx = bang_xep_hang(tt["nt"], tt["kq"], du["lich"][-1])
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
    d = bo_loc_pham_vi(du["danh_muc"], "bg")
    c = st.columns([1.4, 1, 3])
    sap_xep = c[0].selectbox("Sắp xếp", ["Giá trị khớp (cao → thấp)", "% thay đổi (cao → thấp)",
                                         "% thay đổi (thấp → cao)", "OBI (cao → thấp)", "Mã (A → Z)"], key="bg_sx")
    so_dong = c[1].selectbox("Số dòng", [30, 50, 100, 200, "Tất cả"], index=1, key="bg_sd")
    khu_bang_gia(du, tt, list(d["symbol"]), dict(zip(du["danh_muc"]["symbol"], du["danh_muc"]["board"])), sap_xep, so_dong)
    a, b = st.columns([2, 5])
    ma = a.selectbox("Xem chi tiết mã", list(d["symbol"]) or ["—"], key="bg_ma")
    if b.button("Mở trang Cổ phiếu", key="bg_mo") and ma != "—":
        chuyen_den_co_phieu(ma)
    st.caption("Đơn vị giá: nghìn đồng. Màu theo quy ước bảng giá: xanh lá tăng, đỏ giảm, vàng tham chiếu, tím trần, "
               "xanh lam sàn. OBI = (KL đặt mua 3 bước − KL đặt bán 3 bước) / tổng, từ −1 (áp lực bán) đến +1 (áp lực mua). "
               "Nhịp TK = giá trị đã khớp ÷ (ADTV20 × tỷ lệ thời gian giao dịch đã qua); > 1 là sôi động hơn bình thường.")


@st.fragment(run_every=3)
def khu_bang_gia(du, tt, cac_ma, san_cua_ma, sap_xep, so_dong):
    if not cac_ma:
        st.info("Không có mã nào khớp bộ lọc.")
        return
    tp = trong_phien_moi_nhat(thoi_gian_file(DB_INTRADAY))
    if tp is None:
        st.info("Chưa có dữ liệu trong phiên. Khi kết nối SSI, bảng giá tự cập nhật từ 08:55 các ngày giao dịch.")
        return
    ngay = tp["ngay"]
    ref, tran_san, nguon = tham_chieu_va_tran_san(du, ngay)
    thoi_diem = gio_vn() if la_hom_nay(ngay) else pd.Timestamp(ngay + " 15:00").to_pydatetime()
    df = rt.bang_gia(tp["quotes"], tp["nen_cuoi"], tp["rooms"], ref, tran_san, adtv_truoc(tt, ngay), thoi_diem,
                     cac_ma, san_cua_ma)
    khoa_sx = {"Giá trị khớp (cao → thấp)": ("gt_khop_ty", False), "% thay đổi (cao → thấp)": ("chg_pct", False),
               "% thay đổi (thấp → cao)": ("chg_pct", True), "OBI (cao → thấp)": ("obi", False), "Mã (A → Z)": ("symbol", True)}
    cot, tang = khoa_sx[sap_xep]
    if cot in df:
        df = df.sort_values(cot, ascending=tang, na_position="last")
    tong = len(df)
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
    html_md(f'<div class="ghi-chu" style="margin-bottom:4px">{trang_thai} · hiển thị {len(df)}/{tong} mã · '
            f'tham chiếu: {nguon} · làm mới mỗi 3 giây</div>')
    html_md(ui.bang_gia_html(df))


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
                f'{" · VN30" if dm.loc[ma, "la_vn30"] else ""}</span></div>')
    s = du["stock"][du["stock"]["symbol"] == ma].sort_values("trading_date")
    if s.empty:
        st.warning("Chưa có dữ liệu ngày của mã này (có thể chưa tải lịch sử).")
        return
    ngay = du["lich"][-1]
    bx = them_hang_nganh(bang_xep_hang(tt["nt"], tt["kq"], ngay), du["danh_muc"].set_index("symbol")["icb_name"])
    rr = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
    cuoi, truoc = s.iloc[-1], s.iloc[-2] if len(s) > 1 else s.iloc[-1]
    doi = cuoi["close"] / truoc["close"] - 1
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
            "kiện thanh khoản trên HOSE + HNX. Kiểm định cho thấy điểm tổng hợp không dự báo được lợi suất tuần sau (xem kết "
            "quả cập nhật ở trang Kiểm chứng). Dùng để sàng lọc và hiểu cổ phiếu, không dùng như tín hiệu mua/bán.")
    d = bo_loc_pham_vi(du["danh_muc"], "bl")
    lich_co_diem = [x for x in du["lich"] if tt["kq"]["diem"].loc[x].notna().any()]
    ngay = st.select_slider("Phiên", options=lich_co_diem, value=lich_co_diem[-1])
    dm = du["danh_muc"].set_index("symbol")
    bx = them_hang_nganh(bang_xep_hang(tt["nt"], tt["kq"], ngay), dm["icb_name"])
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
def trang_rui_ro(du, tt, bc, h4):
    st.markdown("## Cảnh báo rủi ro tuần tới")
    st.caption("Dự báo mức biến động giá tuần tới bằng EWMA (λ = 0,94, chuẩn RiskMetrics), cập nhật sau mỗi phiên. "
               "Khác với lợi suất, mức biến động dự báo được vì hai lý do: rủi ro tương đối giữa các mã khá bền vững, "
               "và biến động tập trung theo cụm thời gian (giai đoạn dao động mạnh thường kéo dài).")
    h2 = bc["h2"]
    the = [ui.kpi("VN30 · IC ngoài mẫu", f"{h2['ic_ngoai_mau']:+.3f}", f"t = {h2['t_ngoai_mau']:.1f} · H2"),
           ui.kpi("VN30 · số tuần có IC dương", f"{h2['so_tuan_dung_chieu']} / {h2['so_tuan_ngoai_mau']}", "giai đoạn ngoài mẫu")]
    if h4.get("du_du_lieu"):
        the += [ui.kpi("Ngoài VN30 · IC 1/3 cuối", f"{h4['b_sau']['ic_tb']:+.3f}", f"t = {h4['b_sau']['t_stat']:.1f} · H4b"),
                ui.kpi("Ngoài VN30 · trúng nhóm 20% rủi ro nhất", f"{h4['trung_nhom']:.1f} / {h4['co_nhom']:.0f}",
                       f"ngẫu nhiên: {h4['ngau_nhien_nhom']:.1f}")]
    html_md('<div class="the"><div class="tieu-de">Độ tin cậy đã kiểm chứng (tính lại trên dữ liệu mới nhất)</div>'
            + ui.hang_kpi(the)
            + '<div class="ghi-chu">IC là tương quan hạng (theo mặt cắt) giữa rủi ro dự báo và rủi ro thực tế 5 phiên sau; '
              'IC dương nghĩa là mã được dự báo rủi ro hơn thì thực tế cũng rủi ro hơn. H2 (VN30) và H4b (các mã ngoài VN30, '
              'chưa từng dùng khi thiết kế) đều được đăng ký trước.</div></div>')
    ng = h2.get("nguon") or {}
    if ng:
        st.caption(f"Phân tích bổ sung (không thuộc giả thuyết đăng ký trước), VN30, {ng['so_ky']} tuần: chỉ dùng độ biến động "
                   f"dài hạn của từng mã đã cho IC {ng['ic_dai_han']:+.2f}; EWMA đạt {ng['ic_ewma']:+.2f}. Sau khi loại bỏ mức "
                   f"rủi ro riêng của từng mã, phần biến động theo thời gian vẫn dự báo được với IC {ng['ic_cum']:+.2f} "
                   f"(t = {ng['t_cum']:.1f}), tức là có hiện tượng tập trung theo cụm.")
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
    ct = h2["chi_tiet"]
    n_trong = len(h2["trong_mau"])
    fig = go.Figure(go.Bar(x=ct["ngay_tin_hieu"], y=ct["ic_ewma"], marker_color=S1,
                           hovertemplate="Tuần bắt đầu %{x}: IC = %{y:.2f}<extra></extra>"))
    if n_trong < len(ct):
        fig.add_vrect(x0=ct["ngay_tin_hieu"].iloc[n_trong], x1=ct["ngay_tin_hieu"].iloc[-1],
                      fillcolor="rgba(148,163,184,0.10)", line_width=0, annotation_text="Ngoài mẫu")
    fig.add_hline(y=0, line_color="#3a4255")
    fig.update_layout(title="Lịch sử độ chính xác trên VN30: IC của dự báo rủi ro từng tuần (cột dương: thứ tự rủi ro dự báo khớp thực tế)")
    ve(fig, 280)


# ======================= Trang: Kiểm chứng =======================
def trang_kiem_chung(du, tt, bc, h4):
    st.markdown("## Kiểm chứng")
    st.caption("Mọi kết quả được tính lại trên dữ liệu mới nhất mỗi khi mở web. Kết quả không đạt cũng được công bố. "
               "V1–H3 dùng 30 mã VN30 (phạm vi đã đăng ký trước); H4 áp nguyên mô hình lên các mã ngoài VN30.")
    v1, h2, h3 = bc["v1"], bc["h2"], bc["h3"]
    h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY) // 600)
    ic_v1 = v1["ngoai_mau"].attrs["ic"]
    ic_h3 = bt.thong_ke_ic(h3["ic"]) if not h3.empty else {"ic_tb": np.nan, "t_stat": np.nan}
    du_h1 = h1.get("so_moc", 0) >= 30
    an_h1 = gio_vn().strftime("%Y-%m-%d %H:%M") < NGAY_CHOT_H1 + " 15:00"   # che kết quả H1 đến khi phiên chốt kết thúc
    dat = lambda ic, t: "ĐẠT" if ic > 0 and t >= 2 else "KHÔNG ĐẠT"
    dong = [
        {"Kiểm định": "V1 · Điểm 5 nhân tố dự báo lợi suất tuần sau (VN30)", "Dữ liệu": "Ngày, ngoài mẫu",
         "Kết quả": f"IC {ic_v1['ic_tb']:+.3f}, t = {ic_v1['t_stat']:+.2f}", "Kết luận": dat(ic_v1["ic_tb"], ic_v1["t_stat"])},
        {"Kiểm định": "H1 · Mất cân bằng sổ lệnh dự báo giá 5 phút tới (VN30)", "Dữ liệu": "Trong phiên (WebSocket)",
         "Kết quả": (f"Đang thu thập: {h1.get('so_ngay', 0)} phiên, {h1.get('so_moc', 0)} mốc 5 phút" if an_h1 else
                     f"IC {h1['ic_tb']:+.3f}, t = {h1['t_stat']:+.2f} ({h1['so_ngay']} phiên)" if du_h1 else "Không đủ dữ liệu"),
         "Kết luận": (f"Công bố ngày {NGAY_CHOT_H1}" if an_h1 else
                      ("ĐẠT" if h1.get("dat") else "KHÔNG ĐẠT") if du_h1 else "Không đủ dữ liệu")},
        {"Kiểm định": "H2 · Rủi ro (biến động) dự báo được (VN30)", "Dữ liệu": "Ngày, ngoài mẫu",
         "Kết quả": f"IC {h2['ic_ngoai_mau']:+.3f}, t = {h2['t_ngoai_mau']:+.1f}", "Kết luận": dat(h2["ic_ngoai_mau"], h2["t_ngoai_mau"])},
        {"Kiểm định": "H3 · Trọng số thích ứng theo IC quá khứ (VN30)", "Dữ liệu": "Ngày, walk-forward",
         "Kết quả": f"IC {ic_h3['ic_tb']:+.3f}, t = {ic_h3['t_stat']:+.2f}", "Kết luận": dat(ic_h3["ic_tb"], ic_h3["t_stat"])},
    ]
    if h4.get("du_du_lieu"):
        dong += [
            {"Kiểm định": f"H4a · Điểm 5 nhân tố trên {h4['so_ma']} mã ngoài VN30", "Dữ liệu": "Ngày, ngoài mẫu theo mặt cắt",
             "Kết quả": f"IC {h4['a']['ic_tb']:+.3f}, t = {h4['a']['t_stat']:+.2f}", "Kết luận": "ĐẠT" if h4["a_dat"] else "KHÔNG ĐẠT"},
            {"Kiểm định": f"H4b · Dự báo rủi ro trên {h4['so_ma']} mã ngoài VN30", "Dữ liệu": "Ngày, ngoài mẫu theo mặt cắt",
             "Kết quả": f"IC {h4['b_dau']['ic_tb']:+.3f} / {h4['b_sau']['ic_tb']:+.3f} (2/3 đầu / 1/3 cuối)",
             "Kết luận": "ĐẠT" if h4["b_dat"] else "KHÔNG ĐẠT"},
        ]
    else:
        dong.append({"Kiểm định": "H4 · Ngoài mẫu theo mặt cắt (mã ngoài VN30)", "Dữ liệu": "Ngày",
                     "Kết quả": f"Chưa đủ dữ liệu ({h4.get('so_ma', 0)} mã)", "Kết luận": "Chưa chạy"})
    bang(pd.DataFrame(dong))
    st.caption("Tiêu chí đạt: IC > 0 và t ≥ 2 (H1 thêm ≥ 60% số phiên có IC > 0; H4b đạt ở cả hai giai đoạn). Kiểm định 5 giả "
               "thuyết nên ngưỡng hiệu chỉnh Bonferroni là |t| ≥ 2,6.")

    if h4.get("du_du_lieu"):
        st.markdown("#### H4 · Áp nguyên mô hình lên các mã ngoài VN30")
        html_md(ui.hang_kpi([
            ui.kpi("Số mã / bình quân đủ điều kiện mỗi kỳ", f"{h4['so_ma']} / {h4['so_ma_tb_moi_ky']:.0f}"),
            ui.kpi("H4a · IC toàn kỳ", f"{h4['a']['ic_tb']:+.3f}", f"t = {h4['a']['t_stat']:+.2f}"),
            ui.kpi("H4a · nhóm 20% cao − 20% thấp", f"{h4['chenh_nhom_tb'] * 100:+.2f}%/kỳ", f"t = {h4['chenh_nhom_t']:+.2f}"),
            ui.kpi("H4b · trùng nhóm 20% rủi ro nhất", f"{h4['trung_nhom']:.1f} / {h4['co_nhom']:.0f}",
                   f"ngẫu nhiên: {h4['ngau_nhien_nhom']:.1f}")]))
        st.caption("Mô hình được thiết kế trên VN30 và không đổi bất kỳ tham số nào khi áp cho các mã này, nên đây là phép thử "
                   "độc lập. Thiên lệch sống sót: chỉ gồm mã đang niêm yết.")

    st.markdown("#### H1 · Sổ lệnh trong phiên (VN30)")
    if an_h1:
        st.info(f"Đang thu thập: {h1.get('so_ngay', 0)} phiên, {h1.get('so_moc', 0)} mốc 5 phút hợp lệ. Theo kế hoạch đăng ký "
                f"trước (đã điều chỉnh ngày chốt, xem docs/dieu_chinh_H1.md), toàn bộ dữ liệu ghi được đến hết {NGAY_CHOT_H1} sẽ được phân tích MỘT lần sau 15:00 ngày đó. Kết quả được "
                "che cho đến khi chốt để tránh quyết định dừng/tiếp tục thu thập dựa trên kết quả (sai lệch do dừng tùy ý).")
    elif not du_h1:
        st.info(f"Đang thu thập: {h1.get('so_ngay', 0)} phiên, {h1.get('so_moc', 0)} mốc 5 phút hợp lệ (cần tối thiểu 30).")
    else:
        html_md(ui.hang_kpi([
            ui.kpi("Phiên / mốc 5 phút", f"{h1['so_ngay']} / {h1['so_moc']}"),
            ui.kpi("IC trung bình", f"{h1['ic_tb']:+.3f}", f"t = {h1['t_stat']:.2f}"),
            ui.kpi("Phiên có IC > 0", f"{h1['ty_le_ngay_ic_duong'] * 100:.0f}%"),
            ui.kpi("Chênh lệch nhóm OBI cao − thấp", f"{h1['chenh_cao_thap_bps']:+.1f} bps",
                   f"nửa chênh lệch giá mua-bán: {h1['nua_spread_bps']:.1f} bps")]))
        st.caption("Nếu chênh lệch nhỏ hơn nửa chênh lệch giá mua-bán thì tín hiệu có ý nghĩa thống kê nhưng khó giao dịch có lãi.")

    st.markdown("#### V1 · Backtest điểm tổng hợp (VN30)")
    st.caption("Tín hiệu tại đóng cửa phiên t, mua ở giá đóng cửa phiên t+1, bán sau 5 phiên; phí 0,15% mỗi chiều và thuế bán "
               "0,1%; kỳ không chồng lấn; bộ trọng số Cân bằng đặt trước khi xem dữ liệu.")
    kq = v1["chi_tiet"]
    fig = go.Figure()
    for cot, ten, mau in [("top_sau_phi", "Top 5 (sau phí)", S1), ("ca_ro", "Bình quân cả rổ", S2),
                          ("chi_so_vn30", "Chỉ số VN30", S3)]:
        fig.add_trace(go.Scatter(x=kq["ngay_ra"], y=((1 + kq[cot]).cumprod() - 1) * 100, mode="lines", name=ten,
                                 line=dict(color=mau, width=2), hovertemplate=ten + ": %{y:+.1f}%<extra></extra>"))
    n_trong = len(bt.chia_mau(kq)[0])
    fig.add_vrect(x0=kq["ngay_ra"].iloc[n_trong], x1=kq["ngay_ra"].iloc[-1], fillcolor="rgba(148,163,184,0.10)",
                  line_width=0, annotation_text="Ngoài mẫu")
    fig.update_layout(title="Lợi suất tích lũy (%)")
    ve(fig, 340)
    tk = v1["toan_ky"][["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sharpe", "sut_giam_toi_da"]].copy()
    for c_ in ["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sut_giam_toi_da"]:
        tk[c_] = tk[c_].map(pct)
    tk["sharpe"] = tk["sharpe"].map(lambda x: f"{x:.2f}")
    bang(tk.rename(columns={"tong_loi_suat": "Tổng lợi suất", "loi_suat_nam_hoa": "Năm hóa",
                            "bien_dong_nam_hoa": "Biến động năm hóa", "sharpe": "Sharpe (rf = 0)",
                            "sut_giam_toi_da": "Sụt giảm tối đa"}).reset_index(names="Danh mục"))
    tr_, ng_ = bt.chia_mau(kq)

    def _so(d_):
        t_ = bt.tom_tat(d_)
        return t_.loc["Top 5 (sau phí)", "loi_suat_nam_hoa"], t_.loc["Bình quân cả rổ", "loi_suat_nam_hoa"]
    a1, b1 = _so(tr_)
    a2, b2 = _so(ng_)
    st.caption(f"Trong mẫu, Top 5 sau phí {'cao hơn' if a1 > b1 else 'thấp hơn'} bình quân cả rổ ({pct(a1)} so với {pct(b1)} "
               f"năm hóa); ngoài mẫu {'cao hơn' if a2 > b2 else 'thấp hơn'} ({pct(a2)} so với {pct(b2)}). Kết luận về khả năng "
               f"dự báo dựa trên IC ngoài mẫu ({ic_v1['ic_tb']:+.3f}, t = {ic_v1['t_stat']:+.2f}), không dựa trên một đường "
               "lợi suất tích lũy, vì chênh lệch lợi suất có thể đến từ chế độ thị trường hoặc may rủi.")

    st.markdown("#### IC từng nhân tố (VN30)")
    icn = bc["ic_nhan_to"]
    bang(pd.DataFrame([{"Nhân tố": TEN_NHAN_TO[k], "IC trung bình": round(bt.thong_ke_ic(icn[k])["ic_tb"], 3),
                        "t": round(bt.thong_ke_ic(icn[k])["t_stat"], 2),
                        "Tỷ lệ kỳ IC > 0": f"{bt.thong_ke_ic(icn[k])['ty_le_ic_duong'] * 100:.0f}%"} for k in NHAN_TO]))
    st.caption("Kiểm định 5 nhân tố cùng lúc thì xác suất có ít nhất một |t| > 2 chỉ do ngẫu nhiên khoảng 23%, nên các "
               "nhân tố có |t| xấp xỉ 2 chỉ là gợi ý.")
    for ten_file, nhan in [("ke_hoach_kiem_dinh.md", "Kế hoạch kiểm định H1–H3 (đăng ký trước 17/11/2026)"),
                           ("ke_hoach_kiem_dinh_H4.md", "Kế hoạch kiểm định H4 (đăng ký trước khi tải dữ liệu ngoài VN30)")]:
        with st.expander(nhan):
            p = config.GOC / "docs" / ten_file
            st.markdown(p.read_text(encoding="utf-8") if p.exists() else "Không tìm thấy tệp.")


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
**Phạm vi:** toàn bộ cổ phiếu phổ thông HOSE + HNX (không gồm ETF, chứng quyền, UPCoM). Mọi trang dùng chung bộ lọc sàn, ngành ICB, VN30 và danh mục theo dõi.

**Nguồn dữ liệu:** SSI FastConnect API v3.
- REST: `securitiesSummary` (giá, thanh khoản, đặt mua/bán, khối ngoại từng mã), `securitiesSummary?index=VN30` (chỉ số VN30), `securitiesByBoard` (danh sách mã, ngành), `indexSummary` (VNINDEX, HNX-Index, độ rộng, khối ngoại ròng), `masterdata` (giá tham chiếu, trần, sàn).
- WebSocket toàn sàn (`subscribe_board` HOSE + HNX): nến 1 phút, sổ lệnh cuối mỗi phút, trạng thái mới nhất cho mọi mã; riêng VN30 lưu thêm sổ lệnh từng giây và từng lệnh khớp (phục vụ kiểm định H1).
- Gọi API tối đa khoảng 2,5 yêu cầu/giây; tự chờ khi bị giới hạn tần suất (429); dừng hẳn khi bị chặn (403).

**Phần nào thời gian thực, phần nào cập nhật cuối phiên**
- Thời gian thực (tự làm mới 3–10 giây): bảng giá, độ rộng và bình quân toàn thị trường, giá và khối lượng theo phút, sổ lệnh, OBI, nhịp thanh khoản.
- Sau mỗi phiên: 5 nhân tố, điểm, hạng ngành, dự báo rủi ro, nhận định trạng thái, backtest và kiểm định. Các mô hình này định nghĩa trên giá đóng cửa; tính giữa phiên sẽ cho kết quả sai định nghĩa.

**Múi giờ:** mọi thời điểm lưu và hiển thị theo giờ Việt Nam (UTC+7).

**Nhân tố và điểm:** chuẩn hóa z theo mặt cắt từng phiên trên toàn bộ mã đủ điều kiện, cắt ở ±3 (để một giá trị cực đoan không chi phối xếp hạng); điểm là trung bình có trọng số; chỉ dùng dữ liệu đến phiên t (kiểm thử tự động "không nhìn trước tương lai"). Hạng ngành là hạng giữa các mã cùng ngành ICB.

**Cơ sở các ngưỡng:** ADTV20 tối thiểu 10 tỷ đồng/phiên tại chính phiên đó (ngưỡng nghiệp vụ: lệnh 1 tỷ đồng chỉ chiếm tối đa 10% giá trị giao dịch bình quân, hạn chế tác động giá; người dùng chỉnh được); cửa sổ phải có ≥ 75% số phiên mới tính nhân tố; mức cảnh báo rủi ro theo tam phân vị; nhận định thị trường và cảnh báo OBI dùng phân vị của chính lịch sử dữ liệu (độ rộng: 60%/40%; |OBI|: 80%). Biên độ giá HOSE ±7%, HNX ±10%.

**Dự báo rủi ro:** EWMA λ = 0,94 (RiskMetrics) trên lợi suất ngày, quy ra năm; mức cảnh báo là tương đối so với toàn thị trường.

**Không nên dùng sản phẩm để:** ra quyết định mua/bán (điểm tổng hợp không dự báo được lợi suất); dự báo rủi ro tuyệt đối trong khủng hoảng (dữ liệu khoảng 18 tháng); giao dịch tần suất cao.

**Giới hạn khác:** thiên lệch sống sót (chỉ mã đang niêm yết); lãi suất phi rủi ro giả định bằng 0 khi tính Sharpe; nhịp thanh khoản giả định phân bổ đều trong phiên; bình quân trong phiên là bình quân giản đơn, không phải chỉ số chính thức; đăng nhập ở mức nguyên mẫu.

**Bảo mật:** key SSI đọc từ `.env` (không đưa lên GitHub) hoặc nhập trên web (chỉ giữ trong bộ nhớ); chỉ cần quyền dữ liệu; không dùng Private Key; không có chức năng đặt lệnh. Mật khẩu người dùng băm PBKDF2 kèm salt.

*Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.*
""")


# ======================= Trang: Tài khoản & cài đặt =======================
def trang_tai_khoan(du):
    ss = st.session_state
    st.markdown("## Tài khoản và cài đặt")
    conn_u = auth.ket_noi_users()
    if ss["nguoi_dung"]:
        st.markdown(f"Đăng nhập: **{html.escape(ss['nguoi_dung'])}**")
        if st.button("Đăng xuất"):
            ss["nguoi_dung"] = None
            st.rerun()
    else:
        st.markdown("Chế độ **Khách**: xem đầy đủ mọi chức năng. Đăng nhập để lưu cài đặt cá nhân.")
        with st.expander("Đăng nhập / Đăng ký", expanded=True):
            t1, t2 = st.tabs(["Đăng nhập", "Đăng ký"])
            with t1, st.form("dang_nhap"):
                ten = st.text_input("Tên đăng nhập")
                mk = st.text_input("Mật khẩu", type="password")
                if st.form_submit_button("Đăng nhập"):
                    if auth.dang_nhap(conn_u, ten, mk):
                        ss["nguoi_dung"] = ten.strip()
                        da_luu = auth.doc_cai_dat(conn_u, ss["nguoi_dung"])
                        ss["cai_dat"].update({k: v for k, v in da_luu.items() if k in ss["cai_dat"]})
                        st.rerun()
                    else:
                        st.error("Sai tên đăng nhập hoặc mật khẩu.")
            with t2, st.form("dang_ky"):
                ten = st.text_input("Tên đăng nhập mới (3-30 ký tự, không dấu)")
                mk = st.text_input("Mật khẩu (tối thiểu 6 ký tự)", type="password")
                mk2 = st.text_input("Nhập lại mật khẩu", type="password")
                if st.form_submit_button("Tạo tài khoản"):
                    if mk != mk2:
                        st.error("Hai lần nhập mật khẩu không khớp.")
                    else:
                        ok, tb = auth.dang_ky(conn_u, ten, mk)
                        (st.success if ok else st.error)(tb)
                        if ok:
                            ss["nguoi_dung"] = ten.strip()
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
    khoi_tao_phien()
    chuyen_doi_du_lieu_cu()
    ss = st.session_state
    dv = dich_vu(ss["key"], ss["secret"]) if ss["key"] and ss["secret"] else None
    mtime = thoi_gian_file(config.DB_PATH)
    du = tai_du_lieu(mtime)
    if not du["lich"]:
        st.error("Cơ sở dữ liệu chưa có phiên giao dịch nào.")
        st.stop()
    thanh_trang_thai(du, dv)
    cd = ss["cai_dat"]
    tt = tinh(mtime, tuple(trong_so_hien_tai().items()), cd["nguong_adtv_ty"] * 1e9)
    tt_mac_dinh = tinh(mtime, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU)
    trang_ds = {
        "Tổng quan": lambda: trang_tong_quan(du, tt, tt_mac_dinh),
        "Bảng giá": lambda: trang_bang_gia(du, tt),
        "Cổ phiếu": lambda: trang_chi_tiet(du, tt, tt_mac_dinh),
        "Bộ lọc": lambda: trang_bo_loc(du, tt),
        "Rủi ro": lambda: trang_rui_ro(du, tt_mac_dinh, bang_chung(mtime), bang_chung_h4(mtime)),
        "Kiểm chứng": lambda: trang_kiem_chung(du, tt, bang_chung(mtime), bang_chung_h4(mtime)),
        "Dữ liệu": lambda: trang_chat_luong(du),
        "Phương pháp": trang_phuong_phap,
        "Tài khoản & cài đặt": lambda: trang_tai_khoan(du),
    }
    ten_trang = list(trang_ds)
    if "_chuyen_trang" in ss:                 # liên kết từ trang khác (chọn mã -> trang Cổ phiếu)
        ss["trang_hien_tai"] = ss.pop("_chuyen_trang")
    tu_url = st.query_params.get("trang")
    try:
        khung = st.container(key="thanh_dieu_huong")
    except TypeError:                       # Streamlit cũ chưa hỗ trợ key cho container
        khung = st.container()
    with khung:
        trang = st.radio("Điều hướng", ten_trang, index=ten_trang.index(tu_url) if tu_url in ten_trang else 0,
                         horizontal=True, label_visibility="collapsed", key="trang_hien_tai")
    st.query_params["trang"] = trang
    trang_ds[trang]()
    html_md('<div class="ghi-chu" style="margin-top:24px;border-top:1px solid #232937;padding-top:8px">'
            'Smart Screener HOSE + HNX · Đồ án Gói phần mềm ứng dụng cho tài chính 1 · Dữ liệu: SSI FastConnect API · '
            'Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.</div>')


main()
