"""VN30 Smart Screener - giao diện web (Streamlit).

Chạy:  streamlit run app.py      (hoặc bấm đúp CHAY_WEB.bat)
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
from src.data.intraday import DB_INTRADAY, ket_noi_intraday
from src.finance import realtime as rt
from src.finance.factors import NHAN_TO, TEN_NHAN_TO
from src.finance.scoring import bang_xep_hang, giai_thich

st.set_page_config(page_title="VN30 Smart Screener", page_icon="📊", layout="wide",
                   initial_sidebar_state="collapsed")
load_dotenv()
st.markdown(ui.CSS, unsafe_allow_html=True)

S1, S2, S3 = ui.SERIES
TEN_NGAN = {k: TEN_NHAN_TO[k].split(" (")[0] for k in NHAN_TO}
NGAY_CHOT_H1 = "2026-11-24"
KHOANG = {"1 tháng": 21, "3 tháng": 63, "6 tháng": 126, "1 năm": 250, "Tất cả": 10_000}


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


def bang(df, **kw):
    try:
        st.dataframe(df, width="stretch", hide_index=True, **kw)
    except TypeError:
        st.dataframe(df, use_container_width=True, hide_index=True, **kw)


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


# ======================= Dữ liệu ngày =======================
def dam_bao_co_du_lieu():
    if not config.DB_PATH.exists():
        mau = config.GOC / "data_sample" / "screener.db"
        if mau.exists():
            config.THU_MUC_DATA.mkdir(exist_ok=True)
            shutil.copy(mau, config.DB_PATH)
        else:
            st.error("Không tìm thấy dữ liệu (data/screener.db hoặc data_sample/screener.db). "
                     "Hãy chạy: python thu_thap_lich_su.py")
            st.stop()


@st.cache_data(show_spinner="Đang đọc dữ liệu…")
def tai_du_lieu(_mtime):
    conn = storage.ket_noi()
    du = doc_du_lieu(conn)
    du["log"] = storage.doc_bang(conn, "collection_log").tail(40)
    try:
        du["master"] = storage.doc_bang(conn, "master_daily")
    except Exception:                     # CSDL cũ chưa có bảng -> dùng trần/sàn tự tính
        du["master"] = pd.DataFrame(columns=["symbol", "trading_date", "ref_price", "ceiling", "floor"])
    conn.close()
    return du


@st.cache_data(show_spinner="Đang tính nhân tố và điểm…")
def tinh(_mtime, trong_so_items, nguong_adtv):
    return tinh_toan(tai_du_lieu(_mtime), dict(trong_so_items), nguong_adtv)


@st.cache_data(show_spinner="Đang chạy kiểm chứng trên dữ liệu mới nhất…")
def bang_chung(_mtime):
    du = tai_du_lieu(_mtime)
    tt = tinh(_mtime, tuple(config.BO_TRONG_SO["Cân bằng"].items()), config.NGUONG_ADTV_TOI_THIEU)
    lich, close = du["lich"], tt["bang"]["close"]
    ic_ky = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], close, lich)
    diem_h3, _ = kd.diem_thich_ung(tt["kq"]["z"], ic_ky, lich)
    return {"v1": ev.bang_chung_v1(close, tt["kq"]["diem"], tt["chi_so"], lich),
            "h2": ev.bang_chung_h2(tt["nt"], lich),
            "h3": bt.chay_backtest(close, diem_h3, tt["chi_so"], lich), "ic_nhan_to": ic_ky}


@st.cache_data(ttl=600, show_spinner="Đang kiểm định H1 trên toàn bộ dữ liệu trong phiên…")
def bang_chung_h1(_khoa):
    if not DB_INTRADAY.exists():
        return {"so_ngay": 0, "so_moc": 0}
    conn = ket_noi_intraday()
    q = rt.doc_quotes(conn)
    conn.close()
    return rt.kiem_dinh_h1(q)


# ======================= Dữ liệu trong phiên =======================
@st.cache_data(ttl=2, show_spinner=False)
def tai_trong_phien(_mtime_ngay):
    """Trạng thái trong phiên của ngày gần nhất có dữ liệu WebSocket (hôm nay nếu đang giao dịch)."""
    if not DB_INTRADAY.exists():
        return None
    conn = ket_noi_intraday()
    ngay = rt.ngay_trong_phien_gan_nhat(conn)
    if not ngay:
        conn.close()
        return None
    kq = {"ngay": ngay, "quotes": rt.doc_so_lenh_moi_nhat(conn, ngay), "trades": rt.doc_trades_ngay(conn, ngay),
          "rooms": rt.doc_rooms_moi_nhat(conn, ngay)}
    conn.close()
    return kq


@st.cache_data(ttl=600, show_spinner=False)
def nguong_obi(_khoa):
    if not DB_INTRADAY.exists():
        return np.nan
    conn = ket_noi_intraday()
    v = rt.nguong_obi_thong_ke(conn)
    conn.close()
    return v


def adtv_truoc(tt, ngay):
    """ADTV20 tính đến phiên LIỀN TRƯỚC ngày đang xem (không lẫn chính phiên đó vào mức kỳ vọng)."""
    a = tt["nt"]["_adtv"]
    truoc = a[a.index < ngay]
    return truoc.iloc[-1] if len(truoc) else a.iloc[-1]


def tham_chieu_va_tran_san(du, ngay):
    """Giá tham chiếu: masterdata của SSI nếu có, ngược lại giá đóng cửa phiên trước (ghi chú '≈')."""
    s = du["stock"]
    ref = s[s["trading_date"] < ngay].sort_values("trading_date").groupby("symbol")["close"].last()
    m = du["master"]
    nguon = "tính từ giá đóng cửa phiên trước, trần/sàn ±7% theo bước giá HOSE (≈)"
    tran_san = pd.DataFrame(columns=["ceil", "floor"])
    if not m.empty:
        mm = m[m["trading_date"] == ngay].set_index("symbol")
        if not mm.empty:
            ref = mm["ref_price"].combine_first(ref)
            tran_san = mm.rename(columns={"ceiling": "ceil"})[["ceil", "floor"]]
            nguon = "giá tham chiếu/trần/sàn chính thức từ SSI masterdata"
    return ref, tran_san, nguon


# ======================= Phiên làm việc & thanh bên =======================
def khoi_tao_phien():
    ss = st.session_state
    ss.setdefault("nguoi_dung", None)
    ss.setdefault("cai_dat", {"bo_trong_so": "Cân bằng", "tuy_chinh": dict(config.BO_TRONG_SO["Cân bằng"]),
                              "theo_doi": [], "nguong_adtv_ty": config.NGUONG_ADTV_TOI_THIEU / 1e9})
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


def trang_tai_khoan(du):
    ss = st.session_state
    st.markdown("## Tài khoản và cài đặt")
    conn_u = auth.ket_noi_users()
    st.divider()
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
    cac_ma = sorted(du["stock"]["symbol"].unique())
    cd["theo_doi"] = st.multiselect("Danh mục theo dõi", cac_ma, default=[m for m in cd["theo_doi"] if m in cac_ma])
    cd["nguong_adtv_ty"] = st.number_input("Ngưỡng thanh khoản tối thiểu (tỷ/phiên)", 0.0, 500.0,
                                                   float(cd["nguong_adtv_ty"]), 5.0)
    if ss["nguoi_dung"]:
        if st.button("Lưu cài đặt vào tài khoản"):
            auth.luu_cai_dat(conn_u, ss["nguoi_dung"], cd)
            st.success("Đã lưu.")
    else:
        st.caption("Cài đặt của Khách mất khi đóng trình duyệt.")

    st.divider()
    with st.expander("Kết nối SSI (dữ liệu trực tiếp)", expanded=not ss["key"]):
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


# ======================= Thanh trạng thái (tự làm mới) =======================
@st.fragment(run_every=5)
def thanh_trang_thai(du, dv):
    phien = du["lich"][-1]
    gio = gio_vn().strftime("%H:%M:%S  %d/%m/%Y")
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
            chi_tiet += " · đang tải các phiên còn thiếu"
        if sm["trang_thai"] in ("lỗi", "failed"):
            chi_tiet += f" · <span class='giam'>{html.escape(sm['thong_bao'][:120])}</span>"
        if dv.so_lan_cap_nhat_xong != st.session_state["lan_cap_nhat_da_thay"]:
            st.session_state["lan_cap_nhat_da_thay"] = dv.so_lan_cap_nhat_xong
            st.rerun()
    html_md(f'<div class="thanh-tren"><div><b>VN30 SMART SCREENER</b> &nbsp;·&nbsp; HOSE &nbsp;·&nbsp; '
            f'nguồn SSI FastConnect</div><div><span class="cham" style="background:{mau}"></span>'
            f'<b>{chu}</b> &nbsp;·&nbsp; {chi_tiet} &nbsp;·&nbsp; {gio} (giờ VN)</div></div>')


# ======================= Trang: Tổng quan =======================
def trang_tong_quan(du, tt, tt_mac_dinh):
    st.markdown("## Tổng quan thị trường")
    st.caption("Dành cho nhà đầu tư cá nhân theo dõi 30 cổ phiếu vốn hóa lớn nhất HOSE. "
               "Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.")
    m, idx = du["market"], du["index"]
    if len(m) < 50:
        st.warning("Chưa đủ dữ liệu tổng hợp thị trường (cần tối thiểu 50 phiên).")
        return
    c = m.iloc[-1]
    tb20 = m["match_value"].tail(21).iloc[:-1].mean()
    vn30_doi = idx["close"].iloc[-1] / idx["close"].iloc[-2] - 1 if len(idx) >= 2 else np.nan
    html_md(ui.hang_kpi([
        ui.kpi(f"VNINDEX · {c['trading_date']}", f"{c['index_value']:,.2f}", f"{c['index_change_pct']:+.2f}%",
               ui.lop_dau(c["index_change_pct"])),
        ui.kpi("VN30", f"{idx['close'].iloc[-1]:,.2f}" if len(idx) else "—", pct(vn30_doi), ui.lop_dau(vn30_doi)),
        ui.kpi("Tăng / Giảm / Đứng (HOSE)", f"<span class='tang'>{c['advances']:.0f}</span> / "
               f"<span class='giam'>{c['declines']:.0f}</span> / <span class='tc'>{c['unchanged']:.0f}</span>",
               f"trần {c['ceiling_count']:.0f} · sàn {c['floor_count']:.0f}"),
        ui.kpi("Khối ngoại ròng HOSE", f"{c['foreign_net_value'] / 1e9:+,.0f} tỷ", "mua ròng" if c["foreign_net_value"] > 0
               else "bán ròng", ui.lop_dau(c["foreign_net_value"])),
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
                f'<div style="margin-top:8px;font-size:13.5px"><span class="phu">Thanh khoản:</span> '
                f'{html.escape(nd["thanh_khoan"])}<br><span class="phu">Rủi ro chung rổ VN30:</span> biến động dự báo '
                f'{rr["gia_tri"] * 100:.1f}%/năm, cao hơn {rr["phan_vi"]:.0f}% số phiên lịch sử ({muc_rr}).</div>'
                f'<div class="ghi-chu" style="margin-top:8px">Quy tắc: mỗi tín hiệu +1 / −1 / 0; tổng ≥ +2 là Tích cực, '
                f'≤ −2 là Tiêu cực. Độ rộng được tính điểm khi tỷ lệ mã tăng cao hơn 60% hoặc thấp hơn 40% số phiên '
                f'lịch sử. Đây là mô tả trạng thái, không phải dự báo.</div></div>')
        rr_bang = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
        bx = bang_xep_hang(tt["nt"], tt["kq"], du["lich"][-1])
        dong_rr = " &nbsp; ".join(f"<b>{m_}</b> {v * 100:.0f}%" for m_, v in rr_bang["rui_ro_du_bao_nam"].head(5).items())
        dong_bx = " &nbsp; ".join(f"<b>{m_}</b> {v:+.2f}" for m_, v in bx["diem"].dropna().head(5).items())
        html_md(f'<div class="the"><div class="tieu-de">Rủi ro dự báo cao nhất tuần tới</div>{dong_rr}'
                f'<div class="ghi-chu">Biến động năm hóa (EWMA). Chi tiết ở trang Cảnh báo rủi ro.</div></div>'
                f'<div class="the"><div class="tieu-de">Điểm đa nhân tố cao nhất</div>{dong_bx}'
                f'<div class="ghi-chu">Mô tả trạng thái, không dự báo lợi suất. Chi tiết ở trang Bộ lọc cổ phiếu.</div></div>')
    with phai:
        khu_vn30_trong_phien(du, tt)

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
        ve(fig, 330)
    with b:
        gt = mm["foreign_net_value"] / 1e9
        fig = go.Figure(go.Bar(x=mm["trading_date"], y=gt, marker_color=mau_dau(gt), name="Khối ngoại ròng",
                               hovertemplate="%{x}: %{y:+,.0f} tỷ<extra></extra>"))
        fig.update_layout(title="Khối ngoại mua ròng HOSE (tỷ đồng)")
        ve(fig, 330)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=mm["trading_date"], y=mm["rong"], name="Tăng trừ giảm", marker_color=mau_dau(mm["rong"]),
                         opacity=0.6, hovertemplate="%{x}: %{y:+.0f} mã<extra></extra>"))
    fig.add_trace(go.Scatter(x=mm["trading_date"], y=mm["rong_tb5"], mode="lines", name="Trung bình 5 phiên",
                             line=dict(color="#cbd5e1", width=1.6), hovertemplate="TB 5 phiên: %{y:+.0f}<extra></extra>"))
    fig.update_layout(title="Độ rộng thị trường HOSE: số mã tăng trừ số mã giảm")
    ve(fig, 280)


@st.fragment(run_every=10)
def khu_vn30_trong_phien(du, tt):
    tp = tai_trong_phien(thoi_gian_file(DB_INTRADAY))
    if tp is None or tp["trades"].empty:
        html_md('<div class="the"><div class="tieu-de">Diễn biến trong phiên</div>Chưa có dữ liệu trong phiên. '
                'Khi kết nối SSI, web tự nhận dữ liệu từ 08:55 đến 15:00 các ngày giao dịch.</div>')
        return
    ngay = tp["ngay"]
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    gia, _ = rt.gia_theo_phut(tp["trades"])
    v = rt.vn30_trong_phien(gia, ref)
    hom_nay = ngay == gio_vn().strftime("%Y-%m-%d")
    nhan_ngay = "hôm nay" if hom_nay else f"phiên {ngay} (phiên gần nhất có dữ liệu)"
    cuoi = v.iloc[-1]
    html_md(ui.hang_kpi([
        ui.kpi(f"VN30 bình quân giản đơn · {nhan_ngay}", f"{cuoi['binh_quan_pct']:+.2f}%",
               f"cập nhật {v.index[-1].strftime('%H:%M')}", ui.lop_dau(cuoi["binh_quan_pct"])),
        ui.kpi("Số mã VN30 tăng / giảm", f"<span class='tang'>{cuoi['so_tang']:.0f}</span> / "
               f"<span class='giam'>{cuoi['so_giam']:.0f}</span>", f"trên {cuoi['so_ma_co_gia']:.0f} mã có giao dịch"),
    ]))
    fig = go.Figure(go.Scatter(x=v.index, y=v["binh_quan_pct"], mode="lines", line=dict(color=S1, width=2),
                               fill="tozeroy", fillcolor="rgba(57,135,229,0.10)", name="Bình quân",
                               hovertemplate="%{x|%H:%M}: %{y:+.2f}%<extra></extra>"))
    fig.add_hline(y=0, line_color=ui.THAM_CHIEU, line_dash="dot", line_width=1)
    fig.update_layout(title="Biến động bình quân 30 mã so với tham chiếu (%), theo phút")
    bo_gio_nghi(fig)
    ve(fig, 250)
    tk = rt.nhip_thanh_khoan_luy_ke(tp["trades"], adtv_truoc(tt, ngay))
    if not tk.empty:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=tk.index, y=tk["thuc_te_ty"], mode="lines", name="Thực tế",
                                 line=dict(color=S1, width=2), hovertemplate="Thực tế: %{y:,.0f} tỷ<extra></extra>"))
        fig.add_trace(go.Scatter(x=tk.index, y=tk["ky_vong_ty"], mode="lines", name="Kỳ vọng (ADTV20 × thời gian đã qua)",
                                 line=dict(color="#8b93a7", width=1.4, dash="dash"),
                                 hovertemplate="Kỳ vọng: %{y:,.0f} tỷ<extra></extra>"))
        fig.update_layout(title="Giá trị khớp lũy kế rổ VN30 (tỷ đồng)")
        bo_gio_nghi(fig)
        ve(fig, 230)
    st.caption("Bình quân giản đơn 30 mã, không phải chỉ số VN30 chính thức (chỉ số dùng trọng số vốn hóa). "
               "Mức kỳ vọng giả định thanh khoản phân bổ đều theo thời gian; thực tế thường cao hơn đầu và cuối phiên.")


# ======================= Trang: Bảng giá =======================
def trang_bang_gia(du, tt):
    st.markdown("## Bảng giá VN30")
    loc = st.radio("Hiển thị", ["Toàn bộ VN30", "Danh mục theo dõi"], horizontal=True, key="loc_bg")
    khu_bang_gia(du, tt, loc)
    st.caption("Đơn vị giá: nghìn đồng. Màu theo quy ước bảng giá: xanh lá tăng, đỏ giảm, vàng tham chiếu, tím trần, "
               "xanh lam sàn. OBI = (KL đặt mua 3 bước − KL đặt bán 3 bước) / tổng, từ −1 (áp lực bán) đến +1 (áp lực mua). "
               "Nhịp TK = giá trị đã khớp ÷ (ADTV20 × tỷ lệ thời gian giao dịch đã qua); > 1 là sôi động hơn bình thường.")


@st.fragment(run_every=3)
def khu_bang_gia(du, tt, loc):
    tp = tai_trong_phien(thoi_gian_file(DB_INTRADAY))
    cac_ma = sorted(du["universe"]["symbol"]) if not du["universe"].empty else sorted(du["stock"]["symbol"].unique())
    if loc == "Danh mục theo dõi":
        cac_ma = [m for m in cac_ma if m in st.session_state["cai_dat"]["theo_doi"]]
        if not cac_ma:
            st.info("Danh mục theo dõi đang trống. Chọn mã ở thanh bên trái.")
            return
    if tp is None:
        st.info("Chưa có dữ liệu trong phiên. Khi kết nối SSI, bảng giá tự cập nhật từ 08:55 các ngày giao dịch.")
        return
    ngay = tp["ngay"]
    ref, tran_san, nguon = tham_chieu_va_tran_san(du, ngay)
    df = rt.bang_gia(tp["quotes"], tp["trades"], tp["rooms"], ref, tran_san, adtv_truoc(tt, ngay),
                     gio_vn() if ngay == gio_vn().strftime("%Y-%m-%d") else pd.Timestamp(ngay + " 15:00").to_pydatetime(),
                     cac_ma)
    moc = [x for x in [tp["quotes"]["ts"].max() if not tp["quotes"].empty else None,
                       tp["trades"]["ts"].max() if not tp["trades"].empty else None] if x is not None]
    moi_nhat = max(moc) if moc else None
    hom_nay = ngay == gio_vn().strftime("%Y-%m-%d")
    if hom_nay and moi_nhat is not None:
        tre = (gio_vn() - moi_nhat.to_pydatetime()).total_seconds()
        trang_thai = f"cập nhật {moi_nhat.strftime('%H:%M:%S')}"
        if trong_gio_giao_dich() and tre > 120:
            st.error("Dữ liệu trong phiên đã ngừng cập nhật hơn 2 phút. Bảng dưới đây không phản ánh trạng thái hiện tại.")
    else:
        trang_thai = f"phiên {ngay} (phiên gần nhất có dữ liệu), chốt lúc {moi_nhat.strftime('%H:%M:%S') if moi_nhat is not None else '—'}"
    html_md(f'<div class="ghi-chu" style="margin-bottom:4px">{trang_thai} · tham chiếu: {nguon} · làm mới mỗi 3 giây</div>')
    html_md(ui.bang_gia_html(df))


# ======================= Trang: Chi tiết cổ phiếu =======================
def trang_chi_tiet(du, tt, tt_mac_dinh):
    ten = du["universe"].set_index("symbol") if not du["universe"].empty else pd.DataFrame()
    cac_ma = sorted(du["stock"]["symbol"].unique())
    theo_doi = st.session_state["cai_dat"]["theo_doi"]
    trai, phai = st.columns([1, 4])
    with trai:
        ma = st.selectbox("Mã cổ phiếu", cac_ma, index=cac_ma.index(theo_doi[0]) if theo_doi else 0)
    with phai:
        if ma in ten.index:
            html_md(f'<div style="padding-top:28px"><b style="font-size:20px">{ma}</b> &nbsp; '
                    f'{html.escape(str(ten.loc[ma, "company_name"] or ""))} &nbsp; '
                    f'<span class="phu">· {html.escape(str(ten.loc[ma, "icb_name"] or ""))} · HOSE</span></div>')
    s = du["stock"][du["stock"]["symbol"] == ma].sort_values("trading_date")
    ngay = du["lich"][-1]
    bx = bang_xep_hang(tt["nt"], tt["kq"], ngay)
    rr = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
    cuoi, truoc = s.iloc[-1], s.iloc[-2] if len(s) > 1 else s.iloc[-1]
    doi = cuoi["close"] / truoc["close"] - 1
    room = bx.loc[ma, "room_con_lai"] if ma in bx.index else np.nan
    the = [ui.kpi(f"Đóng cửa · {cuoi['trading_date']}", f"{cuoi['close'] / 1000:,.2f}", pct(doi), ui.lop_dau(doi)),
           ui.kpi("GT khớp phiên", f"{cuoi['match_value'] / 1e9:,.0f} tỷ",
                  f"ADTV20 {bx.loc[ma, 'adtv20_ty']:,.0f} tỷ" if ma in bx.index and pd.notna(bx.loc[ma, 'adtv20_ty']) else ""),
           ui.kpi("Room ngoại còn lại", "—" if pd.isna(room) else f"{room * 100:.1f}%")]
    if ma in rr.index:
        lop_rr = {"Cao": "giam", "Trung bình": "tc", "Thấp": "tang"}[rr.loc[ma, "muc"]]
        the.append(ui.kpi("Rủi ro dự báo tuần tới", f"{rr.loc[ma, 'rui_ro_du_bao_nam'] * 100:.1f}%/năm",
                          f"mức {rr.loc[ma, 'muc'].lower()} trong rổ", lop_rr))
    if ma in bx.index and pd.notna(bx.loc[ma, "diem"]):
        the.append(ui.kpi("Hạng đa nhân tố", f"{bx.loc[ma, 'hang']:.0f} / {bx['diem'].notna().sum()}",
                          f"điểm {bx.loc[ma, 'diem']:+.2f}"))
    html_md(ui.hang_kpi(the))
    if ma in bx.index and bx.loc[ma, "ghi_chu"]:
        st.warning(bx.loc[ma, "ghi_chu"])

    khu_mot_ma_trong_phien(du, tt, ma)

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
                               hovertemplate="%{x}: %{y:,.0f} tỷ<extra></extra>"))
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
            fig.update_layout(title=f"Điểm z 5 nhân tố so với rổ VN30 (phiên {ngay})", xaxis=dict(range=[-3.2, 3.2]),
                              hovermode="closest")
            ve(fig, 300)
            st.caption(giai_thich(dong))


@st.fragment(run_every=5)
def khu_mot_ma_trong_phien(du, tt, ma):
    tp = tai_trong_phien(thoi_gian_file(DB_INTRADAY))
    st.markdown("#### Trong phiên")
    if tp is None:
        st.info("Chưa có dữ liệu trong phiên cho mã này.")
        return
    ngay = tp["ngay"]
    t = tp["trades"][tp["trades"]["symbol"] == ma]
    conn = ket_noi_intraday()
    q = rt.doc_quotes(conn, tu_ngay=ngay, symbol=ma)
    conn.close()
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    r = ref.get(ma, np.nan)
    if t.empty and q.empty:
        st.info(f"Chưa có giao dịch của {ma} trong phiên {ngay}.")
        return
    nhan = "hôm nay" if ngay == gio_vn().strftime("%Y-%m-%d") else f"phiên {ngay}"
    a, b, c = st.columns([5, 4, 3])
    with a:
        if not t.empty:
            gia, kl = rt.gia_theo_phut(t)
            fig = go.Figure(go.Scatter(x=gia.index, y=gia[ma] / 1000, mode="lines", line=dict(color=S1, width=2),
                                       hovertemplate="%{x|%H:%M}: %{y:,.2f}<extra></extra>", name="Giá khớp"))
            if pd.notna(r):
                fig.add_hline(y=r / 1000, line_color=ui.THAM_CHIEU, line_dash="dot", line_width=1,
                              annotation_text="Tham chiếu", annotation_font_color=ui.THAM_CHIEU)
            fig.update_layout(title=f"{ma}: giá khớp theo phút ({nhan})")
            bo_gio_nghi(fig)
            ve(fig, 260)
            fig = go.Figure(go.Bar(x=kl.index, y=kl[ma], marker_color=S1,
                                   hovertemplate="%{x|%H:%M}: %{y:,.0f} cp<extra></extra>"))
            fig.update_layout(title="Khối lượng khớp mỗi phút (cổ phiếu)")
            bo_gio_nghi(fig)
            ve(fig, 180)
    with b:
        if not q.empty:
            chuoi = rt.chuoi_obi_theo_phut(q)
            fig = go.Figure(go.Bar(x=chuoi["ts"], y=chuoi["obi"], marker_color=mau_dau(chuoi["obi"].fillna(0)),
                                   hovertemplate="%{x|%H:%M}: OBI %{y:+.2f}<extra></extra>"))
            fig.update_layout(title="Mất cân bằng sổ lệnh 3 bước giá (OBI), cuối mỗi phút", yaxis=dict(range=[-1, 1]))
            bo_gio_nghi(fig)
            ve(fig, 260)
            nguong = nguong_obi(thoi_gian_file(DB_INTRADAY) // 600)
            obi_cuoi = q["obi"].iloc[-1]
            if pd.notna(nguong) and pd.notna(obi_cuoi) and abs(obi_cuoi) >= nguong:
                st.warning(f"OBI hiện tại {obi_cuoi:+.2f} vượt ngưỡng {nguong:.2f} (phân vị 80% lịch sử): áp lực "
                           f"{'mua' if obi_cuoi > 0 else 'bán'} mạnh bất thường trên sổ lệnh.")
            if not t.empty:
                ty_le = t.loc[t["side"] == "B", "quantity"].sum() / max(t["quantity"].sum(), 1)
                st.caption(f"Tỷ lệ khối lượng do bên mua chủ động khớp: {ty_le * 100:.0f}%.")
    with c:
        sl = rt.so_lenh_mot_ma(q)
        if not sl.empty:
            sl = sl.sort_values("gia", ascending=False)
            fig = go.Figure(go.Bar(x=sl["kl"], y=[f"{g / 1000:,.2f}" for g in sl["gia"]], orientation="h",
                                   marker_color=[ui.TANG if b_ == "Mua" else ui.GIAM for b_ in sl["ben"]],
                                   hovertemplate="Giá %{y}: %{x:,.0f} cp<extra></extra>"))
            fig.update_layout(title="Sổ lệnh 3 bước giá (xanh: mua, đỏ: bán)", yaxis=dict(type="category"),
                              hovermode="closest")
            ve(fig, 260)


# ======================= Trang: Bộ lọc =======================
def trang_bo_loc(du, tt):
    st.markdown("## Bộ lọc đa nhân tố")
    st.info("Bảng mô tả trạng thái hiện tại của từng mã theo 5 nhân tố, cập nhật sau mỗi phiên. Kiểm định trên toàn bộ "
            "lịch sử cho thấy điểm tổng hợp không dự báo được lợi suất tuần sau (xem kết quả cập nhật ở trang Kiểm chứng). "
            "Dùng để sàng lọc và hiểu cổ phiếu, không dùng như tín hiệu mua/bán.")
    lich_co_diem = [d for d in du["lich"] if tt["kq"]["diem"].loc[d].notna().any()]
    ngay = st.select_slider("Phiên", options=lich_co_diem, value=lich_co_diem[-1])
    bx = bang_xep_hang(tt["nt"], tt["kq"], ngay)
    ten = du["universe"].set_index("symbol") if not du["universe"].empty else pd.DataFrame(columns=["icb_name"])
    hien = pd.DataFrame({
        "Hạng": bx["hang"].values, "Mã": bx.index, "Ngành": ten.reindex(bx.index)["icb_name"].values,
        "Điểm": bx["diem"].round(2).values,
        **{TEN_NGAN[k]: bx[f"z_{k}"].round(2).values for k in NHAN_TO},
        "LS 20 phiên": (bx["loi_suat_20p"] * 100).values, "ADTV20 (tỷ)": bx["adtv20_ty"].values,
        "Room ngoại còn": (bx["room_con_lai"] * 100).values, "Ghi chú": bx["ghi_chu"].values})
    st.caption(f"Bộ trọng số: {st.session_state['cai_dat']['bo_trong_so']}. Các cột nhân tố là điểm z so với các mã khác "
               "cùng phiên; nhân tố rủi ro đã đổi dấu (biến động thấp được điểm cao).")
    bang(hien, column_config={
        "Điểm": st.column_config.ProgressColumn(min_value=-2, max_value=2, format="%.2f"),
        "LS 20 phiên": st.column_config.NumberColumn(format="%.1f%%"),
        "ADTV20 (tỷ)": st.column_config.NumberColumn(format="%.0f"),
        "Room ngoại còn": st.column_config.NumberColumn(format="%.0f%%")})
    d = bx["diem"].dropna().sort_values()
    fig = go.Figure(go.Bar(x=d.values, y=d.index, orientation="h", marker_color=mau_dau(d.values),
                           hovertemplate="%{y}: điểm %{x:+.2f}<extra></extra>"))
    fig.add_vline(x=0, line_color="#3a4255")
    fig.update_layout(title=f"Điểm tổng hợp phiên {ngay}", hovermode="closest")
    ve(fig, max(420, 20 * len(d)))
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
def trang_rui_ro(du, tt, bc):
    st.markdown("## Cảnh báo rủi ro tuần tới")
    st.caption("Dự báo mức biến động giá tuần tới bằng EWMA (λ = 0,94, chuẩn RiskMetrics), cập nhật sau mỗi phiên. "
               "Khác với lợi suất, mức biến động dự báo được vì hai lý do: rủi ro tương đối giữa các mã khá bền vững, "
               "và biến động tập trung theo cụm thời gian (giai đoạn dao động mạnh thường kéo dài).")
    h2 = bc["h2"]
    html_md('<div class="the"><div class="tieu-de">Độ tin cậy đã kiểm chứng (tính lại trên dữ liệu mới nhất)</div>'
            + ui.hang_kpi([
                ui.kpi("IC ngoài mẫu", f"{h2['ic_ngoai_mau']:+.3f}", f"t = {h2['t_ngoai_mau']:.1f}"),
                ui.kpi("Số tuần có IC dương", f"{h2['so_tuan_dung_chieu']} / {h2['so_tuan_ngoai_mau']}", "giai đoạn ngoài mẫu"),
                ui.kpi("Trúng nhóm 5 mã rủi ro nhất", f"{h2['trung_top5']:.1f} / 5", f"ngẫu nhiên: {h2['ngau_nhien_top5']:.1f}"),
                ui.kpi("IC trong mẫu", f"{h2['ic_trong_mau']:+.3f}")])
            + '<div class="ghi-chu">IC là tương quan hạng (theo mặt cắt 30 mã) giữa rủi ro dự báo và rủi ro thực tế 5 phiên '
              'sau; IC dương nghĩa là mã được dự báo rủi ro hơn thì thực tế cũng rủi ro hơn. Ngoài mẫu là 1/3 thời gian gần '
              'nhất, không dùng khi thiết kế. Giả thuyết H2 được đăng ký trước ngày 17/11/2026.</div></div>')
    ng = h2.get("nguon") or {}
    if ng:
        st.caption(f"Phân tích bổ sung (không thuộc giả thuyết đăng ký trước), toàn kỳ {ng['so_ky']} tuần: chỉ dùng độ biến "
                   f"động dài hạn của từng mã đã cho IC {ng['ic_dai_han']:+.2f} (phần do rủi ro tương đối bền vững); EWMA "
                   f"đạt {ng['ic_ewma']:+.2f}. Sau khi loại bỏ mức rủi ro riêng của từng mã, phần biến động theo thời gian "
                   f"vẫn dự báo được với IC {ng['ic_cum']:+.2f} (t = {ng['t_cum']:.1f}), tức là có hiện tượng tập trung theo cụm.")
    rr = ev.du_bao_rui_ro(tt["nt"])
    ten = du["universe"].set_index("symbol") if not du["universe"].empty else pd.DataFrame(columns=["company_name"])
    df = pd.DataFrame({"Mã": rr.index, "Công ty": ten.reindex(rr.index)["company_name"].values,
                       "Mức cảnh báo": rr["muc"].values,
                       "Rủi ro dự báo (năm hóa)": (rr["rui_ro_du_bao_nam"] * 100).values,
                       "Biến động 20 phiên qua (năm hóa)": (rr["vol20_nam"] * 100).values})
    if st.toggle("Chỉ hiện danh mục theo dõi", value=False) and st.session_state["cai_dat"]["theo_doi"]:
        df = df[df["Mã"].isin(st.session_state["cai_dat"]["theo_doi"])]
    st.markdown(f"Dự báo cho tuần sau phiên **{rr.attrs['ngay']}**. Mức cảnh báo là tương đối trong rổ VN30 "
                "(1/3 cao nhất là Cao).")
    a, b = st.columns([6, 5])
    with a:
        bang(df, column_config={"Rủi ro dự báo (năm hóa)": st.column_config.NumberColumn(format="%.1f%%"),
                                "Biến động 20 phiên qua (năm hóa)": st.column_config.NumberColumn(format="%.1f%%")})
    with b:
        rs = rr.sort_values("rui_ro_du_bao_nam")
        mau = {"Cao": ui.GIAM, "Trung bình": ui.THAM_CHIEU, "Thấp": ui.TANG}
        fig = go.Figure(go.Bar(x=rs["rui_ro_du_bao_nam"] * 100, y=rs.index, orientation="h",
                               marker_color=[mau[m_] for m_ in rs["muc"]],
                               hovertemplate="%{y}: %{x:.1f}%/năm<extra></extra>"))
        fig.update_layout(title="Rủi ro dự báo năm hóa (%): đỏ cao, vàng trung bình, xanh thấp", hovermode="closest")
        ve(fig, max(420, 20 * len(rs)))
    ct = h2["chi_tiet"]
    n_trong = len(h2["trong_mau"])
    fig = go.Figure(go.Bar(x=ct["ngay_tin_hieu"], y=ct["ic_ewma"], marker_color=S1,
                           hovertemplate="Tuần bắt đầu %{x}: IC = %{y:.2f}<extra></extra>"))
    if n_trong < len(ct):
        fig.add_vrect(x0=ct["ngay_tin_hieu"].iloc[n_trong], x1=ct["ngay_tin_hieu"].iloc[-1],
                      fillcolor="rgba(148,163,184,0.10)", line_width=0, annotation_text="Ngoài mẫu")
    fig.add_hline(y=0, line_color="#3a4255")
    fig.update_layout(title="Lịch sử độ chính xác: IC của dự báo rủi ro từng tuần (cột dương: thứ tự rủi ro dự báo khớp với thực tế)")
    ve(fig, 300)


# ======================= Trang: Kiểm chứng =======================
def trang_kiem_chung(du, tt, bc):
    st.markdown("## Kiểm chứng")
    st.caption("Mọi kết quả được tính lại trên dữ liệu mới nhất mỗi khi mở web. Kết quả không đạt cũng được công bố.")
    v1, h2, h3 = bc["v1"], bc["h2"], bc["h3"]
    h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY) // 600)
    ic_v1 = v1["ngoai_mau"].attrs["ic"]
    ic_h3 = bt.thong_ke_ic(h3["ic"]) if not h3.empty else {"ic_tb": np.nan, "t_stat": np.nan}
    du_h1 = h1.get("so_moc", 0) >= 30
    dat = lambda ic, t: "ĐẠT" if ic > 0 and t >= 2 else "KHÔNG ĐẠT"
    bang(pd.DataFrame([
        {"Kiểm định": "V1 · Điểm 5 nhân tố dự báo lợi suất tuần sau", "Dữ liệu": "Ngày, ngoài mẫu",
         "Kết quả": f"IC {ic_v1['ic_tb']:+.3f}, t = {ic_v1['t_stat']:+.2f}", "Kết luận": dat(ic_v1["ic_tb"], ic_v1["t_stat"])},
        {"Kiểm định": "H1 · Mất cân bằng sổ lệnh dự báo giá 5 phút tới", "Dữ liệu": "Trong phiên (WebSocket)",
         "Kết quả": f"IC {h1['ic_tb']:+.3f}, t = {h1['t_stat']:+.2f} ({h1['so_ngay']} phiên)" if du_h1 else "Đang thu thập",
         "Kết luận": ("ĐẠT" if h1.get("dat") else "CHƯA ĐẠT") if du_h1 else "Chưa đủ dữ liệu"},
        {"Kiểm định": "H2 · Rủi ro (biến động) dự báo được", "Dữ liệu": "Ngày, ngoài mẫu",
         "Kết quả": f"IC {h2['ic_ngoai_mau']:+.3f}, t = {h2['t_ngoai_mau']:+.1f}", "Kết luận": dat(h2["ic_ngoai_mau"], h2["t_ngoai_mau"])},
        {"Kiểm định": "H3 · Trọng số thích ứng theo IC quá khứ", "Dữ liệu": "Ngày, walk-forward",
         "Kết quả": f"IC {ic_h3['ic_tb']:+.3f}, t = {ic_h3['t_stat']:+.2f}", "Kết luận": dat(ic_h3["ic_tb"], ic_h3["t_stat"])},
    ]))
    st.caption("Tiêu chí đạt: IC > 0 và t ≥ 2 (H1 thêm điều kiện ≥ 60% số phiên có IC > 0). Kiểm định 3 giả thuyết nên "
               "ngưỡng hiệu chỉnh Bonferroni là |t| ≥ 2,4.")

    st.markdown("#### H1 · Sổ lệnh trong phiên")
    if gio_vn().strftime("%Y-%m-%d") <= NGAY_CHOT_H1:
        st.caption(f"Theo kế hoạch đăng ký trước, kết quả chính thức chốt ngày {NGAY_CHOT_H1}; số liệu cập nhật liên tục.")
    if not du_h1:
        st.info(f"Đang thu thập: {h1.get('so_ngay', 0)} phiên, {h1.get('so_moc', 0)} mốc 5 phút hợp lệ (cần tối thiểu 30).")
    else:
        html_md(ui.hang_kpi([
            ui.kpi("Phiên / mốc 5 phút", f"{h1['so_ngay']} / {h1['so_moc']}"),
            ui.kpi("IC trung bình", f"{h1['ic_tb']:+.3f}", f"t = {h1['t_stat']:.2f}"),
            ui.kpi("Phiên có IC > 0", f"{h1['ty_le_ngay_ic_duong'] * 100:.0f}%"),
            ui.kpi("Chênh lệch nhóm OBI cao − thấp", f"{h1['chenh_cao_thap_bps']:+.1f} bps",
                   f"nửa chênh lệch giá mua-bán: {h1['nua_spread_bps']:.1f} bps")]))
        st.caption("Nếu chênh lệch nhỏ hơn nửa chênh lệch giá mua-bán thì tín hiệu có ý nghĩa thống kê nhưng khó giao dịch có lãi.")

    st.markdown("#### V1 · Backtest điểm tổng hợp")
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
    ve(fig, 360)
    tk = v1["toan_ky"][["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sharpe", "sut_giam_toi_da"]].copy()
    for c_ in ["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sut_giam_toi_da"]:
        tk[c_] = tk[c_].map(pct)
    tk["sharpe"] = tk["sharpe"].map(lambda x: f"{x:.2f}")
    bang(tk.rename(columns={"tong_loi_suat": "Tổng lợi suất", "loi_suat_nam_hoa": "Năm hóa",
                            "bien_dong_nam_hoa": "Biến động năm hóa", "sharpe": "Sharpe (rf = 0)",
                            "sut_giam_toi_da": "Sụt giảm tối đa"}).reset_index(names="Danh mục"))
    tr_, ng_ = bt.chia_mau(kq)
    def _so(d):
        t_ = bt.tom_tat(d)
        return t_.loc["Top 5 (sau phí)", "loi_suat_nam_hoa"], t_.loc["Bình quân cả rổ", "loi_suat_nam_hoa"]
    a1, b1 = _so(tr_)
    a2, b2 = _so(ng_)
    st.caption(f"Trong mẫu, Top 5 sau phí {'cao hơn' if a1 > b1 else 'thấp hơn'} bình quân cả rổ ({pct(a1)} so với {pct(b1)} "
               f"năm hóa); ngoài mẫu {'cao hơn' if a2 > b2 else 'thấp hơn'} ({pct(a2)} so với {pct(b2)}). Kết luận về khả năng "
               f"dự báo dựa trên IC ngoài mẫu ({ic_v1['ic_tb']:+.3f}, t = {ic_v1['t_stat']:+.2f}), không dựa trên một đường "
               "lợi suất tích lũy, vì chênh lệch lợi suất có thể đến từ chế độ thị trường hoặc may rủi.")

    st.markdown("#### IC từng nhân tố")
    icn = bc["ic_nhan_to"]
    bang(pd.DataFrame([{"Nhân tố": TEN_NHAN_TO[k], "IC trung bình": round(bt.thong_ke_ic(icn[k])["ic_tb"], 3),
                        "t": round(bt.thong_ke_ic(icn[k])["t_stat"], 2),
                        "Tỷ lệ kỳ IC > 0": f"{bt.thong_ke_ic(icn[k])['ty_le_ic_duong'] * 100:.0f}%"} for k in NHAN_TO]))
    st.caption("Kiểm định 5 nhân tố cùng lúc thì xác suất có ít nhất một |t| > 2 chỉ do ngẫu nhiên khoảng 23%, nên các "
               "nhân tố có |t| xấp xỉ 2 chỉ là gợi ý.")
    with st.expander("Kế hoạch kiểm định đăng ký trước (docs/ke_hoach_kiem_dinh.md)"):
        p = config.GOC / "docs" / "ke_hoach_kiem_dinh.md"
        st.markdown(p.read_text(encoding="utf-8") if p.exists() else "Không tìm thấy tệp.")


# ======================= Trang: Dữ liệu =======================
def trang_chat_luong(du):
    st.markdown("## Chất lượng dữ liệu")
    st.caption("Nguyên tắc: không tự điền, không xóa dữ liệu bất thường để bảng trông đầy đủ. Dữ liệu thiếu để trống, "
               "bất thường được gắn cờ và công khai tại đây.")
    cl = bao_cao_chat_luong(du["stock"], du["lich"])
    html_md(ui.hang_kpi([ui.kpi("Số mã", f"{cl.shape[0]}"), ui.kpi("Số phiên (lịch sàn)", f"{len(du['lich'])}"),
                         ui.kpi("Phiên mới nhất", du["lich"][-1]),
                         ui.kpi("Tổng phiên thiếu", f"{int(cl['Phiên thiếu (so với lịch sàn)'].sum())}")]))
    bang(cl)
    st.markdown("""
