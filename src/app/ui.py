"""Thành phần giao diện: CSS, thẻ chỉ số, bảng giá dạng HTML, màu theo quy ước thị trường Việt Nam.

Quy ước màu bảng giá VN: tăng = xanh lá, giảm = đỏ, bằng tham chiếu = vàng, trần = tím, sàn = xanh lam.
Mọi màu đi kèm dấu +/- hoặc nhãn chữ, không dùng màu đơn độc để mang ý nghĩa.
"""
import html

import numpy as np
import pandas as pd

TANG, GIAM, THAM_CHIEU, TRAN, SAN = "#22c55e", "#ef4444", "#eab308", "#c084fc", "#38bdf8"
CHU_PHU = "#8b93a7"
# Bảng màu phân loại (chế độ tối) cho các chuỗi không mang nghĩa tăng/giảm
SERIES = ["#3987e5", "#d95926", "#199e70"]

CSS = f"""
<style>
#MainMenu, footer {{visibility: hidden;}}
.block-container {{padding-top: 2.6rem; padding-bottom: 1rem; max-width: 1680px;}}
/* Thanh điều hướng tự dựng (radio ngang trình bày như tab) */
/* Thanh trạng thái + điều hướng luôn nằm ở đầu màn hình khi cuộn (như thanh menu của các trang chứng khoán) */
.st-key-thanh_dieu_huong {{position: sticky; top: 3.75rem; z-index: 990; background: var(--nen);
    padding-top: 4px; box-shadow: 0 6px 10px -8px var(--bong);}}
div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > .st-key-thanh_dieu_huong),
div[data-testid="stLayoutWrapper"]:has(> .st-key-thanh_dieu_huong) {{position: sticky; top: 3.75rem; z-index: 990;}}
.chu-giai {{font-size: 12.5px; color: var(--chu-nhat); background: var(--the); border: 1px solid var(--vien); border-radius: 6px;
    padding: 7px 12px; margin: 2px 0 8px 0; line-height: 1.6;}}
.st-key-thanh_dieu_huong div[role="radiogroup"] {{gap: 0 !important; border-bottom: 1px solid var(--vien); flex-wrap: wrap;}}
.st-key-thanh_dieu_huong label {{padding: 8px 16px !important; margin: 0 !important; border-bottom: 2px solid transparent;
  cursor: pointer; color: var(--chu-mo);}}
.st-key-thanh_dieu_huong label > div:first-child {{display: none !important;}}
.st-key-thanh_dieu_huong label:has(input:checked) {{border-bottom-color: #3b82f6; color: var(--chu-dam);}}
.st-key-thanh_dieu_huong label:has(input:checked) p {{color: var(--chu-dam); font-weight: 600;}}
.st-key-thanh_dieu_huong label:hover p {{color: var(--chu);}}
h1, h2, h3, h4 {{font-weight: 600 !important; letter-spacing: -0.01em;}}
h2 {{font-size: 1.35rem !important; margin-bottom: .2rem !important;}}
.so {{font-variant-numeric: tabular-nums;}}
.tang {{color: var(--tang);}} .giam {{color: var(--giam);}} .tc {{color: var(--tc);}}
.tran {{color: var(--tran);}} .san {{color: var(--san);}} .phu {{color: var(--phu);}}
.thanh-tren {{display: flex; justify-content: space-between; align-items: center;
  border-bottom: 1px solid var(--vien); padding: 2px 0 8px 0; margin-bottom: 10px; font-size: 13px; color: var(--phu);}}
.thanh-tren b {{color: var(--chu);}}
.the-tk {{display: inline-flex; align-items: center; gap: 6px; margin-left: 12px; padding: 2px 10px 2px 3px;
  border-radius: 999px; font-size: 12px; font-weight: 600; vertical-align: middle; white-space: nowrap;}}
.the-tk.khach {{border: 1px solid var(--vien-khach); color: var(--khach-chu); padding-left: 10px;}}
.the-tk.tk {{background: var(--tk-nen); border: 1px solid #3b82f6; color: var(--tk-chu);}}
.the-tk .avt {{display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px;
  border-radius: 50%; background: #3b82f6; color: #fff; font-size: 11px; font-weight: 700;}}
.cham {{display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: middle;}}
.kpi-hang {{display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 6px 0 12px;}}
.kpi {{background: var(--the); border: 1px solid var(--vien); border-radius: 6px; padding: 10px 14px;}}
.kpi .nhan {{font-size: 11.5px; color: var(--phu); text-transform: uppercase; letter-spacing: .04em;}}
.kpi .gt {{font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; margin-top: 2px;}}
.kpi .phu-de {{font-size: 12.5px; font-variant-numeric: tabular-nums; margin-top: 2px;}}
.the {{background: var(--the); border: 1px solid var(--vien); border-radius: 6px; padding: 12px 16px; margin-bottom: 10px;}}
/* Streamlit làm mờ phần đang được vẽ lại (mỗi 3 giây với bảng giá) -> nhìn chập chờn. Tắt hiệu ứng mờ để bảng giá
   và biểu đồ cập nhật liền mạch như bảng điện. */
.stale-element, [data-stale="true"], .element-container[data-stale="true"],
div[data-testid="stElementContainer"][data-stale="true"] {{opacity: 1 !important; transition: none !important;}}
.the-cs {{padding: 2px 2px 0 2px;}}
/* Trang Chấm điểm: tên ngành / mã là nút bấm trình bày như liên kết (bấm vào chữ, không phải ô tick) */
div[class*="st-key-lk_"] button {{background: transparent !important; border: none !important; box-shadow: none !important;
  padding: 0 !important; min-height: 0 !important; color: var(--lk) !important; justify-content: flex-start !important;}}
div[class*="st-key-lk_"] button p {{font-weight: 600; font-size: 14px; text-align: left; margin: 0 !important;
  line-height: 1.5 !important;}}
div[class*="st-key-bang_cd"] div[data-testid="stMarkdownContainer"],
div[class*="st-key-bang_cd"] div[data-testid="stMarkdownContainer"] p {{margin: 0 !important;}}
div[class*="st-key-bang_cd"] div[data-testid="stButton"] {{margin: 0 !important; line-height: 1.5;}}
div[class*="st-key-bang_cd"] div[data-testid="stColumn"] {{align-self: center;}}
div[class*="st-key-lk_"] button:hover p {{text-decoration: underline; color: var(--lk-hover);}}
div[class*="st-key-bang_cd"] div[data-testid="stHorizontalBlock"] {{border-bottom: 1px solid var(--vien4); gap: .5rem;
  padding: 3px 0;}}
div[class*="st-key-bang_cd"] div[data-testid="stHorizontalBlock"]:hover {{background: var(--the);}}
div[class*="st-key-bang_cd"] div[data-testid="stElementContainer"] {{margin-bottom: 0 !important;}}
.o-cd {{font-size: 13.5px; font-variant-numeric: tabular-nums; line-height: 1.5;}}
.tieu-de-cd {{font-size: 11.5px; color: var(--phu); text-transform: uppercase; letter-spacing: .03em;}}
.cs-ten {{font-size: 12px; color: var(--phu); letter-spacing: .04em; font-weight: 600;}}
.cs-diem {{font-size: 19px; font-weight: 600; font-variant-numeric: tabular-nums; line-height: 1.25;}}
.cs-chan {{font-size: 11.5px; font-variant-numeric: tabular-nums; color: var(--chu-nhat); margin-top: -6px; margin-bottom: 6px;}}
.the .tieu-de {{font-size: 12px; color: var(--phu); text-transform: uppercase; letter-spacing: .05em; margin-bottom: 6px;}}
.nhan-trang-thai {{display: inline-block; padding: 2px 10px; border-radius: 4px; font-size: 12.5px; font-weight: 600;}}
.nhan-trang-thai.tang {{background: rgba(34,197,94,.14);}} .nhan-trang-thai.giam {{background: rgba(239,68,68,.14);}}
.nhan-trang-thai.tc {{background: rgba(234,179,8,.14);}}
table.bang-gia {{width: 100%; border-collapse: collapse; font-size: 12.5px; font-variant-numeric: tabular-nums;}}
table.bang-gia th {{background: var(--th); color: var(--chu-mo); font-weight: 500; padding: 4px 5px;
  border: 1px solid var(--vien2); text-align: center; white-space: nowrap;}}
table.bang-gia td {{padding: 3px 6px; border: 1px solid var(--vien3); text-align: right; white-space: nowrap;}}
table.bang-gia td.ma {{text-align: left; font-weight: 700;}}
table.bang-gia tr:hover td {{background: var(--hover);}}
table.bang-gia td.nen-tc {{background: var(--nen-tc);}}
table.bang-gia td.khop {{background: var(--khop); font-weight: 600;}}
table.tin-hieu {{width: 100%; border-collapse: collapse; font-size: 13.5px;}}
table.tin-hieu td {{padding: 6px 8px; border-bottom: 1px solid var(--vien3); vertical-align: top;}}
table.tin-hieu td.ten {{width: 120px; color: var(--phu);}}
table.tin-hieu td.kq {{width: 90px; font-weight: 600;}}
.ghi-chu {{font-size: 12px; color: var(--phu);}}
/* Chú thích bảng giá: hai bảng nhỏ cạnh nhau */
.bang-chu-giai {{display: flex; gap: 18px; flex-wrap: wrap; font-size: 13px;}}
.bang-chu-giai table {{border-collapse: collapse; flex: 1 1 380px;}}
.bang-chu-giai th {{text-align: left; font-size: 11.5px; text-transform: uppercase; letter-spacing: .04em; color: var(--phu);
  padding: 4px 8px; border-bottom: 1px solid var(--vien);}}
.bang-chu-giai td {{padding: 5px 8px; border-bottom: 1px solid var(--vien4); color: var(--chu-nhat); vertical-align: top;}}
.bang-chu-giai td:first-child {{white-space: nowrap; width: 90px;}}
/* Rê chuột vào mã: hiện sàn - tên công ty */
.co-ten {{position: relative; cursor: default;}}
.co-ten:hover::after {{content: attr(data-ten); position: absolute; left: 0; top: calc(100% + 6px); z-index: 60;
  background: #2a3142; color: #e5e7eb; border: 1px solid #3a4255; padding: 6px 11px; border-radius: 6px;
  font-size: 12.5px; font-weight: 500; white-space: nowrap; box-shadow: 0 6px 16px rgba(0,0,0,.45); pointer-events: none;
  letter-spacing: 0; text-transform: none;}}
/* khung ẩn chứa mã cuộn trang: không chiếm chỗ */
div[data-testid="stElementContainer"]:has(iframe[height="0"]) {{display: none;}}
/* Nhãn Khách / tài khoản ở góc phải trên cùng; bấm để mở trang Tài khoản */
div[class*="st-key-nhan_tk_"] {{position: fixed; top: 12px; right: 18px; z-index: 1000002; width: auto !important;}}
div[class*="st-key-nhan_tk_"] button {{min-height: 34px; height: 34px; padding: 0 14px; border-radius: 999px;
  font-size: 12.5px; font-weight: 600; letter-spacing: .03em; white-space: nowrap;}}
div[class*="st-key-nhan_tk_"] button p {{font-size: 12.5px; font-weight: 600;}}
.st-key-nhan_tk_khach button {{background: var(--the); border: 1px solid var(--vien-khach); color: var(--khach-chu);}}
.st-key-nhan_tk_dn button {{background: var(--tk-nen); border: 1px solid #3b82f6; color: var(--tk-chu);}}
.st-key-nhan_tk_dn button p::before {{content: ""; display: inline-block; width: 8px; height: 8px; border-radius: 50%;
  background: #3b82f6; margin-right: 7px; vertical-align: middle;}}
div[class*="st-key-nhan_tk_"] button:hover {{border-color: #3b82f6;}}
</style>
"""


