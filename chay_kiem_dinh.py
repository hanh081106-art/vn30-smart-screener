"""Chạy các kiểm định trên hai nhóm: VN30 (V1 điểm số, H2 rủi ro, H3) và HOSE ngoài VN30 (H4a điểm số, H4b rủi ro),
cùng dự báo biên độ nửa phiên (VN30, HOSE ngoài VN30, VNINDEX).
    python chay_kiem_dinh.py
Kết quả lưu vào ket_qua/. Trang Kiểm chứng trên web tính lại đúng các số này từ dữ liệu mới nhất."""
import pandas as pd

from src import config
from src.analytics import backtest as bt
from src.analytics import kiem_dinh as kd
from src.analytics.pipeline import doc_du_lieu, tinh_toan
from src.data import storage

THU_MUC = config.GOC / "ket_qua"
T_BONFERRONI = 2.69   # hiệu chỉnh Bonferroni α = 0,05/7 (giữ ngưỡng nghiêm hơn mức cần)


def danh_gia(ic: pd.Series, ten: str) -> dict:
    s = bt.thong_ke_ic(ic)
    dat = s["ic_tb"] > 0 and s["t_stat"] >= 2
    print(f"  {ten:12s} n={s['so_ky']:3d}  IC tb = {s['ic_tb']:+.3f}  t = {s['t_stat']:+.2f}  "
          f"IC>0: {s['ty_le_ic_duong'] * 100:.0f}%  -> {'ĐẠT' if dat else 'KHÔNG ĐẠT'}"
          f"{' (đạt cả ngưỡng Bonferroni)' if dat and s['t_stat'] >= T_BONFERRONI else ''}")
    return {**s, "dat": dat}


