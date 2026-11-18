"""Quy trình thu thập: SSI API -> làm sạch -> lưu SQLite.

Dùng 3 nhóm API của SSI:
  1. securitiesSummary (index=VN30) : xác định danh sách mã trong rổ VN30
  2. securitiesSummary (symbol=...) : lịch sử giá, thanh khoản, cung-cầu, khối ngoại từng mã
  3. indexSummary (board=HOSE)      : tổng hợp thị trường (VNINDEX, độ rộng, khối ngoại ròng)
  (+) securitiesByBoard (HOSE)      : tên công ty, ngành ICB để hiển thị
"""
import logging
from datetime import date, datetime, timedelta

from src import config
from src.data import storage
from src.data.cleaning import (gio_viet_nam_hien_tai, lam_sach_danh_sach_gia,
                               lam_sach_dong_thi_truong, VN_TZ)
from src.ssi_api.client import SSIAPIError, SSIBlockedError

log = logging.getLogger("collector")


def doc_ngay(chuoi: str) -> date:
    for dinh_dang in ("%Y/%m/%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(chuoi, dinh_dang).date()
        except ValueError:
            continue
    raise ValueError(f"Ngày không hợp lệ: {chuoi} (dùng dạng YYYY/MM/DD)")


def ngay_api(d: date) -> str:
    return d.strftime(config.DINH_DANG_NGAY_API)


def hom_nay_vn() -> date:
    return datetime.now(VN_TZ).date()


def chia_khoang_ngay(tu: date, den: date, so_ngay: int = config.SO_NGAY_MOI_LAN_GOI):
    """Chia [tu, den] thành các đoạn <= so_ngay ngày để mỗi lần gọi API không quá lớn."""
    bat_dau = tu
    while bat_dau <= den:
        ket_thuc = min(bat_dau + timedelta(days=so_ngay - 1), den)
        yield bat_dau, ket_thuc
        bat_dau = ket_thuc + timedelta(days=1)


def lay_danh_sach_ma(client, conn, index_code: str = config.CHI_SO_MAC_DINH) -> list:
    """Lấy danh sách mã thành phần hiện tại của rổ chỉ số từ API securitiesByBoard.

    Ghi chú (đã kiểm chứng): securitiesSummary với index=VN30 trả về dữ liệu của CHÍNH
    chỉ số VN30 chứ không phải các mã thành phần -> dùng securitiesByBoard có tham số index.
    Kết quả chỉ được chấp nhận khi có 20-40 mã (nếu API bỏ qua tham số index và trả cả sàn
    ~400 mã thì sẽ bị loại, tránh xếp hạng nhầm cả sàn)."""
    # SSI chỉ nhận MỘT trong hai tham số board/index (gửi cả hai -> lỗi 504208)
    cach_thu = [{"index": index_code}]
    for params in cach_thu:
        try:
            cac_dong = client.get("/data/securitiesByBoard", params)
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            log.warning("securitiesByBoard %s lỗi: %s", params, e)
            continue
        cac_ma = sorted({(d.get("symbol") or "").strip().upper() for d in cac_dong} - {"", index_code})
        if 20 <= len(cac_ma) <= 40:
            thong_tin = {(d.get("symbol") or "").upper(): d for d in cac_dong}
            if len(cac_ma) != 30 and index_code == "VN30":
                log.warning("Rổ VN30 trả về %d mã (kỳ vọng 30)", len(cac_ma))
            storage.luu_danh_sach_ma(conn, index_code, cac_ma, thong_tin)
            log.info("Rổ %s gồm %d mã (nguồn: securitiesByBoard %s): %s",
                     index_code, len(cac_ma), params, ", ".join(cac_ma))
            storage.ghi_nhat_ky(conn, f"danh_sach_{index_code}", len(cac_ma), "OK", str(params))
            return cac_ma
        log.warning("securitiesByBoard %s trả về %d mã -> không phải danh sách rổ %s",
                    params, len(cac_ma), index_code)

    # Không lấy được từ API: dùng danh sách đã lưu lần trước (nếu có)
    da_luu = storage.doc_danh_sach_ma(conn, index_code)
    if da_luu:
        log.warning("Dùng danh sách %s đã lưu trước đó (%d mã)", index_code, len(da_luu))
        return da_luu
    storage.ghi_nhat_ky(conn, f"danh_sach_{index_code}", 0, "LOI", "khong lay duoc thanh phan")
    raise SSIAPIError(f"Không lấy được danh sách mã thành phần của {index_code} từ API.")


def lay_cac_nhom_chi_so(client, conn, ma_hop_le: list = None) -> dict:
    """Thành phần các nhóm chỉ số trong config.NHOM_CHI_SO (trừ VN30 đã lấy riêng), dùng làm bộ lọc trên web.
    Nhóm nào lỗi hoặc số mã ngoài khoảng hợp lệ thì bỏ qua (dùng bản đã lưu nếu có) và ghi log; không dừng chương trình.
    Kiểm tra thêm: ≥ 90% số mã phải thuộc danh sách toàn thị trường đã tải (tránh nhận nhầm danh sách khác)."""
    ket_qua = {}
    hop_le = set(ma_hop_le or [])
    for ma_nhom, (_, it_nhat, nhieu_nhat) in config.NHOM_CHI_SO.items():
        if ma_nhom == config.CHI_SO_MAC_DINH:
            continue
        try:
            cac_dong = client.get("/data/securitiesByBoard", {"index": ma_nhom})
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            log.warning("Nhóm %s: securitiesByBoard lỗi: %s", ma_nhom, e)
            cac_dong = []
        cac_ma = sorted({(d.get("symbol") or "").strip().upper() for d in cac_dong} - {"", ma_nhom})
        ty_le_khop = len(set(cac_ma) & hop_le) / len(cac_ma) if cac_ma and hop_le else 1.0
        if it_nhat <= len(cac_ma) <= nhieu_nhat and ty_le_khop >= 0.9:
            storage.luu_danh_sach_ma(conn, ma_nhom, cac_ma, {(d.get("symbol") or "").upper(): d for d in cac_dong})
            log.info("Nhóm %s: %d mã", ma_nhom, len(cac_ma))
            ket_qua[ma_nhom] = cac_ma
        else:
            log.warning("Nhóm %s: nhận %d mã (khớp danh sách toàn thị trường %.0f%%) -> không hợp lệ, bỏ qua",
                        ma_nhom, len(cac_ma), ty_le_khop * 100)
            da_luu = storage.doc_danh_sach_ma(conn, ma_nhom)
            if da_luu:
                ket_qua[ma_nhom] = da_luu
    return ket_qua


def thu_thap_chi_so(client, conn, tu: date, den: date,
                    index_code: str = config.CHI_SO_MAC_DINH) -> int:
    """Lịch sử của chính chỉ số (VN30) - dùng làm mốc so sánh (benchmark) trong backtest."""
    so_dong = 0
    for a, b in chia_khoang_ngay(tu, den):
        tho = client.securities_summary(ngay_api(a), ngay_api(b), index=index_code)
        so_dong += storage.luu_chi_so(conn, lam_sach_danh_sach_gia(tho))
    log.info("Chỉ số %s: lưu %d phiên", index_code, so_dong)
    storage.ghi_nhat_ky(conn, f"chi_so_{index_code}", so_dong, "OK", f"{tu}..{den}")
    return so_dong


def lay_danh_sach_toan_bo(client, conn) -> list:
    """Toàn bộ cổ phiếu phổ thông (stockType = Stock, mã 3 ký tự) trên HOSE, HNX và UPCoM, kèm tên, ngành ICB, sàn.
    Sàn nào lỗi thì bỏ qua sàn đó (ghi log), không làm mất các sàn khác."""
    thong_tin = {}
    for san in config.SAN_PHAN_TICH:
        try:
            ds = client.securities_by_board(san)
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            log.warning("Không lấy được danh sách sàn %s: %s", san, e)
            continue
        for d in ds:
            ma = (d.get("symbol") or "").strip().upper()
            if len(ma) == 3 and d.get("stockType") == "Stock":
                thong_tin[ma] = {**d, "board": san}
    if len(thong_tin) < 100:
        raise SSIAPIError(f"Danh sách toàn thị trường chỉ có {len(thong_tin)} mã - dừng lại để kiểm tra.")
    cac_ma = sorted(thong_tin)
    storage.luu_danh_sach_ma(conn, config.MA_TOAN_BO, cac_ma, thong_tin)
    log.info("Toàn thị trường: %d cổ phiếu (%s)", len(cac_ma),
             ", ".join(f"{s_}: {sum(1 for v in thong_tin.values() if v['board'] == s_)}" for s_ in config.SAN_PHAN_TICH))
    storage.ghi_nhat_ky(conn, "danh_sach_toan_bo", len(cac_ma), "OK")
    return cac_ma


def thu_thap_gia(client, conn, cac_ma: list, tu: date, den: date, tu_ma_moi: date = None, tien_do=None) -> dict:
    """Tải dữ liệu từng mã theo từng đoạn thời gian. Một mã lỗi không làm dừng cả quy trình.

    CHẠY TIẾP ĐƯỢC: mã đã có dữ liệu chỉ tải lại từ (phiên mới nhất của mã − SO_NGAY_LAY_LAI ngày);
    mã chưa có dữ liệu tải từ tu_ma_moi (mặc định: tu). Dừng giữa chừng rồi chạy lại không mất phần đã tải."""
    moi_nhat = storage.ngay_moi_nhat_tung_ma(conn)
    ket_qua = {}
    for i, ma in enumerate(cac_ma, 1):
        if tien_do:
            tien_do(i, len(cac_ma))
        if ma in moi_nhat and moi_nhat[ma]:
            bat_dau = max(tu, doc_ngay(moi_nhat[ma]) - timedelta(days=config.SO_NGAY_LAY_LAI))
        else:
            bat_dau = tu_ma_moi or tu
        if bat_dau > den:
            continue
        so_dong = 0
        try:
            for a, b in chia_khoang_ngay(bat_dau, den):
                tho = client.securities_summary(ngay_api(a), ngay_api(b), symbol=ma)
                so_dong += storage.luu_gia(conn, lam_sach_danh_sach_gia(tho))
            ket_qua[ma] = so_dong
            log.info("[%d/%d] %s: lưu %d dòng (%s → %s)", i, len(cac_ma), ma, so_dong, bat_dau, den)
            storage.ghi_nhat_ky(conn, f"gia_{ma}", so_dong, "OK", f"{bat_dau}..{den}")
        except SSIBlockedError:
            storage.ghi_nhat_ky(conn, f"gia_{ma}", so_dong, "BI_CHAN")
            raise                                  # bị chặn thì dừng hẳn
        except SSIAPIError as e:
            ket_qua[ma] = so_dong
            log.error("[%d/%d] %s: LỖI %s", i, len(cac_ma), ma, e)
            storage.ghi_nhat_ky(conn, f"gia_{ma}", so_dong, "LOI", str(e))
    return ket_qua


def sua_lech_goc_dieu_chinh(client, conn, den: date, cac_ma: list = None) -> dict:
    """Tải lại TOÀN BỘ lịch sử (từ NGAY_BAT_DAU_LICH_SU) cho các mã có giá lệch gốc điều chỉnh (xem
    storage.ma_lech_goc_dieu_chinh) để cả chuỗi theo cùng một gốc. Chỉ xóa dữ liệu cũ của mã SAU KHI tải lại thành
    công; mã lỗi giữ nguyên dữ liệu cũ và được báo lại ở lần chạy sau."""
    lech = storage.ma_lech_goc_dieu_chinh(conn, cac_ma)
    if not lech:
        return {}
    log.warning("%d mã có giá lệch gốc điều chỉnh (sự kiện quyền sau lần tải trước): %s", len(lech),
                ", ".join(f"{m} ({d})" for m, d in list(lech.items())[:20]))
    tu = doc_ngay(config.NGAY_BAT_DAU_LICH_SU)
    kq = {}
    for ma in lech:
        try:
            dong = []
            for a, b in chia_khoang_ngay(tu, den):
                dong += lam_sach_danh_sach_gia(client.securities_summary(ngay_api(a), ngay_api(b), symbol=ma))
            if not dong:
                continue
            conn.execute("DELETE FROM stock_daily WHERE symbol = ?", [ma])
            kq[ma] = storage.luu_gia(conn, dong)
            storage.ghi_nhat_ky(conn, f"dieu_chinh_{ma}", kq[ma], "OK", f"tải lại toàn bộ, lệch từ {lech[ma]}")
            log.info("%s: đã tải lại %d dòng theo gốc điều chỉnh mới", ma, kq[ma])
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            log.error("%s: không tải lại được (%s) - giữ dữ liệu cũ, sẽ thử lại lần sau", ma, e)
    return kq


def thu_thap_thi_truong(client, conn, tu: date, den: date,
                        board: str = config.SAN_MAC_DINH, lay_lai_tu: date = None) -> int:
    """Tải tổng hợp sàn từng ngày làm việc. Bỏ qua ngày đã có trong CSDL (trừ các ngày
    từ lay_lai_tu trở đi - lấy lại để cập nhật dữ liệu đến muộn)."""
    da_co = storage.cac_ngay_da_co_thi_truong(conn, board)
    so_dong, so_ngay_nghi, d = 0, 0, tu
    while d <= den:
        if d.weekday() < 5:                         # bỏ thứ Bảy, Chủ nhật
            can_lay = d.isoformat() not in da_co or (lay_lai_tu and d >= lay_lai_tu)
            if can_lay:
                try:
                    tho = client.index_summary(board, ngay_api(d))
                    sach = [x for x in (lam_sach_dong_thi_truong(t, board) for t in tho) if x]
                    if sach:
                        so_dong += storage.luu_thi_truong(conn, sach)
                    else:
                        so_ngay_nghi += 1           # ngày lễ / chưa có dữ liệu
                except SSIBlockedError:
                    raise
                except SSIAPIError as e:
                    log.error("Tổng hợp %s ngày %s: LỖI %s", board, d, e)
        d += timedelta(days=1)
    log.info("Tổng hợp sàn %s: lưu %d ngày, %d ngày không có dữ liệu (nghỉ lễ)",
             board, so_dong, so_ngay_nghi)
    storage.ghi_nhat_ky(conn, f"thi_truong_{board}", so_dong, "OK", f"{tu}..{den}")
    return so_dong


def _lay_truong(d: dict, *goi_y):
    """Lấy giá trị theo tên trường gần đúng (SSI đặt tên không thống nhất giữa các API)."""
    thap = {k.lower(): v for k, v in d.items()}
    for g in goi_y:
        if g.lower() in thap:
            return thap[g.lower()]
    return None


def thu_thap_master(client, conn, cac_ma: list) -> int:
    """Giá tham chiếu/trần/sàn chính thức (masterdata). KHÔNG bắt buộc: lỗi thì bảng giá dùng
    giá trần/sàn tự tính (HOSE ±7%, HNX ±10%, UPCoM ±15%, ghi chú rõ trên web)."""
    from src.data.cleaning import chuan_hoa_ngay, sang_so
    dong, tho = [], []
    for san in config.SAN_PHAN_TICH:
        try:
            tho += client.get("/data/masterdata", {"board": san})
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            log.warning("Không lấy được masterdata %s: %s", san, e)
            storage.ghi_nhat_ky(conn, f"master_data_{san}", 0, "LOI", str(e))
    bay_gio = gio_viet_nam_hien_tai()
    cac_ma_set = set(cac_ma)
    for d in tho:
        ma = (_lay_truong(d, "symbol") or "").upper()
        if ma not in cac_ma_set:
            continue
        dong.append({"symbol": ma,
                     "trading_date": chuan_hoa_ngay(_lay_truong(d, "tradingDate", "trading_date")) or hom_nay_vn().isoformat(),
                     "ref_price": sang_so(_lay_truong(d, "refPrice", "ref_price", "reference", "basicPrice")),
                     "ceiling": sang_so(_lay_truong(d, "ceiling", "ceilingPrice")),
                     "floor": sang_so(_lay_truong(d, "floor", "floorPrice")),
                     "collected_at": bay_gio})
    dong = [x for x in dong if x["ceiling"] and x["floor"]]
    n = storage.luu_master(conn, dong)
    storage.ghi_nhat_ky(conn, "master_data", n, "OK" if n else "TRONG", "")
    return n


def cap_nhat_tang_dan(client, conn, tien_do=None) -> dict:
    """Cập nhật các phiên còn thiếu (dùng cho script hằng ngày VÀ cho web khi mở).
    Lấy lại SO_NGAY_LAY_LAI ngày gần nhất để bổ sung dữ liệu đến muộn; dòng trùng được thay thế."""
    moi_nhat = storage.ngay_moi_nhat_gia(conn)
    # Trước 15:00 phiên hôm nay CHƯA kết thúc: chỉ lấy đến hết hôm qua để không lưu một dòng
    # dở dang như thể đó là phiên hoàn chỉnh (sẽ làm sai mọi mô hình định nghĩa trên giá đóng cửa).
    bay_gio = datetime.now(VN_TZ)
    den = hom_nay_vn() if bay_gio.hour >= 15 else hom_nay_vn() - timedelta(days=1)
    if moi_nhat is None:
        tu = doc_ngay(config.NGAY_BAT_DAU_LICH_SU)
    else:
        tu = doc_ngay(moi_nhat) - timedelta(days=config.SO_NGAY_LAY_LAI)
    log.info("Cập nhật tăng dần %s -> %s", tu, den)
    thu_thap_chi_so(client, conn, tu, den)
    vn30 = lay_danh_sach_ma(client, conn)
    try:
        cac_ma = lay_danh_sach_toan_bo(client, conn)
    except SSIAPIError as e:                      # không lấy được danh sách 2 sàn: dùng danh sách đã lưu
        log.warning("Không làm mới được danh sách toàn thị trường: %s", e)
        cac_ma = storage.doc_danh_sach_ma(conn, config.MA_TOAN_BO) or vn30
    lay_cac_nhom_chi_so(client, conn, cac_ma)
    thu_thap_gia(client, conn, cac_ma, tu, den, tu_ma_moi=doc_ngay(config.NGAY_BAT_DAU_LICH_SU), tien_do=tien_do)
    sua_lech_goc_dieu_chinh(client, conn, den)          # sự kiện quyền mới -> tải lại cả chuỗi cho cùng gốc
    for san in config.SAN_PHAN_TICH:
        thu_thap_thi_truong(client, conn, tu, den, board=san, lay_lai_tu=tu)
    thu_thap_master(client, conn, cac_ma)
    return {"tu": str(tu), "den": str(den), "phien_moi_nhat": storage.ngay_moi_nhat_gia(conn)}
