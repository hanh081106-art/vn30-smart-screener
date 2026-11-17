# 📊 VN30 Smart Screener

**Bộ lọc đa nhân tố, cảnh báo rủi ro và theo dõi áp lực mua/bán theo thời gian thực cho 30 cổ phiếu VN30**
Đồ án cuối kỳ – Gói phần mềm ứng dụng cho tài chính 1 · Nguồn dữ liệu: **SSI FastConnect API v3** (REST + WebSocket)

> Công cụ phân tích học thuật, **không phải khuyến nghị đầu tư**.

---

## 1. Sản phẩm làm gì?

Giao diện gồm 9 trang trên thanh điều hướng ở đầu trang: **Tổng quan · Bảng giá · Cổ phiếu · Bộ lọc · Rủi ro · Kiểm chứng · Dữ liệu · Phương pháp · Tài khoản & cài đặt**.
Phần trong phiên (bảng giá, biểu đồ theo phút, sổ lệnh) tự làm mới 3–10 giây; phần mô hình ngày cập nhật sau mỗi phiên.

| Chức năng | Giá trị cho người dùng | Bằng chứng |
|---|---|---|
| **Bảng giá VN30** | Bảng điện 3 bước giá, khớp lệnh, cao/thấp, khối ngoại, OBI, nhịp thanh khoản – tự nhảy 3 giây | Màu theo quy ước bảng giá VN; trần/sàn từ SSI masterdata |
| ⚠️ **Cảnh báo rủi ro tuần tới** | Biết trước mã nào nhiều khả năng biến động mạnh tuần sau | Kiểm định ngoài mẫu: IC ≈ +0,43, IC dương ở 25/25 tuần (tự tính lại trên web) |
| 🏆 **Bộ lọc 5 nhân tố** | Xếp hạng & giải thích trạng thái từng mã: động lượng, thanh khoản, khối ngoại, cung cầu, rủi ro | Công bố trung thực: **không** dự báo được lợi suất tuần sau (IC ≈ 0) |
| ⚡ **Trong phiên (thời gian thực)** | Sổ lệnh 3 mức, mất cân bằng mua/bán, nhịp thanh khoản, cảnh báo đột biến – tự làm mới mỗi 5 giây | Kiểm định H1 đăng ký trước, tự cập nhật khi có thêm dữ liệu |
| 🔬 **Kiểm chứng** | Xem toàn bộ backtest, IC, đạt/không đạt | Tính lại từ dữ liệu mới nhất mỗi lần mở |
| 📋 **Chất lượng dữ liệu** | Biết dữ liệu thiếu/bất thường ở đâu | Không tự điền, không xóa dữ liệu bất thường |

**Chế độ Khách** xem được **đầy đủ mọi chức năng**. **Đăng nhập** chỉ để lưu cài đặt cá nhân (danh mục theo dõi, bộ trọng số, ngưỡng thanh khoản).

---

## 2. Chạy web – dành cho người không biết lập trình (Windows)

### Bước 1. Cài Python (chỉ làm một lần)
1. Vào https://www.python.org/downloads/ → bấm nút **Download Python 3.x**.
2. Mở file vừa tải. **QUAN TRỌNG: tick vào ô "Add python.exe to PATH"** ở màn hình đầu tiên → bấm **Install Now** → đợi xong → **Close**.

### Bước 2. Tải mã nguồn
- Trên trang GitHub của dự án: bấm nút xanh **Code** → **Download ZIP** → nhấp phải file ZIP → **Extract All**.
- (Hoặc giải nén file `MSSV_HoTen_NEOAPI_FinTech.zip` đã nộp.)

### Bước 3. Bấm đúp file `CHAY_WEB.bat`
- Lần đầu: tự cài thư viện (3–5 phút, cần Internet). Các lần sau: vài giây.
- Trình duyệt tự mở trang **http://localhost:8501**. Nếu không tự mở, hãy gõ địa chỉ đó vào trình duyệt.
- **Không đóng cửa sổ đen** trong lúc dùng web. Muốn tắt web: đóng cửa sổ đó.
- Windows có thể hiện cảnh báo vì file không có chữ ký số (bình thường với file .bat tự viết; nội dung file là các lệnh dạng chữ, mở bằng Notepad để xem):
  - "Windows protected your PC" → bấm **More info** → **Run anyway**.
  - "Open File - Security Warning" → bấm **Run**. Để không hỏi lại: nhấp phải `CHAY_WEB.bat` → **Properties** → tick **Unblock** → **OK**.

