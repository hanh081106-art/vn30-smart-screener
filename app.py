"""VN30 Smart Screener - giao diện web (Streamlit).

Chạy:  streamlit run app.py      (hoặc bấm đúp CHAY_WEB.bat)
Mọi bằng chứng trên web được TÍNH LẠI từ dữ liệu mới nhất mỗi lần mở, không chép số từ báo cáo.
"""
import os
import shutil
from datetime import datetime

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
from src.app.services import DichVuNen, gio_vn, trong_gio_giao_dich
from src.data import storage
from src.data.intraday import DB_INTRADAY, ket_noi_intraday
from src.finance import realtime as rt
from src.finance.factors import NHAN_TO, TEN_NHAN_TO
from src.finance.scoring import bang_xep_hang, giai_thich

st.set_page_config(page_title="VN30 Smart Screener", page_icon="📊", layout="wide",
                   initial_sidebar_state="expanded")
load_dotenv()

# Bảng màu đã kiểm định (dataviz reference palette): 3 màu phân loại đầu, cặp phân kỳ xanh-đỏ, màu trạng thái
MAU_1, MAU_2, MAU_3 = "#2a78d6", "#eb6834", "#1baf7a"
MAU_DUONG, MAU_AM, MAU_TRUNG_TINH = "#2a78d6", "#e34948", "#9a9993"
ICON_MUC = {"Cao": "🔴 Cao", "Trung bình": "🟡 Trung bình", "Thấp": "🟢 Thấp"}
NGAY_CHOT_H1 = "2026-11-24"


# ======================= Tiện ích hiển thị =======================
def ve(fig):
    fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), hovermode="x unified",
                      legend=dict(orientation="h", y=1.08, x=0))
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.15)", zerolinecolor="rgba(128,128,128,0.4)")
    try:
        st.plotly_chart(fig, width="stretch")
    except TypeError:
        st.plotly_chart(fig, use_container_width=True)


def bang(df, **kw):
    try:
        st.dataframe(df, width="stretch", hide_index=True, **kw)
    except TypeError:
        st.dataframe(df, use_container_width=True, hide_index=True, **kw)


def pct(x, so=2):
    return "—" if x is None or pd.isna(x) else f"{x * 100:+.{so}f}%"


def thoi_gian_file(p):
    return os.path.getmtime(p) if os.path.exists(p) else 0


# ======================= Dữ liệu =======================
def dam_bao_co_du_lieu():
    """Lần chạy đầu: nếu chưa có data/screener.db thì dùng bản dữ liệu mẫu (dữ liệu THẬT đã thu thập)."""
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
    conn.close()
    return du


@st.cache_data(show_spinner="Đang tính nhân tố và điểm…")
def tinh(_mtime, trong_so_items, nguong_adtv):
    du = tai_du_lieu(_mtime)
    tt = tinh_toan(du, dict(trong_so_items), nguong_adtv)
    return tt


@st.cache_data(show_spinner="Đang chạy kiểm chứng trên dữ liệu mới nhất…")
def bang_chung(_mtime):
    """Kiểm chứng với bộ trọng số MẶC ĐỊNH đã đặt trước ('Cân bằng')."""
    du = tai_du_lieu(_mtime)
    tt = tinh(_mtime, tuple(config.BO_TRONG_SO["Cân bằng"].items()), config.NGUONG_ADTV_TOI_THIEU)
    lich, close = du["lich"], tt["bang"]["close"]
    v1 = ev.bang_chung_v1(close, tt["kq"]["diem"], tt["chi_so"], lich)
    h2 = ev.bang_chung_h2(tt["nt"], lich)
    ic_ky = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], close, lich)
    diem_h3, trong_so_h3 = kd.diem_thich_ung(tt["kq"]["z"], ic_ky, lich)
    h3 = bt.chay_backtest(close, diem_h3, tt["chi_so"], lich)
    return {"v1": v1, "h2": h2, "h3": h3, "trong_so_h3": trong_so_h3, "ic_nhan_to": ic_ky}


@st.cache_data(ttl=300, show_spinner=False)
def bang_chung_h1(_mtime_intraday):
    if not DB_INTRADAY.exists():
        return {"so_ngay": 0, "so_moc": 0}
    conn = ket_noi_intraday()
    q = rt.doc_quotes(conn)
    conn.close()
    kq = rt.kiem_dinh_h1(q)
    if not q.empty:
        kq["nguong_obi"] = float(q["obi"].abs().quantile(0.8))     # ngưỡng cảnh báo có cơ sở thống kê
    return kq


def nguong_dot_bien_thanh_khoan(tt):
    """Ngưỡng 'thanh khoản đột biến' = phân vị 90% của tỷ số GT ngày / ADTV20 phiên trước (toàn bộ lịch sử)."""
    ty_so = (tt["bang"]["value"] / tt["nt"]["_adtv"].shift(1)).stack()
    return float(ty_so.quantile(0.9)) if len(ty_so) else 2.0