**Bất thường đã phát hiện và cách xử lý**
- Giá lịch sử là giá đã điều chỉnh (có số lẻ) còn khối lượng/giá trị là số thực tế: lợi suất tính từ giá đóng cửa, thanh khoản tính bằng giá trị (VND).
- GVR từ 27/08/2026: tổng room ngoại bằng 0, room còn lại âm (khối ngoại sở hữu vượt giới hạn) → coi là hết room, có cảnh báo.
- MCH thiếu 5 phiên liên tiếp (18–24/12/2025), sau đó một phiên biến động vượt biên độ: lợi suất phiên ngay sau khoảng trống để trống.
- TCX, VPL niêm yết sau đầu kỳ: không chấm điểm nhân tố khi chưa đủ số phiên tối thiểu.
- Tổng hợp sàn: giá trị mua/bán của khối ngoại luôn bằng 0 dù khối lượng > 0 → chỉ dùng giá trị ròng.
- Room ngoại vẫn được gửi trong giờ nghỉ trưa: trạng thái "ngừng cập nhật" dựa trên sổ lệnh và lệnh khớp, không dựa trên room.
- Thiên lệch sống sót: backtest dùng danh sách VN30 hiện tại cho cả quá khứ.
""")
    st.markdown("#### Nhật ký thu thập dữ liệu ngày")
    bang(du["log"].sort_values("id", ascending=False))
    if DB_INTRADAY.exists():
        conn = ket_noi_intraday()
        dem = pd.read_sql_query("""SELECT substr(trading_time, 1, 10) AS ngay, COUNT(*) AS so_ban_ghi_so_lenh,
                                   COUNT(DISTINCT symbol) AS so_ma FROM quotes GROUP BY 1 ORDER BY 1 DESC""", conn)
        sk = pd.read_sql_query("SELECT * FROM stream_events ORDER BY rowid DESC LIMIT 40", conn)
        conn.close()
        st.markdown("#### Dữ liệu trong phiên đã ghi (WebSocket)")
        bang(dem)
        st.markdown("#### Nhật ký kết nối WebSocket")
        bang(sk)


# ======================= Trang: Phương pháp =======================
def trang_phuong_phap():
    st.markdown("## Phương pháp và giới hạn")
    st.markdown("""
