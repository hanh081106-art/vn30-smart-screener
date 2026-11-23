"""Smart Screener HOSE - giao diện web (Streamlit).

Chạy:  streamlit run app.py      (hoặc bấm đúp CHAY_WEB.bat)
- Phạm vi: cổ phiếu phổ thông HOSE, chia 2 nhóm chấm điểm RIÊNG: VN30 và HOSE ngoài VN30.
- 7 trang: Tổng quan · Bảng giá · Chấm điểm & lọc · Dự báo & rủi ro · Phương pháp & kiểm chứng · Hướng dẫn & giải thích · Tài khoản.
- Không trang nào cần bấm tải lại: trang có số liệu trong phiên làm mới 3 giây/lần; Phương pháp & kiểm chứng cập nhật khi có nửa phiên/phiên mới. Riêng Tổng quan đứng yên tại mốc kết thúc phiên gần
  nhất (cuối phiên sáng 11:30 / cuối ngày 15:00) và tự chuyển khi qua mốc mới.
- Mọi bằng chứng được tính lại từ dữ liệu mới nhất, không chép số từ báo cáo.
"""
import contextlib
import html
import json
import re
import os
import time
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
bo_nho.TEP_TOC_DO = config.GOC / "logs" / "toc_do.log"
from src.app.services import DichVuNen, gio_vn, trong_gio_giao_dich
from src.data import storage
from src.data.intraday import DB_INTRADAY, dung_bang_phut_tu_du_lieu_cu, ket_noi_intraday
from src.finance import moc_phien
from src.finance import realtime as rt
from src.finance.factors import NHAN_TO, TEN_NHAN_TO
from src.finance.danh_muc import bang_danh_muc, chuan_hoa_danh_muc, tong_hop_danh_muc
from src.finance.scoring import bang_xep_hang, giai_thich, them_hang_nganh

st.set_page_config(page_title="Smart Screener · HOSE", page_icon="📊", layout="wide",
                   initial_sidebar_state="collapsed")
load_dotenv()


def doc_bi_mat(ten: str) -> str:
    """Key SSI: biến môi trường (file .env trên máy cá nhân) hoặc Secrets của máy chủ Streamlit (bản web công khai).
    Không bao giờ ghi trong mã nguồn."""
    gia_tri = os.getenv(ten, "")
    if not gia_tri:
        try:
            gia_tri = str(st.secrets.get(ten, "") or "")
        except Exception:                       # không có file secrets (chạy trên máy cá nhân): bình thường
            gia_tri = ""
    return gia_tri.strip()

st.markdown(ui.CSS, unsafe_allow_html=True)
st.markdown(ui.bien_mau(), unsafe_allow_html=True)


def mbd(k: str) -> str:
    """Màu phụ trên biểu đồ (giao diện tối)."""
    return ui.MAU_BIEU_DO[k]

S1, S2, S3 = ui.SERIES
TEN_NGAN = {k: TEN_NHAN_TO[k].split(" (")[0] for k in NHAN_TO}
NGAY_CHOT_H1 = "2026-11-17"   # chốt sớm do giới hạn nguồn lực, quyết định trước khi xem kết quả (docs/dieu_chinh_H1.md)
KHOANG = {"1 tháng": 21, "3 tháng": 63, "6 tháng": 126, "1 năm": 250, "Tất cả": 10_000}
TOAN_BO = config.MA_TOAN_BO
NHOM = config.NHOM_XEP_HANG                      # {"VN30": "VN30", "NGOAI_VN30": "HOSE ngoài VN30"}
CHU_KY_LAM_MOI = 3                               # giây: mọi trang tự cập nhật
PHIEN_BAN_MO_HINH = "hose-2nhom-4tieuchi-2"               # đổi khi đổi cách tính -> không dùng lại kết quả đã lưu của bản cũ
TRANG = ["Tổng quan", "Bảng giá", "Chấm điểm & lọc", "Dự báo & rủi ro", "Phương pháp & kiểm chứng",
         "Hướng dẫn & giải thích", "Tài khoản"]
DO_TRE = ("Độ trễ: giá khớp, sổ lệnh, khối ngoại (SSI đẩy trực tiếp) khoảng 3–5 giây; chỉ số VNINDEX, VN30 tới khoảng "
          "1 phút; phần lịch sử cập nhật vài phút sau 15:00.")


# ======================= Tiện ích =======================
# Thanh công cụ của biểu đồ: luôn hiện ở góc phải trên, chỉ giữ phóng to, thu nhỏ, kéo, và "Reset axes" (biểu tượng
# ngôi nhà) để về kích cỡ ban đầu. Nhấp đúp vào biểu đồ cũng về kích cỡ ban đầu.
CAU_HINH_BIEU_DO = {"displayModeBar": True, "displaylogo": False, "scrollZoom": False, "doubleClick": "reset",
                    "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d", "toggleSpikelines", "toImage",
                                               "hoverClosestCartesian", "hoverCompareCartesian"]}


def ve(fig, cao=None, cau_hinh=None):
    le = dict(l=8, r=8, t=36, b=8)
    try:                                  # biểu đồ đã tự đặt lề (vd bản đồ nhiệt) thì giữ lề đó
        m = fig.layout.margin
        if m.b is not None or m.t is not None:
            le = dict(l=m.l, r=m.r, t=m.t, b=m.b)
    except AttributeError:
        pass
    fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      margin=le, hovermode=getattr(fig.layout, "hovermode", None) or "x unified",
                      font=dict(size=12, color="#cbd5e1"),
                      legend=dict(orientation="h", y=1.1, x=0, bgcolor="rgba(0,0,0,0)"),
                      title=dict(font=dict(size=13, color="#e5e7eb")), **({"height": cao} if cao else {}))
    fig.update_xaxes(showgrid=False, linecolor="#2a3142")
    fig.update_yaxes(gridcolor="#1f2633", zerolinecolor="#3a4255")
    ch = cau_hinh or CAU_HINH_BIEU_DO
    try:
        st.plotly_chart(fig, width="stretch", config=ch)
    except TypeError:
        st.plotly_chart(fig, use_container_width=True, config=ch)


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


def khoa_ip(giay: int = 3) -> int:
    """Khóa bộ nhớ đệm cho dữ liệu trong phiên. Trong giờ giao dịch tệp dữ liệu được ghi liên tục (nhiều lần mỗi giây);
    dùng thẳng thời điểm sửa tệp làm khóa thì mỗi lần vẽ đọc lại CSDL nhiều lần và các khu tính lại từ đầu. Gom theo
    nhịp `giay` giây (bằng chu kỳ làm mới 3 giây) -> mỗi nhịp đọc một lần, các khu và các trang dùng chung kết quả."""
    return int(thoi_gian_file(DB_INTRADAY) // giay)


@st.cache_resource
def _phien_ban_on_dinh():
    return {"gia_tri": None, "mtime": None}


def dau_van_tay_du_lieu():
    """Dấu vân tay NỘI DUNG dữ liệu ngày (số dòng, phiên mới nhất, tổng giá đóng cửa và khối lượng, số mã). Ghi đè dòng
    cũ bằng đúng số liệu cũ (luồng cập nhật lấy lại 7 ngày gần nhất) không đổi dấu vân tay -> không phải tính lại.
    Không gồm giá tham chiếu/trần/sàn của phiên hôm nay (masterdata, ghi lúc 08:30): bảng này không ảnh hưởng điểm hay
    kiểm định, được đọc riêng (master_hom_nay) để việc ghi nó không bắt tính lại toàn bộ đúng lúc đang giao dịch."""
    import sqlite3
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    try:
        a = conn.execute("SELECT COUNT(*), MAX(trading_date), ROUND(TOTAL(close)), ROUND(TOTAL(match_volume)) "
                         "FROM stock_daily").fetchone()
        b = conn.execute("SELECT COUNT(*) FROM universe").fetchone()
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
    """Tính sẵn (luồng nền) nhân tố, điểm hai nhóm, mô hình dao động và các kiểm định của phiên bản dữ liệu này, để
    bấm sang trang Chấm điểm / Dự báo / Kiểm chứng không phải chờ."""
    khoa_np = khoa_mo_hinh()          # mô hình dao động cũng tính trước, lại một lần mỗi khi chốt nửa phiên
    bo_nho.lam_nong((phien_ban, khoa_np), [
        (tinh, (phien_ban, MAC_DINH, config.NGUONG_ADTV_VN30, "VN30")),
        (tinh, (phien_ban, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, "NGOAI_VN30")),
        (mo_hinh_bien_do, (phien_ban, khoa_np)),
        (bang_chung, (phien_ban,)),
        (bang_chung_pham_vi, (phien_ban, "NGOAI_VN30")),
    ])


def cho_ket_qua(phien_ban, ten_trang):
    """Nếu kết quả kiểm định của trang chưa tính xong, báo rõ cho người xem trong lúc chờ."""
    can = [("bang_chung", (phien_ban,)), ("bang_chung_pham_vi", (phien_ban, "NGOAI_VN30"))]
    if ten_trang in ("Dự báo & rủi ro", "Phương pháp & kiểm chứng") and not all(bo_nho.da_co(t, *k) for t, k in can):
        return st.spinner("Đang chạy kiểm định cho dữ liệu mới nhất (chỉ lần đầu sau khi có dữ liệu mới, khoảng "
                          "1 phút; các lần sau mở ngay)…")
    return contextlib.nullcontext()


def bo_gio_nghi(fig):
    """Trục thời gian trong phiên: bỏ khoảng nghỉ trưa 11:30-13:00 và ngoài giờ, không vẽ đường nối giả."""
    fig.update_xaxes(rangebreaks=[dict(bounds=[11.5, 13], pattern="hour"), dict(bounds=[15, 9], pattern="hour")])
    return fig


def mau_dau(gia_tri):
    return np.where(np.asarray(gia_tri, dtype=float) >= 0, ui.TANG, ui.GIAM)


def cuon_len_dau_trang(moc: str = None):
    """Đưa trang về đầu (khi mở phần chi tiết của một mã), hoặc tới mốc `moc` (id một thẻ trên trang, trừ chỗ thanh
    điều hướng cố định), để người dùng không phải tự cuộn tìm."""
    try:
        import streamlit.components.v1 as components
        ss = st.session_state
        ss["_lan_cuon"] = ss.get("_lan_cuon", 0) + 1         # nội dung khác mỗi lần -> mã chạy lại
        components.html(f"""<script>/*{ss["_lan_cuon"]}*/
            const D = window.parent.document;
            const moc = {json.dumps(moc)};
            function cuon() {{
              const m = moc ? D.getElementById(moc) : null;
              for (const e of D.querySelectorAll('[data-testid="stMain"], [data-testid="stAppViewContainer"], section.main')) {{
                if (m) {{
                  const y = m.getBoundingClientRect().top - e.getBoundingClientRect().top + e.scrollTop - 150;
                  e.scrollTo({{top: Math.max(y, 0), behavior: "instant"}});
                }} else e.scrollTo({{top: 0, behavior: "instant"}});
              }}
              if (!m) window.parent.scrollTo(0, 0);
            }}
            cuon(); setTimeout(cuon, 250);</script>""", height=0)
    except Exception:
        pass


# Nút Back/Forward của trình duyệt: Streamlit chỉ đổi địa chỉ (?trang=...) mà không vẽ lại trang. Đoạn mã này gắn
# một lần vào trang chính: khi địa chỉ đổi do Back/Forward thì bấm hộ đúng mục trên thanh điều hướng (giữ nguyên phiên
# làm việc, không tải lại trang nên không mất cài đặt của Khách).
_JS_NUT_QUAY_LAI = r"""
(function () {
  const W = window, D = document;
  if (W.__ssQuayLai) return;
  W.__ssQuayLai = true;
  // Bản đồ nhiệt: bấm vào NGÀNH thì phóng to ngành đó (mặc định của Plotly). Bấm vào ô của MỘT MÃ thì Plotly phóng
  // ô đó kín khung (vô ích) -> chặn, và thay bằng phóng to NGÀNH chứa mã đó (ngành nhỏ thường chỉ bấm trúng ô mã).
  // Nhận biết ô mã qua id "M|..." mà app đặt cho mỗi ô; ngành là "N|...", gốc là "HOSE".
  let choQua = false;
  const idCua = (g) => { const d = g && g.__data__; return (d && d.data && d.data.data && d.data.data.id) || ''; };
  D.addEventListener('click', function (e) {
    if (choQua) return;
    const t = e.target;
    const lop = t && t.closest && t.closest('.treemaplayer');
    if (!lop) return;
    const o = t.closest('g.slice');
    const id = idCua(o);
    if (!id.startsWith('M|')) {               // ngành, gốc, thanh đường dẫn: để Plotly xử lý
      if (!id && o && /^[A-Z0-9]{3}[+\-]/.test((o.textContent || '').trim())) { e.stopPropagation(); e.preventDefault(); }
      return;
    }
    e.stopPropagation(); e.preventDefault();
    const cha = o.__data__ && o.__data__.parent;
    const idCha = cha && cha.data && cha.data.data && cha.data.data.id;
    if (!idCha) return;
    const khung = lop.getBoundingClientRect();
    for (const g of lop.querySelectorAll('g.slice')) {
      if (idCua(g) !== idCha) continue;
      const r = g.getBoundingClientRect();
      if (r.width >= khung.width * 0.97 && r.height >= khung.height * 0.9) return;   // đang xem ngành này rồi
      choQua = true;
      try { g.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: W})); }
      finally { choQua = false; }
      return;
    }
  }, true);
  W.addEventListener('popstate', function () {
    const trang = new URLSearchParams(W.location.search).get('trang');
    if (!trang) return;
    const nhom = D.querySelector('.st-key-trang_hien_tai');
    if (!nhom) return;
    for (const nhan of nhom.querySelectorAll('label')) {
      if ((nhan.textContent || '').trim() === trang) {
        const o = nhan.querySelector('input');
        if (o && !o.checked) nhan.click();
        return;
      }
    }
  });
})();
"""


def gan_nut_quay_lai():
    try:
        import json as _json
        import streamlit.components.v1 as components
        components.html('<script>(function(){const P = window.parent.document;'
                        'if (P.getElementById("ma-quay-lai")) return;'
                        'const s = P.createElement("script"); s.id = "ma-quay-lai";'
                        f's.textContent = {_json.dumps(_JS_NUT_QUAY_LAI).replace("</", "<\\/")};'
                        'P.body.appendChild(s);})();</script>', height=0)
    except Exception:
        pass


def chuyen_den_co_phieu(ma):
    """Liên kết giữa các trang: mở phần chi tiết mã (đầu trang Bảng giá) của mã được chọn."""
    st.session_state["_chuyen_trang"] = "Bảng giá"
    st.session_state["ma_chon"] = ma
    st.rerun()


def dat_chi_tiet_ma(dm, ma, tu_trang):
    """Ghi trạng thái để lần chạy kế tiếp mở chi tiết chấm điểm của mã (có nút quay lại trang cũ)."""
    nhom = "VN30" if bool(dm.loc[ma, "la_vn30"]) else "NGOAI_VN30"
    st.session_state["cd_xem"] = {"cap": 3, "nhom": nhom, "ma": ma, "nganh": dm.loc[ma, "icb_name"], "tu": tu_trang}
    st.session_state["_chuyen_trang"] = "Chấm điểm & lọc"


def mo_chi_tiet_cham_diem(du, ma, tu_trang):
    """Liên kết từ trang khác (Tổng quan, Dự báo, ô tìm mã) tới chi tiết chấm điểm của mã, kèm nút quay lại trang cũ."""
    dat_chi_tiet_ma(du["danh_muc"].set_index("symbol"), ma, tu_trang)
    st.rerun()


TIM_MA_THEO_TRANG = {"Bảng giá": ("Mã / tên công ty · xem giá", "mở giá, sổ lệnh và biểu đồ của mã ngay trên Bảng giá"),
                     "Dự báo & rủi ro": ("Mã / tên công ty · xem dự báo",
                                         "mở dự báo dao động riêng của mã ngay trên trang này")}
TIM_MA_MAC_DINH = ("Mã / tên công ty · xem chấm điểm", "mở chi tiết chấm điểm của mã")


def _chon_tim_ma(dm):
    """Ô tìm mã (một ô duy nhất, trên thanh điều hướng) mở đúng góc nhìn của trang đang đứng: Bảng giá -> giá và sổ
    lệnh; Dự báo -> dự báo riêng của mã; các trang khác -> chi tiết chấm điểm. Chọn xong thì xóa ô."""
    ss = st.session_state
    ma = ss.get("tim_ma")
    ss["tim_ma"] = None
    if ma not in dm.index:
        return
    trang = ss.get("trang_hien_tai") or ss.get("_trang_cuoi") or "Tổng quan"
    if trang == "Bảng giá":
        ss["ma_chon"] = ma
    elif trang == "Dự báo & rủi ro":
        ss["db_ma_xem"] = ma
    else:
        dat_chi_tiet_ma(dm, ma, trang)


def mo_neu_chon_dong(ma, khoa, dm, tu_trang):
    """Bảng chọn dòng (st.dataframe): mở chi tiết mã vừa chọn. Ghi nhớ mã đã mở để quay lại trang không tự mở lần nữa."""
    if ma and ma in dm.index and st.session_state.get(f"_{khoa}_da_mo") != ma:
        st.session_state[f"_{khoa}_da_mo"] = ma
        dat_chi_tiet_ma(dm, ma, tu_trang)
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
@bo_nho.nho(so_toi_da=4, luu_dia=True)
def tai_du_lieu(phien_ban, pham_vi=TOAN_BO):
    if pham_vi != TOAN_BO:                  # tách từ dữ liệu toàn sàn đã đọc, không đọc lại CSDL
        from src.analytics.pipeline import loc_theo_pham_vi
        return loc_theo_pham_vi(tai_du_lieu(phien_ban, TOAN_BO), pham_vi)
    conn = storage.ket_noi()
    du = doc_du_lieu(conn, pham_vi)
    du["log"] = storage.doc_bang(conn, "collection_log").tail(60)
    conn.close()
    return du


@st.cache_data(ttl=30, show_spinner=False)
def master_hom_nay():
    """Giá tham chiếu/trần/sàn chính thức (SSI masterdata) đã lưu; đọc lại tối đa 30 giây/lần, độc lập với dữ liệu ngày."""
    import sqlite3
    try:
        conn = sqlite3.connect(config.DB_PATH, timeout=30)
        try:
            return pd.read_sql_query("SELECT symbol, trading_date, ref_price, ceiling, floor FROM master_daily "
                                     "WHERE trading_date >= date('now', '-10 day')", conn)
        finally:
            conn.close()
    except Exception:                     # CSDL cũ chưa có bảng -> dùng trần/sàn tự tính
        return pd.DataFrame(columns=["symbol", "trading_date", "ref_price", "ceiling", "floor"])


@bo_nho.nho(so_toi_da=2, luu_dia=True)
def co_ban(phien_ban):
    """Nhân tố thô của mọi mã HOSE (tính một lần, các nhóm cắt ra từ đây)."""
    return tinh_co_ban(tai_du_lieu(phien_ban, TOAN_BO))


@bo_nho.nho(so_toi_da=12, luu_dia=True)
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
    m = master_hom_nay()
    m = m[m["trading_date"] == ngay]
    k = (ngay, len(m))                      # có masterdata của ngày (08:30) -> tự chuyển sang giá chính thức
    nho = du.setdefault("_tham_chieu", {})
    if k not in nho:
        nho[k] = _tinh_tham_chieu(du, ngay, m)
    return nho[k]


def _tinh_tham_chieu(du, ngay, m):
    s = du["stock"]
    truoc = s[s["trading_date"] < ngay].sort_values("trading_date").groupby("symbol").last()
    ref = truoc["close"].copy() if not truoc.empty else pd.Series(dtype=float)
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
    ss.setdefault("cai_dat", cai_dat_mac_dinh())
    chuan_hoa_cai_dat(ss["cai_dat"])
    ss.setdefault("loc", {"nganh": [], "nhom": "Toàn HOSE", "thanh_khoan": "Mọi mức", "theo_doi": False})
    ss.setdefault("key", doc_bi_mat("SSI_API_KEY"))
    ss.setdefault("secret", doc_bi_mat("SSI_API_SECRET"))
    ss.setdefault("lan_cap_nhat_da_thay", 0)


@st.cache_resource(show_spinner=False)
def dich_vu(key, secret):
    dv = DichVuNen(key, secret, doc_bi_mat("SSI_CLIENT_ID"))
    dv.bat_dau()
    return dv


def cai_dat_mac_dinh() -> dict:
    return {"ho_so": config.HO_SO_MAC_DINH, "tuy_chinh": dict(config.BO_TRONG_SO[config.HO_SO_MAC_DINH]),
            "rui_ro_tc": "tat_ca", "nguong_adtv_ty": config.NGUONG_ADTV_TOI_THIEU / 1e9, "danh_muc": []}


def chuan_hoa_cai_dat(cd: dict) -> dict:
    """Đưa cài đặt (kể cả cài đặt cũ đã lưu trong tài khoản trước khi có hồ sơ) về dạng hiện tại.
    Cũ 'bo_trong_so': Cân bằng -> hồ sơ Cân bằng; Động lượng -> Chủ động; bộ khác -> Tùy chỉnh với đúng trọng số cũ."""
    cu = {"Động lượng": {"dong_luong": 2.0, "thanh_khoan": 1.0, "cung_cau": 1.0, "khoi_ngoai": 1.0},
          "Theo dòng tiền": {"dong_luong": 1.0, "thanh_khoan": 1.0, "cung_cau": 1.5, "khoi_ngoai": 2.0}}
    md = cai_dat_mac_dinh()
    if "bo_trong_so" in cd:
        b = cd.pop("bo_trong_so")
        if "ho_so" not in cd:
            if b == "Cân bằng":
                cd["ho_so"] = "Cân bằng"
            elif b == "Động lượng":
                cd["ho_so"] = "Chủ động"
            else:
                cd["ho_so"] = "Tùy chỉnh"
                if b in cu:
                    cd["tuy_chinh"] = dict(cu[b])
    if "theo_doi" in cd:                     # danh sách theo dõi cũ -> Danh mục của tôi (chỉ theo dõi, không số lượng)
        cd["danh_muc"] = list(cd.get("danh_muc") or []) + [{"ma": m, "so_luong": None} for m in cd.pop("theo_doi") or []
                                                            if m not in {d.get("ma") for d in cd.get("danh_muc") or []}]
    for k, v in md.items():
        cd.setdefault(k, v)
    cd["danh_muc"] = chuan_hoa_danh_muc(cd["danh_muc"])
    if cd["ho_so"] not in list(config.HO_SO) + ["Tùy chỉnh"]:
        cd["ho_so"] = config.HO_SO_MAC_DINH
    cd["tuy_chinh"] = {k: float(cd["tuy_chinh"].get(k, 1.0)) for k in NHAN_TO}
    if sum(cd["tuy_chinh"].values()) <= 0:
        cd["tuy_chinh"] = dict(md["tuy_chinh"])
    if cd["rui_ro_tc"] not in config.GIOI_HAN_RUI_RO:
        cd["rui_ro_tc"] = "tat_ca"
    return cd


def ma_danh_muc() -> list:
    return [d["ma"] for d in st.session_state["cai_dat"]["danh_muc"]]


def doi_danh_muc(ma, them: bool, so_luong=None):
    """Thêm (hoặc cập nhật số lượng) / bỏ một mã khỏi Danh mục của tôi; đã đăng nhập thì tự lưu."""
    cd = st.session_state["cai_dat"]
    ds = [d for d in cd["danh_muc"] if d["ma"] != ma]
    if them:
        ds.append({"ma": ma, "so_luong": so_luong})
    cd["danh_muc"] = chuan_hoa_danh_muc(ds)
    luu_neu_dang_nhap()


def la_khach() -> bool:
    return not st.session_state.get("nguoi_dung")


def _sang_tai_khoan():
    st.session_state["_chuyen_trang"] = "Tài khoản"


def nut_danh_muc(ma, khoa):
    """Nút Thêm vào / Bỏ khỏi Danh mục của tôi (dùng ở chi tiết mã). Danh mục dành cho tài khoản: Khách được mời đăng
    nhập (tách bạch Khách - chỉ xem, và tài khoản - lưu danh mục, hồ sơ)."""
    if la_khach():
        if st.button(f"Đăng nhập để thêm {ma} vào Danh mục", key=f"them_dm_{khoa}",
                     help="Danh mục của tôi dành cho tài khoản: đăng nhập hoặc đăng ký (miễn phí) để thêm mã và lưu "
                          "cho lần sau."):
            _sang_tai_khoan()
            st.rerun()                     # cả trang (nút có thể nằm trong khu tự cập nhật)
        return
    if ma in ma_danh_muc():
        if st.button(f"Bỏ {ma} khỏi Danh mục của tôi", key=f"bo_dm_{khoa}"):
            doi_danh_muc(ma, False)
            st.rerun()
    elif st.button(f"Thêm {ma} vào Danh mục của tôi", key=f"them_dm_{khoa}",
                   help="Theo dõi mã này; nhập số lượng ở tab Danh mục của tôi (trang Chấm điểm) nếu đang nắm giữ."):
        doi_danh_muc(ma, True)
        st.rerun()


def trong_so_hien_tai():
    """Bộ trọng số 4 tiêu chí của hồ sơ đang chọn."""
    cd = st.session_state["cai_dat"]
    if cd["ho_so"] == "Tùy chỉnh":
        return dict(cd["tuy_chinh"])
    return dict(config.BO_TRONG_SO[cd["ho_so"]])


def gioi_han_hien_tai() -> str:
    cd = st.session_state["cai_dat"]
    return cd["rui_ro_tc"] if cd["ho_so"] == "Tùy chỉnh" else config.HO_SO[cd["ho_so"]]["rui_ro"]


def nguong_hien_tai() -> float:
    """Ngưỡng thanh khoản xếp hạng nhóm HOSE ngoài VN30 (đồng): chung 10 tỷ cho mọi hồ sơ, chỉ đổi ở Tùy chỉnh."""
    cd = st.session_state["cai_dat"]
    return (cd["nguong_adtv_ty"] * 1e9) if cd["ho_so"] == "Tùy chỉnh" else config.NGUONG_ADTV_TOI_THIEU


def luu_neu_dang_nhap():
    """Đã đăng nhập: mỗi lần chỉnh cài đặt là tự lưu vào tài khoản. Khách: chỉ giữ trong phiên trình duyệt."""
    ss = st.session_state
    if ss.get("nguoi_dung"):
        conn_u = auth.ket_noi_users()
        try:
            auth.luu_cai_dat(conn_u, ss["nguoi_dung"], ss["cai_dat"])
        finally:
            conn_u.close()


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
    so_td = len(ma_danh_muc())
    if la_khach():
        loc["theo_doi"] = False
        c[i + 2].checkbox("Chỉ Danh mục của tôi", value=False, key=f"{khoa}_td", disabled=True,
                          help="Danh mục của tôi dành cho tài khoản: đăng nhập để dùng bộ lọc này.")
    else:
        loc["theo_doi"] = c[i + 2].checkbox(f"Chỉ Danh mục của tôi ({so_td})", value=loc.get("theo_doi", False),
                                            key=f"{khoa}_td",
                                            help="Các mã trong Danh mục của tôi (tab ở trang Chấm điểm & lọc).")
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
        d = d[d["symbol"].isin(ma_danh_muc())]
    return d


# ======================= Thanh trạng thái (tự làm mới) =======================
from datetime import datetime as _dt, time as _gio
PHA_KHOP_LENH = ("sang", "chieu")


def pha_phien(t=None):
    """Giai đoạn của ngày giao dịch HOSE theo giờ UTC+7: (khóa, nhãn). Khớp lệnh liên tục 9:00–11:30 và 13:00–14:30,
    ATC 14:30–14:45 (gộp vào phiên chiều), sau 14:45 chỉ còn thỏa thuận."""
    t = t or gio_vn()
    if t.weekday() >= 5:
        return "dong", "Ngoài giờ giao dịch (cuối tuần)"
    g = t.time()
    if g < _gio(9, 0):
        return "chua_mo", "Chưa mở phiên (mở cửa lúc 9:00)"
    if g < _gio(11, 30):
        return "sang", "Phiên sáng"
    if g < _gio(13, 0):
        return "trua", "Nghỉ trưa (phiên chiều mở lúc 13:00)"
    if g < _gio(14, 45):
        return "chieu", "Phiên chiều"
    return "dong", "Đã đóng cửa"


@st.cache_data(ttl=30, show_spinner=False)
def lan_nhan_cuoi_da_luu(_moc: int):
    """Thời điểm nhận dữ liệu trực tiếp gần nhất đã ghi trong CSDL trong phiên (dùng khi web vừa khởi động lại ngoài giờ
    giao dịch, lúc chưa nhận được thông điệp nào trong bộ nhớ). Trả về chuỗi ISO hoặc None."""
    import sqlite3
    try:
        if not DB_INTRADAY.exists():
            return None
        with contextlib.closing(sqlite3.connect(DB_INTRADAY.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as c:
            r = c.execute("SELECT max(recv_time) FROM quote_latest").fetchone()
        return r[0] if r and r[0] else None
    except Exception:
        return None


def nhan_lan_cuoi(iso):
    """'15:00:01' nếu là hôm nay, '15:00 20/11' nếu là ngày khác, None nếu không có."""
    if not iso or len(iso) < 19:
        return None
    if iso[:10] == f"{gio_vn():%Y-%m-%d}":
        return iso[11:19]
    return f"{iso[11:16]} {iso[8:10]}/{iso[5:7]}"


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
        # web vừa khởi động lại (chưa nhận thông điệp nào): lấy mốc đã ghi trong CSDL; không có thì không ghi mốc
        cuoi_hien = cuoi if cuoi != "—" else nhan_lan_cuoi(lan_nhan_cuoi_da_luu(khoa_ip(30)))
        pha, nhan_pha = pha_phien()
        if sm["trang_thai"] in ("connected", "reconnected", "ngoài giờ giao dịch"):
            if pha not in PHA_KHOP_LENH:            # kết nối vẫn mở nhưng sàn không khớp lệnh: không gọi là "trực tiếp"
                mau, chu = "#8b93a7", nhan_pha
            elif cuoi != "—" and (gio_vn().replace(tzinfo=None) - _dt.strptime(
                    f"{gio_vn():%Y-%m-%d} {cuoi}", "%Y-%m-%d %H:%M:%S")).total_seconds() > 120:
                mau, chu = "#eab308", f"{nhan_pha} · chưa nhận dữ liệu mới"
            else:
                chu = f"Trực tiếp · {nhan_pha.lower()}"
        chi_tiet = (f"cập nhật lần cuối {cuoi_hien} · " if cuoi_hien else "") + f"dữ liệu ngày đến phiên {phien}"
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
            f'<b>{chu}</b> &nbsp;·&nbsp; {chi_tiet} &nbsp;·&nbsp; {gio} (UTC+7)</div></div>')


def the_tai_khoan() -> str:
    """Nhãn chế độ ở góc phải thanh trên cùng: KHÁCH (viền xám) hoặc tên tài khoản (nền xanh, chữ cái đầu)."""
    ten = st.session_state.get("nguoi_dung")
    if not ten:
        return ('<span class="the-tk khach" title="Đang xem với chế độ Khách: xem đầy đủ, cài đặt không được lưu">'
                'KHÁCH</span>')
    return (f'<span class="the-tk tk" title="Đã đăng nhập: cài đặt được lưu vào tài khoản">'
            f'<span class="avt">{html.escape(ten[0].upper())}</span>{html.escape(ten)}</span>')


def ten_ma(ma) -> str:
    """'HOSE - Tên công ty' của một mã (hiện khi rê chuột vào mã). Rỗng nếu chưa có tên."""
    return st.session_state.get("_ten_ma", {}).get(str(ma), "")


def ten_cong_ty(ma, rut_gon: bool = True) -> str:
    """Tên công ty của mã (bỏ phần 'HOSE - '); rút gọn theo cách viết tắt thông dụng: CTCP, TMCP, TCT."""
    t = ten_ma(ma).split(" - ", 1)[-1] if ten_ma(ma) else ""
    if rut_gon:
        for dai, ngan in (("Tổng Công ty Cổ phần", "TCT CP"), ("Công ty Cổ phần", "CTCP"), ("Tổng Công ty", "TCT"),
                          ("Thương mại Cổ phần", "TMCP"), ("Trách nhiệm hữu hạn", "TNHH")):
            t = t.replace(dai, ngan)
    return t


def goi_y_ma(ma, hanh_dong: str = ""):
    """Chú thích khi rê chuột vào nút mang tên mã: sàn - tên công ty, kèm việc xảy ra khi bấm."""
    dong = [x for x in (ten_ma(ma), hanh_dong) if x]
    return "\n\n".join(dong) or None


def bang_ten_ma(dm) -> dict:
    """{mã: 'HOSE - Tên công ty'} từ danh sách mã (securitiesByBoard của SSI)."""
    if dm is None or dm.empty or "company_name" not in dm:
        return {}
    d = dm.reset_index() if "symbol" not in dm.columns else dm
    san = d["board"].fillna("HOSE") if "board" in d else pd.Series("HOSE", index=d.index)
    ten = d["company_name"].fillna("").astype(str).str.strip()
    return {m: (f"{b} - {t}" if t else b) for m, b, t in zip(d["symbol"].astype(str), san, ten)}


def _mo_trang_tai_khoan():
    st.session_state["_chuyen_trang"] = "Tài khoản"


def nhan_tai_khoan_goc():
    """Nhãn KHÁCH / tên tài khoản cố định ở góc phải trên cùng. Bấm vào mở trang Tài khoản."""
    ten = st.session_state.get("nguoi_dung")
    if ten:
        st.button(ten, key="nhan_tk_dn", on_click=_mo_trang_tai_khoan,
                  help="Đã đăng nhập: hồ sơ và danh mục được lưu vào tài khoản. Bấm để mở trang Tài khoản.")
    else:
        st.button("KHÁCH", key="nhan_tk_khach", on_click=_mo_trang_tai_khoan,
                  help="Đang xem với chế độ Khách: xem đầy đủ, cài đặt không được lưu. Bấm để đăng nhập / đăng ký.")


SO_SANH_CHE_DO = """
| | Khách | Có tài khoản |
|---|---|---|
| Xem đầy đủ mọi trang và số liệu | Có | Có |
| Chọn hồ sơ đầu tư | Có, mất khi đóng trình duyệt | Có, tự lưu cho lần sau |
| Danh mục của tôi | Không (cần đăng nhập) | Có, tự lưu cho lần sau |
| Tự áp dụng cài đặt đã lưu khi đăng nhập | Không | Có |
| Nhãn ở góc phải thanh trên cùng | KHÁCH | Tên tài khoản |
"""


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
    nc = nen_cuoi_tai(ngay, den_phut, khoa_ip())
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
            fig.add_hline(y=cs["tham_chieu"], line_dash="dot", line_color=mbd("tc"), line_width=1)
        bo_gio_nghi(fig)
        fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          margin=dict(l=0, r=0, t=2, b=0), height=95, showlegend=False, hovermode="x",
                          dragmode=False)                  # biểu đồ nhỏ: không cho phóng to nhầm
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
    khoa = khoa_ip()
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
    bang_cs = doc_chi_so(khoa_ip(), ngay, den)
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
        ui.kpi("Tăng mạnh nhất", " ".join(ui.the_ma(m, ten_ma(m)) for m in anh["doi"].nlargest(3).index),
               " · ".join(f"{x * 100:+.1f}%" for x in anh["doi"].nlargest(3)), "tang"),
        ui.kpi("Giảm mạnh nhất", " ".join(ui.the_ma(m, ten_ma(m)) for m in anh["doi"].nsmallest(3).index),
               " · ".join(f"{x * 100:+.1f}%" for x in anh["doi"].nsmallest(3)), "giam"),
    ]))

    ve_ban_do_nhiet(anh, du["danh_muc"].set_index("symbol"), f"Bản đồ nhiệt theo ngành · {moc['nhan'].lower()}")
    st.caption("Mỗi ô là một mã HOSE có giao dịch, gom theo ngành ICB: diện tích theo giá trị khớp lệnh, màu theo % thay "
               "đổi so với tham chiếu (đỏ giảm, xám đứng giá, xanh tăng; đậm nhất ở ±5%). Rê chuột vào một ô "
               "để xem tên công ty, % thay đổi và giá trị khớp. **Bấm vào một ngành hoặc một mã** để phóng to cả ngành "
               "đó. Các mã giao dịch nhỏ được gom thành ô **\"n mã nhỏ khác\"** (ngành nhỏ: **\"n ngành nhỏ khác\"**): bấm "
               "vào ô đó để phóng to, các mã nhỏ sẽ hiện đủ lớn để đọc. Bấm tên cấp trên (ví dụ **HOSE**) trên thanh "
               "đường dẫn ở đầu bản đồ để quay lại. Bản đồ đứng yên tại cùng mốc với cả trang.")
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
            f'<span class="phu">&nbsp;điểm {nd["diem"]:+d} (thang −{len(nd["tin_hieu"])} đến +{len(nd["tin_hieu"])}: '
            f'{sum(t[1] > 0 for t in nd["tin_hieu"])} tích cực, {sum(t[1] < 0 for t in nd["tin_hieu"])} tiêu cực, '
            f'{sum(t[1] == 0 for t in nd["tin_hieu"])} trung tính)</span>'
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

    with st.container(border=True, key="the_top_da"):
        html_md(f'<div class="tieu-de">Đà tăng / đà giảm · {nhom}</div>')
        cot = st.columns(2, gap="large")
        for c, tieu_de, x in [(cot[0], "Top 5 đà tăng", ls.nlargest(5)), (cot[1], "Top 5 đà giảm", ls.nsmallest(5))]:
            with c:
                html_md(f'<div class="phu" style="margin-bottom:2px">{tieu_de}</div>')
                for ma, v in x.items():
                    d = st.columns([3, 2], vertical_alignment="center")
                    with d[0]:
                        if st.button(ma, key=f"lk_tq_{ma}", help=goi_y_ma(ma, "Bấm để xem chi tiết chấm điểm")):
                            mo_chi_tiet_cham_diem(du, ma, "Tổng quan")
                    d[1].markdown(f'<div style="text-align:right" class="{ui.lop_dau(v)}">{v * 100:+.1f}%</div>',
                                  unsafe_allow_html=True)
        html_md(f'<div class="ghi-chu">Đà = lợi suất 60 phiên (khoảng 3 tháng) tính đến mốc, cùng cửa sổ với tiêu chí '
                f'động lượng; không phải % tăng/giảm trong ngày. Bấm mã để xem chi tiết chấm điểm.'
                f'{" Chỉ gồm mã có thanh khoản bình quân 20 phiên ≥ 10 tỷ." if nhom != NHOM["VN30"] else ""}</div>')
    if st.button("Xem bảng xếp hạng ở trang Chấm điểm →", key="tq_xem_cd"):
        st.session_state["cd_xem"] = {"cap": 1}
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
    nen = nen_ngay_den_moc(ngay, den_phut, khoa_ip())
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
                                 line=dict(color=mbd("phu"), width=1.4, dash="dash"),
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
                                 line=dict(color=mbd("chu"), width=1.6), hovertemplate="TB 5 phiên: %{y:+.0f}<extra></extra>"))
        fig.update_layout(title="Độ rộng HOSE: số mã tăng trừ số mã giảm (SSI)")
        ve(fig, 280)