# ======================= Phiên làm việc =======================
def khoi_tao_phien():
    ss = st.session_state
    ss.setdefault("nguoi_dung", None)
    ss.setdefault("cai_dat", {"bo_trong_so": "Cân bằng",
                              "tuy_chinh": dict(config.BO_TRONG_SO["Cân bằng"]),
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
    if cd["bo_trong_so"] == "Tùy chỉnh":
        return cd["tuy_chinh"]
    return config.BO_TRONG_SO[cd["bo_trong_so"]]


# ======================= Thanh bên =======================
def thanh_ben(du):  # tài khoản, cài đặt, kết nối SSI
    ss = st.session_state
    st.sidebar.title("📊 VN30 Smart Screener")
    st.sidebar.caption("Chọn trang ở thanh điều hướng phía trên.")

    st.sidebar.divider()
    conn_u = auth.ket_noi_users()
    if ss["nguoi_dung"]:
        st.sidebar.success(f"🔐 Thành viên: **{ss['nguoi_dung']}**")
        if st.sidebar.button("Đăng xuất"):
            ss["nguoi_dung"] = None
            st.rerun()
    else:
        st.sidebar.info("👤 Bạn đang xem ở chế độ **Khách**, xem được đầy đủ mọi chức năng. "
                        "Đăng nhập chỉ để **lưu** cài đặt cá nhân.")
        with st.sidebar.expander("Đăng nhập / Đăng ký"):
            tab1, tab2 = st.tabs(["Đăng nhập", "Đăng ký"])
            with tab1, st.form("dang_nhap"):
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
            with tab2, st.form("dang_ky"):
                ten = st.text_input("Tên đăng nhập mới (3-30 ký tự, không dấu)")
                mk = st.text_input("Mật khẩu (≥ 6 ký tự)", type="password")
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

    # ---- Cài đặt cá nhân ----
    st.sidebar.divider()
    st.sidebar.subheader("⚙️ Cài đặt")
    cd = ss["cai_dat"]
    lua_chon = list(config.BO_TRONG_SO) + ["Tùy chỉnh"]
    cd["bo_trong_so"] = st.sidebar.selectbox("Bộ trọng số nhân tố", lua_chon,
                                             index=lua_chon.index(cd["bo_trong_so"]))
    if cd["bo_trong_so"] == "Tùy chỉnh":
        for k in NHAN_TO:
            cd["tuy_chinh"][k] = st.sidebar.slider(TEN_NHAN_TO[k], 0.0, 3.0, float(cd["tuy_chinh"].get(k, 1.0)), 0.5)
    cac_ma = sorted(du["stock"]["symbol"].unique())
    cd["theo_doi"] = st.sidebar.multiselect("Danh mục theo dõi", cac_ma,
                                            default=[m for m in cd["theo_doi"] if m in cac_ma])
    cd["nguong_adtv_ty"] = st.sidebar.number_input("Ngưỡng thanh khoản tối thiểu (tỷ/phiên)", 0.0, 500.0,
                                                   float(cd["nguong_adtv_ty"]), 5.0)
    if ss["nguoi_dung"]:
        if st.sidebar.button("💾 Lưu cài đặt vào tài khoản"):
            auth.luu_cai_dat(conn_u, ss["nguoi_dung"], cd)
            st.sidebar.success("Đã lưu.")
    else:
        st.sidebar.caption("Cài đặt của Khách mất khi đóng trình duyệt.")

    # ---- Kết nối SSI ----
    st.sidebar.divider()
    with st.sidebar.expander("🔑 Kết nối SSI (dữ liệu trực tiếp)", expanded=not ss["key"]):
        if os.getenv("SSI_API_KEY"):
            st.caption("Đang dùng key trong file .env trên máy này.")
        else:
            st.caption("Nhập API Key/Secret tạo tại developers.ssi.com.vn (chỉ cần quyền dữ liệu). "
                       "Key chỉ giữ trong bộ nhớ khi web đang mở, KHÔNG lưu xuống ổ đĩa.")
            k = st.text_input("API Key", type="password", value=ss["key"])
            s = st.text_input("API Secret", type="password", value=ss["secret"])
            if st.button("Kết nối"):
                ss["key"], ss["secret"] = k.strip(), s.strip()
                st.rerun()


# ======================= Thanh trạng thái =======================
@st.fragment(run_every=10)
def thanh_trang_thai(du, dv):
    phien = du["lich"][-1] if du["lich"] else "—"
    bay_gio = gio_vn().strftime("%H:%M:%S %d/%m/%Y")
    if dv is None:
        st.warning(f"🟡 **Chế độ dữ liệu đã lưu**: chưa có key SSI nên không cập nhật trực tiếp. "
                   f"Dữ liệu đến phiên **{phien}**. Giờ hiện tại: {bay_gio} (giờ VN).")
        return
    cn, sm = dv.cap_nhat, dv.stream
    if cn["trang_thai"] == "lỗi":
        st.error(f"🔴 **Không cập nhật được dữ liệu ngày**: {cn['thong_bao']}. "
                 f"Đang hiển thị dữ liệu đến phiên **{phien}**.")
    elif cn["trang_thai"] == "đang cập nhật":
        st.info(f"🔄 {cn['thong_bao']} Đang hiển thị dữ liệu đến phiên **{phien}**.")
    biet_stream = {"connected": "🟢 Trực tiếp", "reconnected": "🟢 Trực tiếp (đã kết nối lại)",
                   "disconnected": "🔴 Mất kết nối, đang thử lại", "failed": "🔴 Kết nối thất bại",
                   "lỗi": "🔴 Lỗi WebSocket", "ngoài giờ giao dịch": "⚪ Ngoài giờ giao dịch"}
    nhan = biet_stream.get(sm["trang_thai"], f"⚪ {sm['trang_thai']}")
    cuoi = dv.bo_ghi.lan_cuoi_nhan[11:19] if dv.bo_ghi and dv.bo_ghi.lan_cuoi_nhan else "—"
    st.caption(f"**{nhan}** · thông điệp cuối: {cuoi} · Dữ liệu ngày đến phiên **{phien}** "
               f"({cn['thong_bao'] or cn['trang_thai']}) · Giờ VN: {bay_gio}")
    if sm["trang_thai"] in ("lỗi", "failed"):
        st.caption(f"Chi tiết lỗi: {sm['thong_bao']}")
    # Khi luồng nền vừa cập nhật xong dữ liệu ngày -> tải lại toàn trang với dữ liệu mới
    if dv.so_lan_cap_nhat_xong != st.session_state["lan_cap_nhat_da_thay"]:
        st.session_state["lan_cap_nhat_da_thay"] = dv.so_lan_cap_nhat_xong
        st.rerun()


# ======================= Các trang =======================
def trang_tong_quan(du, tt, tt_mac_dinh):
    st.header("🏠 Tổng quan thị trường")
    st.markdown("**VN30 Smart Screener** giúp **nhà đầu tư cá nhân** theo dõi 30 cổ phiếu lớn nhất HOSE "
                "qua 5 nhân tố tài chính, **cảnh báo rủi ro tuần tới** (đã kiểm chứng) và áp lực mua/bán "
                "trong phiên theo thời gian thực. *Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.*")
    m = du["market"]
    if len(m) < 50:
        st.warning("Chưa đủ dữ liệu tổng hợp thị trường (cần ≥ 50 phiên).")
        return
    nd = nhan_dinh(m, tt["bang"]["close"], tt["nt"]["_ret"])

    # ---------- Nhận định trạng thái ----------
    hop = {"Tích cực": st.success, "Tiêu cực": st.error, "Trung tính": st.warning}[nd["ket_luan"]]
    hop(f"### Trạng thái thị trường phiên {nd['ngay']}: **{nd['ket_luan']}** (điểm {nd['diem']:+d} / 4)")
    with st.container(border=True):
        for ten, diem, mo_ta in nd["tin_hieu"]:
            icon = "🟢" if diem > 0 else ("🔴" if diem < 0 else "⚪")
            st.markdown(f"{icon} **{ten}:** {mo_ta}")
        st.markdown(f"ℹ️ **Thanh khoản:** {nd['thanh_khoan']}")
        rr = nd["rui_ro_ro"]
        st.markdown(f"⚠️ **Rủi ro chung rổ VN30:** biến động dự báo bình quân {rr['gia_tri'] * 100:.1f}%/năm, "
                    f"cao hơn {rr['phan_vi']:.0f}% số phiên trong lịch sử "
                    f"({'thị trường đang biến động mạnh' if rr['phan_vi'] >= 70 else 'mức biến động bình thường' if rr['phan_vi'] > 30 else 'thị trường đang khá yên'}).")
        st.caption("Quy tắc: mỗi tín hiệu +1 (🟢) / −1 (🔴) / 0 (⚪); tổng ≥ +2 → Tích cực, ≤ −2 → Tiêu cực. "
                   "Độ rộng tính điểm khi tỷ lệ mã tăng cao hơn 60% hoặc thấp hơn 40% số phiên lịch sử (phân vị). "
                   "Đây là MÔ TẢ trạng thái, không phải dự báo.")

    # ---------- Chỉ số chính ----------
    cuoi, idx = m.iloc[-1], du["index"]
    c = st.columns(5)
    c[0].metric(f"VNINDEX ({cuoi['trading_date']})", f"{cuoi['index_value']:,.2f}", f"{cuoi['index_change_pct']:+.2f}%")
    if len(idx) >= 2:
        c[1].metric("Chỉ số VN30", f"{idx['close'].iloc[-1]:,.2f}", pct(idx['close'].iloc[-1] / idx['close'].iloc[-2] - 1))
    c[2].metric("Độ rộng HOSE (tăng / giảm)", f"{cuoi['advances']:.0f} / {cuoi['declines']:.0f}",
                f"{cuoi['unchanged']:.0f} đứng giá", delta_color="off")
    c[3].metric("Khối ngoại ròng HOSE", f"{cuoi['foreign_net_value'] / 1e9:+,.0f} tỷ")
    tb20 = m["match_value"].tail(21).iloc[:-1].mean()
    c[4].metric("GT khớp lệnh HOSE", f"{cuoi['match_value'] / 1e9:,.0f} tỷ",
                f"{(cuoi['match_value'] / tb20 - 1) * 100:+.0f}% so với TB 20 phiên", delta_color="off")

    # ---------- Lối tắt tới phần phân tích ----------
    rr_bang = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
    bx = bang_xep_hang(tt["nt"], tt["kq"], du["lich"][-1])
    ls = (tt["bang"]["close"].iloc[-1] / tt["bang"]["close"].iloc[-2] - 1).dropna().sort_values()
    k = st.columns(3)
    with k[0], st.container(border=True):
        st.markdown("**⚠️ Rủi ro dự báo cao nhất tuần tới**")
        st.markdown(" · ".join(f"**{ma}** {v * 100:.0f}%" for ma, v in rr_bang["rui_ro_du_bao_nam"].head(5).items()))
        st.caption("Biến động năm hóa dự báo (EWMA). Chi tiết & độ tin cậy: trang ⚠️ Cảnh báo rủi ro.")
    with k[1], st.container(border=True):
        st.markdown("**🏆 Điểm đa nhân tố cao nhất**")
        st.markdown(" · ".join(f"**{ma}** {v:+.2f}" for ma, v in bx["diem"].dropna().head(5).items()))
        st.caption("Mô tả trạng thái, không dự báo lợi suất. Chi tiết: trang 🏆 Bộ lọc.")
    with k[2], st.container(border=True):
        st.markdown(f"**📈 Biến động mạnh nhất VN30 phiên {du['lich'][-1]}**")
        st.markdown("Tăng: " + " · ".join(f"**{ma}** {v * 100:+.1f}%" for ma, v in ls.tail(3)[::-1].items()))
        st.markdown("Giảm: " + " · ".join(f"**{ma}** {v * 100:+.1f}%" for ma, v in ls.head(3).items()))

    # ---------- Biểu đồ ----------
    khoang = st.radio("Khoảng thời gian", ["1 tháng", "3 tháng", "6 tháng", "1 năm", "Tất cả"], index=2, horizontal=True)
    so_phien = {"1 tháng": 21, "3 tháng": 63, "6 tháng": 126, "1 năm": 250, "Tất cả": len(m)}[khoang]
    m = m.assign(ma20=m["index_value"].rolling(20).mean(), ma50=m["index_value"].rolling(50).mean(),
                 rong=m["advances"] - m["declines"])
    m["rong_tb5"] = m["rong"].rolling(5).mean()
    mm = m.tail(so_phien)
    trai, phai = st.columns(2)
    with trai:
        fig = go.Figure()
        for cot, ten, mau, rong in [("index_value", "VNINDEX", MAU_1, 2), ("ma20", "TB 20 phiên", MAU_2, 1.5),
                                    ("ma50", "TB 50 phiên", MAU_3, 1.5)]:
            fig.add_trace(go.Scatter(x=mm["trading_date"], y=mm[cot], mode="lines", name=ten,
                                     line=dict(color=mau, width=rong), hovertemplate=ten + ": %{y:,.0f}<extra></extra>"))
        fig.update_layout(title="VNINDEX và đường trung bình 20 / 50 phiên")
        ve(fig)
    with phai:
        gt = mm["foreign_net_value"] / 1e9
        fig = go.Figure(go.Bar(x=mm["trading_date"], y=gt, marker_color=np.where(gt >= 0, MAU_DUONG, MAU_AM),
                               hovertemplate="%{x}: %{y:+,.0f} tỷ<extra></extra>", name="Khối ngoại ròng"))
        fig.update_layout(title="Khối ngoại mua ròng trên HOSE (tỷ đồng; xanh = mua ròng, đỏ = bán ròng)")
        ve(fig)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=mm["trading_date"], y=mm["rong"], name="Tăng − Giảm (từng phiên)",
                         marker_color=np.where(mm["rong"] >= 0, MAU_DUONG, MAU_AM), opacity=0.55,
                         hovertemplate="%{x}: %{y:+.0f} mã<extra></extra>"))
    fig.add_trace(go.Scatter(x=mm["trading_date"], y=mm["rong_tb5"], mode="lines", name="Trung bình 5 phiên",
                             line=dict(color=MAU_TRUNG_TINH, width=2), hovertemplate="TB 5 phiên: %{y:+.0f}<extra></extra>"))
    fig.update_layout(title="Độ rộng thị trường HOSE: số mã tăng trừ số mã giảm", height=320)
    ve(fig)


