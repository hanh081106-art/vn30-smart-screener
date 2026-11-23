# Smart Screener HOSE

**Bộ lọc cổ phiếu thông minh cho sàn HOSE: bảng giá trực tiếp, chấm điểm theo nhóm, dự báo rủi ro và kiểm chứng**
Đồ án cuối kỳ – Gói phần mềm ứng dụng cho tài chính 1 · Nguồn dữ liệu: **SSI FastConnect API v3** (REST + WebSocket)

> Công cụ phân tích học thuật, **không phải khuyến nghị đầu tư**.

---

## 1. Sản phẩm làm gì?

Người dùng: **nhà đầu tư cá nhân** muốn sàng lọc và theo dõi cổ phiếu HOSE. Cổ phiếu chia hai nhóm, **chấm điểm và xếp
hạng riêng**: **VN30** (30 mã lớn nhất) và **HOSE ngoài VN30**. Thanh điều hướng có 7 trang (góc phải có ô **Tìm mã**, gõ mã hoặc tên công ty: ở Bảng giá mở giá và sổ lệnh của mã, ở Dự báo mở dự báo của mã, ở các trang khác mở chi tiết chấm điểm):

| Trang | Nội dung | Cập nhật |
|---|---|---|
| **Tổng quan** | VNINDEX, VN30, số mã tăng/giảm, giá trị khớp, khối ngoại, **bản đồ nhiệt theo ngành**, trạng thái thị trường, đà tăng/giảm 60 phiên | Đứng yên tại mốc kết thúc phiên gần nhất (11:30 hoặc 15:00), tự chuyển khi qua mốc mới |
| **Bảng giá** | Chi tiết một mã ở đầu trang; bảng điện: 3 bước giá, khớp lệnh, cao/thấp, khối ngoại, OBI, nhịp thanh khoản (sắp xếp được, tô vàng khi đột biến từ 2x) | 3 giây |
| **Chấm điểm & lọc** | Hồ sơ đầu tư (Thận trọng / Cân bằng / Chủ động / Tùy chỉnh: trọng số 4 tiêu chí + giới hạn rủi ro dự báo); xếp hạng riêng VN30 và HOSE ngoài VN30 theo ngành, cột rủi ro dự báo nửa phiên tới; điểm tổng = trung bình có trọng số 4 điểm tiêu chí (0–100); chi tiết mã có **diễn biến điểm 60 phiên** và **so sánh 2–3 mã**; tab **Danh mục của tôi** (cần đăng nhập; mã đang giữ hoặc theo dõi, soi bằng cùng bộ lọc) | 3 giây |
| **Dự báo & rủi ro** | Dự báo biên độ dao động nửa phiên tới (phiên chiều / sáng hôm sau) cho từng mã và VNINDEX, khoảng giá, mức rủi ro; **nửa phiên đang diễn ra: dự báo đã chốt so với thực tế đến giờ**; bấm mã xem dự báo riêng của mã, bấm ngành xem cả ngành (độ tin cậy của dự báo ở trang Phương pháp & kiểm chứng) | 3 giây, chốt 11:30 và 15:00 |
| **Phương pháp & kiểm chứng** | 3 tab: **Kết quả kiểm chứng** (công cụ nào trên web đáng tin, công cụ nào chưa, kiểm tra trên dữ liệu thật), **Cách tính và nguồn tham khảo**, **Nguồn và tình trạng dữ liệu** (nguồn từng loại dữ liệu, phiên thiếu, dữ liệu bất thường) | Tự cập nhật khi chốt nửa phiên (11:30, 15:00) và khi có số liệu cuối ngày |
| **Hướng dẫn & giải thích** | Cách dùng web và cách đọc các con số: Khách và tài khoản, lấy lại mật khẩu bằng mã khôi phục, điểm 0–100, hồ sơ đầu tư, vì sao mã chưa xếp hạng / ngoài phạm vi dự báo, dự báo dao động, ý nghĩa kết quả kiểm chứng, giờ cập nhật, thao tác | — |
| **Tài khoản** | Khách xem đầy đủ; đăng nhập để tự lưu hồ sơ đầu tư và Danh mục của tôi; quên mật khẩu (mã khôi phục), đổi mật khẩu, xóa tài khoản | — |