# ======================= Trang: Bảng giá (real-time) =======================
def nhom_cua_ma(du, ma):
    dm = du["danh_muc"].set_index("symbol")
    return "VN30" if ma in dm.index and dm.loc[ma, "la_vn30"] else "NGOAI_VN30"


CHU_GIAI_BANG_GIA = (
    '<div class="bang-chu-giai">'
    '<table><tr><th colspan="2">Màu của giá</th></tr>'
    '<tr><td><span class="tang">xanh lá</span></td><td>tăng so với giá tham chiếu</td></tr>'
    '<tr><td><span class="giam">đỏ</span></td><td>giảm so với giá tham chiếu</td></tr>'
    '<tr><td><span class="tc">vàng</span></td><td>bằng giá tham chiếu (giá đóng cửa phiên trước)</td></tr>'
    '<tr><td><span class="tran">tím</span></td><td>giá trần (tham chiếu +7%)</td></tr>'
    '<tr><td><span class="san">xanh lam</span></td><td>giá sàn (tham chiếu −7%)</td></tr></table>'
    '<table><tr><th colspan="2">Cột và ký hiệu</th></tr>'
    '<tr><td><b>Đơn vị</b></td><td>giá: nghìn đồng · KL: cổ phiếu</td></tr>'
    '<tr><td><b>OBI</b></td><td>(KL đặt mua 3 bước − KL đặt bán 3 bước) / tổng; từ −1 (áp lực bán) đến +1 (áp lực mua)'
    '</td></tr>'
    '<tr><td><b>Nhịp TK</b></td><td>giá trị đã khớp ÷ (thanh khoản bình quân 20 phiên × phần thời gian giao dịch đã qua); '
    '&gt; 1 là sôi động hơn bình thường, <span class="tc"><b>từ 2x</b></span> là đột biến (tô vàng)</td></tr>'
    '<tr><td><b>Room còn</b></td><td>phần room khối ngoại còn được mua, % tổng room</td></tr>'
    '<tr><td><b>*</b></td><td>chưa có sổ lệnh của mã trong phiên</td></tr></table></div>')


def trang_bang_gia(du, tt_nhom):
    st.markdown("## Bảng giá")
    dm = du["danh_muc"].set_index("symbol")
    ss = st.session_state
    ma = ss.get("ma_chon")
    # ---- Chế độ xem MỘT mã: chỉ hiện phần của mã đó ----
    if ma in dm.index:
        if ss.get("_bg_da_cuon") != ma:                  # vừa mở chi tiết mã: đưa trang về đầu
            ss["_bg_da_cuon"] = ma
            cuon_len_dau_trang()
        c = st.columns([1.6, 1.4, 1.3, 4.5], vertical_alignment="center")
        if c[0].button("← Quay lại bảng giá", key="bg_dong"):
            ss["ma_chon"] = ss["_bg_da_cuon"] = None
            st.rerun()
        if c[1].button("Xem chấm điểm →", key="bg_sang_cd"):
            mo_chi_tiet_cham_diem(du, ma, "Bảng giá")
        if c[2].button("Xem dự báo →", key="bg_sang_db"):
            ss["db_ma_xem"], ss["_chuyen_trang"] = ma, "Dự báo & rủi ro"
            st.rerun()
        with st.container(border=True):
            khu_chi_tiet_ma(du, ma, tt_nhom[nhom_cua_ma(du, ma)])
        return
    ss["ma_chon"] = ss["_bg_da_cuon"] = None
    khu_bang_chi_so(du)
    html_md('<div class="ghi-chu" style="margin:2px 0 6px">Gõ mã vào ô <b>Tìm mã</b> ở góc phải trên để xem giá, sổ '
            'lệnh và biểu đồ trong ngày của một mã.</div>')
    # ---- Bộ lọc và bảng giá ----
    d = bo_loc_pham_vi(du["danh_muc"], "bg")
    c = st.columns([1.4, 1, 3])
    sap_xep = c[0].selectbox("Sắp xếp", ["Giá trị khớp (cao → thấp)", "% thay đổi (cao → thấp)",
                                         "% thay đổi (thấp → cao)", "Nhịp TK (sôi động nhất)", "OBI (cao → thấp)",
                                         "Mã (A → Z)"], key="bg_sx")
    so_dong = c[1].selectbox("Số dòng", [30, 50, 100, 200, "Tất cả"], index=1, key="bg_sd")
    with st.expander("Chú thích bảng giá: màu của giá và ý nghĩa các cột", expanded=True):
        html_md(CHU_GIAI_BANG_GIA)
    khu_bang_gia(du, tt_nhom, list(d["symbol"]), sap_xep, so_dong)


def adtv_truoc_hose(tt_nhom, ngay):
    return pd.concat([adtv_truoc(t, ngay) for t in tt_nhom.values()])


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_bang_gia(du, tt_nhom, cac_ma, sap_xep, so_dong):
    if not cac_ma:
        st.info("Không có mã nào khớp bộ lọc.")
        return
    tp = trong_phien_moi_nhat(khoa_ip()) if DB_INTRADAY.exists() else None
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
               "% thay đổi (thấp → cao)": ("chg_pct", True), "Nhịp TK (sôi động nhất)": ("nhip", False),
               "OBI (cao → thấp)": ("obi", False), "Mã (A → Z)": ("symbol", True)}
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
        luc = moi_nhat.strftime('%H:%M:%S')
        pha, nhan_pha = pha_phien()
        if pha in PHA_KHOP_LENH:
            trang_thai = f"cập nhật {luc}"
            tre = (gio_vn().replace(tzinfo=None) - moi_nhat.to_pydatetime().replace(tzinfo=None)).total_seconds()
            if tre > 120:
                st.warning(f"Đang {nhan_pha.lower()} nhưng chưa nhận dữ liệu mới từ SSI kể từ {luc}; web đang tự kết nối "
                           f"lại. Bảng dưới đây là số liệu lúc {luc}.")
        else:
            trang_thai = f"{nhan_pha} · ngừng cập nhật lúc {luc}"
            html_md(f'<div class="the" style="padding:8px 14px;margin-bottom:6px"><b>{nhan_pha}</b> · bảng giá đứng ở '
                    f'lần cập nhật cuối lúc <b>{luc}</b>, sẽ chạy lại khi phiên kế tiếp mở cửa.</div>')
    else:
        trang_thai = f"phiên {ngay} (phiên gần nhất có dữ liệu)"
    so_co_gia = int(df_day["price"].notna().sum()) if "price" in df_day else 0
    so_sl = so_co_gia - int(df_day["khong_so_lenh"].sum()) if "khong_so_lenh" in df_day else 0
    html_md(f'<div class="ghi-chu" style="margin-bottom:4px">{trang_thai} · hiển thị {len(df)}/{tong} mã · '
            f'{so_co_gia} mã có giao dịch, trong đó {so_sl} mã có sổ lệnh · tham chiếu: {nguon} · làm mới mỗi '
            f'{CHU_KY_LAM_MOI} giây (trễ khoảng 3–5 giây so với sàn)</div>')
    if so_co_gia and so_sl == 0 and not trong_gio_giao_dich():
        html_md(f'<div class="the" style="padding:8px 14px;margin-bottom:6px"><span class="tc">Chưa có sổ lệnh cuối phiên '
                f'{ngay[8:10]}/{ngay[5:7]}.</span> <span class="phu">SSI chỉ gửi sổ lệnh (3 bước giá mua/bán) qua WebSocket '
                'trong lúc đang giao dịch và không cung cấp lại sau giờ; kết nối thử ngoài giờ không nhận được thông điệp nào. '
                'Sổ lệnh cuối phiên chỉ có khi có máy đang kết nối lúc đóng cửa (14:45–15:00): web đang chạy, hoặc lượt ghi '
                'tự động trên máy chủ GitHub mỗi ngày giao dịch. Giá khớp, khối lượng, cao/thấp, '
                'khối ngoại bên dưới vẫn là số liệu chính thức.</span></div>')
    html_md(ui.bang_gia_html(df, st.session_state.get("_ten_ma", {})))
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
    nut_danh_muc(ma, "bg")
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
                                   marker_color=[ui.TANG if (x or 0) >= 67 else ui.GIAM if (x or 0) < 34 else mbd("tc")
                                                 for x in v],
                                   hovertemplate="%{y}: %{x:.0f} điểm<extra></extra>"))
            fig.add_vline(x=50, line_color=mbd("vach"), line_dash="dot")
            fig.update_layout(title=f"Điểm từng tiêu chí (0–100) trong nhóm {nhom}", xaxis=dict(range=[0, 100]),
                              hovermode="closest")
            ve(fig, 300)
            st.caption(giai_thich(dong) + " Chi tiết cách chấm: trang Chấm điểm & lọc.")


def khu_lich_su_dai(ma, s):
    st.markdown("#### Lịch sử giá dài hạn")
    ss_ = st.session_state
    if not (ss_.get("key") and ss_.get("secret")):
        st.info("Chưa kết nối được nguồn dữ liệu SSI nên chưa lấy được lịch sử giá dài hạn.")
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
                fig.add_hline(y=r / 1000, line_color=mbd("tc"), line_dash="dot", line_width=1,
                              annotation_text="Tham chiếu", annotation_font_color=mbd("tc"))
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
                st.warning(f"OBI hiện tại {obi_cuoi:+.2f} vượt ngưỡng {nguong:.2f} (cao hơn 80% số phiên trong lịch sử): áp lực "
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
    live = gia_trong_phien(khoa_ip())
    s = du["stock"]
    if live and live["ngay"] > du["lich"][-1]:
        ref, _, _ = tham_chieu_va_tran_san(du, live["ngay"])
        gia = live["gia"].combine_first(ref)
        return gia, ref, live["ngay"], live["luc"].strftime("%H:%M:%S"), True, live
    ngay = du["lich"][-1]
    ref, _, _ = tham_chieu_va_tran_san(du, ngay)
    return s[s["trading_date"] == ngay].set_index("symbol")["close"], ref, ngay, "15:00", False, None


def xep_hang_nhom(du, tt, g, ws, nguong, rr=None, gioi_han="tat_ca", chinh_thuc=False):
    """Bảng xếp hạng một nhóm: điểm TẠM TÍNH nếu phiên đang diễn ra (giá và khối ngoại trực tiếp), ngược lại điểm chốt
    phiên gần nhất. Trả về (bảng, nhãn thời điểm, có phải tạm tính)."""
    from src.finance.factors import nhan_to_trong_phien
    from src.finance.scoring import diem_mot_phien
    gia, ref, ngay, luc, dang_phien, live = gia_hien_tai(du)
    dm = du["danh_muc"].set_index("symbol")
    ngay_cuoi = du["lich"][-1]
    if chinh_thuc and dang_phien:               # bảng tin cần điểm CHÍNH THỨC của phiên gần nhất làm mốc so sánh
        s_ = du["stock"]
        gia = s_[s_["trading_date"] == ngay_cuoi].set_index("symbol")["close"]
        ref = tham_chieu_va_tran_san(du, ngay_cuoi)[0]
        ngay, dang_phien = ngay_cuoi, False
    if dang_phien:
        fnet = live["fnet"]
        if fnet is not None:
            fnet = fnet.reindex(tt["bang"]["close"].columns).fillna(0.0)   # không có thông điệp = không giao dịch
        nt_mot = nhan_to_trong_phien(tt["bang"], tt["nt"], gia, fnet)
        kq_mot = diem_mot_phien(nt_mot, ws, nguong)
        bx = bang_xep_hang(tt["nt"], tt["kq"], ngay_cuoi, nguong, mot_phien=(nt_mot, kq_mot))
        dang_mo = la_hom_nay(ngay) and gio_vn().time() < moc_phien.GIO_CHOT_NGAY
        nhan = ((f"Điểm tạm tính theo giá khớp mới nhất ngày {ngay[8:10]}/{ngay[5:7]} (đang trong phút {luc[:5]}), "
                 "chốt sau 15:00" if dang_mo
                 else f"Điểm tạm tính theo giá cuối ngày {ngay[8:10]}/{ngay[5:7]}, tự thay bằng điểm chính thức khi tải "
                      "xong số liệu cuối ngày của SSI")
                + ("" if fnet is not None else "; khối ngoại của ngày này chưa có, đang dùng số của phiên trước"))
    else:
        bx = bang_xep_hang(tt["nt"], tt["kq"], ngay_cuoi, nguong)
        nhan = f"Điểm chốt phiên {ngay[8:10]}/{ngay[5:7]}/{ngay[:4]}"
    bx = them_hang_nganh(bx, dm["icb_name"])
    bx["gia"] = gia.reindex(bx.index)
    bx["doi"] = bx["gia"] / ref.reindex(bx.index) - 1
    from src.finance.du_bao import qua_gioi_han_rui_ro
    if rr is not None:
        bx["b_hat"] = rr["b_hat"].reindex(bx.index)
        bx["rui_ro"] = rr["muc"].reindex(bx.index)
        bx["qua_ho_so"] = qua_gioi_han_rui_ro(bx["rui_ro"], gioi_han)
    else:                                   # chưa có mô hình dự báo: hồ sơ chỉ áp dụng trọng số
        bx["b_hat"], bx["rui_ro"], bx["qua_ho_so"] = np.nan, None, True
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
    """Chuyển giữa bảng tổng hợp (cấp 1), một ngành (cấp 2), một mã (cấp 3). Vào/ra chế độ chi tiết thì vẽ lại cả trang
    (phần hồ sơ, độ tin cậy ở đầu trang chỉ hiện ở bảng tổng hợp); đi trong chế độ chi tiết thì chỉ vẽ lại khu này."""
    cu = st.session_state.get("cd_xem", {}).get("cap", 1)
    st.session_state["cd_xem"] = xem
    if (cu > 1) != (xem.get("cap", 1) > 1):
        st.rerun()
    st.rerun(scope="fragment")


def trang_cham_diem(du, tt_nhom, phien_ban):
    st.markdown("## Chấm điểm & lọc")
    if st.session_state.get("cd_xem", {}).get("cap", 1) > 1:       # đang xem chi tiết: chỉ hiện phần chi tiết
        khu_cham_diem(du, tt_nhom, trong_so_hien_tai(), nguong_hien_tai(), phien_ban)
        return
    khu_ho_so()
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
            "là **trung bình có trọng số của 4 điểm** đó (vẫn 0–100); thứ hạng trong nhóm xếp theo điểm tổng. **VN30 và HOSE ngoài VN30 chấm "
            "riêng**, không so mã nhỏ với mã lớn. Trong phiên, điểm **tạm tính** từ giá và khối ngoại trực tiếp (động "
            "lượng, khối ngoại thay đổi; thanh khoản và cung cầu theo phiên đã xong vì số liệu đặt lệnh cả ngày chỉ có "
            "sau phiên); chốt sau 15:00.")
    khu_cham_diem(du, tt_nhom, trong_so_hien_tai(), nguong_hien_tai(), phien_ban)