def trang_chi_tiet(du, tt, tt_mac_dinh):
    st.header("🔎 Chi tiết cổ phiếu")
    ten = du["universe"].set_index("symbol")
    cac_ma = sorted(du["stock"]["symbol"].unique())
    theo_doi = st.session_state["cai_dat"]["theo_doi"]
    mac_dinh = theo_doi[0] if theo_doi else cac_ma[0]
    ma = st.selectbox("Chọn mã", cac_ma, index=cac_ma.index(mac_dinh))
    if ma in ten.index:
        st.markdown(f"**{ten.loc[ma, 'company_name'] or ma}** · Ngành: {ten.loc[ma, 'icb_name'] or '—'}")
    s = du["stock"][du["stock"]["symbol"] == ma].sort_values("trading_date")
    if s.empty:
        st.warning("Không có dữ liệu cho mã này.")
        return
    ngay = du["lich"][-1]
    bx = bang_xep_hang(tt["nt"], tt["kq"], ngay)
    rr = ev.du_bao_rui_ro(tt_mac_dinh["nt"])
    cuoi = s.iloc[-1]
    truoc = s.iloc[-2] if len(s) > 1 else cuoi
    c = st.columns(6)
    c[0].metric(f"Giá đóng cửa ({cuoi['trading_date']})", f"{cuoi['close']:,.0f}", pct(cuoi["close"] / truoc["close"] - 1))
    c[1].metric("GT khớp phiên", f"{cuoi['match_value'] / 1e9:,.0f} tỷ")
    c[2].metric("ADTV20", f"{bx.loc[ma, 'adtv20_ty']:,.0f} tỷ" if ma in bx.index and pd.notna(bx.loc[ma, "adtv20_ty"]) else "—")
    room = bx.loc[ma, "room_con_lai"] if ma in bx.index else np.nan
    c[3].metric("Room ngoại còn lại", "—" if pd.isna(room) else f"{room * 100:.1f}%")
    if ma in rr.index:
        c[4].metric("Rủi ro dự báo tuần tới", f"{rr.loc[ma, 'rui_ro_du_bao_nam'] * 100:.1f}%/năm",
                    ICON_MUC[rr.loc[ma, "muc"]], delta_color="off")
    if ma in bx.index and pd.notna(bx.loc[ma, "diem"]):
        c[5].metric("Hạng đa nhân tố", f"{bx.loc[ma, 'hang']:.0f}/{bx['diem'].notna().sum()}", f"điểm {bx.loc[ma, 'diem']:+.2f}",
                    delta_color="off")
    if ma in bx.index and bx.loc[ma, "ghi_chu"]:
        st.warning(bx.loc[ma, "ghi_chu"])

    khoang = st.radio("Khoảng thời gian", ["1 tháng", "3 tháng", "6 tháng", "1 năm", "Tất cả"], index=2,
                      horizontal=True, key="khoang_ct")
    so_phien = {"1 tháng": 21, "3 tháng": 63, "6 tháng": 126, "1 năm": 250, "Tất cả": len(s)}[khoang]
    s = s.assign(tb20=s["close"].rolling(20, min_periods=15).mean(),
                 fnet=(s["foreign_buy_value"] - s["foreign_sell_value"]) / 1e9)
    ss = s.tail(so_phien)
    trai, phai = st.columns(2)
    with trai:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=ss["trading_date"], y=ss["close"], mode="lines", name="Giá đóng cửa",
                                 line=dict(color=MAU_1, width=2), hovertemplate="%{x}: %{y:,.0f}<extra></extra>"))
        fig.add_trace(go.Scatter(x=ss["trading_date"], y=ss["tb20"], mode="lines", name="TB 20 phiên",
                                 line=dict(color=MAU_2, width=1.5), hovertemplate="TB20: %{y:,.0f}<extra></extra>"))
        fig.update_layout(title=f"{ma}: giá đóng cửa (đã điều chỉnh) và TB 20 phiên")
        ve(fig)
    with phai:
        fig = go.Figure(go.Bar(x=ss["trading_date"], y=ss["match_value"] / 1e9, marker_color=MAU_1,
                               hovertemplate="%{x}: %{y:,.0f} tỷ<extra></extra>"))
        fig.update_layout(title=f"{ma}: giá trị khớp lệnh (tỷ đồng)")
        ve(fig)
    trai, phai = st.columns(2)
    with trai:
        fig = go.Figure(go.Bar(x=ss["trading_date"], y=ss["fnet"],
                               marker_color=np.where(ss["fnet"].fillna(0) >= 0, MAU_DUONG, MAU_AM),
                               hovertemplate="%{x}: %{y:+,.1f} tỷ<extra></extra>"))
        fig.update_layout(title=f"{ma}: khối ngoại mua ròng (tỷ; trống = SSI không có dữ liệu)")
        ve(fig)
    with phai:
        if ma in bx.index:
            dong = bx.loc[ma]
            z = [dong[f"z_{k}"] for k in NHAN_TO]
            nhan = [TEN_NHAN_TO[k].split(" (")[0] for k in NHAN_TO]
            fig = go.Figure(go.Bar(x=z, y=nhan, orientation="h",
                                   marker_color=[MAU_DUONG if (v or 0) >= 0 else MAU_AM for v in z],
                                   hovertemplate="%{y}: z = %{x:+.2f}<extra></extra>"))
            fig.add_vline(x=0, line_color=MAU_TRUNG_TINH)
            fig.update_layout(title=f"{ma}: điểm z 5 nhân tố so với rổ VN30 (phiên {ngay})", xaxis=dict(range=[-3.2, 3.2]))
            ve(fig)
            st.markdown(giai_thich(dong))
    hang_ls = tt["kq"]["diem"].rank(axis=1, ascending=False)[ma].dropna().tail(so_phien)
    if not hang_ls.empty:
        fig = go.Figure(go.Scatter(x=hang_ls.index, y=hang_ls.values, mode="lines", line=dict(color=MAU_1, width=2),
                                   hovertemplate="%{x}: hạng %{y:.0f}<extra></extra>"))
        fig.update_layout(title=f"{ma}: thứ hạng đa nhân tố theo thời gian (1 = cao nhất)", height=280,
                          yaxis=dict(autorange="reversed"))
        ve(fig)