# Biến màu dùng trong CSS ở trên (giao diện tối)
BANG_MAU = {"nen": "#0e1117", "the": "#151922", "vien": "#232937", "vien2": "#262c3b", "vien3": "#20263a",
            "vien4": "#1f2633", "th": "#1b2030", "hover": "#1a2030", "nen-tc": "#12161f", "khop": "#141a26",
            "chu": "#e5e7eb", "chu-dam": "#ffffff", "chu-nhat": "#cbd5e1", "chu-mo": "#9aa3b5", "phu": "#8b93a7",
            "vien-khach": "#3a4152", "khach-chu": "#aab2c5", "tk-nen": "#1d3a6e", "tk-chu": "#e5efff",
            "lk": "#60a5fa", "lk-hover": "#93c5fd", "bong": "rgba(0,0,0,.8)",
            "tang": TANG, "giam": GIAM, "tc": THAM_CHIEU, "tran": TRAN, "san": SAN}
# Màu phụ trên biểu đồ Plotly
MAU_BIEU_DO = {"vach": "#3a4255", "phu": "#8b93a7", "chu": "#cbd5e1", "tc": THAM_CHIEU, "trung_tinh": "#3a4152",
               "nen": "#0e1117"}


def bien_mau() -> str:
    """Khối CSS khai báo biến màu."""
    return "<style>:root {" + " ".join(f"--{k}: {v};" for k, v in BANG_MAU.items()) + "}</style>"