**Nguồn dữ liệu:** SSI FastConnect API v3.
- REST: `securitiesSummary` (giá, thanh khoản, đặt mua/bán, khối ngoại), `securitiesSummary?index=VN30` (chỉ số VN30), `securitiesByBoard?index=VN30` (danh sách mã), `indexSummary?board=HOSE` (VNINDEX, độ rộng, khối ngoại ròng), `masterdata` (giá tham chiếu, trần, sàn).
- WebSocket: sổ lệnh 3 bước giá, lệnh khớp (bên mua/bán chủ động), room ngoại; lưu vào `data/intraday.db`.
- Gọi API tối đa khoảng 2 yêu cầu/giây; tự chờ khi bị giới hạn tần suất (429); dừng hẳn khi bị chặn (403).

**Phần nào thời gian thực, phần nào cập nhật cuối phiên**
- Thời gian thực (tự làm mới 3–10 giây): bảng giá, diễn biến bình quân VN30, giá và khối lượng theo phút, sổ lệnh, OBI, nhịp thanh khoản.
- Sau mỗi phiên: 5 nhân tố, điểm tổng hợp, dự báo rủi ro, nhận định trạng thái, backtest và kiểm định. Các mô hình này định nghĩa trên giá đóng cửa; tính giữa phiên sẽ cho kết quả sai định nghĩa.

