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
T_BONFERRONI = 2.4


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
    du_lieu = doc_du_lieu(conn)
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
    conn.close()


if __name__ == "__main__":
    main()
