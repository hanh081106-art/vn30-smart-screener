# Smart Screener HOSE

**Bộ lọc cổ phiếu thông minh cho sàn HOSE: bảng giá trực tiếp, chấm điểm theo nhóm, dự báo rủi ro và kiểm chứng trên dữ liệu thật**

Đồ án cuối kỳ môn *Gói phần mềm ứng dụng cho tài chính 1*, đề tài 2: Bộ lọc cổ phiếu thông minh.
Nguồn dữ liệu: **SSI FastConnect Data API v3** (REST và WebSocket).

| | |
|---|---|
| **Sản phẩm chạy trực tiếp** | https://smart-screener-hose.streamlit.app (nếu ứng dụng đang nghỉ, bấm "Yes, get this app back up!" và chờ 1–3 phút, xem mục 8.1) |
| **Ngôn ngữ / nền tảng** | Python 3.10+, Streamlit, pandas, NumPy, SciPy, Plotly, SQLite |
| **Kiểm thử** | 94 bài kiểm thử tự động (`pytest`) |

> Đây là công cụ phân tích phục vụ học tập, **không phải khuyến nghị đầu tư**.

---

## Mục lục

1. [Bài toán và phạm vi](#1-bài-toán-và-phạm-vi)
2. [Chức năng](#2-chức-năng)
3. [Phương pháp](#3-phương-pháp)
4. [Kiểm chứng](#4-kiểm-chứng)
5. [Kiến trúc](#5-kiến-trúc)
6. [Cấu trúc mã nguồn](#6-cấu-trúc-mã-nguồn)
7. [Dữ liệu](#7-dữ-liệu)
8. [Cài đặt và chạy](#8-cài-đặt-và-chạy)
9. [Kiểm thử tự động](#9-kiểm-thử-tự-động)
10. [Bảo mật](#10-bảo-mật)
11. [Giới hạn](#11-giới-hạn)
12. [Tài liệu tham khảo](#12-tài-liệu-tham-khảo)

---

## 1. Bài toán và phạm vi

**Người dùng mục tiêu:** nhà đầu tư cá nhân cần sàng lọc nhanh khoảng 400 cổ phiếu HOSE, theo dõi giá trong phiên và
biết mức dao động có thể gặp ở nửa phiên tới.

**Ý tưởng chính:**

- **Chấm điểm theo nhóm.** Cổ phiếu được chia thành hai nhóm và xếp hạng **riêng**: **VN30** (30 mã vốn hóa và thanh
  khoản lớn nhất) và **HOSE ngoài VN30**. Như vậy một mã vừa và nhỏ không bị so trực tiếp với các mã vốn hóa lớn.
- **Hồ sơ đầu tư.** Người dùng chọn Thận trọng / Cân bằng / Chủ động hoặc tự đặt trọng số. Mỗi hồ sơ là một bộ trọng
  số 4 tiêu chí kèm giới hạn mức rủi ro dự báo.
- **Dự báo biên độ dao động nửa phiên.** Web không dự báo giá lên hay xuống. Nó dự báo giá có thể đi xa bao nhiêu
  trong nửa phiên tới, rồi đối chiếu với thực tế ngay trong phiên.
- **Kiểm chứng công khai.** Mọi công cụ trên web đều được kiểm tra trên dữ liệu thật. Kết quả hiện ngay trên web, kể
  cả công cụ **không** đạt. Kế hoạch kiểm định được commit lên GitHub trước khi chạy phân tích (thư mục `docs/`).

**Phạm vi:** cổ phiếu phổ thông niêm yết trên HOSE (không gồm chứng quyền, ETF, HNX, UPCoM). Lịch sử dữ liệu ngày tính
từ 05/2025.

---

## 2. Chức năng

Web có 7 trang. Ô tìm kiếm ở góc phải nhận cả mã và tên công ty. Kết quả tìm kiếm mở đúng nội dung của trang đang
xem: giá và sổ lệnh ở Bảng giá, dự báo ở Dự báo & rủi ro, chi tiết chấm điểm ở các trang còn lại.

| Trang | Nội dung | Cập nhật |
|---|---|---|
| **Tổng quan** | VNINDEX, VN30, độ rộng thị trường, giá trị khớp, khối ngoại; **bản đồ nhiệt theo ngành** (bấm để phóng to ngành, các mã nhỏ gom thành nhóm bấm vào được); trạng thái thị trường theo 4 tín hiệu | Giữ nguyên ở mốc cuối phiên gần nhất (11:30 hoặc 15:00), tự chuyển khi qua mốc mới |
| **Bảng giá** | Bảng điện toàn sàn: 3 bước giá mua/bán, khớp lệnh, cao/thấp, khối ngoại, room, mất cân bằng sổ lệnh (OBI), nhịp thanh khoản; chi tiết từng mã | 3 giây trong phiên |
| **Chấm điểm & lọc** | Hồ sơ đầu tư; bảng xếp hạng riêng VN30 và HOSE ngoài VN30, lọc theo ngành; chi tiết mã với diễn biến điểm 60 phiên; so sánh 2–3 mã; **Danh mục của tôi** (cần đăng nhập) | 3 giây trong phiên (điểm tạm tính), chốt sau 15:00 |
| **Dự báo & rủi ro** | Biên độ dự báo nửa phiên tới cho từng mã và VNINDEX, khoảng giá, mức rủi ro; nửa phiên đang diễn ra: dự báo đã chốt so với thực tế; rủi ro 5 phiên tới; xem theo mã hoặc theo ngành | 3 giây, chốt dự báo lúc 11:30 và 15:00 |
| **Phương pháp & kiểm chứng** | 3 tab: kết quả kiểm chứng của từng công cụ; cách tính và nguồn tham khảo; nguồn và tình trạng dữ liệu (phiên thiếu, dữ liệu bất thường) | Tự tính lại khi có nửa phiên hoặc phiên mới |
| **Hướng dẫn & giải thích** | Cách dùng web và cách đọc các con số, chia 4 tab | — |
| **Tài khoản** | Khách xem đầy đủ mọi trang; tài khoản dùng để lưu hồ sơ đầu tư và danh mục; đăng ký, đăng nhập, quên mật khẩu (mã khôi phục), đổi mật khẩu, xóa tài khoản | — |

**Độ trễ thực tế:** giá khớp, sổ lệnh, khối ngoại khoảng 3–5 giây so với sàn. Chỉ số VNINDEX, VN30 trễ tới khoảng 1
phút. Số liệu cuối ngày cập nhật vài phút sau 15:00. Ngoài giờ giao dịch, web hiển thị trạng thái của phiên gần nhất.

---

## 3. Phương pháp

Chi tiết đầy đủ có trên web: trang **Phương pháp & kiểm chứng**, tab *Cách tính và nguồn tham khảo*.

### 3.1. Chấm điểm 4 tiêu chí (`src/finance/factors.py`, `src/finance/scoring.py`)

| Tiêu chí | Cách tính | Cơ sở |
|---|---|---|
| Động lượng | Lợi suất 60 phiên (khoảng 3 tháng) | Jegadeesh & Titman (1993) |
| Thanh khoản | Giá trị giao dịch bình quân 20 phiên | Khả năng mua bán; Amihud (2002) |
| Cung cầu | (KL đặt mua − KL đặt bán) / tổng, bình quân 5 phiên | Chordia, Roll & Subrahmanyam (2002) |
| Khối ngoại | Giá trị mua ròng bình quân 10 phiên / thanh khoản | Vo (2017), thị trường Việt Nam |

Quy trình tại mỗi phiên *t*, chỉ dùng dữ liệu đến phiên *t*:

1. **Điều kiện xếp hạng.** Nhóm HOSE ngoài VN30 cần thanh khoản bình quân 20 phiên từ 10 tỷ đồng (nhóm VN30 không
   lọc). Mã phải có đủ động lượng và thanh khoản. Mỗi cửa sổ cần ít nhất 75% số phiên. Nhóm cần ít nhất 10 mã đủ điều
   kiện.
2. **Điểm tiêu chí.** Xếp hạng phần trăm trong nhóm rồi đổi ra thang 0–100 (100 là tốt nhất nhóm). Dùng thứ hạng nên
   giá trị cực đoan không chi phối điểm, và hai nhóm có thang đo khác nhau không gây lệch.
3. **Điểm tổng.** Trung bình có trọng số của các điểm tiêu chí, vẫn trên thang 0–100. Người dùng tự kiểm được: bốn điểm
   50, 21, 18, 4 với trọng số đều cho điểm tổng 23. Nếu thiếu cung cầu hoặc khối ngoại thì trọng số được chia lại trên
   các tiêu chí còn lại, và web ghi chú điều này.
4. **Hồ sơ đầu tư** (`src/config.py`): Cân bằng chia đều 4 tiêu chí (DeMiguel, Garlappi & Uppal, 2009). Thận trọng
   nhân đôi trọng số thanh khoản và loại mã có rủi ro dự báo mức Cao. Chủ động nhân đôi trọng số động lượng. Mức nhân
   đôi là quy ước thiết kế, **không** tối ưu theo dữ liệu quá khứ.

### 3.2. Dự báo biên độ dao động nửa phiên (`src/finance/du_bao.py`)

- Nửa phiên sáng là 09:00–11:30, nửa phiên chiều là 13:00–14:45.
- **Giá gốc:** phiên chiều lấy giá cuối phiên sáng; phiên sáng lấy giá đóng cửa hôm trước (nên đã gồm khoảng nhảy giá
  qua đêm).
- **Biên độ thực tế** b = max(cao/gốc − 1, 1 − thấp/gốc).
- **Dự báo** b̂ = k·σ̂, trong đó σ̂² là EWMA (λ = 0,94, RiskMetrics) của b² các nửa phiên **cùng loại** trước đó. Sáng
  được so với sáng, chiều với chiều.
- k được chọn để 80% số nửa phiên trong 2/3 thời gian đầu nằm trong khoảng [gốc·(1 − b̂), gốc·(1 + b̂)]. Mô hình được
  đánh giá trên 1/3 thời gian sau mà nó chưa thấy.
- Khoảng giá bị chặn trong biên độ trần/sàn ±7%. Mức rủi ro dùng ngưỡng cố định. Với cổ phiếu: Thấp < ±1%, Trung
  bình ±1–2,5%, Cao > ±2,5%. Với VNINDEX: Thấp < ±0,5%, Trung bình ±0,5–1,2%, Cao > ±1,2%.
- **Phạm vi:** các mã có dữ liệu nến phút lịch sử, tức VNINDEX, VN30 và các mã từng có thanh khoản bình quân 20 phiên
  từ 10 tỷ đồng. Mã ngoài phạm vi được ghi rõ "ngoài phạm vi", không tự điền số.

### 3.3. Rủi ro 5 phiên tới và trạng thái thị trường

- **Rủi ro 5 phiên tới:** EWMA λ = 0,94 trên lợi suất ngày, quy ra %/năm.
- **Trạng thái thị trường** (`src/analytics/market_state.py`) gồm 4 tín hiệu: xu hướng VNINDEX so với đường trung bình
  20/50 phiên, độ rộng, khối ngoại, và tỷ lệ cổ phiếu trên đường trung bình 20 phiên. Mỗi tín hiệu nhận +1, −1 hoặc 0,
  nên tổng nằm trong khoảng −4 đến +4. Tổng ≥ +2 là Tích cực, ≤ −2 là Tiêu cực, còn lại là Trung tính. Mức cao/thấp
  của từng chỉ báo được so với **phân vị lịch sử của chính nó**, không dùng ngưỡng tự đặt. Đây là mô tả trạng thái,
  không phải dự báo.

### 3.4. Nguyên tắc chung

- **Không nhìn trước tương lai:** giá trị tại phiên *t* chỉ dùng dữ liệu đến *t*. Có bài kiểm thử riêng cho nguyên
  tắc này.
- **Không điền dữ liệu thiếu:** phiên thiếu để trống (NaN) và được ghi nhận nguyên nhân (`src/data/phien_thieu.py`).
  Lợi suất tính trên lịch giao dịch chung của sàn, nên phiên ngay sau một khoảng trống không bị gán biến động nhiều
  ngày.
- **Không tự tối ưu tham số theo kết quả quá khứ.** Các tham số được cố định trước khi đánh giá.
- Mọi thời điểm lưu và hiển thị theo giờ Việt Nam (UTC+7).

---

## 4. Kiểm chứng

Kết quả kiểm chứng **không chép tay vào web**. Trang *Phương pháp & kiểm chứng* tính lại từ dữ liệu mới nhất
(`src/analytics/evidence.py`). Lệnh `python chay_kiem_dinh.py` chạy lại toàn bộ và xuất CSV vào `ket_qua/`.

| Công cụ trên web | Cách kiểm chứng | Tiêu chí đạt |
|---|---|---|
| Điểm tổng hợp 4 tiêu chí (VN30; HOSE ngoài VN30) | Backtest: xếp hạng lại mỗi 5 phiên, vào lệnh tại giá đóng cửa *t*+1, kỳ không chồng lấn, có phí 0,15%/chiều và thuế bán 0,1%; IC Spearman giữa điểm và lợi suất 5 phiên sau; so sánh nhóm điểm cao, nhóm điểm thấp, bình quân nhóm | IC > 0 với t ≥ 2 |
| Rủi ro 5 phiên tới (EWMA) | IC Spearman giữa rủi ro dự báo và độ lệch chuẩn thực tế 5 phiên sau, trong mẫu và ngoài mẫu | IC > 0 với t ≥ 2 ở cả hai giai đoạn |
| Biên độ nửa phiên | Tỷ lệ trúng khoảng trên 1/3 thời gian sau; kiểm định Kupiec (1995) về tỷ lệ trật, Christoffersen (1998) về trật dồn liên tiếp | Tỷ lệ trúng cách 80% không quá 5 điểm %, đa số mã qua Kupiec |

Ngoài ngưỡng t ≥ 2, web báo cáo thêm ngưỡng hiệu chỉnh Bonferroni (t ≥ 2,69) và ngưỡng t > 3 của Harvey, Liu & Zhu
(2016), vì việc chạy nhiều phép kiểm định cùng lúc dễ cho kết quả "đạt" do may rủi.

**Kế hoạch đăng ký trước** (`docs/`): `ke_hoach_kiem_dinh.md` (H1–H3), `ke_hoach_kiem_dinh_H4.md` (H4, kiểm định ngoài
mẫu trên mã ngoài VN30) và `dieu_chinh_H1.md` (chốt sớm giai đoạn thu thập H1). Các tệp này là hồ sơ lịch sử, được giữ
nguyên như lúc commit để làm bằng chứng kế hoạch có trước kết quả. Vì vậy chúng còn nhắc tới phiên bản đầu (5 nhân tố,
có HNX). Sản phẩm sau đó thu gọn còn 4 tiêu chí và chỉ sàn HOSE.

---

## 5. Kiến trúc

```
                      SSI FastConnect Data API v3
          ┌──────────────── REST ─────────────────┬────── WebSocket (toàn sàn HOSE) ──────┐
          ▼                                       │                                       ▼
 src/ssi_api/client.py                            │                         src/data/intraday.py
 (token, giới hạn tần suất, thử lại, log)         │                         (hàng đợi + luồng ghi riêng,
          ▼                                       │                          kiểm tra thông điệp, chống trùng)
 src/data/collector.py, cleaning.py,              │                                       ▼
 chi_so.py, nen_phut_rest.py, phien_thieu.py      │                               data/intraday.db
          ▼                                       │                                       │
   data/screener.db  (SQLite, dữ liệu ngày)        │                                       │
          ▼                                       ▼                                       ▼
 src/finance/  factors · scoring · du_bao · danh_muc · realtime · moc_phien · tin_hieu
 src/analytics/ pipeline · backtest · kiem_dinh · evidence · market_state · data_quality
          ▼
 app.py (Streamlit, 7 trang)  ◄──  src/app/services.py  (luồng nền: cập nhật dữ liệu ngày, chỉ số, WebSocket)
                              ◄──  src/app/bo_nho.py    (bộ nhớ đệm tính toán, có lưu xuống đĩa)
                              ◄──  src/app/ui.py, auth.py (giao diện, tài khoản)
```

**Một số quyết định kỹ thuật:**

- **Luồng nền** (`services.py`) tự tải bù các phiên còn thiếu khi web mở. Trong giờ giao dịch, nó tự kết nối WebSocket
  và ngoài giờ thì tự ngắt. Khi lỗi kết nối, nó thử lại sau 10, 20, 40 giây rồi mỗi 60 giây để không bị SSI chặn.
  Giao diện không bị treo trong lúc tải.
- **Callback WebSocket chỉ đẩy dữ liệu vào hàng đợi.** Một luồng riêng ghi xuống SQLite mỗi giây, nên luồng nhận dữ
  liệu không bị nghẽn.
- **Bộ nhớ đệm theo dấu vân tay dữ liệu** (`bo_nho.py`). Khi dữ liệu đổi thì tự tính lại, khi không đổi thì dùng lại
  kết quả, kể cả sau khi khởi động lại.
- **Cập nhật trong phiên:** các khu số liệu là `st.fragment` tự chạy lại mỗi 3 giây, chỉ vẽ lại phần cần thiết thay vì
  cả trang.

---

## 6. Cấu trúc mã nguồn

```
├── app.py                         Giao diện Streamlit: 7 trang, điều hướng, tìm kiếm, biểu đồ
├── src/
│   ├── config.py                  Đường dẫn, hằng số, tham số phương pháp, hồ sơ đầu tư
│   ├── ssi_api/client.py          Kết nối REST SSI: token, giới hạn tần suất, thử lại, log
│   ├── data/
│   │   ├── collector.py           Thu thập: SSI → làm sạch → SQLite (tải tiếp được khi bị dừng)
│   │   ├── cleaning.py            Làm sạch dữ liệu thô, chuẩn hóa ngày giờ UTC+7
│   │   ├── storage.py             Lược đồ và thao tác SQLite cho dữ liệu ngày
│   │   ├── intraday.py            Bộ ghi WebSocket toàn sàn HOSE
│   │   ├── chi_so.py              Chỉ số VNINDEX, VN30 (nến ngày, nến phút)
│   │   ├── nen_phut_rest.py       Bổ sung nến 1 phút qua REST cho mã thiếu dữ liệu trong phiên
│   │   └── phien_thieu.py         Kiểm tra lại các phiên thiếu dữ liệu và ghi nhận nguyên nhân
│   ├── finance/
│   │   ├── factors.py             4 tiêu chí và chỉ số rủi ro
│   │   ├── scoring.py             Điểm 0–100 theo nhóm, điều kiện xếp hạng
│   │   ├── du_bao.py              Dự báo biên độ nửa phiên, kiểm định Kupiec / Christoffersen
│   │   ├── danh_muc.py            Danh mục của tôi
│   │   ├── realtime.py            Phân tích dữ liệu trong phiên (bảng giá, OBI, độ rộng)
│   │   ├── moc_phien.py           Mốc chốt số liệu trang Tổng quan
│   │   └── tin_hieu.py            Các phép so sánh dùng chung
│   ├── analytics/
│   │   ├── pipeline.py            Đọc CSDL → tiêu chí → điểm (dùng chung cho web và script)
│   │   ├── backtest.py            Backtest, IC, các thước đo hiệu quả
│   │   ├── kiem_dinh.py           Kiểm định rủi ro (H2) và trọng số thích ứng (H3)
│   │   ├── evidence.py            Bằng chứng hiển thị trên web, tính lại từ dữ liệu mới nhất
│   │   ├── market_state.py        Trạng thái thị trường (4 tín hiệu, so với phân vị lịch sử)
│   │   └── data_quality.py        Báo cáo chất lượng dữ liệu
│   └── app/
│       ├── services.py            Dịch vụ chạy nền khi web mở
│       ├── bo_nho.py              Bộ nhớ đệm tính toán
│       ├── auth.py                Tài khoản: băm mật khẩu, mã khôi phục, giới hạn nhập sai
│       └── ui.py                  CSS, bảng giá HTML, màu theo quy ước thị trường Việt Nam
├── tests/                         Kiểm thử tự động (pytest)
├── docs/                          Kế hoạch kiểm định đăng ký trước
├── ket_qua/                       Kết quả kiểm định xuất bởi chay_kiem_dinh.py
├── data_sample/                   Dữ liệu thật đóng gói sẵn (web tự giải nén lần chạy đầu)
├── .github/workflows/             Workflow phụ ghi sổ lệnh cuối phiên trên GitHub Actions
├── .streamlit/config.toml         Giao diện tối, cấu hình máy chủ
├── requirements.txt
├── .env.example                   Mẫu khai báo key SSI (tệp .env thật không đưa lên GitHub)
├── CHAY_WEB.bat / chay_web_mac.command   Bấm đúp để chạy trên Windows / macOS
└── Các script dòng lệnh           Xem mục 8.3
```

---

## 7. Dữ liệu

### 7.1. Nguồn

Toàn bộ dữ liệu lấy từ **SSI FastConnect Data**, dịch vụ dữ liệu chính thức của Công ty Chứng khoán SSI. Không có số
liệu nào được tự sinh hoặc ước đoán. Riêng giá trần/sàn khi chưa có masterdata thì được tính theo Quy chế giao dịch
HOSE (giá tham chiếu ±7%), và web gắn dấu "≈" cho các giá này.

| Bảng | Nguồn SSI | Nội dung |
|---|---|---|
| `stock_daily` | `securitiesSummary` | OHLC (giá đã điều chỉnh), GT/KL khớp, KL đặt mua/bán, khối ngoại, room |
| `market_daily` | `indexSummary?board=HOSE` | VNINDEX, số mã tăng/giảm, khối ngoại ròng toàn sàn |
| `index_daily`, `index_day`, `index_minute` | `securitiesSummary`, `ohlc` | Chỉ số VN30, VNINDEX (ngày, 1 phút) |
| `universe` | `securitiesByBoard` | Danh sách cổ phiếu HOSE, tên, ngành ICB, rổ VN30 |
| `master_daily` | `masterdata` | Giá tham chiếu, trần, sàn chính thức |
| `trade_minute`, `quote_minute`, `quote_latest`, `room_latest` | WebSocket, `ohlc` | Nến 1 phút, sổ lệnh, khối ngoại, room của mọi mã |
| `quotes`, `trades`, `rooms` | WebSocket | Sổ lệnh từng giây, từng lệnh khớp của rổ VN30 (phục vụ H1) |
| `phien_thieu` | `securitiesSummary`, `ohlc` | Kết quả kiểm tra lại phiên thiếu: đã tải bù / không giao dịch / không khớp / nguồn thiếu số liệu |

### 7.2. Chất lượng dữ liệu

- Thông điệp WebSocket bất thường (giá ≤ 0, giá mua ≥ giá bán…) không được lưu. Web đếm số thông điệp này và ghi log.
- Khóa duy nhất cho từng lệnh khớp và từng giây sổ lệnh giúp chống trùng khi kết nối lại.
- Sự kiện kết nối, mất kết nối, kết nối lại được ghi vào bảng `stream_events`.
- Tình trạng phiên thiếu và dữ liệu bất thường hiện công khai ở trang *Phương pháp & kiểm chứng*, tab *Nguồn và tình
  trạng dữ liệu*.

### 7.3. Nhật ký và chẩn đoán lỗi

Khi mất kết nối hoặc SSI trả lỗi, nguyên nhân được ghi ở các nơi sau:

| Nơi ghi | Nội dung |
|---|---|
| Thanh trạng thái trên web | Trạng thái kết nối (Trực tiếp, Mất kết nối – đang thử lại…) kèm nội dung lỗi rút gọn |
| `logs/web.log` | Nhật ký của các lớp kết nối, thu thập khi chạy web: thời điểm, mức (INFO/WARNING/ERROR), mô-đun, nội dung lỗi (mã HTTP 429/403, hết hạn token, lỗi WebSocket…) |
| `logs/thu_thap.log`, `logs/trong_phien.log`, `logs/nen_phut_lich_su.log` | Nhật ký của các script dòng lệnh tương ứng |
| Bảng `collection_log` (screener.db) | Mỗi lần tải dữ liệu: thời điểm, tác vụ, số dòng, trạng thái, ghi chú lỗi |
| Bảng `stream_events` (intraday.db) | Mỗi sự kiện WebSocket: kết nối, mất kết nối, kết nối lại, đăng ký luồng |

Thư mục `logs/` không được đưa lên GitHub.

---

## 8. Cài đặt và chạy

### 8.1. Dùng bản trực tuyến

Mở https://smart-screener-hose.streamlit.app, không cần cài đặt. Trong giờ giao dịch (09:00–11:30, 13:00–14:45, thứ
Hai–thứ Sáu), bảng giá và các trang chấm điểm, dự báo tự cập nhật 3 giây/lần. Ngoài giờ, web hiển thị số liệu của
phiên gần nhất.

> **Khi ứng dụng đang nghỉ:** bản trực tuyến chạy trên Streamlit Community Cloud miễn phí, nên tự chuyển sang chế độ
> nghỉ sau 12 giờ không có người truy cập. Nếu màn hình hiện "This app has gone to sleep due to inactivity", bấm
> **"Yes, get this app back up!"** và chờ khoảng 1–3 phút. Sau khi khởi động, thanh trạng thái có thể hiện dòng
> "Đang cập nhật dữ liệu ngày…" trong vài phút đầu do ứng dụng tự tải bù các phiên còn thiếu; tài khoản đã tạo trước
> đó bị xóa khi máy chủ khởi động lại (xem mục 11). Nếu không truy cập được bản trực tuyến, chạy sản phẩm trên máy theo
> mục 8.2.

### 8.2. Chạy trên máy Windows (không cần biết lập trình)

1. Cài Python 3.10 trở lên từ https://www.python.org/downloads/. Khi cài, **tick ô "Add python.exe to PATH"**.
2. Tải mã nguồn: trên GitHub bấm **Code → Download ZIP**, rồi giải nén.
3. Bấm đúp **`CHAY_WEB.bat`**. Lần đầu, chương trình tự tạo môi trường, cài thư viện và giải nén dữ liệu mẫu, mất
   khoảng 3–5 phút. Trình duyệt tự mở http://localhost:8501. Giữ cửa sổ đen mở trong lúc dùng web.

Trên macOS, bấm đúp `chay_web_mac.command` (lần đầu: chuột phải → Open).

**Không có key SSI**, web vẫn chạy đủ mọi trang bằng dữ liệu thật đóng gói sẵn, và thanh trạng thái ghi rõ "dữ liệu
đến phiên …". **Có key SSI** thì web tự tải bù đến phiên mới nhất và nhận dữ liệu trực tiếp trong giờ giao dịch. Cách
khai báo key:

- tạo key tại https://developers.ssi.com.vn (chỉ cần quyền **dữ liệu**);
- sao chép `.env.example` thành `.env` rồi điền `SSI_API_KEY` và `SSI_API_SECRET`;
- hoặc nhập trực tiếp ở trang **Tài khoản → Kết nối SSI**. Key nhập trên web chỉ giữ trong bộ nhớ, không ghi xuống ổ
  đĩa.

### 8.3. Dòng lệnh (người phát triển)

```bash
python -m venv .venv
.venv\Scripts\activate              # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env              # macOS/Linux: cp .env.example .env, rồi điền key
streamlit run app.py
```

| Lệnh | Việc |
|---|---|
| `python thu_thap_lich_su.py` | Tải lịch sử toàn bộ cổ phiếu HOSE từ 05/2025 (một lần; chạy tiếp được nếu bị dừng) |
| `python tai_nen_phut_lich_su.py` | Tải nến 1 phút khoảng 1 năm, tóm tắt thành từng nửa phiên cho mô hình biên độ (một lần) |
| `python kiem_tra_phien_thieu.py` | Kiểm tra lại mọi phiên thiếu dữ liệu với SSI (một lần; sau đó web tự kiểm tra phiên mới) |
| `python chay_kiem_dinh.py` | Chạy toàn bộ kiểm định, xuất CSV vào `ket_qua/` |
| `python bo_sung_nen_phut.py` | Lấy lại nến 1 phút của một phiên qua REST |
| `python ghi_du_lieu_trong_phien.py` | Ghi WebSocket toàn sàn trong phiên mà không cần mở web |
| `python xuat_so_lenh_cuoi_phien.py` | Xuất sổ lệnh cuối phiên ra `data_sample/` (workflow GitHub dùng) |
| `python cap_nhat_du_lieu_mau.py` | Đóng gói dữ liệu hiện tại vào `data_sample/` |
| `python -m pytest -v` | Chạy kiểm thử tự động |

### 8.4. Triển khai lên Streamlit Community Cloud

Bản trực tuyến chạy trên Streamlit Community Cloud, với tệp chính là `app.py`. Key SSI khai báo trong mục **Secrets**
của ứng dụng (định dạng TOML, cùng tên biến như `.env`), không nằm trong mã nguồn. Mỗi lần đẩy code lên nhánh `main`,
máy chủ tự cập nhật.

---

## 9. Kiểm thử tự động

```bash
python -m pytest -v        # 94 bài kiểm thử
```

| Tệp | Nội dung |
|---|---|
| `test_du_lieu.py` | Làm sạch và lưu dữ liệu (mẫu phản hồi thật của SSI), chuẩn hóa ngày, chống trùng, tải tiếp, phát hiện giá lệch gốc điều chỉnh |
| `test_tai_chinh.py` | Tiêu chí, điểm 0–100, điều kiện xếp hạng, không nhìn trước tương lai, backtest (vào lệnh phiên sau, kỳ không chồng lấn, phí theo tỷ lệ thay đổi) |
| `test_du_bao.py` | Biên độ nửa phiên, chọn k, kiểm định Kupiec và Christoffersen |
| `test_trong_phien.py` | Bộ ghi WebSocket: phân tích thông điệp sổ lệnh, lệnh khớp, room; loại thông điệp bất thường; chống trùng khi kết nối lại; nến phút REST không ghi đè WebSocket |
| `test_phien_thieu.py` | Phân loại phiên thiếu |
| `test_danh_muc.py`, `test_tin_hieu.py` | Danh mục của tôi; các phép so sánh dùng chung |
| `test_web_logic.py` | Logic web: OBI và mốc lấy mẫu H1, bước giá và trần/sàn HOSE, mốc chốt trang Tổng quan, chỉ cập nhật dữ liệu khi cần, tài khoản, mã khôi phục, chờ tăng dần khi nhập sai |

Dữ liệu trong kiểm thử là **mẫu phản hồi thật của SSI** hoặc **dữ liệu mô phỏng dựng tay để biết trước đáp án**. Dữ
liệu mô phỏng không được dùng để báo cáo kết quả.

---

## 10. Bảo mật

- Web chỉ **đọc dữ liệu thị trường**: không có chức năng đặt lệnh và không truy cập tài khoản giao dịch nào. Key SSI
  chỉ cấp quyền dữ liệu.
- Không có key, mật khẩu hay tài khoản mặc định nào trong mã nguồn. `.env` và `.streamlit/secrets.toml` bị chặn trong
  `.gitignore`.
- Mật khẩu và mã khôi phục chỉ được lưu dưới dạng băm PBKDF2-HMAC-SHA256 (200.000 vòng, salt ngẫu nhiên 16 byte cho
  mỗi tài khoản), và được so sánh bằng `hmac.compare_digest`.
- **Quên mật khẩu:** mỗi tài khoản có một mã khôi phục 16 ký tự ngẫu nhiên, chỉ hiện một lần và dùng được một lần. NIST
  SP 800-63B công nhận đây là một cách khôi phục tài khoản hợp lệ. Web không cần email.
- **Chống dò mật khẩu:** từ lần nhập sai thứ 3 phải chờ 30 giây, lần thứ 4 chờ 50 giây, mỗi lần sau chờ thêm 20 giây.
  Web có đồng hồ đếm ngược. Thông báo lỗi giống nhau dù sai tên đăng nhập hay sai mật khẩu, nên không lộ tên tài khoản
  nào tồn tại.

---

## 11. Giới hạn

- **Lịch sử ngắn:** dữ liệu ngày từ 05/2025, khoảng 18 tháng, chưa trải qua một cuộc khủng hoảng thị trường.
- **Thiên lệch sống sót:** danh sách mã của SSI chỉ gồm mã đang niêm yết.
- **Sổ lệnh của phiên đã qua:** SSI không cung cấp sổ lệnh 3 bước giá của phiên cũ qua REST. Sổ lệnh chỉ có khi bộ
  ghi đang chạy trong phiên đó. Ô thiếu để trống, không tự điền.
- **Không có chỉ số chính thức** cho riêng nhóm HOSE ngoài VN30.
- **Sharpe ratio** giả định lãi suất phi rủi ro bằng 0.
- **Tài khoản ở mức nguyên mẫu:** lưu trong tệp SQLite cục bộ. Trên Streamlit Community Cloud ổ đĩa không bền, nên tài
  khoản bị xóa mỗi khi máy chủ khởi động lại.
- **Workflow GitHub Actions** ghi sổ lệnh cuối phiên chỉ là phần phụ, vì GitHub không đảm bảo chạy đúng lịch.

---

## 12. Tài liệu tham khảo

- Amihud, Y. (2002). Illiquidity and stock returns. *Journal of Financial Markets*, 5(1), 31–56.
- Chordia, T., Roll, R. & Subrahmanyam, A. (2002). Order imbalance, liquidity, and market returns. *Journal of Financial Economics*, 65(1), 111–130.
- Christoffersen, P. (1998). Evaluating interval forecasts. *International Economic Review*, 39(4), 841–862.
- DeMiguel, V., Garlappi, L. & Uppal, R. (2009). Optimal versus naive diversification. *Review of Financial Studies*, 22(5), 1915–1953.
- Harvey, C., Liu, Y. & Zhu, H. (2016). … and the cross-section of expected returns. *Review of Financial Studies*, 29(1), 5–68.
- Jegadeesh, N. (1990). Evidence of predictable behavior of security returns. *Journal of Finance*, 45(3), 881–898.
- Jegadeesh, N. & Titman, S. (1993). Returns to buying winners and selling losers. *Journal of Finance*, 48(1), 65–91.
- J.P. Morgan/Reuters (1996). *RiskMetrics – Technical Document*, 4th ed.
- Kupiec, P. (1995). Techniques for verifying the accuracy of risk measurement models. *Journal of Derivatives*, 3(2), 73–84.
- Medhat, M. & Schmeling, M. (2022). Short-term momentum. *Review of Financial Studies*, 35(3), 1480–1526.
- NIST (2017). *Digital Identity Guidelines: Authentication and Lifecycle Management* (SP 800-63B).
- Vo, X. V. (2017). Trading of foreign investors and stock returns in an emerging market – Evidence from Vietnam. *International Review of Financial Analysis*, 52, 88–93.
- Sở Giao dịch Chứng khoán TP.HCM. Quy chế giao dịch chứng khoán; Bộ nguyên tắc xây dựng và quản lý bộ chỉ số HOSE-Index.
- SSI. FastConnect Data API – tài liệu dành cho nhà phát triển, https://developers.ssi.com.vn
