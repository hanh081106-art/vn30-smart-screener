"""Chạy kiểm chứng (backtest) trên dữ liệu đã lưu và xuất kết quả ra thư mục ket_qua/.

Cách chạy:
    python chay_backtest.py
"""
import json

import pandas as pd

from src import config
from src.analytics import backtest as bt
from src.analytics.data_quality import bao_cao_chat_luong
from src.analytics.pipeline import doc_du_lieu, tinh_toan
from src.data import storage

THU_MUC = config.GOC / "ket_qua"


def pct(x):
    return "—" if pd.isna(x) else f"{x * 100:+.2f}%"


def in_tom_tat(ten, kq):
    t = bt.tom_tat(kq)
    ic = t.attrs["ic"]
    print(f"\n--- {ten}: {kq['ngay_tin_hieu'].iloc[0]} → {kq['ngay_ra'].iloc[-1]} ({len(kq)} kỳ) ---")
    print(f"IC trung bình = {ic['ic_tb']:+.3f} | t = {ic['t_stat']:+.2f} | "
          f"tỷ lệ kỳ IC > 0 = {ic['ty_le_ic_duong'] * 100:.0f}%")
    print(f"Chênh lệch Top5 - Bottom5 mỗi kỳ = {pct(t.attrs['chenh_top_bottom_tb'])} "
          f"(t = {t.attrs['chenh_top_bottom_t']:+.2f}) | Top5 sau phí thắng cả rổ: "
          f"{t.attrs['ty_le_top_thang_ca_ro'] * 100:.0f}% số kỳ")
    hien = t[["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sharpe", "sut_giam_toi_da"]].copy()
    for c in ["tong_loi_suat", "loi_suat_nam_hoa", "bien_dong_nam_hoa", "sut_giam_toi_da"]:
        hien[c] = hien[c].map(pct)
    hien["sharpe"] = hien["sharpe"].map(lambda x: f"{x:.2f}")
    print(hien.to_string())
    return t


def main():
    THU_MUC.mkdir(exist_ok=True)
    conn = storage.ket_noi()
    du_lieu = doc_du_lieu(conn, "VN30")   # phạm vi đã đăng ký trước cho V1-H3
    lich = du_lieu["lich"]
    print(f"Dữ liệu: {du_lieu['stock']['symbol'].nunique()} mã, {len(lich)} phiên ({lich[0]} → {lich[-1]})")

    chat_luong = bao_cao_chat_luong(du_lieu["stock"], lich)
    chat_luong.to_csv(THU_MUC / "chat_luong_du_lieu.csv", index=False, encoding="utf-8-sig")

    tong_hop, chon = [], {}
    for ten_bo, trong_so in config.BO_TRONG_SO.items():
        tt = tinh_toan(du_lieu, trong_so)
        kq = bt.chay_backtest(tt["bang"]["close"], tt["kq"]["diem"], tt["chi_so"], lich)
        trong, ngoai = bt.chia_mau(kq)
        for doan, d in [("Trong mẫu", trong), ("Ngoài mẫu", ngoai), ("Toàn kỳ", kq)]:
            t = bt.tom_tat(d)
            tong_hop.append({"bo_trong_so": ten_bo, "doan": doan, "so_ky": len(d),
                             "ic_tb": t.attrs["ic"]["ic_tb"], "ic_t": t.attrs["ic"]["t_stat"],
                             "chenh_top_bottom": t.attrs["chenh_top_bottom_tb"],
                             "top5_sau_phi_nam_hoa": t.loc["Top 5 (sau phí)", "loi_suat_nam_hoa"],
                             "ca_ro_nam_hoa": t.loc["Bình quân cả rổ", "loi_suat_nam_hoa"],
                             "vn30_nam_hoa": t.loc["Chỉ số VN30", "loi_suat_nam_hoa"]})
        chon[ten_bo] = (tt, kq)
        kq.to_csv(THU_MUC / f"backtest_{ten_bo.replace(' ', '_')}.csv", index=False, encoding="utf-8-sig")

    tong_hop = pd.DataFrame(tong_hop)
    tong_hop.to_csv(THU_MUC / "so_sanh_bo_trong_so.csv", index=False, encoding="utf-8-sig")

    # Bộ mặc định được đặt TRƯỚC khi xem dữ liệu: "Cân bằng". Báo cáo chi tiết bộ này.
    tt, kq = chon["Cân bằng"]
    print("\n================ BỘ TRỌNG SỐ MẶC ĐỊNH: CÂN BẰNG ================")
    trong, ngoai = bt.chia_mau(kq)
    in_tom_tat("TRONG MẪU", trong)
    in_tom_tat("NGOÀI MẪU", ngoai)
    in_tom_tat("TOÀN KỲ", kq)

    # IC từng nhân tố
    icn = bt.ic_tung_nhan_to(tt["nt"], tt["kq"]["mask"], tt["bang"]["close"], lich)
    icn.to_csv(THU_MUC / "ic_tung_nhan_to.csv", index=False, encoding="utf-8-sig")
    print("\n--- IC từng nhân tố (toàn kỳ) ---")
    for k in [c for c in icn.columns if c != "ngay_tin_hieu"]:
        s = bt.thong_ke_ic(icn[k])
        print(f"{k:12s} IC tb = {s['ic_tb']:+.3f}  t = {s['t_stat']:+.2f}  IC>0: {s['ty_le_ic_duong'] * 100:.0f}%")

    # Quy trình chọn bộ trọng số đúng: chọn trên TRONG MẪU, báo cáo NGOÀI MẪU
    tm = tong_hop[tong_hop["doan"] == "Trong mẫu"].set_index("bo_trong_so")
    tot_nhat = tm["ic_tb"].idxmax()
    nm = tong_hop[(tong_hop["doan"] == "Ngoài mẫu") & (tong_hop["bo_trong_so"] == tot_nhat)].iloc[0]
    print(f"\n--- Chọn bộ trọng số trên trong mẫu: '{tot_nhat}' (IC trong mẫu = {tm.loc[tot_nhat, 'ic_tb']:+.3f})"
          f" → IC ngoài mẫu = {nm['ic_tb']:+.3f} (t = {nm['ic_t']:+.2f})")
    print("\n--- So sánh các bộ trọng số ---")
    print(tong_hop.round(4).to_string(index=False))

    with open(THU_MUC / "tom_tat.json", "w", encoding="utf-8") as f:
        json.dump({"bo_chon_trong_mau": tot_nhat, "so_ky": len(kq),
                   "tu": kq["ngay_tin_hieu"].iloc[0], "den": kq["ngay_ra"].iloc[-1]},
                  f, ensure_ascii=False, indent=2)
    print(f"\nĐã lưu kết quả vào thư mục: {THU_MUC}")
    conn.close()


if __name__ == "__main__":
    main()