def trang_rui_ro(du, tt, bc):
    st.header("⚠️ Cảnh báo rủi ro tuần tới")
    st.markdown("Dự báo **mức biến động giá của tuần tới** cho từng mã bằng mô hình EWMA (λ = 0,94, chuẩn "
                "RiskMetrics). Cơ sở: biến động có tính **tập trung theo cụm**. Tuần này dao động mạnh thì "
                "tuần sau thường cũng mạnh, nên rủi ro dự báo được dù lợi suất thì không.")
    h2 = bc["h2"]
    with st.container(border=True):
        st.markdown("##### ✅ Độ tin cậy đã kiểm chứng (tính lại trên dữ liệu mới nhất)")
        c = st.columns(4)
        c[0].metric("IC ngoài mẫu", f"{h2['ic_ngoai_mau']:+.3f}", f"t = {h2['t_ngoai_mau']:.1f}", delta_color="off")
        c[1].metric("Số tuần dự báo đúng chiều", f"{h2['so_tuan_dung_chieu']}/{h2['so_tuan_ngoai_mau']}")
        c[2].metric("Trúng Top 5 rủi ro nhất", f"{h2['trung_top5']:.1f}/5 mã",
                    f"ngẫu nhiên chỉ {h2['ngau_nhien_top5']:.1f}", delta_color="off")
        c[3].metric("IC trong mẫu", f"{h2['ic_trong_mau']:+.3f}")
        st.caption("IC = tương quan hạng giữa rủi ro dự báo và rủi ro thực tế 5 phiên sau. "
                   "'Ngoài mẫu' = 1/3 thời gian gần nhất, không dùng khi thiết kế. Kế hoạch kiểm định (H2) được "
                   "đăng ký trước ngày 17/11/2026 - xem trang 🔬 Kiểm chứng.")

    rr = ev.du_bao_rui_ro(tt["nt"])
    ten = du["universe"].set_index("symbol")
    df = pd.DataFrame({
        "Mã": rr.index,
        "Công ty": ten.reindex(rr.index)["company_name"].values,
        "Mức cảnh báo": rr["muc"].map(ICON_MUC).values,
        "Rủi ro dự báo (năm hóa)": (rr["rui_ro_du_bao_nam"] * 100).values,
        "Biến động 20 phiên qua (năm hóa)": (rr["vol20_nam"] * 100).values,
        "Theo dõi": ["⭐" if m in st.session_state["cai_dat"]["theo_doi"] else "" for m in rr.index],
    })
    if st.toggle("Chỉ hiện danh mục theo dõi", value=False) and st.session_state["cai_dat"]["theo_doi"]:
        df = df[df["Theo dõi"] == "⭐"]
    st.markdown(f"**Dự báo cho tuần sau phiên {rr.attrs['ngay']}.** Mức cảnh báo là **tương đối trong rổ VN30** "
                "(1/3 cao nhất = Cao).")
    bang(df, column_config={
        "Rủi ro dự báo (năm hóa)": st.column_config.NumberColumn(format="%.1f%%"),
        "Biến động 20 phiên qua (năm hóa)": st.column_config.NumberColumn(format="%.1f%%")})

    ct = h2["chi_tiet"]
    n_trong = len(h2["trong_mau"])
    fig = go.Figure(go.Bar(x=ct["ngay_tin_hieu"], y=ct["ic_ewma"], marker_color=MAU_1, name="IC",
                           hovertemplate="Tuần bắt đầu %{x}: IC = %{y:.2f}<extra></extra>"))
    if n_trong < len(ct):
        fig.add_vrect(x0=ct["ngay_tin_hieu"].iloc[n_trong], x1=ct["ngay_tin_hieu"].iloc[-1],
                      fillcolor="rgba(128,128,128,0.12)", line_width=0, annotation_text="Ngoài mẫu")
    fig.add_hline(y=0, line_color=MAU_TRUNG_TINH)
    fig.update_layout(title="Lịch sử độ chính xác: IC của dự báo rủi ro từng tuần (cột dương = dự báo đúng chiều)",
                      height=320)
    ve(fig)