**Múi giờ:** mọi thời điểm lưu và hiển thị theo giờ Việt Nam (UTC+7).

**Nhân tố và điểm:** chuẩn hóa z theo mặt cắt từng phiên, cắt ở ±3 (để một giá trị cực đoan không chi phối xếp hạng); điểm là trung bình có trọng số; chỉ dùng dữ liệu đến phiên t (kiểm thử tự động "không nhìn trước tương lai").

**Cơ sở các ngưỡng:** ADTV20 tối thiểu 10 tỷ đồng/phiên (ngưỡng nghiệp vụ: lệnh 1 tỷ đồng chỉ chiếm tối đa 10% giá trị giao dịch bình quân, hạn chế tác động giá; người dùng chỉnh được); cửa sổ phải có ≥ 75% số phiên mới tính nhân tố; mức cảnh báo rủi ro theo tam phân vị trong rổ; nhận định thị trường và cảnh báo OBI dùng phân vị của chính lịch sử dữ liệu (độ rộng: 60%/40%; |OBI|: 80%).

**Dự báo rủi ro:** EWMA λ = 0,94 (RiskMetrics) trên lợi suất ngày, quy ra năm; mức cảnh báo là tương đối trong rổ.

**Không nên dùng sản phẩm để:** ra quyết định mua/bán (điểm tổng hợp không dự báo được lợi suất); dự báo rủi ro tuyệt đối trong khủng hoảng (dữ liệu khoảng 18 tháng); giao dịch tần suất cao.