def main():
    THU_MUC.mkdir(exist_ok=True)
    conn = storage.ket_noi()
    du_lieu = doc_du_lieu(conn, "VN30")   # nhóm VN30
    lich = du_lieu["lich"]
    tt = tinh_toan(du_lieu, config.BO_TRONG_SO["Cân bằng"], config.NGUONG_ADTV_VN30)   # VN30 không lọc thanh khoản
    nt, kq = tt["nt"], tt["kq"]

    # ---------- V1: điểm 4 tiêu chí, VN30 ----------
    print("\n=========== V1: ĐIỂM 4 TIÊU CHÍ - NHÓM VN30 ===========")
    from src.analytics import evidence as ev
    v1 = ev.bang_chung_v1(tt["bang"]["close"], kq["diem"], tt["chi_so"], lich)
    v1["chi_tiet"].to_csv(THU_MUC / "v1_backtest.csv", index=False, encoding="utf-8-sig")
    _, cuoi = bt.chia_mau(v1["chi_tiet"])
    danh_gia(v1["chi_tiet"]["ic"], "toàn kỳ")
    danh_gia(cuoi["ic"], "1/3 cuối")
    print(v1["toan_ky"][["tong_loi_suat", "loi_suat_nam_hoa", "sharpe", "sut_giam_toi_da"]].round(3).to_string())

    # ---------- H2 ----------
    print("\n=========== H2: ĐỘ BIẾN ĐỘNG DỰ BÁO ĐƯỢC ===========")
    vol20 = nt["rui_ro"] / (config.SO_PHIEN_MOT_NAM ** 0.5)
    h2 = kd.kiem_dinh_h2(nt["_ret"], vol20, lich)
    h2.to_csv(THU_MUC / "h2_du_bao_rui_ro.csv", index=False, encoding="utf-8-sig")
    trong, ngoai = bt.chia_mau(h2)
    for ten_doan, d in [("Trong mẫu", trong), ("Ngoài mẫu", ngoai)]:
        print(f" {ten_doan} ({d['ngay_tin_hieu'].iloc[0]} → {d['ngay_ket_thuc'].iloc[-1]}):")
        for p in ["vol20", "ewma"]:
            danh_gia(d[f"ic_{p}"], p)
            print(f"{'':16s}trùng Top 5 rủi ro nhất: TB {d[f'trung_top5_{p}'].mean():.2f}/5 mã "
                  f"(ngẫu nhiên ≈ {(5 * 5 / d[f'so_ma_{p}']).mean():.2f})")

    # ---------- H3 ----------
    print("\n=========== H3: TRỌNG SỐ THÍCH ỨNG (WALK-FORWARD) ===========")
    ic_ky = bt.ic_tung_nhan_to(nt, kq["mask"], tt["bang"]["close"], lich)
    diem_h3, trong_so = kd.diem_thich_ung(kq["z"], ic_ky, lich)
    trong_so.to_csv(THU_MUC / "h3_trong_so_theo_thoi_gian.csv", index=False, encoding="utf-8-sig")
    h3 = bt.chay_backtest(tt["bang"]["close"], diem_h3, tt["chi_so"], lich)
    h3.to_csv(THU_MUC / "h3_backtest.csv", index=False, encoding="utf-8-sig")
    print(f" Kỳ được đánh giá: {h3['ngay_tin_hieu'].iloc[0]} → {h3['ngay_ra'].iloc[-1]} ({len(h3)} kỳ)")
    danh_gia(h3["ic"], "H3")
    t = bt.tom_tat(h3)
    print(t[["tong_loi_suat", "loi_suat_nam_hoa", "sharpe", "sut_giam_toi_da"]].round(3).to_string())
    print("\n Trọng số trung bình theo thời gian (dấu âm = nhân tố bị đảo chiều):")
    print(trong_so[[c for c in trong_so.columns if c in config.BO_TRONG_SO['Cân bằng']]].describe()
          .loc[["mean", "min", "max"]].round(3).to_string())

    # ---------- H4: kiểm định ngoài mẫu theo mặt cắt (mã ngoài VN30) ----------
    print("\n=========== H4: NHÓM HOSE NGOÀI VN30 ===========")
    from src.analytics.evidence import bang_chung_h4
    du4 = doc_du_lieu(conn, "NGOAI_VN30")
    so_ma = du4["stock"]["symbol"].nunique()
    if so_ma < 50:
        print(f" Chưa đủ dữ liệu ({so_ma} mã ngoài VN30). Hãy chạy: python thu_thap_lich_su.py")
    else:
        tt4 = tinh_toan(du4, config.BO_TRONG_SO["Cân bằng"])
        h4 = bang_chung_h4(tt4["nt"], tt4["kq"]["diem"], tt4["bang"]["close"], du4["lich"], so_ma)
        print(f" {so_ma} mã; bình quân {h4['so_ma_tb_moi_ky']:.0f} mã đủ điều kiện mỗi kỳ")
        a, ac = h4["a"], h4["a_cuoi"]
        print(f" H4a  IC = {a['ic_tb']:+.3f}  t = {a['t_stat']:+.2f}  (1/3 cuối: {ac['ic_tb']:+.3f}, t = {ac['t_stat']:+.2f})"
              f"  -> {'ĐẠT' if h4['a_dat'] else 'KHÔNG ĐẠT'}")
        print(f"      Nhóm 20% điểm cao − 20% thấp: {h4['chenh_nhom_tb'] * 100:+.2f}%/kỳ (t = {h4['chenh_nhom_t']:+.2f})")
        b1, b2 = h4["b_dau"], h4["b_sau"]
        print(f" H4b  IC 2/3 đầu = {b1['ic_tb']:+.3f} (t = {b1['t_stat']:+.1f}); 1/3 cuối = {b2['ic_tb']:+.3f} (t = {b2['t_stat']:+.1f})"
              f"  -> {'ĐẠT' if h4['b_dat'] else 'KHÔNG ĐẠT'}")
        print(f"      Trùng nhóm 20% rủi ro nhất: {h4['trung_nhom']:.1f}/{h4['co_nhom']:.0f} mã (ngẫu nhiên ≈ {h4['ngau_nhien_nhom']:.1f})")
        h4["chi_tiet_a"].to_csv(THU_MUC / "h4a_backtest.csv", index=False, encoding="utf-8-sig")
        h4["chi_tiet_b"].to_csv(THU_MUC / "h4b_rui_ro.csv", index=False, encoding="utf-8-sig")

    # ---------- Dự báo biên độ nửa phiên ----------
    print("\n=========== DỰ BÁO BIÊN ĐỘ NỬA PHIÊN (thiết kế: trúng khoảng 80%) ===========")
    from src.data.intraday import DB_INTRADAY, ket_noi_intraday
    from src.finance import du_bao as db
    from src.analytics.pipeline import danh_muc_ma, tinh_co_ban
    if not DB_INTRADAY.exists():
        print(" Chưa có dữ liệu trong phiên (chạy python tai_nen_phut_lich_su.py).")
    else:
        ci = ket_noi_intraday()
        db.cap_nhat_tu_nen_phut(ci)
        np_df = db.doc_nua_phien(ci)
        ci.close()
        if np_df["ngay"].nunique() < 60:
            print(f" Mới có {np_df['ngay'].nunique()} ngày tóm tắt nửa phiên, cần khoảng 60 (chạy python tai_nen_phut_lich_su.py).")
        else:
            toan = doc_du_lieu(conn, config.MA_TOAN_BO)
            dm = toan["danh_muc"].set_index("symbol")
            a = tinh_co_ban(toan)["nt"]["_adtv"]
            bb, _ = db.them_sigma(db.bang_bien_do(np_df, toan["lich"]))
            adtv = a.reindex(sorted(set(a.index) | set(bb["ngay"]))).shift(1).stack().reset_index()
            adtv.columns = ["ngay", "symbol", "adtv"]
            bb = bb.merge(adtv, on=["ngay", "symbol"], how="left")
            ranh = db.chia_hai_phan(bb["ngay"])
            print(f" Hiệu chỉnh k đến {ranh}; đánh giá các nửa phiên sau đó đến {bb['ngay'].max()}")
            dong = []
            for ten, d in [("VN30", bb[bb["symbol"].isin(dm.index[dm["la_vn30"]])]),
                           ("HOSE ngoài VN30", bb[bb["symbol"].isin(dm.index[~dm["la_vn30"]]) & (bb["adtv"] >= config.NGUONG_ADTV_TOI_THIEU)]),
                           ("VNINDEX", bb[bb["symbol"] == "VNINDEX"])]:
                k = db.hieu_chinh_k(d, ranh)
                if ten == "VNINDEX":
                    k = {b_: float((x["b"] / x["sigma"]).quantile(0.8)) for b_, x in
                         d[(d["ngay"] <= ranh) & d["sigma"].gt(0)].groupby("buoi")}
                dg = db.danh_gia(d, k, ranh)
                if not dg.get("du"):
                    print(f"  {ten}: chưa đủ dữ liệu")
                    continue
                tm = dg["tung_ma"]
                print(f"  {ten:16s} n={dg['so_quan_sat']:6d}  trúng {dg['trung'] * 100:5.1f}% (sáng {dg['trung_sang'] * 100:.0f}%, "
                      f"chiều {dg['trung_chieu'] * 100:.0f}%)  biên độ TB ±{dg['rong_tb'] * 100:.2f}%  "
                      + (f"Kupiec p = {tm['p_kupiec'].iloc[0]:.2f}, Christoffersen p = {tm['p_christoffersen'].iloc[0]:.2f}"
                         if ten == "VNINDEX" else
                         f"qua Kupiec {dg['ty_le_qua_kupiec'] * 100:.0f}% mã, Christoffersen "
                         f"{dg['ty_le_qua_christoffersen'] * 100:.0f}% mã, IC {dg['ic_tb']:+.2f} (t = {dg['ic_t']:.1f})"))
                dong.append({"nhom": ten, "k_sang": k.get("sang"), "k_chieu": k.get("chieu"),
                             **{x: dg[x] for x in ["so_quan_sat", "trung", "trung_sang", "trung_chieu", "rong_tb",
                                                   "ty_le_qua_kupiec", "ty_le_qua_christoffersen", "ic_tb", "ic_t"]}})
            pd.DataFrame(dong).to_csv(THU_MUC / "du_bao_bien_do_nua_phien.csv", index=False, encoding="utf-8-sig")
    conn.close()


if __name__ == "__main__":
    main()