def trang_bo_loc(du, tt):
    st.header("🏆 Bộ lọc đa nhân tố VN30")
    st.info("ℹ️ Bảng này **mô tả trạng thái hiện tại** của từng mã theo 5 nhân tố. Kiểm định trên 72 tuần cho thấy "
            "điểm tổng hợp **không dự báo được lợi suất tuần sau** (IC ≈ 0, xem 🔬 Kiểm chứng). "
            "Hãy dùng để sàng lọc và hiểu cổ phiếu, không dùng như tín hiệu mua/bán.")
    lich_co_diem = [d for d in du["lich"] if tt["kq"]["diem"].loc[d].notna().any()]
    ngay = st.select_slider("Phiên", options=lich_co_diem, value=lich_co_diem[-1])
    bx = bang_xep_hang(tt["nt"], tt["kq"], ngay)
    ten = du["universe"].set_index("symbol")
    hien = pd.DataFrame({
        "Hạng": bx["hang"].values, "Mã": bx.index,
        "Ngành": ten.reindex(bx.index)["icb_name"].values,
        "Điểm": bx["diem"].round(2).values,
        **{TEN_NHAN_TO[k].split(" (")[0]: bx[f"z_{k}"].round(2).values for k in NHAN_TO},
        "LS 20 phiên": (bx["loi_suat_20p"] * 100).values,
        "ADTV20 (tỷ)": bx["adtv20_ty"].values,
        "Room ngoại còn": (bx["room_con_lai"] * 100).values,
        "Ghi chú": bx["ghi_chu"].values,
        "⭐": ["⭐" if m in st.session_state["cai_dat"]["theo_doi"] else "" for m in bx.index],
    })
    st.caption(f"Bộ trọng số: **{st.session_state['cai_dat']['bo_trong_so']}** · các cột nhân tố là điểm z "
               "(so với các mã khác cùng phiên; nhân tố rủi ro đã đổi dấu: biến động thấp → điểm cao).")
    bang(hien, column_config={
        "Điểm": st.column_config.ProgressColumn(min_value=-2, max_value=2, format="%.2f"),
        "LS 20 phiên": st.column_config.NumberColumn(format="%.1f%%"),
        "ADTV20 (tỷ)": st.column_config.NumberColumn(format="%.0f"),
        "Room ngoại còn": st.column_config.NumberColumn(format="%.0f%%")})

    d = bx["diem"].dropna().sort_values()
    fig = go.Figure(go.Bar(x=d.values, y=d.index, orientation="h",
                           marker_color=np.where(d.values >= 0, MAU_DUONG, MAU_AM),
                           hovertemplate="%{y}: điểm %{x:+.2f}<extra></extra>"))
    fig.add_vline(x=0, line_color=MAU_TRUNG_TINH)
    fig.update_layout(title=f"Điểm tổng hợp phiên {ngay} (xanh = trên trung bình rổ, đỏ = dưới)",
                      height=max(400, 22 * len(d)))
    ve(fig)
    st.caption("Xem phân tích riêng từng mã ở trang 🔎 Chi tiết cổ phiếu.")
    with st.expander("Định nghĩa 5 nhân tố"):
        st.markdown("""
| Nhân tố | Công thức | Ý nghĩa |
|---|---|---|
| Động lượng điều chỉnh rủi ro | Lợi suất 20 phiên ÷ (độ lệch chuẩn ngày × √20) | Xu hướng giá đã trừ yếu tố "biến động mạnh" |
| Thanh khoản | log(giá trị giao dịch bình quân 20 phiên) | Dễ mua/bán, chi phí tác động giá thấp |
| Dòng tiền khối ngoại | Mua ròng bình quân 10 phiên ÷ ADTV20 | Tỷ trọng giao dịch khối ngoại hấp thụ ròng |
| Mất cân bằng cung cầu | (KL đặt mua − KL đặt bán) ÷ tổng, TB 5 phiên | Áp lực mua so với bán |
| Rủi ro | Độ lệch chuẩn lợi suất 20 phiên × √250 | Biến động thấp được điểm cao |
""")