### Bước 4 (tùy chọn). Bật dữ liệu trực tiếp
Không có key, web vẫn chạy đầy đủ bằng **dữ liệu thật đã lưu sẵn** (thanh trạng thái ghi rõ "dữ liệu đến phiên …").
Để web **tự cập nhật các phiên mới và nhận dữ liệu thời gian thực trong giờ giao dịch**:
- Mở trang **Tài khoản & cài đặt** → mục **Kết nối SSI** → dán **API Key** và **API Secret** → bấm **Kết nối**.
- Key tạo tại https://developers.ssi.com.vn (tab *Nhóm quyền*: chỉ cần **All api data** và **All stream data**).
- Key chỉ giữ trong bộ nhớ khi web đang mở, **không lưu xuống ổ đĩa**.

Khi đã kết nối, web **tự làm** mọi việc, không cần chạy lệnh nào:
- Mở web → tự tải bổ sung các phiên còn thiếu; sau 15:05 mỗi ngày tự lấy phiên vừa đóng cửa.
- 08:55–15:00 (thứ Hai–thứ Sáu) → tự kết nối WebSocket, tự **lưu** sổ lệnh/lệnh khớp/room ngoại, tự kết nối lại khi rớt mạng.

**macOS:** bấm đúp `chay_web_mac.command` (lần đầu: chuột phải → Open).

---

## 3. Dành cho người dùng dòng lệnh (tùy chọn)

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # rồi điền SSI_API_KEY, SSI_API_SECRET
streamlit run app.py
```

| Lệnh | Việc |
|---|---|
| `python thu_thap_lich_su.py` | Tải toàn bộ lịch sử (từ 05/2025) vào `data/screener.db` |
| `python cap_nhat_hang_ngay.py` | Cập nhật các phiên còn thiếu (web cũng tự làm) |
| `python ghi_du_lieu_trong_phien.py` | Ghi WebSocket trong phiên mà không cần mở web |
| `python chay_backtest.py` | Backtest phiên bản 1, xuất CSV vào `ket_qua/` |
| `python chay_kiem_dinh.py` | Kiểm định H2, H3 theo kế hoạch đăng ký trước |
| `python -m pytest -v` | Chạy 43 kiểm thử tự động |
| `python cap_nhat_du_lieu_mau.py` | Sao chép dữ liệu hiện tại sang `data_sample/` |

---

## 3b. Ghi dữ liệu trong phiên tự động (không cần mở máy)

Workflow `.github/workflows/ghi_trong_phien.yml` chạy bộ ghi WebSocket trên máy chủ GitHub, key lấy từ
**GitHub Secrets**. Vì lịch `schedule` của GitHub có thể trễ hoặc bị bỏ qua, workflow được gọi đúng giờ
(08:50 và 12:50, thứ Hai–thứ Sáu) bởi dịch vụ hẹn giờ cron-job.org qua GitHub API – xem
`docs/huong_dan_hen_gio_cron_job.md`. Dữ liệu tải về ở mục *Artifacts* và gộp bằng `python gop_du_lieu_trong_phien.py`.

## 4. Kiến trúc

```
SSI FastConnect API v3 ──REST──► src/ssi_api/client.py   (token, giới hạn tần suất, thử lại, log)
        │                                   │
        └──WebSocket──► src/data/intraday.py │ src/data/collector.py + cleaning.py
                         (hàng đợi + luồng ghi)│ (làm sạch, chống trùng, giờ VN)
                                   ▼          ▼
                     data/intraday.db    data/screener.db (SQLite)
                                   │          │
                                   ▼          ▼
                 src/finance/realtime.py   src/finance/factors.py + scoring.py
                 (OBI, nhịp thanh khoản,    (5 nhân tố, z-score, điểm tổng)
                  kiểm định H1)                    │
                                   │      src/analytics/ (backtest, kiểm định H2/H3,
                                   │       bằng chứng, chất lượng dữ liệu)
                                   ▼          ▼
                         app.py (Streamlit) + src/app/services.py (luồng nền: cập nhật & WebSocket)
                                   ▼
                               Người dùng (Khách / Thành viên – src/app/auth.py)
