# Smart Screener HOSE · HNX · UPCoM

**Bộ lọc đa nhân tố, cảnh báo rủi ro và bảng giá thời gian thực cho toàn bộ cổ phiếu HOSE, HNX và UPCoM**
Đồ án cuối kỳ – Gói phần mềm ứng dụng cho tài chính 1 · Nguồn dữ liệu: **SSI FastConnect API v3** (REST + WebSocket)

> Công cụ phân tích học thuật, **không phải khuyến nghị đầu tư**.

---

## 1. Sản phẩm làm gì?

Người dùng: **nhà đầu tư cá nhân** muốn sàng lọc và theo dõi cổ phiếu trên toàn thị trường. Giao diện gồm 9 trang trên
thanh điều hướng ở đầu trang: **Tổng quan · Bảng giá · Cổ phiếu · Bộ lọc · Rủi ro · Kiểm chứng · Dữ liệu · Phương pháp ·
Tài khoản & cài đặt**. Mọi trang dùng chung bộ lọc **sàn, ngành ICB, VN30, danh mục theo dõi**; chọn một mã ở bất kỳ
bảng nào sẽ mở trang Cổ phiếu của mã đó.

| Chức năng | Giá trị cho người dùng | Bằng chứng |
|---|---|---|
| **Bảng giá** | Bảng điện toàn thị trường: 3 bước giá, khớp lệnh, cao/thấp, khối ngoại, OBI, nhịp thanh khoản – tự nhảy 3 giây | Màu theo quy ước bảng giá VN; trần/sàn từ SSI masterdata |
| **Cảnh báo rủi ro tuần tới** | Biết trước mã nào nhiều khả năng biến động mạnh tuần sau | VN30 ngoài mẫu: IC ≈ +0,43, IC dương ở 25/25 tuần; kiểm định lại trên các mã ngoài VN30 (H4b) |
| **Bộ lọc 5 nhân tố** | Xếp hạng toàn thị trường và **trong ngành**: động lượng, thanh khoản, khối ngoại, cung cầu, rủi ro | Công bố trung thực: **không** dự báo được lợi suất tuần sau (V1, H4a) |
| **Tổng quan** | VNINDEX, HNX-Index, nhận định trạng thái có cơ sở thống kê, độ rộng toàn thị trường trong phiên | Ngưỡng theo phân vị lịch sử |
| **Cổ phiếu** | Giá/khối lượng theo phút, sổ lệnh, OBI, khối ngoại, điểm nhân tố, hạng ngành | Tính lại trên dữ liệu mới nhất |
| **Kiểm chứng / Dữ liệu** | Toàn bộ kiểm định đạt/không đạt; độ phủ và bất thường của dữ liệu | Kế hoạch kiểm định đăng ký trước trong `docs/` |

Phần trong phiên tự làm mới 3–10 giây; phần mô hình ngày cập nhật sau mỗi phiên (định nghĩa trên giá đóng cửa).
**Chế độ Khách** xem được đầy đủ mọi chức năng; **đăng nhập** chỉ để lưu cài đặt cá nhân.

---

## 2. Chạy web – dành cho người không biết lập trình (Windows)

### Bước 1. Cài Python (chỉ làm một lần)
1. Vào https://www.python.org/downloads/ → bấm **Download Python 3.x**.
2. Mở file vừa tải. **QUAN TRỌNG: tick vào ô "Add python.exe to PATH"** → **Install Now** → **Close**.

### Bước 2. Tải mã nguồn
- Trên GitHub: nút xanh **Code** → **Download ZIP** → nhấp phải file ZIP → **Extract All**.
- (Hoặc giải nén file `.zip` đã nộp.)

### Bước 3. Bấm đúp file `CHAY_WEB.bat`
- Lần đầu: tự cài thư viện (3–5 phút, cần Internet) và tự giải nén dữ liệu mẫu. Các lần sau: vài giây.
- Trình duyệt tự mở **http://localhost:8501**. Nếu không tự mở, gõ địa chỉ đó vào trình duyệt.
- **Không đóng cửa sổ đen** trong lúc dùng web. Muốn tắt web: đóng cửa sổ đó.
- Windows có thể cảnh báo vì file không có chữ ký số (bình thường với file .bat tự viết; mở bằng Notepad để xem nội dung):
  - "Windows protected your PC" → **More info** → **Run anyway**.
  - "Open File - Security Warning" → **Run**. Để không hỏi lại: nhấp phải `CHAY_WEB.bat` → **Properties** → tick **Unblock** → **OK**.

### Bước 4 (tùy chọn). Bật dữ liệu trực tiếp
Không có key, web vẫn chạy đầy đủ bằng **dữ liệu thật đã lưu sẵn** (thanh trạng thái ghi rõ "dữ liệu đến phiên …").
Để web **tự cập nhật các phiên mới và nhận dữ liệu thời gian thực toàn sàn trong giờ giao dịch**:
- Mở trang **Tài khoản & cài đặt** → mục **Kết nối SSI** → dán **API Key** và **API Secret** → **Kết nối**.
- Key tạo tại https://developers.ssi.com.vn (tab *Nhóm quyền*: chỉ cần **All api data** và **All stream data**).
- Key chỉ giữ trong bộ nhớ khi web đang mở, **không lưu xuống ổ đĩa**.