@st.fragment(run_every=5)
def khu_truc_tiep(du, tt, dv):
    hom_nay = gio_vn().strftime("%Y-%m-%d")
    if not DB_INTRADAY.exists():
        st.info("Chưa có dữ liệu trong phiên. " + ("Web sẽ tự ghi khi vào giờ giao dịch." if dv else
                                                   "Cần kết nối SSI (thanh bên trái) để nhận dữ liệu trực tiếp."))
        return
    conn = ket_noi_intraday()
    q = rt.doc_quotes(conn, tu_ngay=hom_nay)
    t = rt.doc_trades(conn, tu_ngay=hom_nay)
    conn.close()
    if q.empty and t.empty:
        trang_thai = "đang trong giờ giao dịch, chờ dữ liệu…" if trong_gio_giao_dich() else "ngoài giờ giao dịch"
        st.info(f"Hôm nay ({hom_nay}) chưa có dữ liệu trong phiên: {trang_thai}. "
                + ("" if dv else "Chưa kết nối SSI nên web không nhận được dữ liệu trực tiếp."))
        return
    s = du["stock"]
    tham_chieu = s[s["trading_date"] < hom_nay].sort_values("trading_date").groupby("symbol")["close"].last()
    adtv = tt["nt"]["_adtv"].iloc[-1]
    bay_gio = gio_vn()
    df = rt.trang_thai_trong_phien(q, t, adtv, tham_chieu, bay_gio)
    h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY))
    nguong_obi = h1.get("nguong_obi", 0.5)
    nguong_tk = nguong_dot_bien_thanh_khoan(tt)
    canh_bao = []
    for ma, r in df.iterrows():
        g = []
        if pd.notna(r.get("obi")) and r["obi"] >= nguong_obi:
            g.append("🟦 Áp lực mua mạnh")
        if pd.notna(r.get("obi")) and r["obi"] <= -nguong_obi:
            g.append("🟥 Áp lực bán mạnh")
        if pd.notna(r.get("nhip_thanh_khoan")) and r["nhip_thanh_khoan"] >= nguong_tk:
            g.append("⚡ Thanh khoản đột biến")
        canh_bao.append(" ".join(g))
    df["canh_bao"] = canh_bao
    cuoi = max([x for x in [q["ts"].max() if not q.empty else None, t["ts"].max() if not t.empty else None] if x is not None])
    tre = (bay_gio - cuoi.to_pydatetime()).total_seconds()
    st.caption(f"Cập nhật mỗi 5 giây · dữ liệu mới nhất lúc **{cuoi.strftime('%H:%M:%S')}** "
               f"({'trễ ' + str(int(tre)) + ' giây' if tre < 3600 else 'không còn cập nhật'}) · "
               f"đã qua {df.attrs.get('ty_le_thoi_gian', 0) * 100:.0f}% thời gian giao dịch")
    if tre > 120 and trong_gio_giao_dich():
        st.error("🔴 Dữ liệu trong phiên đã ngừng cập nhật hơn 2 phút. Các số dưới đây KHÔNG phải trạng thái hiện tại.")
    hien = pd.DataFrame({
        "Mã": df.index, "Giá": df.get("gia"), "% so tham chiếu": df.get("thay_doi_pct"),
        "OBI (−1 bán … +1 mua)": df.get("obi"), "Tỷ lệ mua chủ động": df.get("ty_le_mua_chu_dong"),
        "Chênh lệch giá (bps)": df.get("spread_bps"), "GT khớp (tỷ)": df.get("gt_khop_ty"),
        "Nhịp thanh khoản (x kỳ vọng)": df.get("nhip_thanh_khoan"), "Cảnh báo": df["canh_bao"],
    }).sort_values("OBI (−1 bán … +1 mua)", ascending=False)
    bang(hien, column_config={
        "Giá": st.column_config.NumberColumn(format="%,.0f"),
        "% so tham chiếu": st.column_config.NumberColumn(format="%+.2f%%"),
        "OBI (−1 bán … +1 mua)": st.column_config.ProgressColumn(min_value=-1, max_value=1, format="%+.2f"),
        "Tỷ lệ mua chủ động": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.0f%%"),
        "Chênh lệch giá (bps)": st.column_config.NumberColumn(format="%.1f"),
        "GT khớp (tỷ)": st.column_config.NumberColumn(format="%.1f"),
        "Nhịp thanh khoản (x kỳ vọng)": st.column_config.NumberColumn(format="%.2f")})
    st.caption(f"Ngưỡng cảnh báo có cơ sở thống kê: |OBI| ≥ {nguong_obi:.2f} (phân vị 80% của |OBI| trên toàn bộ dữ "
               f"liệu đã ghi); nhịp thanh khoản ≥ {nguong_tk:.2f} lần (phân vị 90% của GT ngày ÷ ADTV20 trong lịch sử). "
               "Nhịp thanh khoản giả định phân bổ đều theo thời gian (thực tế thường cao đầu/cuối phiên).")
    if not q.empty:
        ma = st.selectbox("Biểu đồ áp lực mua/bán theo phút", sorted(q["symbol"].unique()), key="ma_obi")
        chuoi = rt.chuoi_obi_theo_phut(q[q["symbol"] == ma])
        trai, phai = st.columns(2)
        with trai:
            fig = go.Figure(go.Bar(x=chuoi["ts"], y=chuoi["obi"],
                                   marker_color=np.where(chuoi["obi"] >= 0, MAU_DUONG, MAU_AM),
                                   hovertemplate="%{x|%H:%M}: OBI %{y:+.2f}<extra></extra>"))
            fig.update_layout(title=f"{ma}: mất cân bằng sổ lệnh cuối mỗi phút", height=300, yaxis=dict(range=[-1, 1]))
            ve(fig)
        with phai:
            fig = go.Figure(go.Scatter(x=chuoi["ts"], y=chuoi["mid"], mode="lines", line=dict(color=MAU_1, width=2),
                                       hovertemplate="%{x|%H:%M}: %{y:,.0f}<extra></extra>"))
            fig.update_layout(title=f"{ma}: giá giữa (trung bình giá mua/bán tốt nhất)", height=300)
            ve(fig)


def trang_trong_phien(du, tt, dv):
    st.header("⚡ Trong phiên: thời gian thực")
    st.markdown("Dữ liệu từ **WebSocket SSI**: sổ lệnh 3 mức giá, từng lệnh khớp (bên mua/bán chủ động), room "
                "khối ngoại. Web **tự lưu** mọi thông điệp vào cơ sở dữ liệu trong giờ giao dịch.")
    khu_truc_tiep(du, tt, dv)
    h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY))
    with st.container(border=True):
        st.markdown("##### 🔬 Bằng chứng H1: mất cân bằng sổ lệnh có dự báo được giá 5 phút tới? (tự cập nhật)")
        if gio_vn().strftime("%Y-%m-%d") <= NGAY_CHOT_H1:
            st.caption(f"Theo kế hoạch đăng ký trước, kết quả chính thức chốt ngày {NGAY_CHOT_H1}. Số liệu dưới đây "
                       "cập nhật liên tục khi có thêm dữ liệu và có thể thay đổi.")
        if h1.get("so_moc", 0) < 30:
            st.info(f"Đang thu thập dữ liệu: {h1.get('so_ngay', 0)} phiên, {h1.get('so_moc', 0)} mốc 5 phút hợp lệ. "
                    "Chưa đủ để kết luận.")
        else:
            c = st.columns(4)
            c[0].metric("Số phiên / mốc 5 phút", f"{h1['so_ngay']} / {h1['so_moc']}")
            c[1].metric("IC trung bình", f"{h1['ic_tb']:+.3f}", f"t = {h1['t_stat']:.2f}", delta_color="off")
            c[2].metric("Tỷ lệ phiên có IC > 0", f"{h1['ty_le_ngay_ic_duong'] * 100:.0f}%")
            c[3].metric("Kết luận (t ≥ 2 và ≥ 60% phiên)", "✅ ĐẠT" if h1["dat"] else "❌ CHƯA ĐẠT")
            st.markdown(f"Ý nghĩa kinh tế: nhóm 20% OBI cao nhất có giá giữa 5 phút sau cao hơn nhóm 20% thấp nhất "
                        f"**{h1['chenh_cao_thap_bps']:+.1f} bps**, so với nửa chênh lệch giá mua-bán "
                        f"**{h1['nua_spread_bps']:.1f} bps**. "
                        + ("Chênh lệch **nhỏ hơn** chi phí vượt chênh lệch giá, nên dự báo được về thống kê nhưng khó "
                           "giao dịch có lãi." if h1["chenh_cao_thap_bps"] < h1["nua_spread_bps"] else
                           "Chênh lệch lớn hơn nửa spread (chưa tính phí, thuế)."))