def lop_mau(gia, tham_chieu, tran=None, san=None) -> str:
    """Lớp CSS theo quy ước bảng giá: trần / sàn / tăng / giảm / tham chiếu."""
    if gia is None or tham_chieu is None or pd.isna(gia) or pd.isna(tham_chieu) or gia == 0:
        return ""
    if tran and not pd.isna(tran) and gia >= tran:
        return "tran"
    if san and not pd.isna(san) and gia <= san:
        return "san"
    if gia > tham_chieu:
        return "tang"
    if gia < tham_chieu:
        return "giam"
    return "tc"


def lop_dau(x) -> str:
    if x is None or pd.isna(x):
        return ""
    return "tang" if x > 0 else ("giam" if x < 0 else "tc")


def so(x, kieu="gia") -> str:
    """Định dạng số kiểu bảng giá VN: giá theo nghìn đồng (51.30), khối lượng có dấu phẩy."""
    if x is None or (isinstance(x, float) and np.isnan(x)) or (isinstance(x, (int, float)) and x == 0 and kieu == "gia"):
        return ""
    if kieu == "gia":
        return f"{x / 1000:,.2f}"
    if kieu == "kl":
        return f"{x:,.0f}"
    if kieu == "pct":
        return f"{x:+.2f}%"
    if kieu == "ty":
        return f"{x:,.1f}"
    return str(x)