def mo_ta_trong_so(ws: dict) -> str:
    tong = sum(ws.values()) or 1.0
    return " · ".join(f"{TEN_TC[k]} {ws[k] / tong * 100:.0f}%" for k in NHAN_TO)


def _dong_bo_widget(khoa, gia_tri):
    """Giữ widget (có key) khớp với cài đặt khi cài đặt đổi từ nơi khác (đăng nhập, đổi hồ sơ)."""
    if khoa not in st.session_state or st.session_state.get(f"_{khoa}_goc") != gia_tri:
        st.session_state[khoa] = gia_tri
        st.session_state[f"_{khoa}_goc"] = gia_tri


def khu_ho_so():
    """Thanh hồ sơ đầu tư ở đầu trang: mỗi hồ sơ = trọng số 4 tiêu chí + giới hạn rủi ro dự báo. Áp dụng cho bảng xếp
    hạng; đã đăng nhập thì tự lưu vào tài khoản."""
    ss = st.session_state
    cd = ss["cai_dat"]
    ds = list(config.HO_SO) + ["Tùy chỉnh"]
    _dong_bo_widget("cd_ho_so", cd["ho_so"])
    chon = st.radio("Hồ sơ đầu tư", ds, horizontal=True, key="cd_ho_so",
                    help="Chọn theo mục tiêu và mức chấp nhận rủi ro của bạn (hoặc của khách hàng nếu bạn là môi giới). Hồ sơ đổi trọng số "
                         "4 tiêu chí và giới hạn mức rủi ro dự báo; điểm vẫn xếp hạng trên toàn nhóm, mã vượt giới hạn "
                         "rủi ro chỉ bị ẩn.")
    if chon != cd["ho_so"]:
        if chon == "Tùy chỉnh":                       # bắt đầu tùy chỉnh từ hồ sơ đang dùng
            cd["tuy_chinh"], cd["rui_ro_tc"] = trong_so_hien_tai(), gioi_han_hien_tai()
            cd["nguong_adtv_ty"] = nguong_hien_tai() / 1e9
        cd["ho_so"] = chon
        ss["_cd_ho_so_goc"] = chon
        luu_neu_dang_nhap()
        st.rerun()
    if cd["ho_so"] == "Tùy chỉnh":
        with st.container(border=True):
            cot = st.columns(4)
            moi = {}
            for i, k in enumerate(NHAN_TO):
                _dong_bo_widget(f"tc_w_{k}", float(cd["tuy_chinh"][k]))
                moi[k] = cot[i].slider(f"Trọng số {TEN_TC[k].lower()}", 0.0, 3.0, step=0.5, key=f"tc_w_{k}")
            c2 = st.columns([2, 2, 3])
            ds_rr = list(config.GIOI_HAN_RUI_RO)
            _dong_bo_widget("tc_rr", cd["rui_ro_tc"])
            rr = c2[0].selectbox("Giới hạn rủi ro dự báo", ds_rr, format_func=config.GIOI_HAN_RUI_RO.get, key="tc_rr")
            _dong_bo_widget("tc_ng", float(cd["nguong_adtv_ty"]))
            ng = c2[1].number_input("Ngưỡng thanh khoản HOSE ngoài VN30 (tỷ/phiên)", 0.0, 500.0, step=5.0, key="tc_ng",
                                    help="Mã có thanh khoản bình quân 20 phiên dưới ngưỡng không được xếp hạng. "
                                         "VN30 không lọc.")
            if sum(moi.values()) <= 0:
                st.warning("Cần ít nhất một trọng số lớn hơn 0; đang giữ trọng số trước đó.")
            elif moi != cd["tuy_chinh"] or rr != cd["rui_ro_tc"] or ng != cd["nguong_adtv_ty"]:
                cd["tuy_chinh"], cd["rui_ro_tc"], cd["nguong_adtv_ty"] = moi, rr, ng
                for khoa, v in [("tc_rr", rr), ("tc_ng", ng)] + [(f"tc_w_{k}", moi[k]) for k in NHAN_TO]:
                    ss[f"_{khoa}_goc"] = v
                luu_neu_dang_nhap()
                st.rerun()
    y = ("Bạn tự đặt trọng số, giới hạn rủi ro và ngưỡng thanh khoản." if cd["ho_so"] == "Tùy chỉnh"
         else config.HO_SO[cd["ho_so"]]["y_tuong"])
    luu = ("tự lưu vào tài khoản" if ss.get("nguoi_dung") else "chế độ Khách: chỉ giữ đến khi đóng trình duyệt")
    html_md(f'<div class="the" style="padding:8px 14px"><b>{html.escape(cd["ho_so"])}</b> <span class="phu">· {y}</span>'
            f'<div class="ghi-chu" style="margin-top:4px">Trọng số: {mo_ta_trong_so(trong_so_hien_tai())} · Rủi ro: '
            f'{config.GIOI_HAN_RUI_RO[gioi_han_hien_tai()].lower()} · Ngưỡng thanh khoản HOSE ngoài VN30: '
            f'{nguong_hien_tai() / 1e9:,.0f} tỷ/phiên · {luu}</div></div>')
    with st.expander("Quy tắc của các hồ sơ"):
        dong = ["| Hồ sơ | Trọng số (động lượng · thanh khoản · cung cầu · khối ngoại) | Giới hạn rủi ro dự báo | Căn cứ |",
                "|---|---|---|---|"]
        can_cu = {"Thận trọng": "Thanh khoản cao thì dễ mua bán, chi phí giao dịch thấp (Amihud, 2002)",
                  "Cân bằng": "Trọng số đều khi không có căn cứ đáng tin để ưu tiên tiêu chí nào (DeMiguel, Garlappi "
                              "& Uppal, 2009)",
                  "Chủ động": "Động lượng giá khung 3–12 tháng (Jegadeesh & Titman, 1993)"}
        for ten, h in config.HO_SO.items():
            w = config.BO_TRONG_SO[ten]
            dong.append(f"| **{ten}** | {' · '.join(f'{w[k]:g}' for k in NHAN_TO)} | "
                        f"{config.GIOI_HAN_RUI_RO[h['rui_ro']]} | {can_cu[ten]} |")
        st.markdown("\n".join(dong))
        st.markdown(
            "- **Mức rủi ro** là dự báo dao động của **nửa phiên kế tiếp**, cùng số ở trang Dự báo & rủi ro: thấp dưới "
            "±1%, trung bình ±1–2,5%, cao trên ±2,5%. Có giới hạn rủi ro thì mã **chưa đủ lịch sử để dự báo** cũng bị "
            "ẩn (chưa biết rủi ro).\n"
            "- **Giới hạn rủi ro chỉ ẩn mã, không chấm lại điểm**: điểm vẫn là thứ hạng trên toàn nhóm, để so được giữa "
            "các hồ sơ và với kết quả kiểm chứng.\n"
            "- **Mức nhấn \"2\"** (gấp đôi một tiêu chí) là **quy ước thiết kế**, không tối ưu theo dữ liệu quá khứ. "
            "Ngưỡng thanh khoản xếp hạng chung 10 tỷ/phiên cho mọi hồ sơ, chỉ đổi ở Tùy chỉnh.\n"
            "- Phần kiểm chứng (trang Phương pháp & kiểm chứng) kiểm định với hồ sơ **Cân bằng**; độ tin cậy bên dưới là của cấu hình đó.")


def rui_ro_hien_tai(du, phien_ban):
    """Mức rủi ro dự báo cho nửa phiên kế tiếp của từng mã (cùng số trang Dự báo). Trả (bảng | None, mục tiêu dự báo)."""
    from src.finance import du_bao as db
    mt = db.muc_tieu(gio_vn(), moc_phien.ngay_lam_viec_sau)
    mh = mo_hinh_bien_do(phien_ban, khoa_mo_hinh())
    if not mh.get("du"):
        return None, mt
    dm = du["danh_muc"].set_index("symbol")
    nhom = pd.Series(np.where(dm["la_vn30"], "VN30", "NGOAI_VN30"), index=dm.index)
    return db.rui_ro_tung_ma(mh["ke_tiep"], {g: mh[g]["k"] for g in NHOM}, nhom, mt["buoi"]), mt


MAU_RUI_RO = {"Thấp": "tang", "Trung bình": "tc", "Cao": "giam"}


def o_rui_ro(muc, b_hat):
    if muc is None or (isinstance(muc, float) and pd.isna(muc)):
        return '<span class="phu" title="Chưa đủ lịch sử để dự báo">—</span>'
    return f'<span class="{MAU_RUI_RO[muc]}" title="Dự báo dao động ±{b_hat * 100:.2f}%">{muc}</span>'


def khu_do_tin_cay(phien_ban):
    """Nhãn độ tin cậy lấy từ kết quả kiểm chứng (điểm cao có thật sự đi kèm lợi suất cao hơn không)."""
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
            'lời hơn. Chi tiết ở trang Phương pháp &amp; kiểm chứng, tab Kết quả kiểm chứng, câu 1.</div></div>')


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_cham_diem(du, tt_nhom, ws, nguong_hose, phien_ban):
    xem = st.session_state.setdefault("cd_xem", {"cap": 1})
    rr, mt = rui_ro_hien_tai(du, phien_ban)
    gh = gioi_han_hien_tai()
    bang = {}
    for g in NHOM:
        bang[g] = xep_hang_nhom(du, tt_nhom[g], g, ws, nguong_nhom(g, nguong_hose), rr, gh)
    ss = st.session_state
    if "_cd_tab_moi" in ss:                             # mở tab từ trang khác (vd Tài khoản)
        ss["_cd_tab_luu"] = ss.pop("_cd_tab_moi")
        ss["cd_tab"] = ss["_cd_tab_luu"]
    elif "cd_tab" not in ss:                            # trạng thái widget bị dọn khi rời trang: giữ tab đang xem
        ss["cd_tab"] = ss.get("_cd_tab_luu", "Xếp hạng")
    if xem["cap"] > 1:                                  # chế độ chi tiết: không hiện thanh chọn phần xem
        tab = ss.get("_cd_tab_luu", "Xếp hạng")
        ss.pop("cd_tab", None)
    else:
        tab = st.radio("Phần xem", ["Xếp hạng", "Danh mục của tôi"], horizontal=True, key="cd_tab",
                       label_visibility="collapsed")
    ss["_cd_tab_luu"] = tab
    if ss.get("_cd_tab_cu") not in (None, tab) and not xem.get("tu"):
        xem = ss["cd_xem"] = {"cap": 1}                 # đổi phần xem: về đầu phần đó
    ss["_cd_tab_cu"] = tab
    moi = {g: frozenset() for g in NHOM}                # (đã bỏ nhãn MỚI/RỜI so với phiên trước: dễ gây hiểu nhầm)
    nhan, dang_phien = bang["VN30"][1], bang["VN30"][2]
    nhan_rr = (f'rủi ro = dự báo dao động {TEN_BUOI[mt["buoi"]]} {mt["ngay"][8:10]}/{mt["ngay"][5:7]}' if rr is not None
               else "chưa có dự báo rủi ro (thiếu lịch sử nửa phiên), hồ sơ chỉ áp dụng trọng số")
    html_md(f'<div class="ghi-chu" style="margin:4px 0 8px">{"<b>" + nhan + "</b>" if dang_phien else nhan} · {nhan_rr} · '
            + (f'<b>cập nhật lần cuối {gio_vn():%H:%M:%S}</b>, tự cập nhật mỗi {CHU_KY_LAM_MOI} giây (giá trễ khoảng 3–5 giây so với sàn)' if dang_phien
             else 'không đổi đến phiên sau') + '</div>')
    # ---- đường dẫn quay lại ----
    vi_tri = (xem["cap"], xem.get("nhom"), xem.get("nganh"), xem.get("ma"))
    html_md('<div id="moc-cham-diem"></div>')
    if xem["cap"] > 1 and ss.get("_cd_da_cuon") != vi_tri:     # vừa mở ngành / mã: cuộn tới đầu phần này
        cuon_len_dau_trang("moc-cham-diem")
    ss["_cd_da_cuon"] = vi_tri
    if xem["cap"] > 1 and xem.get("tu"):
        c = st.columns([2.6, 8], vertical_alignment="center")
        with c[0]:
            if st.button(f"← Quay lại {xem['tu']}", key="bc_quay"):
                tu = xem["tu"]
                ss["cd_xem"] = {"cap": 1}
                if tu in TRANG:
                    ss["_chuyen_trang"] = tu
                st.rerun()
    elif xem["cap"] > 1:
        # nút Quay lại rõ ràng (lùi một bậc: mã -> ngành -> tổng hợp) + đường dẫn bấm được ở bên cạnh
        len_mot_bac = xem["cap"] == 3 and xem.get("nganh")
        c = st.columns([1.3, 1.6, 0.15, 2.4, 0.15, 1.2, 4.5], vertical_alignment="center")
        with c[0]:
            if st.button("← Quay lại", key="bc_quay_bac",
                         help="Về danh sách ngành " + xem["nganh"] if len_mot_bac else "Về bảng tổng hợp theo ngành"):
                if len_mot_bac:
                    di_den(cap=2, nhom=xem["nhom"], nganh=xem["nganh"])
                else:
                    di_den(cap=1)
        with c[1]:
            if st.button("Tổng hợp theo ngành", key="lk_bc_tong"):
                di_den(cap=1)
        if xem.get("nganh"):
            c[2].markdown("›")
            with c[3]:
                if st.button(xem["nganh"], key="lk_bc_nganh"):
                    di_den(cap=2, nhom=xem["nhom"], nganh=xem["nganh"])
        if xem["cap"] == 3:
            c[4].markdown("›")
            c[5].markdown(f"**{xem['ma']}**")
    if xem["cap"] == 3:
        tang_3_ma(du, xem["nhom"], xem["ma"], bang[xem["nhom"]][0], tt_nhom[xem["nhom"]], phien_ban, xem.get("nganh"),
                  {g_: bang[g_][0] for g_ in NHOM})
    elif tab == "Danh mục của tôi":
        tab_danh_muc(du, {g: bang[g][0] for g in NHOM})
    elif xem["cap"] == 1:
        for g, ten in NHOM.items():
            tang_1_nhom(g, ten, *bang[g][:1], nguong_nhom(g, nguong_hose), phien_ban)
    elif xem["cap"] == 2:
        tang_2_nganh(xem["nhom"], xem["nganh"], bang[xem["nhom"]][0], moi[xem["nhom"]])
    else:
        tang_3_ma(du, xem["nhom"], xem["ma"], bang[xem["nhom"]][0], tt_nhom[xem["nhom"]], phien_ban, xem.get("nganh"),
                  {g_: bang[g_][0] for g_ in NHOM})


COT_DM = [0.8, 9.6, 0.6]
O_DM = [2.4, 1.0, 0.8, 0.7, 0.85, 0.55, 0.85, 1.0, 0.75, 0.95]


def tab_danh_muc(du, bx_theo_nhom):
    """Danh mục của tôi: mã đang nắm giữ (có số lượng) hoặc chỉ theo dõi, soi bằng chính bộ lọc và hồ sơ đang chọn."""
    ss = st.session_state
    cd = ss["cai_dat"]
    dm = du["danh_muc"].set_index("symbol")
    nhom_cua_ma = pd.Series(np.where(dm["la_vn30"], "VN30", "NGOAI_VN30"), index=dm.index)
    if la_khach():
        html_md('<div class="the" style="padding:14px 16px;margin:6px 0"><b>Danh mục của tôi dành cho tài khoản.</b> '
                '<span class="phu">Đăng nhập hoặc đăng ký (miễn phí) để thêm mã đang nắm giữ hay muốn theo dõi, nhập số '
                'lượng và lưu cho lần sau. Mỗi mã sẽ được soi bằng đúng bộ lọc của web: điểm, hạng trong nhóm, rủi ro dự '
                'báo nửa phiên tới, thanh khoản.</span></div>')
        if st.button("Đăng nhập / Đăng ký →", key="dm_sang_tk", type="primary"):
            _sang_tai_khoan()
            st.rerun()
        return
    html_md('<div class="ghi-chu" style="margin:2px 0 8px">Nhập mã bạn đang nắm giữ (kèm số lượng) hoặc chỉ muốn theo dõi '
            '(số lượng 0). Mỗi mã được soi bằng đúng bộ lọc của web: điểm và hạng trong nhóm theo hồ sơ '
            f'<b>{html.escape(cd["ho_so"])}</b>, rủi ro dự báo nửa phiên tới, thanh khoản. '
            + "Danh mục tự lưu vào tài khoản." + '</div>')
    with st.form("dm_them", clear_on_submit=True, border=False):
        c = st.columns([2.2, 2, 1.4, 3], vertical_alignment="bottom")
        ma = c[0].selectbox("Mã hoặc tên công ty", sorted(dm.index), index=None, placeholder="Gõ mã hoặc tên công ty",
                            format_func=lambda m: f"{m} · {ten_cong_ty(m)}" if ten_cong_ty(m) else m,
                            help="Gõ mã (vd: FPT) hoặc một phần tên công ty (vd: Vinamilk, Hòa Phát) để tìm.")
        sl = c[1].number_input("Số lượng đang giữ (để 0 nếu chưa mua, chỉ theo dõi)", min_value=0, max_value=10 ** 9, value=0, step=100)
        if c[2].form_submit_button("Thêm / cập nhật", type="primary", use_container_width=True) and ma:
            doi_danh_muc(ma, True, int(sl) or None)
            st.rerun(scope="fragment")
    if not cd["danh_muc"]:
        st.info("Danh mục đang trống. Thêm mã ở ô trên, hoặc bấm \"Thêm vào Danh mục của tôi\" khi xem chi tiết một mã.")
        return
    df = bang_danh_muc(cd["danh_muc"], bx_theo_nhom, nhom_cua_ma, dm["icb_name"])
    th = tong_hop_danh_muc(df)
    if th["so_giu"]:
        the = [ui.kpi("Tổng giá trị nắm giữ", f"{th['tong_gia_tri'] / 1e6:,.1f} tr.đ",
                      f"{th['so_giu']} mã đang giữ · {th['so_theo_doi']} mã chỉ theo dõi")]
        if pd.notna(th["dao_dong_tien"]):
            the.append(ui.kpi("Dao động dự kiến nửa phiên tới", f"±{th['dao_dong_tien'] / 1e6:,.1f} tr.đ",
                              f"±{th['dao_dong_pct'] * 100:.2f}% danh mục · cộng thẳng từng mã (giả định cùng chiều, mức "
                              "thận trọng)" + (f" · chưa tính {th['so_thieu_du_bao']} mã thiếu dự báo"
                                               if th["so_thieu_du_bao"] else "")))
        if not th["ty_trong_nganh"].empty:
            the.append(ui.kpi("Ngành chiếm tỷ trọng lớn nhất", html.escape(str(th["ty_trong_nganh"].index[0])),
                              f"{th['ty_trong_nganh'].iloc[0] * 100:.0f}% giá trị danh mục"))
        the.append(ui.kpi(f"Vượt giới hạn rủi ro của hồ sơ {cd['ho_so']}", f"{th['so_khong_hop']} / {th['so_ma']} mã",
                          config.GIOI_HAN_RUI_RO[gioi_han_hien_tai()].lower()
                          + (f" · {th['so_chua_ro']} mã chưa có dự báo (chưa biết rủi ro)" if th["so_chua_ro"] else ""),
                          "giam" if th["so_khong_hop"] else "tang"))
        html_md(ui.hang_kpi(the))
    df = df.assign(_giu=df["gia_tri"].notna()).sort_values(["_giu", "gia_tri", "diem"], ascending=[False, False, False])
    with st.container(key="bang_cd_dm"):
        c = st.columns(COT_DM, vertical_alignment="center")
        c[0].markdown(luoi([("Mã", "left")], [1], True), unsafe_allow_html=True)
        c[1].markdown(luoi([("Công ty", "left"), ("Nhóm", "left"), ("Số lượng", "right"), ("Giá", "right"), ("Giá trị (tr.đ)", "right"),
                            ("Điểm", "right"), ("Hạng trong nhóm", "right"), ("Rủi ro", "right"), ("Hợp hồ sơ", "right"),
                            ("So với TK bình quân", "right")], O_DM, True), unsafe_allow_html=True)
        for _, r in df.iterrows():
            ma = r["ma"]
            c = st.columns(COT_DM, vertical_alignment="center")
            with c[0]:
                if st.button(ma, key=f"lk_dm_{ma}", help=goi_y_ma(ma, "Bấm để xem chi tiết chấm điểm")) and pd.notna(r["nhom"]):
                    di_den(cap=3, nhom=r["nhom"], ma=ma, nganh=r["nganh"], tu="Danh mục của tôi")
            if pd.isna(r["diem"]):
                hang = f'<span class="phu" title="{html.escape(r["ghi_chu"] if isinstance(r["ghi_chu"], str) else "")}">chưa xếp hạng</span>'
                hop = '<span class="phu">—</span>'
            else:
                hang = f"{r['hang']:.0f}/{r['so_xep']}"
                hop = '<span class="tang">Có</span>' if r["qua_ho_so"] else '<span class="giam">Không</span>'
            tl = r["ty_le_adtv"]
            o_tl = ('<span class="phu">—</span>' if pd.isna(tl) else '<span class="phu">dưới 0.01%</span>' if tl < 1e-4
                    else f'<span class="{"giam" if tl >= 1 else ""}">{tl * 100:,.2f}%</span>')
            c[1].markdown(luoi([
                (f'<span class="phu" title="{html.escape(ten_cong_ty(ma, False))}">{html.escape(ten_cong_ty(ma))}</span>',
                 "left"),
                (NHOM.get(r["nhom"], "—"), "left"),
                (f'{r["so_luong"]:,.0f}' if pd.notna(r["so_luong"]) else '<span class="phu">theo dõi</span>', "right"),
                (o_gia(r["gia"], np.nan), "right"),
                (f'{r["gia_tri"] / 1e6:,.1f}' if pd.notna(r["gia_tri"]) else '<span class="phu">—</span>', "right"),
                (o_diem(r["diem"]), "right"), (hang, "right"),
                (o_rui_ro(r["rui_ro"], r["b_hat"]) if pd.notna(r["rui_ro"]) else '<span class="phu">ngoài phạm vi</span>',
                 "right"), (hop, "right"), (o_tl, "right")], O_DM), unsafe_allow_html=True)
            with c[2]:
                if st.button("Bỏ", key=f"lk_dm_bo_{ma}", help=f"Bỏ {ma} khỏi danh mục"):
                    doi_danh_muc(ma, False)
                    st.rerun(scope="fragment")
    thieu = []
    for _, r in df.iterrows():
        ly_do = []
        if pd.isna(r["diem"]):
            gc = r["ghi_chu"] if isinstance(r["ghi_chu"], str) and r["ghi_chu"] else "chưa đủ dữ liệu"
            ly_do.append(f"chưa xếp hạng ({gc[0].lower() + gc[1:]})")
        if pd.isna(r["rui_ro"]):
            ly_do.append(LY_DO_KHONG_DU_BAO)
        if ly_do:
            thieu.append(f"<b>{r['ma']}</b>: " + "; ".join(ly_do))
    if thieu:
        html_md('<div class="the" style="padding:8px 14px;margin-top:6px"><span class="phu">Mã chưa được web đánh giá đầy '
                'đủ (vẫn theo dõi giá và có trong bộ lọc "Chỉ Danh mục của tôi" ở các trang):</span><br>' + "<br>".join(thieu) +
                '</div>')
    html_md('<div class="ghi-chu" style="margin-top:6px">Giá theo giá khớp hiện tại (ngoài giờ: giá chốt gần nhất), đơn vị '
            'nghìn đồng. <b>So với TK bình quân</b> = giá trị nắm giữ / giá trị giao dịch bình quân 20 phiên của mã: '
            'trên 100% (tô đỏ) nghĩa là lượng nắm giữ lớn hơn cả một phiên giao dịch bình thường, khó bán nhanh. '
            '<b>Hợp hồ sơ</b> chỉ xét giới hạn rủi ro dự báo; mã chưa xếp hạng (thanh khoản dưới ngưỡng hoặc thiếu lịch '
            'sử) ghi "chưa xếp hạng". Muốn sửa số lượng: nhập lại mã với số lượng mới.</div>')
    tt = th["ty_trong_nganh"]
    if len(tt) >= 2:
        fig = go.Figure(go.Bar(x=(tt * 100).values[::-1], y=list(tt.index)[::-1], orientation="h", marker_color=S1,
                               hovertemplate="%{y}: %{x:.1f}%<extra></extra>"))
        fig.update_layout(title="Tỷ trọng theo ngành (% giá trị nắm giữ)", xaxis=dict(ticksuffix="%"))
        ve(fig, 60 + 34 * len(tt))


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
        yeu, nguoc = [], []
        for k in NHAN_TO:
            tk = bt.thong_ke_ic(ic[k])
            mo_ta = f"{TEN_TC[k].lower()} (IC {tk['ic_tb']:+.3f}, t = {tk['t_stat']:+.2f})"
            if pd.notna(tk["t_stat"]) and tk["t_stat"] <= -2:
                nguoc.append(mo_ta)
            elif not (pd.notna(tk["t_stat"]) and tk["ic_tb"] > 0 and tk["t_stat"] >= 2):
                yeu.append(mo_ta)
        if yeu:
            gc.append("Kiểm định trên dữ liệu thật: ở nhóm này, " + ", ".join(yeu) +
                      " chưa cho thấy mã điểm cao có lợi suất 5 phiên sau cao hơn.")
        if nguoc:
            gc.append("Ngược chiều: " + ", ".join(nguoc) + " - mã điểm cao ở tiêu chí này lại tăng kém hơn ở tuần sau. "
                      "Điểm vẫn giữ đúng định nghĩa (mô tả trạng thái), không đảo dấu sau khi xem kết quả.")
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
O_1 = [0.85, 0.85, 0.7, 0.9, 0.9, 0.9, 0.9, 0.9, 0.6]
SO_NGANH_MAC_DINH = 15