```

```
vn30-smart-screener/
├── app.py                    # giao diện web
├── CHAY_WEB.bat              # bấm đúp để chạy (Windows)
├── src/ssi_api/              # kết nối SSI
├── src/data/                 # thu thập, làm sạch, lưu trữ, ghi WebSocket
├── src/finance/              # nhân tố, điểm, phân tích trong phiên
├── src/analytics/            # backtest, kiểm định, bằng chứng, chất lượng dữ liệu
├── src/app/                  # đăng nhập, dịch vụ nền
├── tests/                    # 43 kiểm thử tự động
├── docs/ke_hoach_kiem_dinh.md  # kế hoạch kiểm định đăng ký trước (17/11/2026)
├── data_sample/screener.db   # dữ liệu THẬT đã thu thập (để chạy không cần key)
└── .env.example              # mẫu cấu hình (không chứa key thật)
```

---

## 5. Dữ liệu

| Bảng | Nguồn (SSI) | Nội dung chính |
|---|---|---|
| `stock_daily` | `GET /api/v3/data/securitiesSummary?symbol=` | OHLC (giá **đã điều chỉnh**), GT/KL khớp, KL & số lệnh đặt mua/bán, mua/bán khối ngoại, room |
| `index_daily` | `securitiesSummary?index=VN30` | Chỉ số VN30 (benchmark) |
| `market_daily` | `GET /api/v3/data/indexSummary?board=HOSE` | VNINDEX, số mã tăng/giảm/trần/sàn, khối ngoại ròng |
| `universe` | `GET /api/v3/data/securitiesByBoard?index=VN30` | 30 mã, tên, ngành ICB |
| `quotes`, `trades`, `rooms` | WebSocket `wss://stream.ssi.com.vn/ws/v3` | Sổ lệnh 3 mức (mỗi giây), lệnh khớp (bên chủ động), room ngoại |
| `collection_log`, `stream_events` | – | Nhật ký thu thập, kết nối/mất kết nối |

Mọi thời điểm theo **giờ Việt Nam (UTC+7)**. Ngày giao dịch lưu dạng `YYYY-MM-DD`.

---

## 6. Phương pháp (tóm tắt)

- **5 nhân tố** (chỉ dùng dữ liệu đến phiên t): động lượng 20 phiên điều chỉnh rủi ro; log ADTV20; khối ngoại mua ròng TB 10 phiên ÷ ADTV20; mất cân bằng đặt mua–bán TB 5 phiên; độ biến động năm hóa (đổi dấu).
- **Chuẩn hóa** z theo mặt cắt, cắt ±3; loại mã ADTV20 < 10 tỷ hoặc thiếu nhân tố bắt buộc; thiếu khối ngoại/cung cầu → chia lại trọng số và **ghi chú**.
- **Backtest**: tín hiệu đóng cửa t → mua đóng cửa t+1 → bán sau 5 phiên; kỳ không chồng lấn; phí 0,15%/chiều + thuế bán 0,1%; chia trong/ngoài mẫu theo thời gian.
- **Rủi ro**: EWMA λ = 0,94 (RiskMetrics). Dự báo được vì (1) rủi ro tương đối giữa các mã bền vững và (2) biến động tập trung theo cụm thời gian (phân tích bổ sung trên trang Rủi ro).
- **Trong phiên**: OBI 3 mức = (ΣKL mua − ΣKL bán)/(Σ tổng); nhịp thanh khoản = GT khớp ÷ (ADTV20 × % thời gian giao dịch đã qua). Ngưỡng cảnh báo lấy từ **phân vị thống kê** của dữ liệu.

---

## 7. Giới hạn đã biết

- Điểm tổng hợp **không dự báo** được lợi suất (đã kiểm chứng) → chỉ dùng để sàng lọc/mô tả.
- Dữ liệu ~18 tháng; chưa trải qua khủng hoảng; **thiên lệch sống sót** (VN30 hiện tại áp cho quá khứ).
- Sharpe giả định lãi suất phi rủi ro = 0; nhịp thanh khoản giả định phân bổ đều trong phiên.
- Lịch sử sổ lệnh chỉ có từ 17/11/2026 (SSI không cung cấp lịch sử sổ lệnh).
- Đăng nhập ở mức nguyên mẫu (file cục bộ, chưa có khôi phục mật khẩu / giới hạn số lần thử).
- Phụ thuộc tính sẵn sàng của SSI API; khi lỗi, web hiển thị dữ liệu đã lưu kèm cảnh báo.

## 8. Bảo mật

- Key SSI chỉ ở `.env` (đã chặn trong `.gitignore`) hoặc nhập trên web (chỉ trong bộ nhớ). Không dùng Private Key, **không có chức năng đặt lệnh**.
- Key chỉ cấp quyền dữ liệu (nguyên tắc quyền tối thiểu).
- Mật khẩu người dùng băm PBKDF2-SHA256 (200.000 vòng) + salt ngẫu nhiên.