**Độ trễ:** giá khớp, sổ lệnh, khối ngoại khoảng 3–5 giây; chỉ số VNINDEX, VN30 tới khoảng 1 phút; phần lịch sử cập nhật vài
phút sau 15:00.

---

## 2. Chạy web – dành cho người không biết lập trình (Windows)

### Bước 1. Cài Python (chỉ làm một lần)
1. Vào https://www.python.org/downloads/ → bấm **Download Python 3.x**.
2. Mở file vừa tải. **QUAN TRỌNG: tick vào ô "Add python.exe to PATH"** → **Install Now** → **Close**.

### Bước 2. Tải mã nguồn
- Trên GitHub: nút xanh **Code** → **Download ZIP** → nhấp phải file ZIP → **Extract All**.

### Bước 3. Bấm đúp file `CHAY_WEB.bat`
- Lần đầu: tự cài thư viện (3–5 phút, cần Internet) và tự giải nén dữ liệu mẫu. Các lần sau: vài giây.
- Trình duyệt tự mở **http://localhost:8501**. Nếu không tự mở, gõ địa chỉ đó vào trình duyệt.
- **Không đóng cửa sổ đen** trong lúc dùng web. Muốn tắt web: đóng cửa sổ đó.
- Nếu Windows cảnh báo: "Windows protected your PC" → **More info** → **Run anyway**.

### Bước 4 (tùy chọn). Bật dữ liệu trực tiếp
Không có key, web vẫn chạy đầy đủ bằng **dữ liệu thật đã lưu sẵn** (thanh trạng thái ghi rõ "dữ liệu đến phiên …").
Để web **tự cập nhật đến phiên mới nhất và chạy trực tiếp trong giờ giao dịch**:
- Mở trang **Tài khoản** → mục **Kết nối dữ liệu SSI** → dán **API Key** và **API Secret** → **Kết nối**.
- Key tạo tại https://developers.ssi.com.vn (chỉ cần quyền **dữ liệu**). Key chỉ giữ trong bộ nhớ, **không lưu xuống ổ đĩa**.

**Không cần máy nào bật sẵn:** mỗi lần mở web, web tự tải bù mọi phiên còn thiếu từ SSI (thanh trạng thái báo tiến độ,
khoảng 3–4 phút sau nhiều ngày không mở), rồi trong giờ giao dịch tự kết nối WebSocket toàn sàn HOSE.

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
| `python thu_thap_lich_su.py` | Tải lịch sử toàn bộ cổ phiếu HOSE (từ 05/2025) – một lần, chạy tiếp được nếu bị dừng |
| `python tai_nen_phut_lich_su.py` | Tải nến 1 phút khoảng 1 năm, tóm tắt thành từng nửa phiên cho trang Dự báo – một lần, khoảng 1–1,5 giờ, chạy tiếp được |
| `python kiem_tra_phien_thieu.py` | Hỏi lại SSI mọi phiên một mã không có dữ liệu: tải bù nếu SSI có, nếu không ghi nhận không giao dịch / SSI thiếu số liệu – một lần, sau đó web tự kiểm tra phiên mới |
| `python chay_kiem_dinh.py` | Chạy các kiểm định trên hai nhóm, xuất CSV vào `ket_qua/` |
| `python bo_sung_nen_phut.py` | Lấy lại nến 1 phút của một phiên từ SSI (web tự làm sau phiên) |
| `python ghi_du_lieu_trong_phien.py` | Ghi WebSocket toàn sàn trong phiên mà không cần mở web |
| `python xuat_so_lenh_cuoi_phien.py` | Xuất sổ lệnh cuối phiên ra `data_sample/` (máy chủ GitHub dùng) |
| `python cap_nhat_du_lieu_mau.py` | Đóng gói dữ liệu hiện tại thành `data_sample/` để đưa lên GitHub |
| `python -m pytest -v` | Chạy kiểm thử tự động |