def trang_kiem_chung(du, tt, bc):
    st.header("🔬 Kiểm chứng")
    st.markdown("Mọi kết quả dưới đây được **tính lại trên dữ liệu mới nhất** mỗi khi mở web. Cả kết quả không đạt "
                "cũng được công bố.")
    v1 = bc["v1"]
    h2 = bc["h2"]
    h3 = bc["h3"]
    h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY))
    ic_v1_nm = v1["ngoai_mau"].attrs["ic"]
    ic_h3 = bt.thong_ke_ic(h3["ic"]) if not h3.empty else {"ic_tb": np.nan, "t_stat": np.nan}
    tom = pd.DataFrame([
        {"Kiểm định": "V1: Điểm 5 nhân tố dự báo lợi suất tuần sau", "Dữ liệu": "Ngày, ngoài mẫu",
         "Kết quả": f"IC {ic_v1_nm['ic_tb']:+.3f}, t = {ic_v1_nm['t_stat']:+.2f}",
         "Kết luận": "✅ ĐẠT" if ic_v1_nm["ic_tb"] > 0 and ic_v1_nm["t_stat"] >= 2 else "❌ KHÔNG ĐẠT"},
        {"Kiểm định": "H1: Mất cân bằng sổ lệnh dự báo giá 5 phút tới", "Dữ liệu": "Trong phiên (WebSocket)",
         "Kết quả": (f"IC {h1['ic_tb']:+.3f}, t = {h1['t_stat']:+.2f} ({h1['so_ngay']} phiên)"
                     if h1.get("so_moc", 0) >= 30 else "Đang thu thập dữ liệu"),
         "Kết luận": ("✅ ĐẠT" if h1.get("dat") else "❌ CHƯA ĐẠT") if h1.get("so_moc", 0) >= 30 else "⏳"},
        {"Kiểm định": "H2: Rủi ro (biến động) dự báo được", "Dữ liệu": "Ngày, ngoài mẫu",
         "Kết quả": f"IC {h2['ic_ngoai_mau']:+.3f}, t = {h2['t_ngoai_mau']:+.1f}, đúng chiều "
                    f"{h2['so_tuan_dung_chieu']}/{h2['so_tuan_ngoai_mau']} tuần",
         "Kết luận": "✅ ĐẠT" if h2["ic_ngoai_mau"] > 0 and h2["t_ngoai_mau"] >= 2 else "❌ KHÔNG ĐẠT"},
        {"Kiểm định": "H3: Trọng số thích ứng theo IC quá khứ", "Dữ liệu": "Ngày, walk-forward",
         "Kết quả": f"IC {ic_h3['ic_tb']:+.3f}, t = {ic_h3['t_stat']:+.2f}",
         "Kết luận": "✅ ĐẠT" if ic_h3["ic_tb"] > 0 and ic_h3["t_stat"] >= 2 else "❌ KHÔNG ĐẠT"},
    ])
    bang(tom)
    st.caption("Tiêu chí đạt: IC > 0 và t ≥ 2 (H1 thêm điều kiện ≥ 60% phiên có IC > 0). Kiểm định 3 giả thuyết nên "
               "ngưỡng hiệu chỉnh Bonferroni là |t| ≥ 2,4.")

    st.subheader("V1: Backtest điểm tổng hợp (bộ trọng số Cân bằng, đặt trước khi xem dữ liệu)")
    kq = v1["chi_tiet"]
    st.markdown("Tín hiệu tại đóng cửa phiên t → **mua ở giá đóng cửa phiên t+1** (không mua ở chính giá dùng để tính "
                "tín hiệu) → bán sau 5 phiên. Có phí 0,15% mỗi chiều + thuế bán 0,1%. Kỳ không chồng lấn.")
    fig = go.Figure()
    for cot, ten, mau in [("top_sau_phi", "Top 5 (sau phí)", MAU_1), ("ca_ro", "Bình quân cả rổ", MAU_2),
                          ("chi_so_vn30", "Chỉ số VN30", MAU_3)]:
        fig.add_trace(go.Scatter(x=kq["ngay_ra"], y=((1 + kq[cot]).cumprod() - 1) * 100, mode="lines",
                                 name=ten, line=dict(color=mau, width=2),
                                 hovertemplate=ten + ": %{y:+.1f}%<extra></extra>"))
    n_trong = len(bt.chia_mau(kq)[0])
    fig.add_vrect(x0=kq["ngay_ra"].iloc[n_trong], x1=kq["ngay_ra"].iloc[-1], fillcolor="rgba(128,128,128,0.12)",
                  line_width=0, annotation_text="Ngoài mẫu")
    fig.update_layout(title="Lợi suất tích lũy (%)", height=380)
    ve(fig)
    bang_tk = v1["toan_ky"][["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sharpe", "sut_giam_toi_da"]]
    bang_tk = bang_tk.rename(columns={"tong_loi_suat": "Tổng lợi suất", "loi_suat_nam_hoa": "Năm hóa",
                                      "bien_dong_nam_hoa": "Biến động năm hóa", "sharpe": "Sharpe (rf = 0)",
                                      "sut_giam_toi_da": "Sụt giảm tối đa"}).reset_index(names="Danh mục")
    for c in ["Tổng lợi suất", "Năm hóa", "Biến động năm hóa", "Sụt giảm tối đa"]:
        bang_tk[c] = bang_tk[c].map(pct)
    bang_tk["Sharpe (rf = 0)"] = bang_tk["Sharpe (rf = 0)"].map(lambda x: f"{x:.2f}")
    bang(bang_tk)
    st.markdown("**Diễn giải:** Top 5 thắng trong giai đoạn thị trường tăng (trong mẫu) nhưng thua khi thị trường giảm "
                "(ngoài mẫu). IC ≈ 0 cho thấy chênh lệch là do may rủi/chế độ thị trường, không phải khả năng dự báo.")

    st.subheader("IC từng nhân tố riêng lẻ")
    icn = bc["ic_nhan_to"]
    tk = pd.DataFrame([{**{"Nhân tố": TEN_NHAN_TO[k]}, **{
        "IC trung bình": round(bt.thong_ke_ic(icn[k])["ic_tb"], 3),
        "t": round(bt.thong_ke_ic(icn[k])["t_stat"], 2),
        "Tỷ lệ kỳ IC > 0": f"{bt.thong_ke_ic(icn[k])['ty_le_ic_duong'] * 100:.0f}%"}} for k in NHAN_TO])
    bang(tk)
    st.caption("Kiểm định 5 nhân tố cùng lúc thì xác suất có ít nhất một |t| > 2 chỉ do ngẫu nhiên ≈ 23%, "
               "nên các nhân tố có |t| ≈ 2 chỉ là gợi ý, chưa phải kết luận.")

    with st.expander("📄 Kế hoạch kiểm định đăng ký trước (docs/ke_hoach_kiem_dinh.md)"):
        p = config.GOC / "docs" / "ke_hoach_kiem_dinh.md"
        st.markdown(p.read_text(encoding="utf-8") if p.exists() else "Không tìm thấy tệp.")