Khi đã kết nối, web **tự làm** mọi việc ở chạy ngầm, người dùng **không phải chờ**: mở web là xem được ngay; web tự tải
các phiên còn thiếu (thanh trạng thái báo tiến độ) và từ 08:55–15:00 thứ Hai–thứ Sáu tự kết nối WebSocket toàn sàn,
tự lưu dữ liệu, tự kết nối lại khi rớt mạng.

**macOS:** bấm đúp `chay_web_mac.command` (lần đầu: chuột phải → Open).

---

## 3. Dành cho người phát triển (dòng lệnh)

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # rồi điền SSI_API_KEY, SSI_API_SECRET
streamlit run app.py
```

| Lệnh | Việc |
|---|---|
| `python thu_thap_lich_su.py` | Tải lịch sử toàn bộ HOSE + HNX + UPCoM (từ 05/2025) – **một lần, khoảng 70–80 phút, chạy tiếp được nếu bị dừng** |
| `python cap_nhat_hang_ngay.py` | Cập nhật các phiên còn thiếu (web cũng tự làm) |
| `python ghi_du_lieu_trong_phien.py` | Ghi WebSocket toàn sàn trong phiên mà không cần mở web |
| `python chay_backtest.py` | Backtest V1 (VN30), xuất CSV vào `ket_qua/` |
| `python chay_kiem_dinh.py` | Kiểm định H2, H3 (VN30) và H4 (mã ngoài VN30) theo kế hoạch đăng ký trước |
| `python sua_gia_dieu_chinh.py` | Kiểm tra và sửa lịch sử giá lệch gốc điều chỉnh sau cổ tức/chia tách (web tự làm sau mỗi lần cập nhật) |
| `python xuat_so_lenh_cuoi_phien.py` | Xuất sổ lệnh cuối phiên gần nhất ra `data_sample/` (máy chủ GitHub tự chạy mỗi ngày) |
| `python bo_sung_nen_phut.py` | Lấy lại nến 1 phút của phiên mới nhất từ SSI cho các mã chưa có dữ liệu trong phiên (web tự làm sau 15:05) |
| `python gop_du_lieu_trong_phien.py` | Gộp dữ liệu trong phiên tải từ GitHub Actions |
| `python cap_nhat_du_lieu_mau.py` | Đóng gói dữ liệu hiện tại thành `data_sample/screener.db.gz` |
| `python -m pytest -v` | Chạy 59 kiểm thử tự động |

### Web hoạt động thế nào khi mở vào các thời điểm khác nhau (không cần máy nào bật sẵn)
| Mở web lúc | Thấy gì |
|---|---|
| Trong giờ giao dịch (09:00–15:00) | Mọi thứ trực tiếp: bảng giá có sổ lệnh 3 bước giá, khớp lệnh, biểu đồ trong phiên, bảng chỉ số (web tự kết nối WebSocket SSI) |
| Ngoài giờ giao dịch | Phiên gần nhất đến lúc đóng cửa: giá, khối lượng, cao/thấp, khối ngoại, nến 1 phút mọi mã, bảng chỉ số (web tự lấy từ SSI qua REST trong vài phút sau khi mở) |

**Giới hạn của nguồn dữ liệu:** SSI không cung cấp sổ lệnh 3 bước giá của phiên đã qua qua REST (đã thử kết nối WebSocket
lúc 17:27 ngày 17/11/2026: không nhận thông điệp nào). Sổ lệnh của một phiên chỉ có nếu phiên đó có một bộ ghi đang chạy.
Ô thiếu sổ lệnh được để trống và đánh dấu `*`, không tự điền.

Phần cộng thêm (không bắt buộc): workflow `.github/workflows/ghi_trong_phien.yml` thử ghi sổ lệnh trên máy chủ GitHub mỗi
ngày giao dịch rồi commit `data_sample/so_lenh_cuoi_phien.db.gz`; lịch của GitHub không được đảm bảo. Có thể thay bằng lịch
Windows trên một máy bật vào giờ đó (`CAI_LICH_TU_DONG.bat`). Khi mở web, sổ lệnh trong tệp được nạp nếu đúng phiên đang xem.

### Diễn biến trong phiên khi web không mở
Khi mở web (có key SSI), web tự cập nhật dữ liệu ngày rồi **tự lấy lại nến 1 phút** của phiên mới nhất cho mọi mã chưa có
(REST `/data/ohlc`, khoảng 5 phút, chạy nền, thanh trạng thái hiện tiến độ). Nhờ vậy biểu đồ giá theo phút của mọi mã luôn có,
kể cả phiên web không mở. Sổ lệnh 3 bước giá thì **chỉ** có khi web mở trong giờ giao dịch (SSI không cung cấp sổ lệnh của phiên
đã qua qua REST); mã thiếu sổ lệnh được đánh dấu `*` trên Bảng giá, không tự điền.

---

## 4. Kiến trúc

```
SSI FastConnect API v3 ──REST──► src/ssi_api/client.py   (token, giới hạn tần suất, thử lại, log)
        │                                   │
        └──WebSocket toàn sàn──► src/data/intraday.py   src/data/collector.py + cleaning.py
           (subscribe_board)     (nến phút mọi mã;       (2 sàn, ngành ICB, tải tiếp được,
                                  VN30 từng giây cho H1)   làm sạch, chống trùng, giờ VN)
                                   ▼                         ▼
                         data/intraday.db           data/screener.db (SQLite)
                                   ▼                         ▼
                 src/finance/realtime.py        src/finance/factors.py + scoring.py
                 (bảng giá, OBI, nhịp TK,       (5 nhân tố, z-score toàn thị trường, hạng ngành)
                  độ rộng trong phiên, H1)                   │
                                   │        src/analytics/ (backtest, kiểm định H2/H3/H4,
                                   │         nhận định thị trường, chất lượng dữ liệu)
                                   ▼                         ▼
                         app.py (Streamlit) + src/app/services.py (luồng nền: cập nhật & WebSocket)
                                   ▼
                    Người dùng (Khách / Thành viên – src/app/auth.py)
