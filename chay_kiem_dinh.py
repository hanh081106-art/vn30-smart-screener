"""Chạy kiểm định H2 và H3 theo kế hoạch đăng ký trước (docs/ke_hoach_kiem_dinh.md).
    python chay_kiem_dinh.py
Kết quả lưu vào ket_qua/."""
import pandas as pd

from src import config
from src.analytics import backtest as bt
from src.analytics import kiem_dinh as kd
from src.analytics.pipeline import doc_du_lieu, tinh_toan
from src.data import storage

THU_MUC = config.GOC / "ket_qua"
T_BONFERRONI = 2.69   # 7 giả thuyết (H1, H2, H3, H4a, H4b, H5a, H5b), α = 0,05/7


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
    du_lieu = doc_du_lieu(conn, "VN30")   # phạm vi đã đăng ký trước cho V1-H3
    lich = du_lieu["lich"]
    tt = tinh_toan(du_lieu, config.BO_TRONG_SO["Cân bằng"])
    nt, kq = tt["nt"], tt["kq"]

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
    print("\n=========== H4: NGOÀI MẪU THEO MẶT CẮT (HOSE + HNX, TRỪ VN30) ===========")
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

        # ---------- H5: UPCoM (đăng ký trước, docs/ke_hoach_kiem_dinh_H5_UPCOM.md) ----------
        print("\n=========== H5: UPCoM (KẾ HOẠCH LẬP TRƯỚC KHI TẢI DỮ LIỆU UPCoM) ===========")
        du_u = doc_du_lieu(conn, "UPCOM")
        so_u = du_u["stock"]["symbol"].nunique()
        if so_u < 50:
            print(f" Chỉ có {so_u} mã UPCoM có dữ liệu -> chưa kiểm định được (chạy thu_thap_lich_su.py)")
        else:
            tt_u = tinh_toan(du_u, config.BO_TRONG_SO["Cân bằng"])
            h5 = bang_chung_h4(tt_u["nt"], tt_u["kq"]["diem"], tt_u["bang"]["close"], du_u["lich"], so_u)
            if h5.get("du_du_lieu"):
                a, ac = h5["a"], h5["a_cuoi"]
                print(f" {so_u} mã; {h5['so_ky_a']} kỳ có ≥ 10 mã đủ điều kiện; bình quân {h5['so_ma_tb_moi_ky']:.0f} mã/kỳ")
                if h5["a_du"]:
                    print(f" H5a  IC = {a['ic_tb']:+.3f}  t = {a['t_stat']:+.2f}  (1/3 cuối: {ac['ic_tb']:+.3f}, t = {ac['t_stat']:+.2f})"
                          f"  -> {'ĐẠT' if h5['a_dat'] else 'KHÔNG ĐẠT'}"
                          f"{' (đạt cả ngưỡng Bonferroni 2,69)' if h5['a_dat'] and a['t_stat'] >= 2.69 else ''}")
                else:
                    print(f" H5a  KHÔNG ĐỦ DỮ LIỆU ({h5['so_ky_a']} kỳ, cần ≥ 10 theo kế hoạch)")
                b1, b2 = h5["b_dau"], h5["b_sau"]
                print(f" H5b  IC 2/3 đầu = {b1['ic_tb']:+.3f} (t = {b1['t_stat']:+.1f}); 1/3 cuối = {b2['ic_tb']:+.3f} "
                      f"(t = {b2['t_stat']:+.1f})  -> {'ĐẠT' if h5['b_dat'] else 'KHÔNG ĐẠT'}")
                print(f"      Trùng nhóm 20% rủi ro nhất: {h5['trung_nhom']:.1f}/{h5['co_nhom']:.0f} mã (ngẫu nhiên ≈ {h5['ngau_nhien_nhom']:.1f})")

        # ---------- Toàn thị trường (tổng hợp, mô tả - đúng điểm số trang Bộ lọc/Rủi ro hiển thị) ----------
        print("\n=========== TOÀN THỊ TRƯỜNG (TỔNG HỢP, MÔ TẢ) ===========")
        du_tb = doc_du_lieu(conn, config.MA_TOAN_BO)
        so_tb = du_tb["stock"]["symbol"].nunique()
        tt_tb = tinh_toan(du_tb, config.BO_TRONG_SO["Cân bằng"])
        tb = bang_chung_h4(tt_tb["nt"], tt_tb["kq"]["diem"], tt_tb["bang"]["close"], du_tb["lich"], so_tb)
        if tb.get("du_du_lieu"):
            a, ac = tb["a"], tb["a_cuoi"]
            print(f" {so_tb} mã; bình quân {tb['so_ma_tb_moi_ky']:.0f} mã đủ điều kiện mỗi kỳ")
            print(f" Điểm 5 nhân tố: IC = {a['ic_tb']:+.3f}  t = {a['t_stat']:+.2f}  (1/3 cuối: {ac['ic_tb']:+.3f}, t = {ac['t_stat']:+.2f})")
            print(f"      Nhóm 20% điểm cao − 20% thấp: {tb['chenh_nhom_tb'] * 100:+.2f}%/kỳ (t = {tb['chenh_nhom_t']:+.2f})")
            b1, b2 = tb["b_dau"], tb["b_sau"]
            print(f" Rủi ro: IC 2/3 đầu = {b1['ic_tb']:+.3f} (t = {b1['t_stat']:+.1f}); 1/3 cuối = {b2['ic_tb']:+.3f} (t = {b2['t_stat']:+.1f})")
            print(f"      Trùng nhóm 20% rủi ro nhất: {tb['trung_nhom']:.1f}/{tb['co_nhom']:.0f} mã (ngẫu nhiên ≈ {tb['ngau_nhien_nhom']:.1f})")
            tb["chi_tiet_a"].to_csv(THU_MUC / "toan_thi_truong_backtest.csv", index=False, encoding="utf-8-sig")
            tb["chi_tiet_b"].to_csv(THU_MUC / "toan_thi_truong_rui_ro.csv", index=False, encoding="utf-8-sig")
    conn.close()


if __name__ == "__main__":
    main()
