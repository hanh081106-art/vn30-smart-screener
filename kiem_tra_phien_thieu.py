"""CHẠY MỘT LẦN: hỏi lại SSI mọi phiên một mã không có dữ liệu ngày (dù HOSE có họp).

- Phiên SSI nay có số liệu -> tải bù (tải lại cả lịch sử của mã để cùng một gốc giá điều chỉnh).
- Phiên vẫn không có -> đối chiếu nến ngày của SSI và ghi nhận: không giao dịch / không có lệnh khớp / SSI thiếu số
  liệu ngày dù nến ngày có giao dịch. Kết quả hiện ở trang Phương pháp & kiểm chứng > tab Nguồn và tình trạng dữ liệu.
Sau lần này web tự kiểm tra các phiên mới sau mỗi lần cập nhật, không cần chạy lại.
CHẠY TIẾP ĐƯỢC: dừng giữa chừng rồi chạy lại sẽ bỏ qua các mã đã kiểm tra.

Cách chạy (Terminal trong VS Code, đã kích hoạt .venv):
    python kiem_tra_phien_thieu.py
"""
import logging
import sys
import time


from src import config
from src.data import storage
from src.data.phien_thieu import TEN_LOAI, doc_ket_qua, kiem_tra, lich_san, tim_phien_thieu
from src.ssi_api.client import SSIAPIError, SSIBlockedError, tao_client_tu_env


def chan_doan_khoi_ngoai(client, conn, so_mau=3):
    """In nguyên văn các trường khối ngoại SSI trả về cho vài phiên đang thiếu số liệu khối ngoại (để biết SSI bỏ
    trống trường hay trả giá trị rỗng). Không in key hay thông tin tài khoản."""
    mau = conn.execute("""SELECT symbol, trading_date FROM stock_daily
                          WHERE foreign_buy_value IS NULL AND match_volume > 0
                          ORDER BY trading_date DESC LIMIT ?""", [so_mau]).fetchall()
    if not mau:
        print("Không có phiên nào thiếu số liệu khối ngoại.")
        return
    print("\n===== CHẨN ĐOÁN SỐ LIỆU KHỐI NGOẠI (gửi phần này cho người hỗ trợ) =====")
    for ma, ngay in mau:
        d = ngay.replace("-", "/")  # định dạng ngày SSI: YYYY/MM/DD
        tho = client.securities_summary(d, d, symbol=ma)
        if not tho:
            print(f"{ma} {ngay}: SSI không trả dòng nào")
            continue
        r = tho[0]
        truong = {k: r.get(k, "<không có trường>") for k in ("totalForeignBuy", "totalForeignBuyValue",
                                                              "totalForeignSell", "totalForeignSellValue",
                                                              "remainForeignRoom", "totalForeignRoom")}
        khac = sorted(k for k in r if "oreign" in k and k not in truong)
        print(f"{ma} {ngay}: {truong}" + (f" | trường khác có chữ 'foreign': {khac}" if khac else ""))
    tong = conn.execute("SELECT COUNT(*), SUM(foreign_buy_value IS NULL) FROM stock_daily").fetchone()
    print(f"Tổng: {tong[1]}/{tong[0]} dòng thiếu số liệu khối ngoại")


def main():
    config.cai_dat_log()
    logging.getLogger("ssi_api").setLevel(logging.WARNING)
    bat_dau = time.time()
    client = tao_client_tu_env()
    conn = storage.ket_noi()
    lich = lich_san(conn)
    thieu = tim_phien_thieu(conn, lich=lich)
    print(f"Lịch sàn: {len(lich)} phiên ({lich[0]} -> {lich[-1]}). "
          f"{len(thieu)} mã có phiên không có dữ liệu, tổng {sum(map(len, thieu.values()))} phiên.")
    print(f"Ước tính: khoảng {len(thieu) * 5 / 2.5 / 60:.0f} phút.\n")

    def tien_do(i, n, ma, so):
        print(f"\r[{i}/{n}] {ma}: {so} phiên        ", end="", flush=True)
    try:
        dem = kiem_tra(client, conn, tien_do=tien_do)
        print()
        chan_doan_khoi_ngoai(client, conn)
    except SSIBlockedError as e:
        print(f"\nDỪNG: {e}")
        sys.exit(1)
    except SSIAPIError as e:
        print(f"\nDỪNG do lỗi API: {e}\n>>> Chạy lại lệnh này sẽ tiếp tục từ chỗ đã dừng.")
        sys.exit(1)

    kq = doc_ket_qua(conn)
    print("\n===== KẾT QUẢ (tất cả các lần chạy) =====")
    if kq.empty:
        print("Không có phiên nào cần kiểm tra.")
    else:
        tk = kq.groupby("loai").agg(so_phien=("ngay", "count"), so_ma=("symbol", "nunique"))
        tk.index = tk.index.map(lambda x: TEN_LOAI.get(x, x))
        print(tk.to_string())
        thu_muc = config.GOC / "ket_qua"
        thu_muc.mkdir(exist_ok=True)
        kq.assign(loai=kq["loai"].map(TEN_LOAI)).sort_values(["symbol", "ngay"]).to_csv(
            thu_muc / "phien_thieu.csv", index=False, encoding="utf-8-sig")
        print(f"Chi tiết: ket_qua/phien_thieu.csv")
    con = tim_phien_thieu(conn, lich=lich)
    print(f"Sau khi tải bù: {sum(map(len, con.values()))} phiên không có dữ liệu ({len(con)} mã).")
    print(f"Số yêu cầu tới SSI: {client.so_lan_goi} | Thời gian: {(time.time() - bat_dau) / 60:.1f} phút")
    conn.close()


if __name__ == "__main__":
    main()