def loc_theo_ho_so(bx):
    """Bảng sau khi ẩn mã vượt giới hạn rủi ro (trừ khi người dùng bấm hiện lại) và dòng mô tả số mã bị ẩn."""
    if st.session_state.get("cd_hien_an") or bx["qua_ho_so"].all():
        return bx, ""
    an = bx[~bx["qua_ho_so"]]
    phan = []
    for muc, ten_muc in [("Cao", "rủi ro Cao"), ("Trung bình", "rủi ro Trung bình")]:
        n = int((an["rui_ro"] == muc).sum())
        if n:
            phan.append(f"{n} mã {ten_muc}")
    n0 = int(an["rui_ro"].isna().sum())
    if n0:
        phan.append(f"{n0} mã chưa đủ lịch sử để dự báo")
    return bx[bx["qua_ho_so"]], (f"Hồ sơ {st.session_state['cai_dat']['ho_so']} đang ẩn " + ", ".join(phan) + ".")


def nut_hien_an(khoa, mo_ta):
    """Dòng 'đang ẩn ...' kèm nút hiện lại / ẩn lại."""
    ss = st.session_state
    if ss.get("cd_hien_an"):
        c = st.columns([5, 1.2], vertical_alignment="center")
        c[0].markdown('<div class="ghi-chu">Đang hiện cả mã vượt giới hạn rủi ro của hồ sơ.</div>', unsafe_allow_html=True)
        with c[1]:
            if st.button("Ẩn theo hồ sơ", key=f"lk_an_{khoa}"):
                ss["cd_hien_an"] = False
                st.rerun(scope="fragment")
    elif mo_ta:
        c = st.columns([5, 1.2], vertical_alignment="center")
        c[0].markdown(f'<div class="ghi-chu">{mo_ta}</div>', unsafe_allow_html=True)
        with c[1]:
            if st.button("Hiện lại", key=f"lk_hien_{khoa}"):
                ss["cd_hien_an"] = True
                st.rerun(scope="fragment")


def nhan_ma(ma, moi):
    return f"{ma} · MỚI" if ma in moi else ma


def tang_1_nhom(g, ten, bx, nguong, phien_ban, moi=frozenset()):
    from src.finance.scoring import tong_hop_nganh
    so_loai = int(bx["diem"].isna().sum())
    bx, mo_ta_an = loc_theo_ho_so(bx)
    th = tong_hop_nganh(bx)
    st.markdown(f"#### {ten}")
    co_gioi_han = gioi_han_hien_tai() != "tat_ca"
    if co_gioi_han:
        nut_hien_an(f"t1_{g}", mo_ta_an)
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
                            *[(TEN_TC[k], "right") for k in NHAN_TO], ("Rủi ro", "right"), ("Số mã", "right")], O_1, True),
                      unsafe_allow_html=True)
        for i, r in hien.iterrows():
            dong = bx.loc[r["ma"]]
            c = st.columns(COT_1, vertical_alignment="center")
            with c[0]:
                if st.button(r["nganh"], key=f"lk_ng_{g}_{i}", help="Xem mọi mã của ngành này"):
                    di_den(cap=2, nhom=g, nganh=r["nganh"])
            c[1].markdown(luoi([(o_diem(r["diem_tb"]), "right")], [1]), unsafe_allow_html=True)
            with c[2]:
                if st.button(nhan_ma(r["ma"], moi), key=f"lk_ma_{g}_{i}", help=goi_y_ma(r["ma"], "Bấm để xem chi tiết chấm điểm" + (
                        " (MỚI vào nhóm 20% điểm cao nhất so với cuối phiên trước)" if r["ma"] in moi else ""))):
                    di_den(cap=3, nhom=g, ma=r["ma"], nganh=r["nganh"])
            c[3].markdown(luoi([(o_gia(dong["gia"], dong["doi"]), "right"), (o_doi(dong["doi"]), "right"),
                                (o_diem(r["diem"]), "right"), *[(o_diem(r[f"s_{k}"]), "right") for k in NHAN_TO],
                                (o_rui_ro(dong["rui_ro"], dong["b_hat"]), "right"),
                                (f'{r["so_ma_co_diem"]}/{r["so_ma"]}', "right")], O_1), unsafe_allow_html=True)
    if len(th) > SO_NGANH_MAC_DINH:
        if st.button(("Thu gọn" if het else f"Hiện tất cả {len(th)} ngành"), key=f"lk_het_{g}"):
            st.session_state[f"cd_het_{g}"] = not het
            st.rerun(scope="fragment")
    gc = ["Ngành chỉ có 1 mã được chấm thì mã nổi bật chính là mã duy nhất (ghi 1/1). Bấm tên ngành để xem mọi mã, bấm "
          "mã để xem vì sao được điểm này. Ngành "
          "theo phân ngành ICB của SSI. Cột Rủi ro là mức dao động dự báo của mã "
          "nổi bật ở nửa phiên kế tiếp (rê chuột để xem ±%)."]
    if g == "NGOAI_VN30" and so_loai:
        gc.append(f"{so_loai} mã không được xếp hạng (thanh khoản bình quân 20 phiên dưới {nguong / 1e9:,.0f} tỷ/phiên hoặc "
                  f"chưa đủ {config.CUA_SO_DONG_LUONG} phiên lịch sử); vẫn xem được khi bấm vào ngành.")
    gc += ghi_chu_nhom(g, phien_ban)
    html_md('<div class="ghi-chu" style="margin:4px 0 18px">' + "<br>".join(gc) + "</div>")


COT_2 = [1.0, 9.0]
O_2 = [0.85, 0.85, 0.8, 0.7, 0.8, 0.8, 0.8, 0.8, 0.85, 0.95, 2.8]