**Giới hạn của nguồn dữ liệu:** SSI không cung cấp sổ lệnh 3 bước giá của phiên đã qua qua REST. Sổ lệnh của một phiên chỉ
có nếu phiên đó có bộ ghi đang chạy (web mở trong giờ giao dịch, hoặc workflow GitHub `ghi_trong_phien.yml` chạy được – lịch
của GitHub không được đảm bảo). Ô thiếu sổ lệnh để trống và đánh dấu `*`, không tự điền.

---

## 4. Kiến trúc

```
SSI FastConnect API v3 ──REST──► src/ssi_api/client.py   (token, giới hạn tần suất, thử lại, log)
        │                                   │
        └──WebSocket HOSE──► src/data/intraday.py      src/data/collector.py + cleaning.py
                              (nến phút mọi mã;          (cổ phiếu HOSE, ngành ICB, tải tiếp được,
                               VN30 từng giây cho H1)      làm sạch, chống trùng, UTC+7)
                                   ▼                         ▼
                         data/intraday.db           data/screener.db (SQLite)
                                   ▼                         ▼
     src/finance/realtime.py, moc_phien.py        src/finance/factors.py + scoring.py
     (bảng giá, mốc Tổng quan, độ rộng)           (tiêu chí, điểm z RIÊNG từng nhóm)
                                   │        src/analytics/ (backtest, kiểm định, trạng thái thị trường)
                                   ▼                         ▼
                         app.py (Streamlit) + src/app/services.py (luồng nền: cập nhật, chỉ số, WebSocket)
```

---

## 5. Dữ liệu

| Bảng | Nguồn (SSI) | Nội dung chính |
|---|---|---|
| `stock_daily` | `securitiesSummary?symbol=` | OHLC (giá **đã điều chỉnh**), GT/KL khớp, KL đặt mua/bán, khối ngoại, room |
| `index_daily` | `securitiesSummary?index=VN30` | Chỉ số VN30 |
| `market_daily` | `indexSummary?board=HOSE` | VNINDEX, số mã tăng/giảm, khối ngoại ròng |
| `universe` | `securitiesByBoard` | Cổ phiếu HOSE (tên, ngành ICB); rổ VN30 |
| `master_daily` | `masterdata` | Giá tham chiếu, trần, sàn chính thức |
| `index_day`, `index_minute` | `ohlc` | Nến ngày và nến 1 phút của VNINDEX, VN30 |
| `trade_minute`, `quote_minute`, `quote_latest`, `room_latest` | WebSocket / `ohlc` | Nến 1 phút, sổ lệnh, trạng thái mới nhất – mọi mã |
| `quotes`, `trades`, `rooms` | WebSocket | Sổ lệnh từng giây – riêng VN30 (kiểm định H1) |

Mọi thời điểm theo **giờ Việt Nam (UTC+7)**.

---

## 6. Giới hạn đã biết

- Dữ liệu từ 05/2025; chưa trải qua khủng hoảng; **thiên lệch sống sót** (chỉ mã đang niêm yết).
- Sổ lệnh 3 bước giá của phiên đã qua không lấy lại được (giới hạn của SSI).
- Không có chỉ số chính thức cho riêng nhóm HOSE ngoài VN30.
- Đăng nhập ở mức nguyên mẫu (file cục bộ, chưa có khôi phục mật khẩu).

## 7. Bảo mật

- Key SSI chỉ ở `.env` (đã chặn trong `.gitignore`), GitHub Secrets, hoặc nhập trên web (chỉ trong bộ nhớ).
  Không dùng Private Key, **không có chức năng đặt lệnh**; key chỉ cấp quyền dữ liệu.
- Mật khẩu người dùng băm PBKDF2-SHA256 + salt ngẫu nhiên.