def trang_chat_luong(du):
    st.header("📋 Chất lượng dữ liệu")
    st.markdown("Nguyên tắc: **không tự điền, không xóa dữ liệu bất thường để bảng trông đầy đủ**. Dữ liệu thiếu để "
                "trống, bất thường được gắn cờ và công khai ở đây.")
    cl = bao_cao_chat_luong(du["stock"], du["lich"])
    c = st.columns(4)
    c[0].metric("Số mã", cl.shape[0])
    c[1].metric("Số phiên (lịch sàn)", len(du["lich"]))
    c[2].metric("Phiên mới nhất", du["lich"][-1])
    c[3].metric("Tổng phiên thiếu", int(cl["Phiên thiếu (so với lịch sàn)"].sum()))
    bang(cl)
    st.markdown("""
**Các bất thường đã phát hiện và cách xử lý**
- **Giá lịch sử là giá đã điều chỉnh** (có số lẻ) còn khối lượng/giá trị là số thực tế, nên lợi suất được tính từ giá đóng cửa, thanh khoản tính bằng giá trị (VND). Cột "Phiên giá đã điều chỉnh" đếm số phiên có lệch > 1% giữa giá trị khớp và giá bình quân × khối lượng.
- **GVR từ 27/08/2026: tổng room ngoại = 0, room còn lại âm** (khối ngoại sở hữu vượt giới hạn) nên được coi là **hết room**, có cảnh báo, không đưa con số âm vào tính toán.
- **MCH thiếu 5 phiên liên tiếp (18-24/12/2025)**, sau đó một phiên biến động vượt biên độ HOSE. Lợi suất phiên ngay sau khoảng trống được để **trống** (không gán biến động nhiều ngày cho một ngày).
- **TCX, VPL niêm yết sau đầu kỳ**: không chấm điểm nhân tố khi chưa đủ số phiên tối thiểu.
- **Tổng hợp sàn**: giá trị mua/bán của khối ngoại luôn trả về 0 dù khối lượng > 0, nên chỉ dùng giá trị **ròng**.
- **Thiên lệch sống sót**: backtest dùng danh sách VN30 hiện tại cho cả quá khứ.
""")
    st.subheader("Nhật ký thu thập dữ liệu ngày (40 dòng gần nhất)")
    bang(du["log"].sort_values("id", ascending=False))
    if DB_INTRADAY.exists():
        conn = ket_noi_intraday()
        sk = pd.read_sql_query("SELECT * FROM stream_events ORDER BY rowid DESC LIMIT 40", conn)
        dem = pd.read_sql_query("""SELECT substr(trading_time,1,10) AS ngay, COUNT(*) AS so_ban_ghi_so_lenh,
                                   COUNT(DISTINCT symbol) AS so_ma FROM quotes GROUP BY 1 ORDER BY 1 DESC""", conn)
        conn.close()
        st.subheader("Dữ liệu trong phiên đã ghi (WebSocket)")
        bang(dem)
        st.subheader("Nhật ký kết nối WebSocket (mất kết nối, kết nối lại, lỗi)")
        bang(sk)


def trang_phuong_phap():
    st.header("📖 Phương pháp & giới hạn")
    st.markdown("""
**Nguồn dữ liệu:** SSI FastConnect API v3 (developers.ssi.com.vn).
- REST: `securitiesSummary` (giá, thanh khoản, đặt mua/bán, khối ngoại từng mã), `securitiesSummary?index=VN30` (chỉ số VN30), `securitiesByBoard?index=VN30` (danh sách mã), `indexSummary?board=HOSE` (VNINDEX, độ rộng, khối ngoại ròng).
- WebSocket: sổ lệnh 3 mức, lệnh khớp, room ngoại (lưu vào `data/intraday.db`).
- Gọi API tối đa ~2 yêu cầu/giây, tự chờ khi bị giới hạn tần suất (429), dừng hẳn khi bị chặn (403).

**Múi giờ:** mọi thời điểm lưu và hiển thị theo giờ Việt Nam (UTC+7).

**Nhân tố và điểm:** chuẩn hóa z theo mặt cắt từng phiên, cắt ở ±3; điểm = trung bình có trọng số; chỉ dùng dữ liệu đến phiên t (đã kiểm thử tự động "không nhìn trước tương lai"). Loại mã có ADTV20 dưới ngưỡng hoặc thiếu nhân tố bắt buộc.

**Dự báo rủi ro:** EWMA λ = 0,94 (RiskMetrics) trên lợi suất ngày, quy ra năm; mức cảnh báo là tương đối trong rổ.

**Giới hạn - sản phẩm KHÔNG nên được dùng để:**
- Ra quyết định mua/bán: điểm tổng hợp **không** dự báo được lợi suất (đã kiểm chứng).
- Dự báo rủi ro tuyệt đối trong khủng hoảng: mô hình học từ ~18 tháng dữ liệu, chưa trải qua biến cố cực đoan.
- Giao dịch tần suất cao: tín hiệu sổ lệnh (nếu có) nhỏ hơn chênh lệch giá mua-bán.

**Các giới hạn khác:** thiên lệch sống sót (VN30 hiện tại), giai đoạn dữ liệu ngắn, lãi suất phi rủi ro giả định = 0 khi tính Sharpe, nhịp thanh khoản giả định phân bổ đều trong phiên, đăng nhập ở mức nguyên mẫu (file cục bộ, chưa có khôi phục mật khẩu).

**Bảo mật:** key SSI đọc từ `.env` (không đưa lên GitHub) hoặc nhập trên web (chỉ giữ trong bộ nhớ); key chỉ cần quyền dữ liệu, không dùng Private Key, không có chức năng đặt lệnh. Mật khẩu người dùng băm PBKDF2 + salt.

*Công cụ phân tích học thuật - không phải khuyến nghị đầu tư.*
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
    thanh_ben(du)
    thanh_trang_thai(du, dv)
    cd = ss["cai_dat"]
    tt = tinh(mtime, tuple(trong_so_hien_tai().items()), cd["nguong_adtv_ty"] * 1e9)

    tt_mac_dinh = tinh(mtime, tuple(config.BO_TRONG_SO["Cân bằng"].items()), config.NGUONG_ADTV_TOI_THIEU)
    cac_trang = [
        st.Page(lambda: trang_tong_quan(du, tt, tt_mac_dinh), title="Thị trường", icon="🏠",
                url_path="thi-truong", default=True),
        st.Page(lambda: trang_bo_loc(du, tt), title="Bộ lọc cổ phiếu", icon="🏆", url_path="bo-loc"),
        st.Page(lambda: trang_chi_tiet(du, tt, tt_mac_dinh), title="Chi tiết cổ phiếu", icon="🔎", url_path="chi-tiet"),
        st.Page(lambda: trang_rui_ro(du, tt_mac_dinh, bang_chung(mtime)), title="Cảnh báo rủi ro", icon="⚠️",
                url_path="rui-ro"),
        st.Page(lambda: trang_trong_phien(du, tt, dv), title="Trong phiên", icon="⚡", url_path="trong-phien"),
        st.Page(lambda: trang_kiem_chung(du, tt, bang_chung(mtime)), title="Kiểm chứng", icon="🔬", url_path="kiem-chung"),
        st.Page(lambda: trang_chat_luong(du), title="Chất lượng dữ liệu", icon="📋", url_path="du-lieu"),
        st.Page(trang_phuong_phap, title="Phương pháp", icon="📖", url_path="phuong-phap"),
    ]
    try:
        dieu_huong = st.navigation(cac_trang, position="top")      # thanh điều hướng ngang (Streamlit mới)
    except TypeError:
        dieu_huong = st.navigation(cac_trang)                      # bản Streamlit cũ: điều hướng ở thanh bên
    dieu_huong.run()
    st.caption("VN30 Smart Screener · Đồ án Gói phần mềm ứng dụng cho tài chính 1 · Dữ liệu: SSI FastConnect API · "
               "Công cụ học thuật, không phải khuyến nghị đầu tư.")


main()