def kpi(nhan: str, gia_tri: str, phu_de: str = "", lop: str = "") -> str:
    return (f'<div class="kpi"><div class="nhan">{html.escape(nhan)}</div>'
            f'<div class="gt {lop}">{gia_tri}</div><div class="phu-de {lop}">{phu_de}</div></div>')


def hang_kpi(cac_the: list) -> str:
    return '<div class="kpi-hang">' + "".join(cac_the) + "</div>"


def the_ma(ma, ten: str = "") -> str:
    """Mã cổ phiếu; rê chuột vào hiện 'HOSE - Tên công ty' ngay (không chờ như title của trình duyệt)."""
    ma = html.escape(str(ma))
    if not ten:
        return ma
    return f'<span class="co-ten" data-ten="{html.escape(ten, quote=True)}">{ma}</span>'


def bang_gia_html(df: pd.DataFrame, ten=None) -> str:
    """Bảng giá dạng bảng điện. df có các cột: symbol, ref, ceil, floor, b1..b3, bv1..bv3, a1..a3, av1..av3,
    price, qty, chg, chg_pct, total_vol, high, low, f_buy, f_sell, room, obi, nhip."""
    dau = ("<tr><th rowspan=2>Mã</th><th rowspan=2>TC</th><th rowspan=2>Trần</th><th rowspan=2>Sàn</th>"
           "<th colspan=6>Bên mua</th><th colspan=4>Khớp lệnh</th><th colspan=6>Bên bán</th>"
           "<th rowspan=2>Tổng KL</th><th rowspan=2>Cao</th><th rowspan=2>Thấp</th>"
           "<th colspan=2>Nước ngoài</th><th rowspan=2>Room<br>còn</th>"
           "<th colspan=2>Phân tích</th></tr>"
           "<tr><th>Giá 3</th><th>KL 3</th><th>Giá 2</th><th>KL 2</th><th>Giá 1</th><th>KL 1</th>"
           "<th>Giá</th><th>KL</th><th>+/-</th><th>%</th>"
           "<th>Giá 1</th><th>KL 1</th><th>Giá 2</th><th>KL 2</th><th>Giá 3</th><th>KL 3</th>"
           "<th>Mua</th><th>Bán</th><th>OBI</th><th>Nhịp TK</th></tr>")
    hang = []
    for _, r in df.iterrows():
        ref, tran, san = r.get("ref"), r.get("ceil"), r.get("floor")
        m = lambda g: lop_mau(g, ref, tran, san)
        o = []
        dau_sao = '<sup title="Không có sổ lệnh 3 bước giá cho mã này">*</sup>' if r.get("khong_so_lenh") is True else ""
        o.append(f'<td class="ma {m(r.get("price"))}">{the_ma(r["symbol"], (ten or {}).get(str(r["symbol"]), ""))}'
                 f'{dau_sao}</td>')
        o.append(f'<td class="tc nen-tc">{so(ref)}</td><td class="tran nen-tc">{so(tran)}</td>'
                 f'<td class="san nen-tc">{so(san)}</td>')
        for i in (3, 2, 1):
            g = r.get("b%d" % i)
            kl = so(r.get("bv%d" % i), "kl") if g else ""
            o.append(f'<td class="{m(g)}">{so(g)}</td><td class="{m(g)}">{kl}</td>')
        gia = r.get("price")
        lp = m(gia)
        chg = r.get("chg")
        if chg is not None and not pd.isna(chg) and abs(chg) < 5:      # nhỏ hơn nửa bước giá nhỏ nhất -> bằng tham chiếu
            chg = 0.0
        chg_txt = "" if chg is None or pd.isna(chg) else ("0.00" if chg == 0 else "{:+.2f}".format(chg / 1000))
        pct_txt = "" if pd.isna(r.get("chg_pct")) else ("0.00%" if chg == 0 else so(r.get("chg_pct"), "pct"))
        o.append(f'<td class="khop {lp}">{so(gia)}</td><td class="khop {lp}">{so(r.get("qty"), "kl")}</td>'
                 f'<td class="khop {lp}">{chg_txt}</td><td class="khop {lp}">{pct_txt}</td>')
        for i in (1, 2, 3):
            g = r.get("a%d" % i)
            kl = so(r.get("av%d" % i), "kl") if g else ""
            o.append(f'<td class="{m(g)}">{so(g)}</td><td class="{m(g)}">{kl}</td>')
        o.append(f'<td>{so(r.get("total_vol"), "kl")}</td><td class="{m(r.get("high"))}">{so(r.get("high"))}</td>'
                 f'<td class="{m(r.get("low"))}">{so(r.get("low"))}</td>')
        room = r.get("room")
        room_txt = "" if room is None or pd.isna(room) else "{:.1f}%".format(room * 100)
        o.append(f'<td>{so(r.get("f_buy"), "kl")}</td><td>{so(r.get("f_sell"), "kl")}</td><td>{room_txt}</td>')
        obi, nhip = r.get("obi"), r.get("nhip")
        obi_txt = "" if obi is None or pd.isna(obi) else "{:+.2f}".format(obi)
        nhip_txt = "" if nhip is None or pd.isna(nhip) else "{:.2f}x".format(nhip)
        nhip_lop = ' class="tc" style="font-weight:700"' if nhip is not None and pd.notna(nhip) and nhip >= 2 else ""
        o.append(f'<td class="{lop_dau(obi)}">{obi_txt}</td><td{nhip_lop}>{nhip_txt}</td>')
        hang.append("<tr>" + "".join(o) + "</tr>")
    return f'<table class="bang-gia"><thead>{dau}</thead><tbody>{"".join(hang)}</tbody></table>'


def bang_tin_hieu_html(tin_hieu: list) -> str:
    """tin_hieu: list (tên, điểm, mô tả)."""
    dong = []
    for ten, diem, mo_ta in tin_hieu:
        lop, chu = ("tang", "Tích cực") if diem > 0 else (("giam", "Tiêu cực") if diem < 0 else ("tc", "Trung tính"))
        dong.append(f'<tr><td class="ten">{html.escape(ten)}</td><td class="kq {lop}">{chu}</td>'
                    f'<td>{html.escape(mo_ta)}</td></tr>')
    return '<table class="tin-hieu">' + "".join(dong) + "</table>"