def tang_2_nganh(g, nganh, bx, moi=frozenset()):
    loc, mo_ta_an = loc_theo_ho_so(bx[bx["nganh"] == nganh])
    d = loc.sort_values("diem", ascending=False, na_position="last")
    st.markdown(f"#### {nganh} · {NHOM[g]}")
    if gioi_han_hien_tai() != "tat_ca":
        nut_hien_an(f"t2_{g}", mo_ta_an)
    co = d["diem"].notna().sum()
    html_md(f'<div class="ghi-chu">{co} mã được chấm điểm / {len(d)} mã của ngành trong nhóm {NHOM[g]}. Hạng ngành là '
            f'hạng giữa các mã cùng ngành trong nhóm. Bấm mã để xem chi tiết.</div>')
    with st.container(key=f"bang_cd2_{g}"):
        c = st.columns(COT_2, vertical_alignment="center")
        c[0].markdown(luoi([("Mã", "left")], [1], True), unsafe_allow_html=True)
        c[1].markdown(luoi([("Giá", "right"), ("+/- %", "right"), ("Hạng ngành", "right"), ("Điểm", "right"),
                            *[(TEN_TC[k], "right") for k in NHAN_TO], ("Rủi ro", "right"), ("Thanh khoản (tỷ)", "right"),
                            ("Ghi chú", "left")], O_2, True), unsafe_allow_html=True)
        for ma, r in d.iterrows():
            c = st.columns(COT_2, vertical_alignment="center")
            with c[0]:
                if st.button(nhan_ma(ma, moi), key=f"lk_ma2_{ma}",
                             help=goi_y_ma(ma, ("MỚI vào nhóm 20% điểm cao nhất so với cuối phiên trước. " if ma in moi else "")
                                           + "Bấm để xem chi tiết chấm điểm")):
                    di_den(cap=3, nhom=g, ma=ma, nganh=nganh)
            c[1].markdown(luoi([
                (o_gia(r["gia"], r["doi"]), "right"), (o_doi(r["doi"]), "right"),
                (f'{r["hang_nganh"]:.0f}/{r["so_ma_nganh"]:.0f}' if pd.notna(r["hang_nganh"]) else "—", "right"),
                (o_diem(r["diem"]), "right"), *[(o_diem(r[f"s_{k}"]), "right") for k in NHAN_TO],
                (o_rui_ro(r["rui_ro"], r["b_hat"]), "right"),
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


def tang_3_ma(du, g, ma, bx, tt, phien_ban, nganh=None, bx_cac_nhom=None):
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
                  f"hạng {r['hang']:.0f}/{so_xep} trong nhóm {NHOM[g]} · trung bình có trọng số 4 tiêu chí"
                  if pd.notna(r["diem"]) else "",
                  ui.lop_dau(r["diem"] - 50) if pd.notna(r["diem"]) else ""),
           ui.kpi("Hạng trong ngành", f"{r['hang_nganh']:.0f} / {r['so_ma_nganh']:.0f}" if pd.notna(r["hang_nganh"]) else "—",
                  html.escape(r["nganh"])),
           ui.kpi("Giá", o_gia(r["gia"], r["doi"]), o_doi(r["doi"]))]
    ho_so = st.session_state["cai_dat"]["ho_so"]
    if r["rui_ro"] is None or (isinstance(r["rui_ro"], float) and pd.isna(r["rui_ro"])):
        the.append(ui.kpi("Rủi ro dự báo nửa phiên tới", "—", "chưa đủ lịch sử để dự báo"))
    else:
        the.append(ui.kpi("Rủi ro dự báo nửa phiên tới", f'<span class="{MAU_RUI_RO[r["rui_ro"]]}">{r["rui_ro"]}</span>',
                          f'dao động dự kiến ±{r["b_hat"] * 100:.2f}% · chi tiết ở trang Dự báo'))
    the.append(ui.kpi(f"Hợp hồ sơ {ho_so}", "Có" if r["qua_ho_so"] else "Không",
                      "" if r["qua_ho_so"] else f"{config.GIOI_HAN_RUI_RO[gioi_han_hien_tai()].lower()}",
                      "tang" if r["qua_ho_so"] else "giam"))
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
    ts = trong_so_hien_tai()
    co = [k for k in NHAN_TO if pd.notna(r[f"s_{k}"]) and ts.get(k, 0) > 0]
    tong_ts = sum(ts[k] for k in co) or 1.0           # tiêu chí thiếu dữ liệu: chia lại trọng số trên phần còn lại
    phep = " + ".join(f"{TEN_NGAN[k].lower()} {r[f's_{k}']:.0f} × {ts[k] / tong_ts * 100:.0f}%" for k in co)
    st.caption(f"Cách đọc: mỗi điểm tiêu chí 0–100 là thứ hạng của mã trong nhóm {NHOM[g]} ({so_xep} mã được xếp hạng), "
               f"100 là tốt nhất nhóm. Điểm tổng = {phep}"
               + (f" = {r['diem']:.0f}" if pd.notna(r["diem"]) else "")
               + ". " + giai_thich(r))
    a, b = st.columns([5, 6])
    with a:
        vals = [r[f"s_{k}"] for k in NHAN_TO]
        fig = go.Figure(go.Bar(x=vals, y=[TEN_TC[k] for k in NHAN_TO], orientation="h",
                               marker_color=[ui.TANG if (v or 0) >= 67 else ui.GIAM if (v or 0) < 34 else mbd("tc")
                                             for v in vals],
                               hovertemplate="%{y}: %{x:.0f} điểm<extra></extra>"))
        fig.add_vline(x=50, line_color=mbd("vach"), line_dash="dot")
        fig.update_layout(title="Điểm từng tiêu chí (0–100, trong nhóm)", xaxis=dict(range=[0, 100]), hovermode="closest")
        ve(fig, 260)
    with b:
        s = du["stock"][du["stock"]["symbol"] == ma].sort_values("trading_date").tail(130)
        if not s.empty:
            fig = go.Figure(go.Scatter(x=s["trading_date"], y=s["close"] / 1000, mode="lines", line=dict(color=S1, width=2),
                                       hovertemplate="%{x}: %{y:,.2f}<extra></extra>", name="Đóng cửa"))
            if len(s) > config.CUA_SO_DONG_LUONG:
                goc = s["trading_date"].iloc[-config.CUA_SO_DONG_LUONG]
                fig.add_vline(x=goc, line_color=mbd("phu"), line_dash="dot")
                fig.add_annotation(x=goc, y=1, yref="paper", text="mốc 60 phiên", showarrow=False,
                                   font=dict(size=11, color=mbd("phu")), xanchor="left")
            fig.update_layout(title="Giá đóng cửa đã điều chỉnh (nghìn đồng)")
            ve(fig, 260)
    c = st.columns([2.2, 1.6, 1.8, 2.4])
    with c[0]:
        nut_danh_muc(ma, "cd")
    with c[1]:
        if st.button("Xem giá và sổ lệnh →", key="cd_sang_bg"):
            chuyen_den_co_phieu(ma)
    with c[2]:
        if st.button(f"Xem dự báo dao động {ma} →", key="cd_sang_db",
                     help="Biên độ dự báo nửa phiên tới của riêng mã này và lịch sử dự báo so với thực tế"):
            st.session_state["_db_ma_moi"] = ma
            st.session_state["_chuyen_trang"] = "Dự báo & rủi ro"
            st.rerun()
    khu_dien_bien_diem(ma, tt, r)
    khu_so_sanh(du, g, ma, bx_cac_nhom or {g: bx})


def khu_dien_bien_diem(ma, tt, r):
    """Điểm tổng (0–100, trung bình có trọng số 4 tiêu chí) và thứ hạng của mã qua 60 phiên gần nhất, theo đúng trọng
    số của hồ sơ đang chọn. Trả lời câu hỏi: mã này đang mạnh lên hay yếu đi theo bộ lọc?"""
    diem = tt["kq"]["diem"]
    if ma not in diem.columns:
        return
    s = diem[ma].dropna().tail(config.CUA_SO_DONG_LUONG)
    if len(s) < 5:
        return
    hang = diem.loc[s.index].rank(axis=1, ascending=False, method="min")[ma]
    so = diem.loc[s.index].notna().sum(axis=1)
    fig = go.Figure(go.Scatter(x=s.index, y=s.values, mode="lines+markers", line=dict(color=S1, width=2),
                               marker=dict(size=4), name="Điểm chính thức",
                               customdata=list(zip(hang.astype(int), so.astype(int))),
                               hovertemplate="%{x}: %{y:.0f} điểm · hạng %{customdata[0]}/%{customdata[1]}<extra></extra>"))
    if pd.notna(r["diem"]) and abs(r["diem"] - s.iloc[-1]) > 1e-9:
        fig.add_trace(go.Scatter(x=["hiện tại"], y=[r["diem"]], mode="markers", marker=dict(size=9, color=mbd("tc")),
                                 name="Điểm tạm tính", hovertemplate="Tạm tính: %{y:.0f} điểm<extra></extra>"))
    fig.update_layout(title=f"Diễn biến điểm tổng {len(s)} phiên gần nhất (0–100; rê chuột để xem thứ hạng trong nhóm)",
                      yaxis=dict(range=[0, 100]), hovermode="closest")
    ve(fig, 260)
    tb_dau, tb_cuoi = s.head(10).mean(), s.tail(10).mean()
    xu_huong = ("mạnh lên" if tb_cuoi - tb_dau >= 10 else "yếu đi" if tb_dau - tb_cuoi >= 10 else "đi ngang")
    st.caption(f"Bình quân 10 phiên gần nhất {tb_cuoi:.0f} điểm, 10 phiên đầu khung {tb_dau:.0f} điểm: {xu_huong} theo bộ "
               "lọc (chênh từ 10 điểm trở lên mới coi là mạnh lên/yếu đi). Điểm tính lại theo trọng số hồ sơ đang chọn.")


def khu_so_sanh(du, g, ma, bx_cac_nhom):
    """So sánh mã đang xem với tối đa 2 mã khác trên đúng các tiêu chí của bộ lọc."""
    dm = du["danh_muc"].set_index("symbol")
    tat_ca = sorted(m for b in bx_cac_nhom.values() for m in b.index if m != ma)
    khac = st.multiselect("So sánh với (tối đa 2 mã)", tat_ca, max_selections=2, key=f"ss_{ma}",
                          placeholder="Chọn mã để so sánh trên cùng tiêu chí")
    if not khac:
        return
    cot = {}
    for m in [ma] + khac:
        gm = "VN30" if bool(dm.loc[m, "la_vn30"]) else "NGOAI_VN30"
        b = bx_cac_nhom.get(gm)
        if b is None or m not in b.index:
            continue
        x = b.loc[m]
        so_xep = int(b["diem"].notna().sum())
        rr_ = x.get("rui_ro")
        cot[m] = {
            "Nhóm": NHOM[gm], "Ngành": str(x["nganh"]),
            "Điểm tổng (0–100)": f"{x['diem']:.0f}" if pd.notna(x["diem"]) else "chưa xếp hạng",
            "Hạng trong nhóm": f"{x['hang']:.0f}/{so_xep}" if pd.notna(x["diem"]) else "—",
            **{f"{TEN_TC[k]} (điểm)": (f"{x[f's_{k}']:.0f}" if pd.notna(x[f"s_{k}"]) else "—") for k in NHAN_TO},
            **{f"{TEN_TC[k]} (số liệu)": mo_ta_gia_tri(k, x[f"tho_{k}"]) for k in NHAN_TO},
            "Rủi ro dự báo nửa phiên tới": (f"{rr_} (±{x['b_hat'] * 100:.2f}%)" if isinstance(rr_, str) else "chưa có dự báo"),
            "Hợp hồ sơ": "Có" if bool(x.get("qua_ho_so", True)) else "Không",
            "Thanh khoản bình quân 20 phiên": f"{x['adtv20_ty']:,.1f} tỷ" if pd.notna(x["adtv20_ty"]) else "—",
            "Giá (nghìn đồng)": f"{x['gia'] / 1000:,.2f}" if pd.notna(x["gia"]) else "—",
            "+/- % hôm nay": f"{x['doi'] * 100:+.2f}%" if pd.notna(x["doi"]) else "—",
        }
    bang(pd.DataFrame(cot).rename_axis("Tiêu chí").reset_index())
    khac_nhom = len({v["Nhóm"] for v in cot.values()}) > 1
    st.caption("Điểm là thứ hạng 0–100 TRONG NHÓM của từng mã" + (
        "; các mã đang so khác nhóm (VN30 và HOSE ngoài VN30) nên điểm chỉ so được gián tiếp, nên so số liệu gốc."
        if khac_nhom else ", cùng nhóm nên so trực tiếp được."))


# ======================= Dùng chung: biên độ nửa phiên, bản đồ nhiệt =======================
def cao_thap_nua_phien(ngay, buoi):
    a, b = {"sang": ("09:00", "11:30"), "chieu": ("13:00", "15:00")}[buoi]
    if not DB_INTRADAY.exists():
        return pd.DataFrame(columns=["cao", "thap"])
    conn = ket_noi_intraday()
    try:
        return pd.read_sql_query("SELECT symbol, MAX(high) AS cao, MIN(low) AS thap FROM trade_minute WHERE minute >= ? "
                                 "AND minute <= ? AND low > 0 GROUP BY symbol", conn,
                                 params=[f"{ngay}T{a}", f"{ngay}T{b}"]).set_index("symbol")
    finally:
        conn.close()


def nua_phien_dang_xem(du, dang_phien, ngay):
    """(ngày, buổi, đang diễn ra): nửa phiên đang chạy, hoặc nửa phiên vừa xong gần nhất."""
    from datetime import time as time_
    t = gio_vn().time()
    if dang_phien and la_hom_nay(ngay):
        if t < time_(11, 30):
            return ngay, "sang", True
        if t < time_(13, 0):
            return ngay, "sang", False
        if t < time_(15, 0):
            return ngay, "chieu", True
        return ngay, "chieu", False
    return du["lich"][-1], "chieu", False


def bien_do_so_voi_du_bao(du, phien_ban, ngay, buoi, dang_dien_ra, chi_trong_mau=True):
    """Biên độ thực tế và biên độ dự báo b̂ của từng mã trong nửa phiên: nửa phiên đã xong lấy từ dữ liệu mô hình
    (σ̂ đã dự báo cho chính nửa phiên đó); đang diễn ra (hoặc chưa kịp lưu) tính từ nến phút hôm nay."""
    from src.finance import du_bao as db
    from src.finance.tin_hieu import bien_do_thuc_te
    mh = mo_hinh_bien_do(phien_ban, khoa_mo_hinh())
    if not mh.get("du"):
        return None, mh
    dm = du["danh_muc"].set_index("symbol")
    nhom = pd.Series(np.where(dm["la_vn30"], "VN30", "NGOAI_VN30"), index=dm.index)
    bb = mh["bb"]
    d = bb[(bb["ngay"] == ngay) & (bb["buoi"] == buoi) & bb["sigma"].gt(0)].set_index("symbol")
    if not dang_dien_ra and not d.empty:
        k = nhom.reindex(d.index).map(lambda g: mh[g]["k"].get(buoi, np.nan) if g in NHOM else np.nan)
        kq = pd.DataFrame({"b": d["b"], "b_hat": d["sigma"] * k, "len": np.nan, "xuong": np.nan})
    else:
        rr = db.rui_ro_tung_ma(mh["ke_tiep"], {g: mh[g]["k"] for g in NHOM}, nhom, buoi)
        ref = tham_chieu_va_tran_san(du, ngay)[0]
        if buoi == "sang":
            goc = ref
        else:
            nc = nen_cuoi_tai(ngay, "11:30", khoa_ip(60))
            if nc.empty:
                return None, mh
            goc = nc.set_index("symbol")["close"].combine_first(ref)
        kq = bien_do_thuc_te(cao_thap_nua_phien(ngay, buoi), goc).join(rr["b_hat"], how="inner")
    adtv = dm["adtv_ty"] if "adtv_ty" in dm else pd.Series(np.inf, index=dm.index)
    trong_mau = (nhom == "VN30") | (adtv >= config.NGUONG_ADTV_TOI_THIEU / 1e9)
    if chi_trong_mau:
        kq = kq[kq.index.isin(trong_mau.index[trong_mau])]
    kq["nhom"] = nhom.reindex(kq.index)
    return kq, mh


def dong_ma(du, ma, o_html, rong, khoa, tu="Dự báo & rủi ro", du_bao=False):
    """Một dòng: tên mã bấm được + các ô số liệu. Bấm: mở chi tiết chấm điểm, hoặc (du_bao=True) dự báo riêng của mã."""
    c = st.columns([0.9, sum(rong)], vertical_alignment="center")
    with c[0]:
        if st.button(ma, key=khoa, help=goi_y_ma(ma, "Bấm để xem dự báo riêng của mã" if du_bao
                                                 else "Bấm để xem chi tiết chấm điểm")) \
                and ma in du["danh_muc"]["symbol"].values:
            if du_bao:
                st.session_state["_db_ma_moi"] = ma
                st.rerun()
            mo_chi_tiet_cham_diem(du, ma, tu)
    c[1].markdown(luoi(o_html, rong), unsafe_allow_html=True)


NGUONG_GOM_O = 0.02          # mã chiếm dưới 2% giá trị khớp của ngành (hoặc của nhóm) thì gom vào "n mã nhỏ khác"
NGUONG_GOM_NGANH = 0.015     # ngành chiếm dưới 1,5% giá trị khớp toàn sàn thì gom vào "n ngành nhỏ khác"
SO_O_GOM_TOI_THIEU = 3


def ve_ban_do_nhiet(anh, dm, tieu_de="Bản đồ nhiệt theo ngành"):
    """Treemap: mỗi ô một mã HOSE có giao dịch, gom theo ngành ICB; diện tích = giá trị khớp, màu = % thay đổi."""
    d = anh.join(dm[["icb_name"]], how="inner")
    d = d[(d["gt"] > 0) & d["doi"].notna()]
    if d.empty:
        return
    d["icb_name"] = d["icb_name"].fillna("Khác")
    ng = d.groupby("icb_name").apply(lambda x: pd.Series({"gt": x["gt"].sum(), "doi": np.average(x["doi"], weights=x["gt"])}))
    ng = ng.sort_values("gt", ascending=False)
    # Chọn một ngành để phóng to (các ngành nhỏ trên bản đồ toàn sàn chữ quá nhỏ, khó rê chuột)
    ds_chon = ["Toàn sàn HOSE"] + list(ng.index)
    if st.session_state.get("bdn_nganh") not in ds_chon:
        st.session_state["bdn_nganh"] = ds_chon[0]
    c = st.columns([2.2, 6], vertical_alignment="bottom")
    chon = c[0].selectbox("Xem ngành", ds_chon, key="bdn_nganh",
                          format_func=lambda n: n if n not in ng.index else
                          f"{n} · {ng.loc[n, 'doi'] * 100:+.2f}% · {ng.loc[n, 'gt'] / 1e9:,.0f} tỷ",
                          help="Chọn một ngành để phóng to ngành đó: đọc được mã nhỏ, dễ rê chuột xem chi tiết.")
    if chon in ng.index:
        d, ng = d[d["icb_name"] == chon], ng.loc[[chon]]
        tieu_de = f"{tieu_de} · ngành {chon}"
    # Plotly chỉ vẽ MỘT gốc: thêm gốc "HOSE" để mọi ngành cùng hiện (thiếu gốc chung thì chỉ thấy ngành đầu tiên).
    # Ô nhỏ được GOM thành nhóm "n mã nhỏ khác" / "n ngành nhỏ khác" (có thể lồng 2–3 tầng): bấm vào nhóm thì phóng to
    # đúng nhóm đó, các mã nhỏ hiện đủ lớn để đọc. Thiếu bước này, đuôi các mã giao dịch ít chỉ là những ô li ti.
    goc_doi = np.average(d["doi"], weights=d["gt"])
    nut = []                                            # (id, nhãn, cha, giá trị tỷ, % đổi, mô tả)
    nut.append(("HOSE", "HOSE", "", d["gt"].sum() / 1e9, goc_doi, "Cổ phiếu phổ thông HOSE"))

    def tb(x):
        return float(np.average(x["doi"], weights=x["gt"]))

    def them_ma(cha, x, nganh, tang=1):
        x = x.sort_values("gt", ascending=False)
        nho = x[x["gt"] / x["gt"].sum() < NGUONG_GOM_O]
        if len(nho) >= SO_O_GOM_TOI_THIEU and tang <= 3:
            for m, r in x.drop(nho.index).iterrows():
                nut.append((f"M|{m}", m, cha, r["gt"] / 1e9, r["doi"], ten_ma(m) or "HOSE"))
            gid = f"G{tang}|{nganh}"
            nut.append((gid, f"{len(nho)} mã nhỏ khác", cha, nho["gt"].sum() / 1e9, tb(nho),
                        f"{len(nho)} mã giá trị khớp nhỏ của ngành {nganh} · bấm để phóng to"))
            them_ma(gid, nho, nganh, tang + 1)
        else:
            for m, r in x.iterrows():
                nut.append((f"M|{m}", m, cha, r["gt"] / 1e9, r["doi"], ten_ma(m) or "HOSE"))

    tong = d["gt"].sum()
    nganh_nho = [n for n in ng.index if ng.loc[n, "gt"] / tong < NGUONG_GOM_NGANH] if len(ng) > 1 else []
    if len(nganh_nho) < SO_O_GOM_TOI_THIEU:
        nganh_nho = []
    if nganh_nho:
        x = ng.loc[nganh_nho]
        nut.append(("NG|nho", f"{len(nganh_nho)} ngành nhỏ khác", "HOSE", x["gt"].sum() / 1e9,
                    float(np.average(x["doi"], weights=x["gt"])), "Các ngành có giá trị khớp nhỏ · bấm để phóng to"))
    for n, r in ng.iterrows():
        cha = "NG|nho" if n in nganh_nho else "HOSE"
        nut.append((f"N|{n}", n, cha, r["gt"] / 1e9, r["doi"], "Ngành " + n))
        them_ma(f"N|{n}", d[d["icb_name"] == n], n)
    fig = go.Figure(go.Treemap(
        ids=[a[0] for a in nut], labels=[a[1] for a in nut], parents=[a[2] for a in nut],
        # "remainder": ô cha giá trị 0, kích thước = tổng ô con (tránh sai số cộng số thực làm Plotly bỏ ô)
        values=[a[3] if a[0].startswith("M|") else 0 for a in nut], branchvalues="remainder",
        customdata=[[a[4] * 100, a[5], a[3]] for a in nut],
        marker=dict(colors=[a[4] for a in nut], cmin=-0.05, cmax=0.05,
                    colorscale=[[0, ui.GIAM], [0.5, mbd("trung_tinh")], [1, ui.TANG]], line=dict(width=1, color=mbd("nen"))),
        texttemplate="<b>%{label}</b><br>%{customdata[0]:+.2f}%",
        hovertemplate="<b>%{label}</b> %{customdata[0]:+.2f}% · GT khớp %{customdata[2]:,.1f} tỷ<br>%{customdata[1]}"
                      "<extra></extra>",
        hoverlabel=dict(align="left"),
        # thanh đường dẫn: sau khi phóng to một ngành, bấm "HOSE" trên thanh này để quay lại toàn sàn
        pathbar=dict(visible=True, thickness=22, textfont=dict(size=12)), tiling=dict(pad=1)))
    fig.update_layout(title=dict(text=tieu_de, y=0.985, yanchor="top"), hovermode="closest",
                      margin=dict(l=8, r=8, t=58, b=30))
    ve(fig, 560, {"displayModeBar": False, "displaylogo": False})


# ======================= Trang: Dự báo & rủi ro =======================
TEN_BUOI = {"sang": "phiên sáng", "chieu": "phiên chiều"}
SO_NGAY_TOI_THIEU_DU_BAO = 60          # cần khoảng 60 ngày tóm tắt nửa phiên để hiệu chỉnh k và đánh giá


@st.cache_resource(show_spinner=False)
def _tom_tat_nua_phien_moi(moc):
    """Tóm tắt nửa phiên vừa kết thúc từ nến 1 phút vào bảng nua_phien: một lần cho mỗi mốc nửa phiên (11:31, 15:01)
    trong mỗi lần chạy web. Làm TRƯỚC khi lấy khóa mô hình, để khóa không đổi ngay sau khi mô hình vừa tính xong (trước
    đây việc này nằm trong hàm mô hình nên mô hình bị tính hai lần liền, mỗi lần hàng chục giây với toàn sàn)."""
    from src.finance import du_bao as db
    if DB_INTRADAY.exists():
        conn = ket_noi_intraday()
        try:
            db.cap_nhat_tu_nen_phut(conn)
        finally:
            conn.close()
    return True


@st.cache_data(ttl=60, show_spinner=False)
def khoa_nua_phien(khoa):
    if not DB_INTRADAY.exists():
        return (0, None)
    conn = ket_noi_intraday()
    try:
        return tuple(conn.execute("SELECT COUNT(*), MAX(ngay), ROUND(SUM(kl)) FROM nua_phien").fetchone())
    finally:
        conn.close()


def khoa_mo_hinh():
    """Khóa của mô hình biên độ: dữ liệu nửa phiên đã lưu (số dòng, ngày cuối, tổng khối lượng) và mốc nửa phiên đã
    kết thúc theo đồng hồ (đổi lúc 11:31, 15:01) -> mô hình tính lại ngay khi chốt nửa phiên hoặc có số liệu bổ sung."""
    from src.finance.du_bao import moc_nua_phien
    moc = moc_nua_phien(gio_vn())
    _tom_tat_nua_phien_moi(moc)
    return khoa_nua_phien((moc, int(thoi_gian_file(DB_INTRADAY) // 60))) + (moc,)


@st.fragment(run_every=CHU_KY_LAM_MOI)
def canh_nua_phien_moi(khoa_da_ve):
    """Không vẽ gì. Mỗi 3 giây so khóa mô hình: vừa chốt nửa phiên (11:30, 15:00) hoặc vừa có số liệu nửa phiên mới
    -> vẽ lại cả trang (Kiểm chứng, Dự báo, Phương pháp) để bảng và nhật ký lên số mới mà không cần chuyển trang."""
    if khoa_mo_hinh() != khoa_da_ve:
        st.rerun()


@bo_nho.nho(so_toi_da=2, luu_dia=True)
def mo_hinh_bien_do(phien_ban, khoa_np):
    """Tóm tắt nửa phiên -> biên độ thực tế, σ̂ EWMA, hệ số k (hiệu chỉnh trên 2/3 thời gian đầu) và đánh giá trên 1/3
    thời gian sau, riêng cho VN30, HOSE ngoài VN30 (mã đủ thanh khoản tại từng ngày) và VNINDEX."""
    from src.finance import du_bao as db
    if not DB_INTRADAY.exists():
        return {"du": False, "so_ngay": 0}
    conn = ket_noi_intraday()
    try:
        np_df = db.doc_nua_phien(conn)
    finally:
        conn.close()
    so_ngay = np_df.loc[np_df["symbol"] != "VNINDEX", "ngay"].nunique() if not np_df.empty else 0
    if so_ngay < SO_NGAY_TOI_THIEU_DU_BAO:
        return {"du": False, "so_ngay": so_ngay}
    du = tai_du_lieu(phien_ban, TOAN_BO)
    dm = du["danh_muc"].set_index("symbol")
    bb, ke_tiep = db.them_sigma(db.bang_bien_do(np_df, tai_du_lieu(phien_ban, TOAN_BO)["lich"]))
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
    live = gia_trong_phien(khoa_ip())
    s = du["stock"]
    dong_cua = s[s["trading_date"] == du["lich"][-1]].set_index("symbol")["close"]
    hom_nay = gio_vn().strftime("%Y-%m-%d")
    if mt["goc_tu"] == "hien_tai" and live and live["ngay"] == hom_nay:
        ref, _, _ = tham_chieu_va_tran_san(du, hom_nay)
        return live["gia"].combine_first(ref), f"giá hiện tại ({live['luc'].strftime('%H:%M:%S')})"
    if mt["goc_tu"] == "cuoi_sang":
        nc = nen_cuoi_tai(hom_nay, "11:30", khoa_ip(60))
        if not nc.empty:
            ref, _, _ = tham_chieu_va_tran_san(du, hom_nay)
            return nc.set_index("symbol")["close"].combine_first(ref), "giá cuối phiên sáng (11:30)"
    if live and live["ngay"] > du["lich"][-1] and (live["ngay"] < hom_nay or gio_vn().time() >= moc_phien.GIO_CHOT_NGAY):
        return live["gia"].combine_first(dong_cua), f"giá đóng cửa {live['ngay'][8:10]}/{live['ngay'][5:7]}"
    ng = du["lich"][-1]
    return dong_cua, f"giá đóng cửa {ng[8:10]}/{ng[5:7]}"


def goc_chi_so(du, mt):
    bang_cs = doc_chi_so(khoa_ip())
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
    khoa_np = khoa_mo_hinh()
    canh_nua_phien_moi(khoa_np)
    mh = mo_hinh_bien_do(phien_ban, khoa_np)
    ss = st.session_state
    if "_db_ma_moi" in ss:                              # mở từ chi tiết mã / bấm mã trong bảng
        ss["db_ma_xem"] = ss.pop("_db_ma_moi")
    ma_xem = ss.get("db_ma_xem")
    if ma_xem not in set(du["danh_muc"]["symbol"]):
        ma_xem = ss["db_ma_xem"] = None
    if ma_xem and mh.get("du"):
        # Chế độ xem MỘT mã: chỉ hiện phần của mã đó (ẩn bộ lọc và các bảng chung), đưa trang về đầu
        if ss.get("_db_da_cuon") != ma_xem:
            ss["_db_da_cuon"] = ma_xem
            cuon_len_dau_trang()
        c = st.columns([1.6, 1.4, 1.5, 4], vertical_alignment="center")
        if c[0].button("← Quay lại bảng dự báo", key="db_dong"):
            ss["db_ma_xem"] = ss["_db_da_cuon"] = None
            st.rerun()
        if c[1].button("Xem chấm điểm →", key="db_sang_cd_tren"):
            mo_chi_tiet_cham_diem(du, ma_xem, "Dự báo & rủi ro")
        if c[2].button("Xem giá, sổ lệnh →", key="db_sang_bg"):
            chuyen_den_co_phieu(ma_xem)
        with st.container(border=True):
            khu_du_bao_mot_ma(du, tt_nhom, phien_ban, mh, ma_xem)
        return
    else:
        ss["_db_da_cuon"] = None
    # Chế độ xem MỘT ngành (bấm tên ngành ở bảng VN30 / HOSE ngoài VN30): chỉ hiện bảng của ngành đó
    nganh_xem = next(((g, n) for g, n in ss.get("db_nganh", {}).items() if g in NHOM and n), None)
    if nganh_xem and mh.get("du"):
        if ss.get("_db_da_cuon_nganh") != nganh_xem:
            ss["_db_da_cuon_nganh"] = nganh_xem
            cuon_len_dau_trang()
        if st.button("← Quay lại bảng dự báo", key="db_ve_tu_nganh"):
            ss["db_nganh"] = {k: v for k, v in ss.get("db_nganh", {}).items() if k not in NHOM}
            ss["_db_da_cuon_nganh"] = None
            st.rerun()
        khu_du_bao(du, tt_nhom, mh, list(du["danh_muc"]["symbol"]), [], chi_nhom=nganh_xem[0])
        return
    ss["_db_da_cuon_nganh"] = None
    st.caption("Dự báo **mức dao động** của nửa phiên tới cho từng mã và VNINDEX: trong phiên sáng dự báo phiên chiều, "
               "trong phiên chiều dự báo phiên sáng hôm sau. **Không dự báo giá tăng hay giảm**: kiểm định trên dữ liệu "
               "thật cho thấy hướng giá không dự báo được đáng tin cậy (trang Phương pháp & kiểm chứng).")
    if mh.get("du"):
        html_md('<div class="ghi-chu" style="margin:2px 0 6px">Bấm một mã trong các bảng bên dưới, hoặc gõ mã vào ô '
                '<b>Tìm mã</b> ở góc phải trên, để xem dự báo riêng của mã.</div>')
    d = bo_loc_pham_vi(du["danh_muc"], "rr", co_nhom=False)
    muc_loc = st.multiselect("Mức rủi ro", ["Cao", "Trung bình", "Thấp"], default=[], placeholder="Mọi mức", key="db_muc")
    khu_du_bao(du, tt_nhom, mh, list(d["symbol"]), muc_loc)
    khu_nua_phien_dang_xem(du, phien_ban, list(d["symbol"]))
    khu_rui_ro_5_phien(du, tt_nhom, bc, h4, d)


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_du_bao(du, tt_nhom, mh, cac_ma_loc, muc_loc, chi_nhom=None):
    """chi_nhom: đang xem MỘT ngành của nhóm này -> chỉ vẽ bảng của nhóm đó (không VNINDEX, không thẻ chọn nhóm)."""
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
    dm = du["danh_muc"].set_index("symbol")
    nguong = nguong_hien_tai()
    if chi_nhom:
        ve_bang_du_bao_nhom(du, tt_nhom, mh, dm, chi_nhom, buoi, goc, tran, san, cac_ma_loc, muc_loc, nhan_goc, nguong)
        return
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
    dg_cs = mh["VNINDEX"]["danh_gia"]
    if the and ket_luan_du_bao_bien_do(dg_cs, True) == "Không đạt":
        html_md(f'<div class="ghi-chu" style="margin:-4px 0 8px"><span class="tc">Lưu ý:</span> dự báo VNINDEX chưa đạt '
                f'kiểm định: thực tế nằm trong khoảng {dg_cs["trung"] * 100:.1f}% số lần (thiết kế 80%), nên coi khoảng '
                'này là mức dao động tối thiểu (chi tiết ở trang Phương pháp &amp; kiểm chứng).</div>')
    # ---- hai nhóm ----
    if st.session_state["loc"].get("theo_doi"):        # Chỉ Danh mục của tôi: một bảng chung, không lọc thanh khoản
        bang_du_bao_danh_muc(du, dm, mh, buoi, goc, tran, san, cac_ma_loc, muc_loc, nhan_goc)
        return
    for (g, ten), tab in zip(NHOM.items(), st.tabs([f"{v}" for v in NHOM.values()])):
        with tab:
            ve_bang_du_bao_nhom(du, tt_nhom, mh, dm, g, buoi, goc, tran, san, cac_ma_loc, muc_loc, nhan_goc, nguong)
    st.caption("Khoảng giá được thiết kế để giá thực tế của nửa phiên nằm trong khoảng khoảng 80% số lần; tỷ lệ trúng thật "
               "trên dữ liệu mô hình chưa thấy ở trang Phương pháp & kiểm chứng.")


def ve_bang_du_bao_nhom(du, tt_nhom, mh, dm, g, buoi, goc, tran, san, cac_ma_loc, muc_loc, nhan_goc, nguong):
    from src.finance import du_bao as db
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
    bang_du_bao_bam(du, f, dm, g)
    st.caption(f"Bấm mã để xem dự báo riêng của mã, bấm ngành để xem dự báo cả ngành · {len(f)} mã · giá gốc: {nhan_goc} · "
               "đơn vị giá: nghìn đồng · khoảng giá đã chặn trong trần/sàn ±7% · mức rủi ro theo ngưỡng cố định: thấp "
               "dưới ±1%, trung bình ±1–2,5%, cao trên ±2,5%"
               + ("" if g == "VN30" else f" · chỉ mã có thanh khoản bình quân 20 phiên ≥ {nguong / 1e9:,.0f} tỷ"))


def bang_du_bao_danh_muc(du, dm, mh, buoi, goc, tran, san, cac_ma, muc_loc, nhan_goc):
    """Dự báo cho các mã trong Danh mục của tôi: một bảng chung cả hai nhóm (cột Nhóm), gồm cả mã chưa có dự báo."""
    from src.finance import du_bao as db
    phan = []
    for g in NHOM:
        ds = [m for m in cac_ma if m in dm.index and bool(dm.loc[m, "la_vn30"]) == (g == "VN30")]
        if not ds:
            continue
        f = db.du_bao_nua_phien(mh["ke_tiep"], mh[g]["k"], buoi, goc.reindex(ds), tran, san)
        f = f.reindex(ds)
        f["nhom"] = NHOM[g]
        phan.append(f)
    if not phan:
        st.info("Danh mục của tôi chưa có mã nào khớp bộ lọc. Thêm mã ở trang Chấm điểm & lọc, tab Danh mục của tôi.")
        return
    f = pd.concat(phan)
    f["muc_hien"] = f["muc"].where(f["b_hat"].notna(), "Chưa có dự báo")
    if muc_loc:
        f = f[f["muc"].isin(muc_loc)]
    f = f.sort_values("b_hat", ascending=False, na_position="last")
    bang_du_bao_bam(du, f, dm, "dm", co_nhom=True)
    so_thieu = int(f["b_hat"].isna().sum())
    st.caption(f"Danh mục của tôi: {len(f)} mã, cả VN30 và HOSE ngoài VN30 (không áp ngưỡng thanh khoản) · giá gốc: "
               f"{nhan_goc} · đơn vị giá: nghìn đồng · mức rủi ro: thấp dưới ±1%, trung bình ±1–2,5%, cao trên ±2,5%"
               + (f" · {so_thieu} mã {LY_DO_KHONG_DU_BAO}" if so_thieu else ""))


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_nua_phien_dang_xem(du, phien_ban, cac_ma_loc):
    """Nửa phiên đang diễn ra (hoặc vừa xong): dự báo đã chốt cho nửa phiên đó đặt cạnh biên độ thực tế đến giờ."""
    from src.finance.tin_hieu import ngoai_khoang
    _, _, ngay, _, dang_phien, _ = gia_hien_tai(du)
    ngay_np, buoi, dang = nua_phien_dang_xem(du, dang_phien, ngay)
    ten_np = f"{TEN_BUOI[buoi]} {ngay_np[8:10]}/{ngay_np[5:7]}"
    st.markdown(f"#### {'Đang diễn ra' if dang else 'Vừa xong'}: {ten_np} · dự báo đã chốt so với thực tế"
                + (" đến giờ" if dang else ""))
    kq, mh = bien_do_so_voi_du_bao(du, phien_ban, ngay_np, buoi, dang)
    if kq is None or kq.empty:
        html_md(f'<div class="ghi-chu">Chưa có dữ liệu để đối chiếu {ten_np}.</div>')
        return
    kq = kq[kq.index.isin(set(cac_ma_loc))]
    if kq.empty:
        html_md('<div class="ghi-chu">Không có mã nào khớp bộ lọc.</div>')
        return
    v, ty_le, n = ngoai_khoang(kq[["b", "len", "xuong"]], kq["b_hat"])
    html_md(ui.hang_kpi([ui.kpi("Đã vượt khoảng dự báo", f"{ty_le * 100:.0f}%" if pd.notna(ty_le) else "—",
                                f"{len(v)}/{n} mã · thiết kế: khoảng 20% vào cuối nửa phiên"
                                + (" · trong phiên tỷ lệ tăng dần" if dang else ""))]))
    if v.empty:
        html_md('<div class="ghi-chu">Chưa có mã nào vượt khoảng dự báo.</div>')
        return
    rong = [1.0, 1.0, 1.0, 0.8, 0.8]
    html_md(luoi([("Mã", "left"), ("Nhóm", "left"), ("Dao động thực tế", "right"), ("Dự báo", "right"), ("Gấp", "right"),
                  ("Hướng", "right")], [0.9] + rong, True))
    with st.container(key="bang_cd_db_vk"):
        for ma, r in v.head(15).iterrows():
            huong = ("—" if pd.isna(r["len"]) else
                     '<span class="tang">lên</span>' if r["len"] >= r["xuong"] else '<span class="giam">xuống</span>')
            dong_ma(du, ma, [(NHOM.get(kq.loc[ma, "nhom"], "—"), "left"), (f'±{r["b"] * 100:.2f}%', "right"),
                             (f'±{r["b_hat"] * 100:.2f}%', "right"), (f'{r["vuot"]:.1f}x', "right"), (huong, "right")],
                    rong, f"lk_db_vk_{ma}", du_bao=True)
    st.caption(f"Các mã vượt khoảng nhiều nhất (tối đa 15), trong VN30 và mã có thanh khoản bình quân ≥ 10 tỷ/phiên, theo bộ "
               "lọc phía trên. Dao động thực tế tính so với giá gốc của dự báo (phiên sáng: giá đóng cửa phiên trước; phiên "
               "chiều: giá cuối phiên sáng). Bấm mã để xem dự báo riêng của mã.")


SO_DONG_DU_BAO = 25
LY_DO_KHONG_DU_BAO = ("ngoài phạm vi dự báo: mô hình dao động cần lịch sử khớp lệnh theo phút nên chỉ áp dụng cho mã có "
                      "thanh khoản bình quân từ 10 tỷ/phiên (đã đạt mức này trong năm qua); mã thanh khoản thấp có quá ít "
                      "giao dịch để dự báo đáng tin")


def _mo_du_bao_cua_ma(ma):
    st.session_state["_db_ma_moi"] = ma


def _mo_du_bao_nganh(khoa, nganh):
    st.session_state.setdefault("db_nganh", {})[khoa] = nganh


def bang_du_bao_bam(du, f, dm, khoa, co_nhom=False):
    """Bảng dự báo bấm được: bấm mã -> dự báo riêng của mã (đầu trang); bấm ngành -> chỉ các mã của ngành đó kèm tóm tắt
    ngành. Hiện 25 dòng đầu, bấm 'Hiện tất cả' để xem hết (bảng tự cập nhật 3 giây nên giữ nhẹ)."""
    ss = st.session_state
    nganh_ma = dm.reindex(f.index)["icb_name"].fillna("Khác")
    nganh = ss.get("db_nganh", {}).get(khoa)
    if nganh:
        f = f[nganh_ma == nganh]
        nganh_ma = nganh_ma[f.index]
        c = st.columns([1.6, 8], vertical_alignment="center")
        with c[0]:
            if khoa not in NHOM and st.button("← Tất cả ngành", key=f"db_tat_ca_{khoa}"):
                ss["db_nganh"].pop(khoa, None)
                st.rerun(scope="fragment")
        co = f[f["b_hat"].notna()]
        dem = co["muc"].value_counts()
        c[1 if khoa not in NHOM else 0].markdown(f"**Ngành {html.escape(nganh)}** · {NHOM.get(khoa, 'Danh mục của tôi')} · "
                                                 f"{len(f)} mã")
        if not co.empty:
            html_md(ui.hang_kpi([
                ui.kpi("Biên độ dự kiến trung vị của ngành", f"±{co['b_hat'].median() * 100:.2f}%",
                       f"thấp nhất ±{co['b_hat'].min() * 100:.2f}% · cao nhất ±{co['b_hat'].max() * 100:.2f}%"),
                ui.kpi("Số mã theo mức rủi ro", f"{dem.get('Cao', 0)} / {dem.get('Trung bình', 0)} / {dem.get('Thấp', 0)}",
                       "cao / trung bình / thấp"),
                ui.kpi("Dao động mạnh nhất", co["b_hat"].idxmax(), f"±{co['b_hat'].max() * 100:.2f}%", "giam")]))
    if f.empty:
        html_md('<div class="ghi-chu">Không có mã nào khớp bộ lọc.</div>')
        return
    het = ss.get(f"db_het_{khoa}", False)
    xem = f if het or nganh else f.head(SO_DONG_DU_BAO)
    rong = ([0.9] if co_nhom else []) + [0.8, 1.0, 1.3, 0.9]
    tieu_de = ([("Nhóm", "left")] if co_nhom else []) + [("Giá gốc", "right"), ("Biên độ dự kiến", "right"),
                                                          ("Khoảng giá", "right"), ("Mức rủi ro", "right")]
    html_md(luoi([("Mã", "left"), ("Ngành", "left")] + tieu_de, [0.8, 2.2] + rong, True))
    with st.container(key=f"bang_cd_db_{khoa}"):
        for ma, r in xem.iterrows():
            c = st.columns([0.8, 2.2, sum(rong)], vertical_alignment="center")
            with c[0]:
                if st.button(ma, key=f"lk_dbm_{khoa}_{ma}", help=goi_y_ma(ma, "Bấm để xem dự báo riêng của mã")):
                    _mo_du_bao_cua_ma(ma)
                    st.rerun()                   # cả trang: phần dự báo riêng của mã nằm ngoài khu tự cập nhật
            with c[1]:
                if nganh:
                    st.markdown(f'<span class="phu">{html.escape(nganh_ma[ma])}</span>', unsafe_allow_html=True)
                elif st.button(nganh_ma[ma], key=f"lk_dbn_{khoa}_{ma}", help="Bấm để xem dự báo của cả ngành"):
                    _mo_du_bao_nganh(khoa, nganh_ma[ma])
                    # nhóm VN30/HOSE: cả trang chuyển sang chế độ xem một ngành; Danh mục: lọc ngay trong bảng
                    st.rerun() if khoa in NHOM else st.rerun(scope="fragment")
            co_db = pd.notna(r["b_hat"])
            o = ([(r["nhom"], "left")] if co_nhom else []) + [
                (f'{r["goc"] / 1000:,.2f}' if pd.notna(r["goc"]) else "—", "right"),
                (f'±{r["b_hat"] * 100:.2f}%' if co_db else '<span class="phu">—</span>', "right"),
                (f'{r["thap"] / 1000:,.2f} – {r["cao"] / 1000:,.2f}' if co_db else '<span class="phu">—</span>', "right"),
                (o_rui_ro(r["muc"], r["b_hat"]) if co_db else
                 '<span class="phu" title="Chỉ dự báo mã có thanh khoản bình quân từ 10 tỷ/phiên">ngoài phạm vi</span>',
                 "right")]
            c[2].markdown(luoi(o, rong), unsafe_allow_html=True)
    if not nganh and len(f) > SO_DONG_DU_BAO:
        with st.container(key=f"lk_db_het_{khoa}"):
            if st.button("Thu gọn" if het else f"Hiện tất cả {len(f)} mã", key=f"lk_db_het_b_{khoa}"):
                ss[f"db_het_{khoa}"] = not het
                st.rerun(scope="fragment")


def mo_du_bao_ma(ma, khoa):
    """Bảng dự báo: chọn một dòng -> mở phần dự báo riêng của mã đó ở đầu trang (nhớ mã đã mở để không mở lại)."""
    if ma and st.session_state.get(f"_{khoa}_da_mo") != ma:
        st.session_state[f"_{khoa}_da_mo"] = ma
        st.session_state["_db_ma_moi"] = ma
        st.rerun()


@st.fragment(run_every=CHU_KY_LAM_MOI)
def khu_du_bao_mot_ma(du, tt_nhom, phien_ban, mh, ma):
    """Dự báo riêng của một mã: nửa phiên tới (biên độ, khoảng giá, mức rủi ro), nửa phiên đang diễn ra so với thực tế,
    lịch sử dự báo so với thực tế của chính mã đó, rủi ro 5 phiên tới."""
    from src.finance import du_bao as db
    dm = du["danh_muc"].set_index("symbol")
    g = "VN30" if bool(dm.loc[ma, "la_vn30"]) else "NGOAI_VN30"
    html_md(f'<div style="margin:6px 0"><b style="font-size:22px">{ma}</b> &nbsp; '
            f'{html.escape(str(dm.loc[ma, "company_name"] or ""))} &nbsp; <span class="phu">· '
            f'{html.escape(str(dm.loc[ma, "icb_name"]))} · nhóm {NHOM[g]}</span></div>')
    # ---- nửa phiên tới ----
    mt = db.muc_tieu(gio_vn(), moc_phien.ngay_lam_viec_sau)
    buoi = mt["buoi"]
    goc, nhan_goc = gia_goc_du_bao(du, mt)
    if buoi == "chieu":
        ref, tran_san, _ = tham_chieu_va_tran_san(du, mt["ngay"])
    else:
        ref, tran_san = goc, pd.DataFrame(columns=["ceil", "floor"])
    tran = ref.map(lambda x: rt.gia_tran_san(x)[0])
    san = ref.map(lambda x: rt.gia_tran_san(x)[1])
    if not tran_san.empty:
        tran = tran_san["ceil"].combine_first(tran)
        san = tran_san["floor"].combine_first(san)
    f = db.du_bao_nua_phien(mh["ke_tiep"], mh[g]["k"], buoi, goc.reindex([ma]), tran, san)
    ten_toi = f"{TEN_BUOI[buoi]} {mt['ngay'][8:10]}/{mt['ngay'][5:7]}"
    trang_thai = f"cập nhật theo giá, chốt lúc {mt['chot_luc']}" if mt["dang_chay"] else f"đã chốt lúc {mt['chot_luc']}"
    if f.empty or pd.isna(f["b_hat"].iloc[0]):
        st.info(f"{ma} chưa có dự báo cho {ten_toi}: chưa đủ lịch sử nửa phiên (mã mới niêm yết, ít giao dịch hoặc chưa "
                "từng đạt ngưỡng thanh khoản nên chưa tải lịch sử nến phút). Web tự ghi thêm mỗi phiên khi đang chạy.")
    else:
        r = f.iloc[0]
        html_md(ui.hang_kpi([
            ui.kpi(f"Dự báo {ten_toi}", f"±{r['b_hat'] * 100:.2f}%", trang_thai),
            ui.kpi("Khoảng giá dự kiến (nghìn đồng)", f"{r['thap'] / 1000:,.2f} – {r['cao'] / 1000:,.2f}",
                   f"giá gốc {r['goc'] / 1000:,.2f} ({nhan_goc}); đã chặn trong trần/sàn"),
            ui.kpi("Mức rủi ro", f'<span class="{MAU_RUI_RO[r["muc"]]}">{r["muc"]}</span>',
                   "thấp dưới ±1% · trung bình ±1–2,5% · cao trên ±2,5%")]))
    # ---- nửa phiên đang diễn ra / vừa xong ----
    _, _, ngay_gia, _, dang_phien, _ = gia_hien_tai(du)
    ngay_np, buoi_np, dang = nua_phien_dang_xem(du, dang_phien, ngay_gia)
    kq, _ = bien_do_so_voi_du_bao(du, phien_ban, ngay_np, buoi_np, dang, chi_trong_mau=False)
    ten_np = f"{TEN_BUOI[buoi_np]} {ngay_np[8:10]}/{ngay_np[5:7]}" + (" (đang diễn ra)" if dang else "")
    if kq is not None and ma in kq.index and pd.notna(kq.loc[ma, "b_hat"]):
        x = kq.loc[ma]
        vuot = x["b"] > x["b_hat"]
        html_md(f'<div class="the" style="padding:8px 14px"><span class="phu">{ten_np}:</span> dao động thực tế '
                f'{"đến giờ " if dang else ""}<b>±{x["b"] * 100:.2f}%</b> so với dự báo đã chốt <b>±{x["b_hat"] * 100:.2f}%</b>'
                f' → <span class="{"giam" if vuot else "tang"}"><b>{"Đã vượt khoảng" if vuot else "Trong khoảng"}</b></span>'
                + (" (trong phiên, giá còn chạy nên kết quả có thể đổi)" if dang else "") + '</div>')
    # ---- lịch sử dự báo so với thực tế của chính mã ----
    bb = mh["bb"]
    h = bb[(bb["symbol"] == ma) & bb["sigma"].gt(0)].copy()
    if len(h) >= 5:
        h["b_hat"] = h["sigma"] * h["buoi"].map(lambda b: mh[g]["k"].get(b, np.nan))
        h = h[h["b_hat"].notna()]
        h["trung"] = h["b"] <= h["b_hat"]
        gan = h.tail(40)
        nhan = [f"{d_[8:10]}/{d_[5:7]} {'S' if b_ == 'sang' else 'C'}" for d_, b_ in zip(gan["ngay"], gan["buoi"])]
        fig = go.Figure()
        fig.add_trace(go.Bar(x=nhan, y=gan["b"] * 100, name="Thực tế",
                             marker_color=[S1 if t else ui.GIAM for t in gan["trung"]],
                             hovertemplate="%{x}: thực tế ±%{y:.2f}%<extra></extra>"))
        fig.add_trace(go.Scatter(x=nhan, y=gan["b_hat"] * 100, name="Dự báo (±)", mode="lines+markers",
                                 line=dict(color=mbd("tc"), width=2), marker=dict(size=4),
                                 hovertemplate="%{x}: dự báo ±%{y:.2f}%<extra></extra>"))
        fig.update_layout(title=f"{len(gan)} nửa phiên gần nhất: dao động thực tế (cột; đỏ = vượt dự báo) và biên độ "
                                "dự báo (đường)", yaxis=dict(ticksuffix="%"), hovermode="closest")
        ve(fig, 300)
        dg = h[h["ngay"] > mh["ranh_gioi"]]
        tong_nhom = mh[g]["danh_gia"].get("trung") if mh[g]["danh_gia"].get("du") else None
        st.caption(f"S = phiên sáng, C = phiên chiều. Trong giai đoạn đánh giá (sau {mh['ranh_gioi']}, mô hình chưa thấy), "
                   + (f"{ma} nằm trong khoảng dự báo {int(dg['trung'].sum())}/{len(dg)} nửa phiên "
                      f"({dg['trung'].mean() * 100:.0f}%)" if len(dg) else f"{ma} chưa có nửa phiên nào")
                   + (f"; cả nhóm {NHOM[g]}: {tong_nhom * 100:.1f}%" if tong_nhom else "")
                   + ". Thiết kế: 80%. Một mã riêng lẻ có ít quan sát nên tỷ lệ dao động quanh 80% là bình thường.")
    # ---- rủi ro 5 phiên tới ----
    rr5 = ev.du_bao_rui_ro(tt_nhom[g]["nt"])
    if ma in rr5.index:
        x = rr5.loc[ma]
        st.caption(f"Rủi ro 5 phiên tới (độ biến động EWMA theo ngày, quy ra năm): {x['rui_ro_du_bao_nam'] * 100:.1f}%/năm "
                   f"· biến động 20 phiên qua {x['vol20_nam'] * 100:.1f}%/năm.")


def khu_rui_ro_5_phien(du, tt_nhom, bc, h4, d):
    with st.expander("Rủi ro 5 phiên tới (độ biến động EWMA theo ngày)"):
        st.caption("Độ tin cậy của dự báo này ở trang Phương pháp & kiểm chứng, tab Kết quả kiểm chứng, câu 2.")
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


# ======================= Trang: Phương pháp & kiểm chứng =======================
NGUONG_BONFERRONI = 2.69         # hiệu chỉnh Bonferroni α = 0,05/7 (giữ ngưỡng nghiêm hơn mức cần)
NGUONG_HLZ = 3.0                 # Harvey, Liu & Zhu (2016): t > 3 cho một yếu tố mới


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


def _lop_kl(kl):
    return "tang" if kl.startswith("Đạt · bằng chứng mạnh") else "tc" if kl.startswith("Đạt") else \
        "phu" if kl.startswith("Chưa") else "giam"


def _bang_backtest(kq, nhom_20: bool):
    tk = bt.tom_tat(kq)
    if nhom_20:
        tk = tk.rename(index={"Top 5 (sau phí)": "Nhóm điểm cao (top 20%), sau phí",
                              "Top 5 (trước phí)": "Nhóm điểm cao (top 20%), trước phí",
                              "Bottom 5": "Nhóm điểm thấp (bottom 20%)", "Bình quân cả rổ": "Bình quân các mã đủ điều kiện"})
    else:
        tk = tk.rename(index={"Top 5 (sau phí)": "Nhóm điểm cao (top 5), sau phí",
                              "Top 5 (trước phí)": "Nhóm điểm cao (top 5), trước phí",
                              "Bottom 5": "Nhóm điểm thấp (bottom 5)", "Bình quân cả rổ": "Bình quân cả rổ VN30"})
    tk = tk[["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sharpe", "sut_giam_toi_da"]].dropna(how="all").copy()
    for c_ in ["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sut_giam_toi_da"]:
        tk[c_] = tk[c_].map(pct)
    tk["sharpe"] = tk["sharpe"].map(lambda x: "—" if pd.isna(x) else f"{x:.2f}")
    # Thuật ngữ quốc tế giữ tiếng Anh (Sharpe ratio, Max drawdown); phần còn lại tiếng Việt thông dụng
    return tk.rename(columns={"tong_loi_suat": "Tổng lợi suất", "loi_suat_nam_hoa": "Lợi suất bình quân năm",
                              "bien_dong_nam_hoa": "Độ biến động (năm)", "sharpe": "Sharpe ratio",
                              "sut_giam_toi_da": "Max drawdown"}).reset_index(names="Danh mục")


def ket_luan_du_bao_bien_do(dg, chi_so=False):
    """Đạt khi tỷ lệ trúng khoảng ở phần mô hình chưa thấy cách thiết kế 80% không quá 5 điểm % và (với cổ phiếu) đa số
    mã qua kiểm định Kupiec; với VNINDEX là một chuỗi nên dùng trực tiếp p-value Kupiec."""
    if not dg or not dg.get("du"):
        return "Chưa đủ dữ liệu"
    lech = abs(dg["trung"] - 0.80)
    if chi_so:
        p = dg["tung_ma"]["p_kupiec"].iloc[0]
        return "Đạt" if p > 0.05 and lech <= 0.05 else "Không đạt"
    return "Đạt" if lech <= 0.05 and dg["ty_le_qua_kupiec"] >= 0.7 else "Không đạt"


def bang_doi_chieu_bien_do(mh):
    dong = []
    for g, ten in [("VN30", "VN30"), ("NGOAI_VN30", "HOSE ngoài VN30"), ("VNINDEX", "VNINDEX")]:
        dg = mh[g]["danh_gia"]
        if not dg.get("du"):
            dong.append({"Nhóm": ten, "Trúng khoảng": "chưa đủ dữ liệu"})
            continue
        r = {"Nhóm": ten, "Số nửa phiên đánh giá": dg["so_quan_sat"], "Trúng khoảng (thiết kế 80%)": f"{dg['trung'] * 100:.1f}%",
             "Phiên sáng / chiều": f"{dg['trung_sang'] * 100:.0f}% / {dg['trung_chieu'] * 100:.0f}%",
             "Biên độ dự báo TB": f"±{dg['rong_tb'] * 100:.2f}%"}
        if g == "VNINDEX":
            tm = dg["tung_ma"].iloc[0]
            r["Kupiec: tỷ lệ trật đúng 20%"] = f"p = {tm['p_kupiec']:.2f}"
            r["Christoffersen: không trật dồn"] = f"p = {tm['p_christoffersen']:.2f}" if pd.notna(tm["p_christoffersen"]) else "—"
            r["Xếp hạng đúng (IC)"] = "—"
        else:
            r["Kupiec: tỷ lệ trật đúng 20%"] = f"{dg['ty_le_qua_kupiec'] * 100:.0f}% số mã đạt"
            r["Christoffersen: không trật dồn"] = (f"{dg['ty_le_qua_christoffersen'] * 100:.0f}% số mã đạt"
                                                  if pd.notna(dg["ty_le_qua_christoffersen"]) else "—")
            r["Xếp hạng đúng (IC)"] = f"{dg['ic_tb']:+.2f} (t = {dg['ic_t']:.1f})" if pd.notna(dg["ic_tb"]) else "—"
        r["Kết luận"] = ket_luan_du_bao_bien_do(dg, g == "VNINDEX")
        dong.append(r)
    return pd.DataFrame(dong)


def nhat_ky_nua_phien(mh, so=10):
    """Các nửa phiên gần nhất: tỷ lệ mã có giá nằm trong khoảng dự báo đã chốt; VNINDEX trúng hay trật."""
    ds = []
    for g, ten in [("VN30", "VN30"), ("NGOAI_VN30", "HOSE ngoài VN30")]:
        dg = mh[g]["danh_gia"]
        if dg.get("du"):
            ds.append(dg["gan_day"].assign(nhom=ten))
    if not ds:
        return pd.DataFrame()
    gd = pd.concat(ds)
    gd["thu_tu"] = gd["ngay"] + gd["buoi"].map({"sang": "0", "chieu": "1"})
    b = gd.pivot_table(index=["thu_tu", "ngay", "buoi"], columns="nhom", values="trung").sort_index(ascending=False).head(so)
    b = b.map(lambda x: "—" if pd.isna(x) else f"{x * 100:.0f}%").reset_index().drop(columns="thu_tu")
    cs = mh["VNINDEX"]["danh_gia"]
    if cs.get("du"):
        ct = cs["chi_tiet"].set_index(["ngay", "buoi"])
        b["VNINDEX"] = [("trúng" if not ct.loc[(n, b_), "trat"] else "trật") if (n, b_) in ct.index else "—"
                        for n, b_ in zip(b["ngay"], b["buoi"])]
    b["buoi"] = b["buoi"].map(TEN_BUOI)
    return b.rename(columns={"ngay": "Ngày", "buoi": "Buổi"})


def trang_phuong_phap_kiem_chung(du, bc, h4, phien_ban):
    """Một trang trả lời 'có tin được web không': kết quả kiểm chứng (bằng chứng), cách tính và nguồn (cách làm), tình
    trạng dữ liệu (giới hạn). Tự vẽ lại khi chốt nửa phiên hoặc có số liệu nửa phiên mới."""
    khoa_np = khoa_mo_hinh()
    canh_nua_phien_moi(khoa_np)
    st.markdown("## Phương pháp & kiểm chứng")
    t1, t2, t3 = st.tabs(["Kết quả kiểm chứng", "Cách tính và nguồn tham khảo", "Nguồn và tình trạng dữ liệu"])
    with t1:
        trang_kiem_chung(du, bc, h4, phien_ban, khoa_np)
    with t2:
        noi_dung_phuong_phap()
    with t3:
        khu_tinh_trang_du_lieu(du)


def trang_kiem_chung(du, bc, h4, phien_ban, khoa_np):
    mh = mo_hinh_bien_do(phien_ban, khoa_np)
    st.markdown("#### Những gì web hiển thị có đáng tin không?")
    html_md('<div class="the"><div class="ghi-chu" style="font-size:14px;line-height:1.6">'
            "Trang này lấy dữ liệu thật của cổ phiếu HOSE trong quá khứ để kiểm tra lại cách chấm điểm và cách dự báo của web: "
            "tại mỗi thời điểm chỉ dùng thông tin đã có lúc đó, rồi so với điều xảy ra sau đó. Phương pháp cố định trước, "
            "đánh giá trên phần dữ liệu mô hình chưa thấy; cái nào không đạt cũng ghi rõ. "
            f"Kết quả tính đến phiên <b>{du['lich'][-1]}</b>. Trang tự cập nhật, không cần tải lại: nhật ký dự báo thêm dòng "
            "ngay khi chốt nửa phiên (11:30, 15:00); kết quả kiểm định tính lại khi có số liệu cuối ngày.</div></div>")
    v1, h2 = bc["v1"], bc["h2"]
    co_h4 = h4.get("du_du_lieu", False)
    ic_v1_ngoai, ic_v1_toan = v1["ngoai_mau"].attrs["ic"], v1["toan_ky"].attrs["ic"]
    kl1 = {"VN30": muc_bang_chung(ic_v1_ngoai["ic_tb"], ic_v1_ngoai["t_stat"]),
           "NGOAI_VN30": muc_bang_chung(h4["a"]["ic_tb"], h4["a"]["t_stat"]) if co_h4 else "Chưa đủ dữ liệu"}
    kl2r = {"VN30": muc_bang_chung(h2["ic_ngoai_mau"], h2["t_ngoai_mau"]),
            "NGOAI_VN30": muc_bang_chung(min(h4["b_dau"]["ic_tb"], h4["b_sau"]["ic_tb"]),
                                         min(h4["b_dau"]["t_stat"], h4["b_sau"]["t_stat"])) if co_h4 else "Chưa đủ dữ liệu"}
    kl2b = ({g: ket_luan_du_bao_bien_do(mh[g]["danh_gia"], g == "VNINDEX") for g in ("VN30", "NGOAI_VN30", "VNINDEX")}
            if mh.get("du") else {g: "Chưa đủ dữ liệu" for g in ("VN30", "NGOAI_VN30", "VNINDEX")})

    # ---------- Tóm tắt: 3 câu hỏi ----------
    def o_kl(nhan, kl):
        return f'<div style="margin:3px 0"><span class="phu">{nhan}:</span> <b class="{_lop_kl(kl)}">{kl}</b></div>'
    html_md('<div class="kpi-hang" style="grid-template-columns:repeat(auto-fit,minmax(300px,1fr))">'
            '<div class="kpi"><div class="nhan">1. Mua theo mã điểm cao có lời hơn không?</div>'
            + o_kl("VN30", kl1["VN30"]) + o_kl("HOSE ngoài VN30", kl1["NGOAI_VN30"])
            + '<div class="phu-de phu">Trang Chấm điểm: dùng để sàng lọc theo đặc điểm, không phải dự báo tăng giá.</div></div>'
            '<div class="kpi"><div class="nhan">2. Dự báo mức dao động có đúng không?</div>'
            + o_kl("Biên độ nửa phiên · VN30", kl2b["VN30"]) + o_kl("Biên độ nửa phiên · HOSE ngoài VN30", kl2b["NGOAI_VN30"])
            + o_kl("Biên độ nửa phiên · VNINDEX", kl2b["VNINDEX"])
            + o_kl("Rủi ro 5 phiên tới · VN30", kl2r["VN30"]) + o_kl("Rủi ro 5 phiên tới · HOSE ngoài VN30", kl2r["NGOAI_VN30"])
            + '</div>'
            '<div class="kpi"><div class="nhan">3. Gần đây web dự báo đúng không?</div>'
            '<div class="phu-de" style="font-size:13.5px">Nhật ký các lần chốt dự báo và các lần chọn Top 5 gần nhất, so với '
            'kết quả thật. Tự dài thêm sau mỗi phiên.</div></div></div>')

    # ---------- Câu 1 ----------
    st.markdown("### 1. Nếu mua theo mã điểm cao, tôi có lời hơn không?")
    st.markdown("**Cách kiểm tra.** Mỗi tuần, tại đóng cửa phiên t, chấm điểm 4 tiêu chí (trọng số Cân bằng) riêng trong từng "
                "nhóm; mua ở giá đóng cửa phiên t+1, giữ 5 phiên, tính phí 0,15% mỗi chiều và thuế bán 0,1%. So nhóm điểm cao "
                "nhất với nhóm điểm thấp nhất, và đo IC giữa điểm với lợi suất 5 phiên sau. Đạt khi IC > 0 và t ≥ 2 "
                "(VN30: xét 1/3 thời gian cuối; HOSE ngoài VN30: cả giai đoạn, vì mô hình thiết kế trên VN30 rồi áp nguyên sang).")
    lua_chon = ["VN30 · 5 mã điểm cao nhất"] + (["HOSE ngoài VN30 · nhóm 20% điểm cao nhất"] if co_h4 else [])
    chon = st.radio("Nhóm", lua_chon, horizontal=True, key="kc_bt", label_visibility="collapsed")
    if chon.startswith("VN30"):
        kq, nhom_20, g, tk_ic = v1["chi_tiet"], False, "VN30", ic_v1_ngoai
        duong = [("top_sau_phi", "5 mã điểm cao nhất (sau phí)", S1), ("bottom", "5 mã điểm thấp nhất", S3),
                 ("chi_so_vn30", "Chỉ số VN30", S2)]
    else:
        kq, nhom_20, g, tk_ic = h4["chi_tiet_a"], True, "NGOAI_VN30", h4["a"]
        duong = [("top_sau_phi", "Nhóm 20% điểm cao nhất (sau phí)", S1), ("bottom", "Nhóm 20% điểm thấp nhất", S3),
                 ("ca_ro", "Bình quân các mã đủ điều kiện", S2)]
    tl = {c: (1 + kq[c].fillna(0)).prod() - 1 for c, _, _ in duong if c in kq and kq[c].notna().any()}
    ten_ss = "chỉ số VN30" if g == "VN30" else "bình quân các mã"
    ss = tl.get("chi_so_vn30" if g == "VN30" else "ca_ro", np.nan)
    html_md(f'<div class="the" style="padding:10px 14px">{kq["ngay_vao"].iloc[0] if not kq.empty else ""} → '
            f'{kq["ngay_ra"].iloc[-1] if not kq.empty else ""}: nhóm điểm cao <b>{pct(tl.get("top_sau_phi", np.nan))}</b> '
            f'(sau phí), nhóm điểm thấp <b>{pct(tl.get("bottom", np.nan))}</b>, {ten_ss} <b>{pct(ss)}</b>. '
            f'IC = {_so_ic(tk_ic)}, t = {_so_t(tk_ic)} → <b class="{_lop_kl(kl1[g])}">{kl1[g]}</b>.'
            + (" Chênh lệch lợi suất không đủ ổn định để coi là điểm số có tác dụng dự báo." if not kl1[g].startswith("Đạt")
               else "") + "</div>")
    fig = go.Figure()
    for cot, ten, mau in duong:
        if cot in kq and kq[cot].notna().any():
            fig.add_trace(go.Scatter(x=kq["ngay_ra"], y=((1 + kq[cot].fillna(0)).cumprod() - 1) * 100, mode="lines", name=ten,
                                     line=dict(color=mau, width=2), hovertemplate=ten + ": %{y:+.1f}%<extra></extra>"))
    n_trong = len(bt.chia_mau(kq)[0])
    if n_trong < len(kq):
        fig.add_vrect(x0=kq["ngay_ra"].iloc[n_trong], x1=kq["ngay_ra"].iloc[-1], fillcolor="rgba(148,163,184,0.10)",
                      line_width=0, annotation_text="1/3 cuối")
    fig.update_layout(title="Lợi suất tích lũy nếu mỗi tuần mua theo điểm số (%)")
    ve(fig, 320)
    with st.expander("Bảng lợi suất và rủi ro của từng danh mục"):
        bang(_bang_backtest(kq, nhom_20))
        st.caption("Sharpe ratio = lợi suất bình quân năm / độ biến động (năm), chưa trừ lãi suất phi rủi ro; càng cao "
                   "càng tốt. Max drawdown = mức giảm lớn nhất tính từ đỉnh gần nhất của danh mục.")
    icn = {"VN30": bc["ic_nhan_to"], "NGOAI_VN30": h4.get("ic_nhan_to") if co_h4 else None}
    dong_nt = []
    for k in NHAN_TO:
        r = {"Tiêu chí": TEN_NHAN_TO[k]}
        for gg, ten in NHOM.items():
            if icn[gg] is not None and not icn[gg].empty:
                tk = bt.thong_ke_ic(icn[gg][k])
                r[f"{ten} · IC"] = f"{tk['ic_tb']:+.3f}"
                r[f"{ten} · t"] = f"{tk['t_stat']:+.2f}"
                r[f"{ten} · có tác dụng?"] = ("có" if tk["ic_tb"] > 0 and tk["t_stat"] >= 2 else
                                              "ngược chiều" if tk["t_stat"] <= -2 else "chưa")
        dong_nt.append(r)
    st.markdown("**Từng tiêu chí có giúp chọn mã không, ở từng nhóm?**")
    bang(pd.DataFrame(dong_nt))
    st.caption("'Ngược chiều': mã có điểm tiêu chí cao lại tăng KÉM hơn ở tuần sau, đủ ổn định để đáng chú ý (t ≤ −2). Web "
               "không tự đảo dấu tiêu chí sau khi xem kết quả (đó là chỉnh cho khớp quá khứ); xét nhiều tiêu chí cùng lúc thì "
               "một |t| quanh 2 cũng có thể do may rủi.")
    st.markdown("**Ý nghĩa cho nhà đầu tư.** " + (
        "Điểm xếp hạng chưa chứng minh được là chọn ra cổ phiếu tăng tốt hơn tuần sau, ở cả hai nhóm. Điểm nên dùng để "
        "**sàng lọc** theo đặc điểm mong muốn (đang có đà tăng, thanh khoản tốt, cung cầu và dòng tiền ngoại tích cực), "
        "không nên coi là dự báo tăng giá." if not any(k.startswith("Đạt") for k in kl1.values()) else
        "Điểm có khả năng dự báo ở nhóm đạt kiểm định; nhóm còn lại chỉ nên dùng để sàng lọc theo đặc điểm.")
        + " Mô phỏng chỉ để minh họa: kết luận dựa trên IC qua nhiều tuần, không dựa trên một đường lợi suất tích lũy.")

    # ---------- Câu 2 ----------
    st.markdown("### 2. Dự báo mức dao động có đúng không?")
    st.markdown("**a) Biên độ nửa phiên tới** (trang Dự báo & rủi ro). Khoảng giá được thiết kế để giá thực tế nằm trong "
                "khoảng 80% số lần. Hệ số của mô hình chỉnh trên 2/3 thời gian đầu; bảng dưới đánh giá trên 1/3 thời gian "
                "sau. Đạt khi tỷ lệ trúng cách 80% không quá 5 điểm % và đa số mã qua kiểm định Kupiec.")
    if mh.get("du"):
        bang(bang_doi_chieu_bien_do(mh))
        nk = nhat_ky_nua_phien(mh)
        if not nk.empty:
            st.markdown("**10 nửa phiên gần nhất: tỷ lệ mã có giá nằm trong khoảng dự báo đã chốt**")
            bang(nk)
        d = mh["VN30"]["danh_gia"]
        if d.get("du"):
            ct = pd.concat([mh[x]["danh_gia"]["chi_tiet"] for x in ("VN30", "NGOAI_VN30") if mh[x]["danh_gia"].get("du")])
            ct["nhom_du_bao"] = pd.qcut(ct["b_hat"], 10, labels=False, duplicates="drop")
            nb = ct.groupby("nhom_du_bao").agg(du_bao=("b_hat", "mean"), thuc_te=("b", "mean"), trung=("trat", lambda x: 1 - x.mean()))
            fig = go.Figure()
            fig.add_trace(go.Bar(x=nb.index + 1, y=nb["thuc_te"] * 100, name="Biên độ thực tế TB", marker_color=S1,
                                 hovertemplate="Nhóm %{x}: thực tế ±%{y:.2f}%<extra></extra>"))
            fig.add_trace(go.Scatter(x=nb.index + 1, y=nb["du_bao"] * 100, name="Biên độ dự báo TB", mode="lines+markers",
                                     line=dict(color=S2, width=2), hovertemplate="dự báo ±%{y:.2f}%<extra></extra>"))
            fig.update_layout(title="Mã được dự báo dao động mạnh có dao động mạnh thật không? (10 nhóm theo mức dự báo, "
                                    "phần mô hình chưa thấy)", xaxis=dict(title="nhóm 1 = dự báo dao động ít nhất … 10 = nhiều nhất"))
            ve(fig, 300)
            st.caption("Cột (thực tế) tăng dần theo đường (dự báo) nghĩa là mô hình xếp đúng mã nào sẽ dao động mạnh hơn. "
                       "Biên độ thực tế trung bình nhỏ hơn biên độ dự báo là bình thường, vì khoảng được đặt rộng đủ để trúng 80% số lần.")
        if kl2b["VNINDEX"] == "Không đạt":
            dg = mh["VNINDEX"]["danh_gia"]
            st.warning(f"VNINDEX chưa đạt: thực tế nằm trong khoảng {dg['trung'] * 100:.1f}% số lần (thiết kế 80%), các lần "
                       "trật hay dồn liên tiếp. Lý do có thể: chỉ có một chuỗi nên ít quan sát, và mô hình EWMA phản ứng chậm khi "
                       "thị trường chuyển nhanh từ giai đoạn yên sang giai đoạn biến động mạnh. Trên trang Dự báo, khoảng của "
                       "VNINDEX được ghi chú là mức tối thiểu. Mô hình không được chỉnh lại sau khi xem kết quả.")
    else:
        st.info("Chưa đủ lịch sử nửa phiên để đánh giá (chạy `python tai_nen_phut_lich_su.py` một lần).")
    st.markdown("**b) Rủi ro 5 phiên tới** (độ biến động EWMA theo ngày, trang Dự báo & rủi ro, mục thu gọn). Mỗi tuần so thứ "
                "tự rủi ro dự báo với thứ tự biến động thực tế 5 phiên sau.")
    ct2 = h2["chi_tiet"]
    ngoai2 = ct2.iloc[len(h2["trong_mau"]):]
    dong2 = [{"Nhóm": "VN30 · 30 mã", "Giai đoạn đánh giá": "1/3 cuối", "IC": f"{h2['ic_ngoai_mau']:+.3f}",
              "t": f"{h2['t_ngoai_mau']:+.1f}",
              "Trúng nhóm rủi ro nhất mỗi tuần": f"{ngoai2['trung_top5_ewma'].mean():.1f}/5 (ngẫu nhiên {h2['ngau_nhien_top5']:.1f})",
              "Kết luận": kl2r["VN30"]}]
    if co_h4:
        dong2.append({"Nhóm": f"HOSE ngoài VN30 · {h4['so_ma']} mã", "Giai đoạn đánh giá": "2/3 đầu · 1/3 cuối",
                      "IC": f"{h4['b_dau']['ic_tb']:+.3f} · {h4['b_sau']['ic_tb']:+.3f}",
                      "t": f"{h4['b_dau']['t_stat']:+.1f} · {h4['b_sau']['t_stat']:+.1f}",
                      "Trúng nhóm rủi ro nhất mỗi tuần": f"{h4['trung_nhom']:.1f}/{h4['co_nhom']:.0f} (ngẫu nhiên {h4['ngau_nhien_nhom']:.1f})",
                      "Kết luận": kl2r["NGOAI_VN30"]})
    bang(pd.DataFrame(dong2))
    st.markdown("**Ý nghĩa cho nhà đầu tư.** Web dự báo khá đúng **mã nào sẽ dao động mạnh, mạnh cỡ nào**, nhưng không cho "
                "biết giá lên hay xuống. Cách dùng hợp lý: chọn khối lượng mua, đặt mức cắt lỗ/chốt lời theo khoảng giá dự báo, "
                "giảm tỷ trọng mã có mức rủi ro cao.")

    # ---------- Câu 3 ----------
    st.markdown("### 3. Gần đây web dự báo đúng không?")
    if mh.get("du"):
        nk = nhat_ky_nua_phien(mh)
        if not nk.empty:
            st.markdown("**10 nửa phiên gần nhất:** tỷ lệ mã có giá nằm trong khoảng dự báo đã chốt (thiết kế 80%)")
            bang(nk)
    ct = v1["chi_tiet"].tail(8).iloc[::-1]
    if not ct.empty:
        st.markdown("**8 lần chọn 5 mã điểm cao nhất VN30 gần nhất** (mua phiên sau ngày chọn, giữ 5 phiên)")
        bang(pd.DataFrame({"Ngày chọn": ct["ngay_tin_hieu"].values, "5 mã điểm cao nhất": ct["ma_top"].str.replace(",", ", ").values,
                           "Lợi suất 5 mã (sau phí)": ct["top_sau_phi"].map(pct).values,
                           "Chỉ số VN30": ct["chi_so_vn30"].map(pct).values,
                           "Lợi suất 5 mã điểm thấp nhất": ct["bottom"].map(pct).values,
                           "Hơn chỉ số?": ["có" if a > b else "không" for a, b in zip(ct["top_sau_phi"], ct["chi_so_vn30"])]}))
        so_hon = int((v1["chi_tiet"]["top_sau_phi"] > v1["chi_tiet"]["chi_so_vn30"]).sum())
        st.caption(f"Cả giai đoạn: 5 mã điểm cao nhất hơn chỉ số VN30 ở {so_hon}/{len(v1['chi_tiet'])} tuần. Vài tuần đúng hoặc "
                   "sai liên tiếp chưa nói lên điều gì; kết luận ở mục 1 dựa trên toàn bộ các tuần.")

    # ---------- Giới hạn và chi tiết kỹ thuật ----------
    st.markdown("### Giới hạn")
    st.markdown(
        "- Dữ liệu từ 05/2025, chưa trải qua khủng hoảng lớn; chỉ gồm mã đang niêm yết (thiên lệch sống sót).\n"
        "- Lịch sử nửa phiên khoảng 1 năm (SSI chỉ lưu nến 1 phút của 1 năm gần nhất).\n"
        "- Sổ lệnh 3 bước giá của phiên đã qua SSI không cung cấp, nên chưa đủ dữ liệu kiểm tra sổ lệnh có báo trước giá "
        "hay không (chi tiết bên dưới).\n"
        "- Không có chỉ số chính thức cho riêng nhóm HOSE ngoài VN30, nên nhóm này so với bình quân các mã trong nhóm.")
    with st.expander("Chi tiết kỹ thuật: IC, t, ngưỡng nghiêm ngặt, các phép kiểm tra phụ"):
        st.markdown(
            "- **IC**: tương quan thứ hạng (Spearman) giữa dự báo và thực tế theo từng kỳ, từ −1 đến +1; báo cáo trung bình "
            "các kỳ. **t** = IC trung bình / (độ lệch chuẩn / √số kỳ). t ≥ 2 là ngưỡng thông thường.\n"
            f"- **Ngưỡng nghiêm ngặt**: làm nhiều phép kiểm tra thì dễ có kết quả 'đạt' do may rủi. Hiệu chỉnh Bonferroni cho "
            f"t ≥ {NGUONG_BONFERRONI}; Harvey, Liu & Zhu (2016) đề xuất t > {NGUONG_HLZ:.0f} cho một yếu tố mới. 'Bằng chứng "
            f"mạnh' là đạt t ≥ {NGUONG_BONFERRONI}. Rủi ro 5 phiên tới (t = {h2['t_ngoai_mau']:.1f} với VN30) vượt cả hai ngưỡng.\n"
            "- **Kupiec (1995)**: kiểm tra tỷ lệ trật khoảng có đúng 20% không. **Christoffersen (1998)**: kiểm tra các lần trật "
            "có dồn liên tiếp không. 'Đạt' là không bác bỏ ở mức 5%.")
        h3 = bc["h3"]
        ic_h3 = bt.thong_ke_ic(h3["ic"]) if not h3.empty else {"ic_tb": np.nan, "t_stat": np.nan}
        kl3 = muc_bang_chung(ic_h3["ic_tb"], ic_h3["t_stat"])
        st.markdown(f"**Tự điều chỉnh trọng số theo hiệu quả 26 tuần trước** (VN30): IC {_so_ic(ic_h3)}, t = {_so_t(ic_h3)} → "
                    f"{kl3}. " + ("Vì vậy web giữ trọng số cố định theo hồ sơ người dùng chọn." if kl3 == "Không đạt" else ""))
        h1 = bang_chung_h1(thoi_gian_file(DB_INTRADAY) // 600)
        st.markdown(f"**Sổ lệnh có báo trước giá 5 phút tới không** (VN30): mới có {h1.get('so_moc', 0)} mốc 5 phút hợp lệ "
                    f"trong {h1.get('so_ngay', 0)} phiên, cần tối thiểu 30 mốc → chưa đủ dữ liệu để kết luận. Cột OBI ở Bảng "
                    "giá chỉ nên đọc như thông tin mô tả áp lực đặt lệnh.")
        ng = h4.get("nguon") or {}
        if ng:
            st.markdown(f"**Nguồn độ chính xác của cảnh báo rủi ro** (HOSE ngoài VN30): chỉ dùng mức biến động dài hạn của "
                        f"từng mã đã cho IC {ng['ic_dai_han']:+.2f}, EWMA đạt {ng['ic_ewma']:+.2f}; sau khi loại phần mã nhỏ "
                        f"vốn luôn biến động mạnh, EWMA vẫn bắt được giai đoạn một mã biến động bất thường (IC "
                        f"{ng['ic_cum']:+.2f}, t = {ng['t_cum']:.1f}).")


# ----- Tab: Cách tính và nguồn tham khảo -----
def noi_dung_phuong_phap():
    if True:
        st.markdown("""
**Phạm vi:** cổ phiếu phổ thông niêm yết trên HOSE (không gồm ETF, chứng quyền, trái phiếu, phái sinh), chia hai nhóm **chấm điểm và xếp hạng riêng**: **VN30** (30 mã vốn hóa lớn, thanh khoản cao nhất) và **HOSE ngoài VN30**. Chỉ số đại diện cả sàn là VNINDEX.

**Nguồn dữ liệu:** SSI FastConnect API v3.
- REST: `securitiesSummary` (giá, thanh khoản, đặt mua/bán, khối ngoại từng mã; chỉ số VN30), `securitiesByBoard` (danh sách mã, ngành ICB), `indexSummary` (tổng hợp sàn HOSE: VNINDEX, độ rộng, khối ngoại ròng), `ohlc` (nến 1 phút của mọi mã và của VNINDEX, VN30; nến ngày dài hạn), `masterdata` (giá tham chiếu, trần, sàn).
- WebSocket toàn sàn HOSE (`subscribe_board`): nến 1 phút, sổ lệnh 3 bước giá, room ngoại của mọi cổ phiếu; riêng VN30 lưu thêm sổ lệnh từng giây (phục vụ kiểm định H1).
- Gọi API tối đa khoảng 2,5 yêu cầu/giây; tự chờ khi bị giới hạn tần suất (429); dừng hẳn khi bị chặn (403).
- Không cần mở máy liên tục: mỗi lần mở web, web tự tải bù mọi phiên còn thiếu từ SSI rồi chạy trực tiếp.

**Tự cập nhật và độ trễ** (không trang nào cần bấm tải lại). Bảng giá, Chấm điểm & lọc, Dự báo & rủi ro và bảng chỉ số trang Tổng quan làm mới 3 giây/lần. Phương pháp & kiểm chứng chỉ đổi khi có nửa phiên hoặc phiên mới, nên cập nhật đúng lúc đó (chốt nửa phiên 11:30, 15:00; tải xong số liệu cuối ngày) thay vì tính lại liên tục.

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

Mỗi tiêu chí xếp hạng **trong từng nhóm** (VN30 riêng, HOSE ngoài VN30 riêng) rồi đổi ra thang 0–100 (100 = tốt nhất nhóm); dùng thứ hạng nên một giá trị cực đoan không chi phối điểm và thang đo khác nhau giữa hai nhóm không gây lệch. Điểm tổng là trung bình có trọng số của 4 điểm tiêu chí (vẫn thang 0–100), thứ hạng trong nhóm xếp theo điểm tổng. Chỉ dùng dữ liệu đến phiên t (kiểm thử tự động "không nhìn trước tương lai"). Trọng số mặc định chia đều theo DeMiguel, Garlappi & Uppal (2009): trong 14 mô hình tối ưu được kiểm tra ngoài mẫu, không mô hình nào thắng đều đặn cách chia đều 1/N vì sai số ước lượng; web không tự tối ưu trọng số theo dữ liệu quá khứ. Trong phiên, điểm tạm tính từ giá và khối ngoại trực tiếp, chốt sau 15:00.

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

**Bảo mật:** web chỉ đọc dữ liệu thị trường, không có chức năng đặt lệnh và không truy cập tài khoản giao dịch của ai. Mật khẩu và mã khôi phục của người dùng không lưu ở dạng gốc mà chỉ lưu dạng mã hóa một chiều theo chuẩn PBKDF2-SHA256, nên không ai xem được, kể cả người quản trị web.

*Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.*
""")


NGUON_DU_LIEU = """
| Dữ liệu | Nguồn (SSI FastConnect Data) | Cập nhật |
|---|---|---|
| Giá khớp, sổ lệnh 3 bước giá, khối ngoại trong phiên | Kênh dữ liệu trực tuyến (streaming) | Liên tục trong giờ khớp lệnh, trễ khoảng 3–5 giây |
| Giá tham chiếu, trần, sàn của phiên | Thông tin mã chứng khoán trong ngày | Mỗi sáng trước giờ mở cửa |
| Chỉ số VNINDEX, VN30 | Số liệu chỉ số theo phút | Khoảng 1 phút một lần |
| Giá, khối lượng, khối ngoại cuối ngày (lịch sử) | Số liệu giao dịch theo ngày | Vài phút sau 15:00 |
| Danh sách mã, ngành ICB, rổ VN30 | Danh mục chứng khoán | Mỗi ngày, cùng lúc cập nhật số liệu cuối ngày |

Web chỉ dùng quyền **đọc dữ liệu**, không có chức năng đặt lệnh. Mọi số liệu trên web đều lấy từ nguồn trên (không tự
điền, không lấy từ trang khác).
"""


def khu_tinh_trang_du_lieu(du):
    st.markdown("#### Nguồn dữ liệu")
    st.markdown(NGUON_DU_LIEU)
    st.markdown("#### Tình trạng dữ liệu")
    st.caption("Nguyên tắc: không tự điền, không xóa dữ liệu bất thường để bảng trông đầy đủ. Dữ liệu thiếu để trống, "
               "bất thường được gắn cờ và công khai tại đây.")
    d = bo_loc_pham_vi(du["danh_muc"], "dl")
    from src.data.phien_thieu import doc_ket_qua
    conn = storage.ket_noi()
    try:
        pt = doc_ket_qua(conn)
    finally:
        conn.close()
    cl = bao_cao_chat_luong(du["stock"][du["stock"]["symbol"].isin(d["symbol"])], du["lich"], pt)
    dm = du["danh_muc"]
    tong = (lambda c: int(cl[c].sum()) if not cl.empty else 0)
    html_md(ui.hang_kpi([ui.kpi("Số mã HOSE", f"{len(dm)}", f"VN30 {int(dm['la_vn30'].sum())} · ngoài VN30 "
                                                          f"{int((~dm['la_vn30']).sum())}"),
                         ui.kpi("Số phiên (lịch sàn)", f"{len(du['lich'])}", f"phiên mới nhất {du['lich'][-1]}"),
                         ui.kpi("Phiên mã không giao dịch", f"{tong('Trong đó: không giao dịch')}",
                                "SSI không có giao dịch của mã (không phải mất dữ liệu)"),
                         ui.kpi("Phiên SSI thiếu số liệu", f"{tong('Trong đó: SSI thiếu số liệu')}",
                                "nến ngày có giao dịch nhưng không có số liệu ngày"),
                         ui.kpi("Phiên chưa kiểm tra", f"{tong('Trong đó: chưa kiểm tra')}",
                                "web tự kiểm tra sau mỗi lần cập nhật"),
                         ui.kpi("Phiên thiếu khối ngoại", f"{tong('Thiếu khối ngoại (SSI để trống)')}",
                                f"trên {tong('Số phiên')} phiên có giao dịch")]))
    st.markdown("""
**Vì sao một mã có phiên không có dữ liệu?** Lịch sàn là các ngày HOSE có họp. Mỗi phiên một mã không có dữ liệu ngày được
hỏi lại SSI: tải lại số liệu ngày (có thì tải bù) và đối chiếu nến ngày của SSI. Phiên SSI không có giao dịch nào của mã
được ghi là **không giao dịch**. Nguyên nhân có thể là không có lệnh khớp (mã ít thanh khoản), mã bị tạm ngừng hoặc
đình chỉ giao dịch, hoặc chuyển sàn (ví dụ MCH: phiên cuối trên UPCoM 17/12/2025, phiên đầu trên HOSE 25/12/2025, nên
thiếu đúng 5 phiên). SSI không cho biết nguyên nhân từng phiên, nên web chỉ mô tả (phiên lẻ, ngừng liên tục, không giao
dịch đến nay), không đoán. Phiên không giao dịch không được điền số: lợi suất qua khoảng trống để trống, tiêu chí thiếu
số phiên tối thiểu thì không chấm.

**Vì sao thiếu số liệu khối ngoại?** Ở các phiên này SSI vẫn trả dòng số liệu ngày (có giá, khối lượng) nhưng để trống
mọi trường khối ngoại, kể cả room còn lại và tổng room, chủ yếu ở mã vốn hóa nhỏ. Vì room cũng trống nên web không coi
là "khối ngoại không giao dịch" (bằng 0) mà để trống: mã thiếu số liệu này được chấm trên 3 tiêu chí còn lại, có ghi chú
ở trang Chấm điểm. Đây là giới hạn của nguồn SSI, web không tự điền.
""")
    bang(cl)
    st.markdown("""
**Bất thường đã phát hiện và cách xử lý**
- Giá lịch sử là giá đã điều chỉnh (có số lẻ) còn khối lượng/giá trị là số thực tế: lợi suất tính từ giá đóng cửa, thanh khoản tính bằng giá trị (VND).
- Room ngoại: tổng room bằng 0 hoặc room còn lại âm (khối ngoại sở hữu vượt giới hạn) → coi là hết room, có cảnh báo.
- Mã có phiên không giao dịch: lợi suất phiên ngay sau khoảng trống để trống; phiên không giao dịch tính giá trị giao dịch bằng 0 khi tính thanh khoản bình quân.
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


# ======================= Trang: Tài khoản =======================
_MAU_CHO = re.compile(r"\s*Vui lòng thử lại sau (\d+) giây\.")


def bao_loi_dang_nhap(tb: str):
    """Hiện thông báo lỗi đăng nhập / khôi phục. Nếu phải chờ thì có đồng hồ đếm ngược chạy ngay trên trình duyệt
    (không tải lại trang), về 0 thì báo đã thử lại được."""
    m = _MAU_CHO.search(tb or "")
    if not m:
        st.error(tb)
        return
    import streamlit.components.v1 as components
    truoc = html.escape(tb[:m.start()].strip())
    giay = int(m.group(1))
    components.html(f"""<style>body{{margin:0;overflow:hidden}}</style>
<div id="hop" style="font-family:'Source Sans Pro','Source Sans 3',sans-serif;font-size:15px;line-height:1.5;
  padding:12px 16px;border-radius:8px;background:rgba(255,75,75,0.12);color:#ffb4b4;">
  {truoc + ' ' if truoc else ''}<span id="cho">Vui lòng thử lại sau <b id="s">{giay}</b> giây.</span>
</div>
<script>
(function(){{
  const het = Date.now() + {giay} * 1000;
  const s = document.getElementById('s'), cho = document.getElementById('cho'), hop = document.getElementById('hop');
  function chay(){{
    const con = Math.ceil((het - Date.now()) / 1000);
    if (con > 0) {{ s.textContent = con; setTimeout(chay, 250); return; }}
    cho.textContent = 'Bạn có thể thử lại ngay bây giờ.';
    hop.style.background = 'rgba(33,195,84,0.12)'; hop.style.color = '#9ee6b4';
  }}
  chay();
}})();
</script>""", height=76)


def form_dang_nhap(conn_u, khoa: str) -> bool:
    ss = st.session_state
    with st.form(f"dang_nhap_{khoa}"):
        ten = st.text_input("Tên đăng nhập")
        mk = st.text_input("Mật khẩu", type="password")
        if st.form_submit_button("Đăng nhập", type="primary", use_container_width=True):
            ok, tb = auth.thu_dang_nhap(conn_u, ten, mk)
            if ok:
                ss["nguoi_dung"] = ten.strip()
                da_luu = auth.doc_cai_dat(conn_u, ss["nguoi_dung"])
                ss["cai_dat"] = chuan_hoa_cai_dat({**cai_dat_mac_dinh(), **da_luu})
                return True
            bao_loi_dang_nhap(tb)
    return False


def khu_dang_nhap(conn_u, khoa: str) -> bool:
    """Ô đăng nhập kèm liên kết "Quên mật khẩu?" bên dưới (như các trang đăng nhập thông thường); bấm vào thì thay bằng
    ô đặt mật khẩu mới bằng mã khôi phục, có liên kết quay lại đăng nhập."""
    ss = st.session_state
    co = f"_quen_mk_{khoa}"
    if ss.get(co):
        if form_quen_mk(conn_u, khoa):
            ss[co] = False
            return True
        with st.container(key=f"lk_ve_dn_{khoa}"):
            if st.button("← Quay lại đăng nhập", key=f"lk_ve_dn_b_{khoa}"):
                ss[co] = False
                st.rerun()
        return False
    if form_dang_nhap(conn_u, khoa):
        return True
    with st.container(key=f"lk_quen_{khoa}"):
        if st.button("Quên mật khẩu?", key=f"lk_quen_b_{khoa}"):
            ss[co] = True
            st.rerun()
    return False


def form_quen_mk(conn_u, khoa: str) -> bool:
    """Đặt mật khẩu mới bằng mã khôi phục (cấp khi đăng ký). Thành công: đăng nhập luôn và hiện mã khôi phục mới."""
    ss = st.session_state
    st.caption("Nhập tên đăng nhập và mã khôi phục (16 ký tự, dạng XXXX-XXXX-XXXX-XXXX) bạn đã lưu khi đăng ký. Mỗi mã "
               "dùng được một lần; đặt mật khẩu xong web cấp mã mới cho lần sau.")
    with st.form(f"quen_mk_{khoa}", clear_on_submit=True):
        ten = st.text_input("Tên đăng nhập")
        ma = st.text_input("Mã khôi phục", type="password")
        mk = st.text_input("Mật khẩu mới (tối thiểu 6 ký tự)", type="password")
        mk2 = st.text_input("Nhập lại mật khẩu mới", type="password")
        if st.form_submit_button("Đặt mật khẩu mới", type="primary", use_container_width=True):
            if mk != mk2:
                st.error("Hai lần nhập mật khẩu mới không khớp.")
                return False
            ok, tb, ma_moi = auth.khoi_phuc_mat_khau(conn_u, ten, ma, mk)
            if not ok:
                bao_loi_dang_nhap(tb)
                return False
            ss["nguoi_dung"] = ten.strip()
            ss["cai_dat"] = chuan_hoa_cai_dat({**cai_dat_mac_dinh(), **auth.doc_cai_dat(conn_u, ss["nguoi_dung"])})
            ss["_ma_kp_moi"] = ma_moi
            return True
    return False


def hien_ma_khoi_phuc():
    """Hiện mã khôi phục vừa cấp (sau đăng ký / khôi phục / tạo lại) cho đến khi người dùng xác nhận đã lưu."""
    ss = st.session_state
    ma = ss.get("_ma_kp_moi")
    if not ma:
        return

    def noi_dung():
        st.markdown("Đây là **mã khôi phục** của tài khoản **" + html.escape(ss.get("nguoi_dung") or "") + "**. Khi quên "
                    "mật khẩu, bấm **Quên mật khẩu?** dưới nút Đăng nhập rồi nhập mã này để đặt mật khẩu mới.")
        st.code(ma, language=None)
        st.warning("Mã chỉ hiện **một lần**: chép hoặc chụp lại và cất ở nơi an toàn. Web không gửi email và không xem "
                   "được mã này (chỉ lưu bản đã mã hóa), nên mất mã thì không khôi phục được tài khoản.")
        if st.button("Tôi đã lưu mã", type="primary", key="da_luu_ma_kp"):
            ss.pop("_ma_kp_moi", None)
            st.rerun()

    if not hasattr(st, "dialog"):
        with st.container(border=True):
            noi_dung()
        return
    try:                                  # hộp thoại không đóng được bằng dấu X (Streamlit mới); bản cũ thì đóng được
        hop = st.dialog("Lưu mã khôi phục", dismissible=False)
    except TypeError:
        hop = st.dialog("Lưu mã khôi phục")
    hop(noi_dung)()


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
                    luu_neu_dang_nhap()                 # giữ hồ sơ và danh mục đang dùng sang tài khoản mới
                    ss["_ma_kp_moi"] = auth.tao_ma_khoi_phuc(conn_u, ss["nguoi_dung"])   # hiện MỘT lần
                    return True
                st.error(tb)
    return False


def trang_chao_mung():
    """Màn hình đầu tiên khi mở web: chọn Khách / Đăng nhập / Đăng ký. Khách xem ĐẦY ĐỦ mọi chức năng; tài khoản chỉ để
    lưu cài đặt cá nhân (hồ sơ đầu tư, danh sách theo dõi)."""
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
            st.markdown("Xem **đầy đủ** bảng giá, chấm điểm, dự báo, kiểm chứng. Hồ sơ đầu tư chọn khi là Khách chỉ giữ "
                        "đến khi đóng trình duyệt; **Danh mục của tôi** cần đăng nhập.")
            if st.button("Vào xem với chế độ Khách", type="primary", use_container_width=True, key="vao_khach"):
                ss["da_vao"] = True
                st.rerun()
        with t_dn:
            if khu_dang_nhap(conn_u, "chao"):
                ss["da_vao"] = True
                st.rerun()
        with t_dk:
            st.caption("Tài khoản giúp lưu cài đặt cá nhân của bạn cho lần sau. Web không lưu mật khẩu gốc, "
                       "nên không ai xem được mật khẩu của bạn.")
            if form_dang_ky(conn_u, "chao"):
                ss["da_vao"] = True
                st.rerun()


def trang_tai_khoan(du):
    ss = st.session_state
    st.markdown("## Tài khoản")
    conn_u = auth.ket_noi_users()
    cd = ss["cai_dat"]
    # ---- chế độ và đăng nhập ----
    if ss["nguoi_dung"]:
        c = st.columns([6, 1.2], vertical_alignment="center")
        c[0].markdown(f'<div class="the" style="padding:10px 14px">Chế độ: {the_tai_khoan()} &nbsp; <span class="phu">'
                      'hồ sơ đầu tư và danh mục tự lưu vào tài khoản mỗi lần chỉnh</span></div>', unsafe_allow_html=True)
        with c[1]:
            if st.button("Đăng xuất", use_container_width=True):
                ss["nguoi_dung"] = None
                ss["da_vao"] = False                       # về màn hình chào
                ss["cai_dat"] = cai_dat_mac_dinh()         # không để lại cài đặt của tài khoản trên trình duyệt
                st.rerun()
    else:
        html_md(f'<div class="the" style="padding:10px 14px">Chế độ: {the_tai_khoan()} &nbsp; <span class="phu">'
                'xem đầy đủ mọi chức năng; đăng nhập để lưu hồ sơ đầu tư và danh mục cho lần sau</span></div>')
        with st.expander("Đăng nhập / Đăng ký", expanded=True):
            t1, t2 = st.tabs(["Đăng nhập", "Đăng ký"])
            with t1:
                if khu_dang_nhap(conn_u, "tk"):
                    st.rerun()
            with t2:
                if form_dang_ky(conn_u, "tk"):
                    st.rerun()
    # ---- dữ liệu cá nhân (chỉ xem, chỉnh ở nơi dùng) ----
    st.markdown("#### " + ("Đã lưu trong tài khoản" if ss["nguoi_dung"] else "Đang dùng trong phiên này"))
    so_giu = sum(1 for d in cd["danh_muc"] if d["so_luong"])
    c = st.columns(2)
    with c[0]:
        with st.container(border=True):
            html_md(f'<div class="phu">Hồ sơ đầu tư</div><div style="font-size:20px;font-weight:600">'
                    f'{html.escape(cd["ho_so"])}</div><div class="ghi-chu">{mo_ta_trong_so(trong_so_hien_tai())} · '
                    f'{config.GIOI_HAN_RUI_RO[gioi_han_hien_tai()].lower()}</div>')
            if st.button("Đổi ở trang Chấm điểm & lọc →", key="tk_sang_hs"):
                ss["cd_xem"], ss["_cd_tab_moi"] = {"cap": 1}, "Xếp hạng"
                ss["_chuyen_trang"] = "Chấm điểm & lọc"
                st.rerun()
    with c[1]:
        with st.container(border=True):
            if la_khach():
                html_md('<div class="phu">Danh mục của tôi</div><div style="font-size:20px;font-weight:600">Cần đăng nhập'
                        '</div><div class="ghi-chu">Đăng nhập hoặc đăng ký ở bên dưới để thêm mã và lưu danh mục.</div>')
            else:
                ds = ", ".join(ma_danh_muc()[:8]) + (" …" if len(cd["danh_muc"]) > 8 else "")
                html_md(f'<div class="phu">Danh mục của tôi</div><div style="font-size:20px;font-weight:600">'
                        f'{len(cd["danh_muc"])} mã</div><div class="ghi-chu">{so_giu} đang giữ · '
                        f'{len(cd["danh_muc"]) - so_giu} chỉ theo dõi{(" · " + html.escape(ds)) if ds else ""}</div>')
                if st.button("Mở Danh mục của tôi →", key="tk_sang_dm"):
                    ss["cd_xem"], ss["_cd_tab_moi"] = {"cap": 1}, "Danh mục của tôi"
                    ss["_chuyen_trang"] = "Chấm điểm & lọc"
                    st.rerun()
    if not ss["nguoi_dung"]:
        st.caption("Chế độ Khách: hồ sơ chỉ giữ đến khi đóng trình duyệt, Danh mục của tôi cần đăng nhập. Đăng nhập hoặc "
                   "đăng ký để lưu; hồ sơ đang dùng sẽ được giữ sang tài khoản mới đăng ký.")
    # ---- bảo mật ----
    if ss["nguoi_dung"]:
        st.markdown("#### Bảo mật")
        a, b = st.columns(2)
        with a:
            with st.expander("Đổi mật khẩu"):
                with st.form("doi_mk", clear_on_submit=True):
                    cu = st.text_input("Mật khẩu hiện tại", type="password")
                    moi = st.text_input("Mật khẩu mới (tối thiểu 6 ký tự)", type="password")
                    moi2 = st.text_input("Nhập lại mật khẩu mới", type="password")
                    if st.form_submit_button("Đổi mật khẩu"):
                        if moi != moi2:
                            st.error("Hai lần nhập mật khẩu mới không khớp.")
                        else:
                            ok, tb = auth.doi_mat_khau(conn_u, ss["nguoi_dung"], cu, moi)
                            (st.success if ok else st.error)(tb)
        with st.expander("Mã khôi phục (dùng khi quên mật khẩu)",
                         expanded=not auth.co_ma_khoi_phuc(conn_u, ss["nguoi_dung"])):
            if auth.co_ma_khoi_phuc(conn_u, ss["nguoi_dung"]):
                st.caption("Tài khoản đã có mã khôi phục. Nếu nghi mã bị lộ hoặc đã làm mất, tạo mã mới: mã cũ hết hiệu "
                           "lực ngay.")
            else:
                st.warning("Tài khoản chưa có mã khôi phục (tạo trước khi web có chức năng này). Tạo ngay để lấy lại "
                           "được tài khoản khi quên mật khẩu.")
            with st.form("tao_ma_kp", clear_on_submit=True):
                mk_kp = st.text_input("Nhập mật khẩu hiện tại để tạo mã mới", type="password")
                if st.form_submit_button("Tạo mã khôi phục mới"):
                    if auth.dang_nhap(conn_u, ss["nguoi_dung"], mk_kp):
                        ss["_ma_kp_moi"] = auth.tao_ma_khoi_phuc(conn_u, ss["nguoi_dung"])
                        st.rerun()
                    else:
                        st.error("Mật khẩu không đúng.")
        with b:
            with st.expander("Xóa tài khoản"):
                st.caption("Xóa vĩnh viễn tài khoản cùng hồ sơ và danh mục đã lưu. Không khôi phục được.")
                with st.form("xoa_tk"):
                    mk = st.text_input("Nhập mật khẩu để xác nhận", type="password")
                    if st.form_submit_button("Xóa tài khoản"):
                        ok, tb = auth.xoa_tai_khoan(conn_u, ss["nguoi_dung"], mk)
                        if ok:
                            ss["nguoi_dung"], ss["da_vao"] = None, False
                            ss["cai_dat"] = cai_dat_mac_dinh()
                            st.rerun()
                        st.error(tb)
    if st.button("Khác biệt giữa Khách và tài khoản, cách lấy lại mật khẩu →", key="tk_sang_hd"):
        ss["_chuyen_trang"] = "Hướng dẫn & giải thích"
        st.rerun()
    if not doc_bi_mat("SSI_API_KEY"):                # chỉ khi chạy trên máy chưa cấu hình kết nối SSI
        with st.expander("Kết nối SSI"):
            khu_ket_noi_ssi()


def khu_ket_noi_ssi():
    ss = st.session_state
    if doc_bi_mat("SSI_API_KEY"):
        st.caption("Dữ liệu lấy từ SSI FastConnect Data (dịch vụ dữ liệu chính thức của Công ty Chứng khoán SSI): giá, "
                   "sổ lệnh, khối ngoại trong phiên và số liệu cuối ngày. Web chỉ dùng quyền đọc dữ liệu, không có chức "
                   "năng đặt lệnh.")
    else:
        st.caption("Nhập API Key/Secret tạo tại developers.ssi.com.vn (chỉ cần quyền dữ liệu). "
                   "Key chỉ giữ trong bộ nhớ khi web đang mở, không lưu xuống ổ đĩa.")
        k = st.text_input("API Key", type="password", value=ss["key"])
        s = st.text_input("API Secret", type="password", value=ss["secret"])
        if st.button("Kết nối"):
            ss["key"], ss["secret"] = k.strip(), s.strip()
            st.rerun()


# ======================= Trang: Hướng dẫn & giải thích =======================
def _muc(tieu_de, noi_dung, mo=False):
    # nội dung viết lùi vào trong mã nguồn: bỏ tối đa 4 dấu cách đầu dòng để Markdown không hiểu thành khối mã
    noi_dung = re.sub(r"(?m)^ {1,4}", "", noi_dung)
    with st.expander(tieu_de, expanded=mo):
        st.markdown(noi_dung)


def trang_huong_dan():
    st.markdown("## Hướng dẫn & giải thích")
    st.caption("Cách dùng web và cách đọc các con số. Phần cách tính chi tiết, nguồn tham khảo và kết quả kiểm chứng ở "
               "trang Phương pháp & kiểm chứng.")
    t1, t2, t3, t4 = st.tabs(["Bắt đầu", "Đọc các con số", "Thời gian và dữ liệu", "Thao tác"])
    with t1:
        _muc("Web này dùng để làm gì?", """
    Bộ lọc cổ phiếu sàn HOSE cho nhà đầu tư và môi giới, dữ liệu từ SSI FastConnect:
    - **Theo dõi** giá, sổ lệnh, khối ngoại trực tiếp trong phiên (Tổng quan, Bảng giá).
    - **Sàng lọc** mã theo 4 tiêu chí và hồ sơ đầu tư của bạn (Chấm điểm & lọc).
    - **Ước lượng rủi ro**: mức dao động giá dự kiến của nửa phiên tới (Dự báo & rủi ro).
    - **Kiểm chứng**: mọi công cụ trên đều được kiểm tra trên dữ liệu thật và công bố kết quả, kể cả khi chưa đạt
      (Phương pháp & kiểm chứng).

    Đây là công cụ phân tích phục vụ học tập, **không phải khuyến nghị đầu tư**.
    """, mo=True)
        _muc("Mỗi trang làm gì?", """
    | Trang | Dùng để | Cập nhật |
    |---|---|---|
    | Tổng quan | Toàn cảnh thị trường: chỉ số, độ rộng, khối ngoại, bản đồ nhiệt, top mã | Theo mốc: cuối phiên sáng (11:30), cuối ngày (15:00) |
    | Bảng giá | Giá và sổ lệnh từng mã, chi tiết một mã | Mỗi 3 giây trong giờ khớp lệnh |
    | Chấm điểm & lọc | Xếp hạng theo 4 tiêu chí và hồ sơ đầu tư; Danh mục của tôi | Mỗi 3 giây (điểm tạm tính), chốt sau 15:00 |
    | Dự báo & rủi ro | Mức dao động dự kiến nửa phiên tới của từng mã, ngành, VNINDEX | Mỗi 3 giây, chốt lúc 11:30 và 15:00 |
    | Phương pháp & kiểm chứng | Cách tính, nguồn tham khảo, kết quả kiểm chứng, nguồn và tình trạng dữ liệu | Khi có số liệu nửa phiên / cuối ngày mới |
    | Hướng dẫn & giải thích | Cách dùng web và cách đọc các con số (trang này) | — |
| Tài khoản | Đăng nhập, đăng ký, đổi mật khẩu, mã khôi phục | — |
    """)
        _muc("Khách và tài khoản khác nhau thế nào?", SO_SANH_CHE_DO + """
    Khách xem được đầy đủ số liệu. Tài khoản dùng để **lưu** hồ sơ đầu tư và **Danh mục của tôi** cho lần sau.
    """)
        _muc("Quên mật khẩu thì làm sao?", """
    Khi đăng ký, web cấp một **mã khôi phục** 16 ký tự (dạng XXXX-XXXX-XXXX-XXXX) và chỉ hiện một lần: hãy chép hoặc chụp
    lại và cất ở nơi an toàn. Khi quên mật khẩu, bấm liên kết **Quên mật khẩu?** ngay dưới nút Đăng nhập, nhập tên đăng nhập, mã khôi phục và
    mật khẩu mới.
    - Mỗi mã dùng được **một lần**; đặt mật khẩu xong web cấp mã mới.
    - Nhập sai mật khẩu hoặc mã khôi phục từ lần thứ 3 thì phải chờ 30 giây mới thử lại được, lần thứ 4 chờ 50 giây, mỗi lần sai tiếp theo chờ thêm 20 giây. Nhập đúng thì tính lại từ đầu.
    - Web không dùng email và chỉ lưu mã ở dạng đã mã hóa, nên **mất mã thì không lấy lại được tài khoản**.
    - Đã đăng nhập thì có thể tạo mã mới ở **Tài khoản → Bảo mật** (mã cũ hết hiệu lực).
    """)
    with t2:
        _muc("Điểm 0–100 đọc thế nào?", """
    - Mỗi **tiêu chí** (động lượng, thanh khoản, cung cầu, khối ngoại) được xếp hạng trong nhóm rồi đổi ra thang 0–100:
      100 là tốt nhất nhóm, 50 là ở giữa. VN30 và HOSE ngoài VN30 xếp hạng **riêng**.
    - **Điểm tổng** = trung bình có trọng số của 4 điểm tiêu chí, theo hồ sơ đầu tư đang chọn. Ví dụ hồ sơ Cân bằng (mỗi
      tiêu chí 25%), các điểm 50, 21, 18, 4 cho điểm tổng (50 + 21 + 18 + 4) / 4 ≈ 23.
    - **Hạng trong nhóm** xếp theo điểm tổng. **Nhóm điểm cao** là 20% số mã có điểm tổng cao nhất.
    - Điểm dùng để **sàng lọc theo đặc điểm**; kiểm chứng cho thấy điểm cao chưa chắc đi kèm lợi suất tuần sau cao hơn.
    """)
        _muc("Các hồ sơ đầu tư khác nhau ra sao?", "\n".join(
            f"- **{ten}**: {config.HO_SO[ten]['y_tuong']} Trọng số: {mo_ta_trong_so(config.BO_TRONG_SO[ten])}; "
            f"rủi ro: {config.GIOI_HAN_RUI_RO[config.HO_SO[ten]['rui_ro']].lower()}." for ten in config.BO_TRONG_SO)
            + "\n- **Tùy chỉnh**: tự đặt trọng số, giới hạn rủi ro và ngưỡng thanh khoản.\n\n"
            "Giới hạn rủi ro chỉ **ẩn** các mã vượt mức, không làm thay đổi điểm của các mã còn lại.")
        _muc("Vì sao một mã \"chưa xếp hạng\" hoặc \"ngoài phạm vi dự báo\"?", f"""
    - **Chưa xếp hạng**: mã HOSE ngoài VN30 có thanh khoản bình quân 20 phiên dưới ngưỡng (mặc định
      {config.NGUONG_ADTV_TOI_THIEU / 1e9:,.0f} tỷ đồng/phiên), hoặc chưa đủ lịch sử để tính tiêu chí. Mã giao dịch quá ít
      thì giá dễ bị một vài lệnh đẩy lệch, xếp hạng không có ý nghĩa.
    - **Ngoài phạm vi dự báo**: mô hình dao động cần lịch sử khớp lệnh theo phút, nên chỉ áp dụng cho mã có thanh khoản
      bình quân từ {config.NGUONG_ADTV_TOI_THIEU / 1e9:,.0f} tỷ đồng/phiên (đã đạt mức này trong năm qua).
    - Các mã này vẫn xem giá bình thường ở Bảng giá và vẫn thêm được vào Danh mục của tôi.
    """)
        _muc("Dự báo dao động là gì? Có dự báo giá tăng hay giảm không?", """
    Web dự báo **mức dao động** của nửa phiên tới: giá có thể đi xa khỏi giá gốc bao nhiêu phần trăm (về phía nào cũng
    được). Khoảng giá được thiết kế để giá thực tế nằm trong khoảng khoảng 80% số lần.
    - Mức rủi ro cổ phiếu: **thấp** dưới ±1%, **trung bình** ±1–2,5%, **cao** trên ±2,5%. VNINDEX: thấp dưới ±0,5%,
      trung bình ±0,5–1,2%, cao trên ±1,2%.
    - Trong phiên sáng dự báo phiên chiều; trong phiên chiều và ngoài giờ dự báo phiên sáng hôm sau.
    - **Không dự báo hướng tăng/giảm**: kiểm chứng trên dữ liệu thật cho thấy hướng giá không dự báo được đáng tin.
    """)
        _muc("Kết quả kiểm chứng \"đạt\", \"thấp\", \"không đạt\" nghĩa là gì?", """
    - **Đạt**: công cụ làm được điều nó hứa trên dữ liệu mà mô hình chưa từng thấy (ví dụ khoảng dự báo dao động của cổ
      phiếu chứa giá thực tế gần đúng 80% số lần).
    - **Thấp / không đạt**: chưa chứng minh được. Web vẫn hiển thị công cụ nhưng ghi rõ mức tin cậy ngay cạnh, để người
      dùng tự cân nhắc. Ví dụ điểm số có độ tin cậy thấp trong việc chọn mã lời hơn; dự báo dao động VNINDEX chưa đạt nên
      chỉ nên coi là mức dao động tối thiểu.
    - Chi tiết ở trang Phương pháp & kiểm chứng, tab Kết quả kiểm chứng.
    """)
    with t3:
        _muc("Số liệu cập nhật lúc nào, trễ bao lâu?", """
    - **Trong giờ khớp lệnh** (9:00–11:30, 13:00–14:45, giờ UTC+7): giá, sổ lệnh, khối ngoại trễ khoảng 3–5 giây so với
      sàn; các trang tự cập nhật mỗi 3 giây, không cần tải lại. Chỉ số VNINDEX, VN30 trễ khoảng 1 phút.
    - **Nghỉ trưa, sau khi đóng cửa, cuối tuần**: các trang giữ số liệu tại lần cập nhật cuối của phiên gần nhất và ghi rõ
      thời điểm đó; thanh trên cùng ghi "Nghỉ trưa" hoặc "Đã đóng cửa" thay vì "Trực tiếp".
    - **Sau 15:00**: web tải số liệu cuối ngày, chốt điểm và dự báo cho phiên sáng hôm sau.
    - Nguồn từng loại dữ liệu: trang Phương pháp & kiểm chứng, tab Nguồn và tình trạng dữ liệu.
    """)
    with t4:
        _muc("Tìm mã, quay lại, xem một ngành, phóng to biểu đồ", """
    - **Tìm mã**: ô ở góc phải trên, gõ mã hoặc một phần tên công ty. Ở Bảng giá ô này mở giá và sổ lệnh, ở Dự báo mở dự
      báo của mã, ở các trang khác mở chi tiết chấm điểm.
    - **Xem chi tiết**: bấm vào mã hoặc tên ngành (chữ xanh) trong các bảng. Khi đang xem chi tiết, bấm **← Quay lại** để
      về bảng; nút quay lại của trình duyệt dùng để chuyển giữa các trang.
    - **Bản đồ nhiệt** (Tổng quan): bấm vào một ngành, một mã hoặc ô "n mã nhỏ khác" để phóng to; bấm tên cấp trên ở thanh đường dẫn đầu bản đồ để quay lại; rê chuột vào ô để xem chi tiết.
    - **Biểu đồ**: kéo chuột để phóng to một đoạn; bấm biểu tượng **ngôi nhà** ở góc phải biểu đồ, hoặc nhấp đúp, để về
      kích cỡ ban đầu.
    - Rê chuột vào một mã để xem tên công ty.
    """)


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
    nhan_tai_khoan_goc()
    hien_ma_khoi_phuc()
    mtime = phien_ban_du_lieu(dv)
    ss["_phien_ban"] = mtime
    lam_nong_ket_qua(mtime)
    du = tai_du_lieu(mtime, TOAN_BO)
    ss["_ten_ma"] = bang_ten_ma(du["danh_muc"])
    if not du["lich"]:
        st.error("Cơ sở dữ liệu chưa có phiên giao dịch nào.")
        st.stop()
    if "_chuyen_trang" in ss:                 # liên kết từ trang khác (chọn mã -> chi tiết mã ở trang Bảng giá)
        ss["trang_hien_tai"] = ss["_trang_cuoi"] = ss.pop("_chuyen_trang")
    tu_url = st.query_params.get("trang")
    # Thanh trạng thái + thanh điều hướng: vẽ TRƯỚC khi tính toán (hiện ngay) và cố định ở đầu màn hình khi cuộn (CSS).
    try:
        khung = st.container(key="thanh_dieu_huong")
    except TypeError:                       # Streamlit cũ chưa hỗ trợ key cho container
        khung = st.container()
    with khung:
        thanh_trang_thai(du, dv)
        if ss.get("trang_hien_tai") not in TRANG:
            # trạng thái của thanh điều hướng có thể bị Streamlit dọn khi một lần chạy bị ngắt giữa chừng (vd thanh trạng
            # thái tự vẽ lại lúc vừa tải xong dữ liệu): khôi phục trang đang xem thay vì nhảy về Tổng quan
            cuoi = ss.get("_trang_cuoi")
            ss["trang_hien_tai"] = cuoi if cuoi in TRANG else (tu_url if tu_url in TRANG else TRANG[0])
        c_nav = st.columns([10, 2.2], vertical_alignment="center")
        with c_nav[0]:
            trang = st.radio("Điều hướng", TRANG, horizontal=True, label_visibility="collapsed", key="trang_hien_tai")
        with c_nav[1]:
            dm_tim = du["danh_muc"].set_index("symbol")
            goi_y, viec = TIM_MA_THEO_TRANG.get(trang, TIM_MA_MAC_DINH)
            st.selectbox("Tìm mã", sorted(dm_tim.index), index=None, placeholder=goi_y + "…", key="tim_ma",
                         label_visibility="collapsed", on_change=_chon_tim_ma, args=(dm_tim,),
                         format_func=lambda m: f"{m} · {ten_cong_ty(m)}" if ten_cong_ty(m) else m,
                         help=f"Gõ mã hoặc một phần tên công ty (vd: FPT, Hòa Phát) để {viec}. Ở Bảng giá ô này mở giá và sổ lệnh, ở Dự báo mở dự báo của mã, ở "
                              "các trang khác mở chi tiết chấm điểm.")
        ss["_trang_cuoi"] = trang
    cd = ss["cai_dat"]
    ws = tuple(trong_so_hien_tai().items())
    tt_nhom = {g: tinh(mtime, ws, nguong_nhom(g, nguong_hien_tai()), g) for g in NHOM}
    trang_ds = {
        "Tổng quan": lambda: trang_tong_quan(du, tinh(mtime, MAC_DINH, config.NGUONG_ADTV_TOI_THIEU, TOAN_BO)),
        "Bảng giá": lambda: trang_bang_gia(du, tt_nhom),
        "Chấm điểm & lọc": lambda: trang_cham_diem(du, tt_nhom, mtime),
        "Dự báo & rủi ro": lambda: trang_du_bao(du, {g: tinh(mtime, MAC_DINH, nguong_nhom(g, config.NGUONG_ADTV_TOI_THIEU), g)
                                                     for g in NHOM},
                                                bang_chung(mtime), bang_chung_h4(mtime), mtime),
        "Phương pháp & kiểm chứng": lambda: trang_phuong_phap_kiem_chung(du, bang_chung(mtime), bang_chung_h4(mtime), mtime),
        "Hướng dẫn & giải thích": trang_huong_dan,
        "Tài khoản": lambda: trang_tai_khoan(du),
    }
    st.query_params["trang"] = trang
    gan_nut_quay_lai()
    _t0 = time.time()
    with cho_ket_qua(mtime, trang):
        trang_ds[trang]()
    bo_nho.ghi_toc_do(f"vẽ trang {trang}", time.time() - _t0, 2.0)
    html_md('<div class="ghi-chu" style="margin-top:24px;border-top:1px solid var(--vien);padding-top:8px">'
            'Smart Screener HOSE · Đồ án Gói phần mềm ứng dụng cho tài chính 1 · Dữ liệu: SSI FastConnect API · '
            f'{DO_TRE} · Công cụ phân tích học thuật, không phải khuyến nghị đầu tư.</div>')


main()