```

---

## 5. Dữ liệu

| Bảng | Nguồn (SSI) | Nội dung chính |
|---|---|---|
| `stock_daily` | `securitiesSummary?symbol=` | OHLC (giá **đã điều chỉnh**), GT/KL khớp, KL & số lệnh đặt mua/bán, khối ngoại, room |
| `index_daily` | `securitiesSummary?index=VN30` | Chỉ số VN30 (benchmark) |
| `market_daily` | `indexSummary?board=HOSE/HNX` | VNINDEX, HNX-Index, số mã tăng/giảm/trần/sàn, khối ngoại ròng |
| `universe` | `securitiesByBoard` | Toàn bộ cổ phiếu HOSE + HNX + UPCoM (sàn, tên, ngành ICB); rổ VN30 |
| `master_daily` | `masterdata` | Giá tham chiếu, trần, sàn chính thức |
| `trade_minute`, `quote_minute`, `quote_latest`, `room_latest` | WebSocket | Nến 1 phút, sổ lệnh cuối phút, trạng thái mới nhất – mọi mã |
| `quotes`, `trades`, `rooms` | WebSocket | Sổ lệnh từng giây, từng lệnh khớp, room – riêng VN30 (kiểm định H1) |

Mọi thời điểm theo **giờ Việt Nam (UTC+7)**.

---

## 6. Phương pháp (tóm tắt)

- **5 nhân tố** (chỉ dùng dữ liệu đến phiên t): động lượng 20 phiên điều chỉnh rủi ro; log ADTV20; khối ngoại mua ròng
  TB 10 phiên ÷ ADTV20; mất cân bằng đặt mua–bán TB 5 phiên; độ biến động năm hóa (đổi dấu).
- **Chuẩn hóa** z theo mặt cắt trên toàn bộ mã đủ điều kiện (ADTV20 ≥ 10 tỷ tại chính phiên đó), cắt ±3; hạng trong ngành ICB.
- **Backtest**: tín hiệu đóng cửa t → mua đóng cửa t+1 → bán sau 5 phiên; kỳ không chồng lấn; phí + thuế; chia trong/ngoài mẫu.
- **Rủi ro**: EWMA λ = 0,94. Dự báo được vì (1) rủi ro tương đối giữa các mã bền vững và (2) biến động tập trung theo cụm.
- **Kiểm định đăng ký trước**: V1–H3 trên VN30 (`docs/ke_hoach_kiem_dinh.md`); H4 áp nguyên mô hình lên các mã ngoài VN30
  (`docs/ke_hoach_kiem_dinh_H4.md`) – phép thử ngoài mẫu theo mặt cắt.

---

## 7. Giới hạn đã biết

- Điểm tổng hợp **không dự báo** được lợi suất (đã kiểm chứng) → chỉ dùng để sàng lọc/mô tả.
- Dữ liệu ~18 tháng; chưa trải qua khủng hoảng; **thiên lệch sống sót** (chỉ mã đang niêm yết); không gồm UPCoM.
- Sharpe giả định lãi suất phi rủi ro = 0; nhịp thanh khoản giả định phân bổ đều trong phiên; bình quân trong phiên là
  bình quân giản đơn, không phải chỉ số chính thức.
- Lịch sử sổ lệnh chỉ có từ 17/11/2026 (SSI không cung cấp lịch sử sổ lệnh).
- Đăng nhập ở mức nguyên mẫu (file cục bộ, chưa có khôi phục mật khẩu / giới hạn số lần thử).

## 8. Bảo mật

- Key SSI chỉ ở `.env` (đã chặn trong `.gitignore`), GitHub Secrets, hoặc nhập trên web (chỉ trong bộ nhớ).
  Không dùng Private Key, **không có chức năng đặt lệnh**; key chỉ cấp quyền dữ liệu.
- Mật khẩu người dùng băm PBKDF2-SHA256 (200.000 vòng) + salt ngẫu nhiên.