**Giới hạn khác:** thiên lệch sống sót; lãi suất phi rủi ro giả định bằng 0 khi tính Sharpe; nhịp thanh khoản giả định phân bổ đều trong phiên; VN30 trong phiên là bình quân giản đơn, không phải chỉ số chính thức; đăng nhập ở mức nguyên mẫu.

**Bảo mật:** key SSI đọc từ `.env` (không đưa lên GitHub) hoặc nhập trên web (chỉ giữ trong bộ nhớ); chỉ cần quyền dữ liệu; không dùng Private Key; không có chức năng đặt lệnh. Mật khẩu người dùng băm PBKDF2 kèm salt.

*Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.*
""")


# ======================= Chạy =======================
def main():
    dam_bao_co_du_lieu()
    khoi_tao_phien()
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
    tt_mac_dinh = tinh(mtime, tuple(config.BO_TRONG_SO["Cân bằng"].items()), config.NGUONG_ADTV_TOI_THIEU)
    trang_ds = {
        "Tổng quan": lambda: trang_tong_quan(du, tt, tt_mac_dinh),
        "Bảng giá": lambda: trang_bang_gia(du, tt),
        "Cổ phiếu": lambda: trang_chi_tiet(du, tt, tt_mac_dinh),
        "Bộ lọc": lambda: trang_bo_loc(du, tt),
        "Rủi ro": lambda: trang_rui_ro(du, tt_mac_dinh, bang_chung(mtime)),
        "Kiểm chứng": lambda: trang_kiem_chung(du, tt, bang_chung(mtime)),
        "Dữ liệu": lambda: trang_chat_luong(du),
        "Phương pháp": trang_phuong_phap,
        "Tài khoản & cài đặt": lambda: trang_tai_khoan(du),
    }
    ten_trang = list(trang_ds)
    tu_url = st.query_params.get("trang")
    try:
        khung = st.container(key="thanh_dieu_huong")
    except TypeError:                       # Streamlit cũ chưa hỗ trợ key cho container
        khung = st.container()
    with khung:
        trang = st.radio("Điều hướng", ten_trang, index=ten_trang.index(tu_url) if tu_url in ten_trang else 0,
                         horizontal=True, label_visibility="collapsed", key="trang_hien_tai")
    st.query_params["trang"] = trang        # giữ trang khi tải lại trình duyệt
    trang_ds[trang]()
    html_md('<div class="ghi-chu" style="margin-top:24px;border-top:1px solid #232937;padding-top:8px">'
            'VN30 Smart Screener · Đồ án Gói phần mềm ứng dụng cho tài chính 1 · Dữ liệu: SSI FastConnect API · '
            'Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.</div>')


main()
