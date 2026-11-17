# Kế hoạch kiểm định đăng ký trước (pre-registration)

**Ngày lập: 17/11/2026, trước khi phân tích bất kỳ dữ liệu nào cho các giả thuyết dưới đây.**
Thời điểm commit tệp này lên GitHub là bằng chứng kế hoạch có trước kết quả.
Mọi kết quả, kể cả kết quả không đạt, đều được báo cáo đầy đủ. Không loại bỏ phiên/mã dựa trên kết quả.

## Bối cảnh
Phiên bản 1 (5 nhân tố, trọng số bằng nhau, xếp hạng tuần) đã được kiểm định trên 386 phiên
(05/05/2025 – 16/11/2026): IC trung bình ≈ 0, không có khả năng dự báo lợi suất tuần sau.
Bộ dữ liệu ngày này coi như đã "được sử dụng". Các giả thuyết mới dưới đây được đặt ra với quy
tắc kiểm định cố định từ trước, chỉ thử **một cấu hình** cho mỗi giả thuyết.

Vì kiểm định 3 giả thuyết, ngoài ngưỡng danh nghĩa |t| ≥ 2 sẽ báo cáo thêm ngưỡng hiệu chỉnh
Bonferroni (α = 0,05/3 → |t| ≥ 2,4).

---

## H1 – Mất cân bằng sổ lệnh dự báo biến động giá ngắn hạn (dữ liệu MỚI từ WebSocket)

**Cơ sở:** lý thuyết vi cấu trúc thị trường: áp lực lệnh chờ mua/bán lệch về một phía tạo
áp lực giá ngắn hạn. Ở dữ liệu ngày (phiên bản 1), nhân tố cung cầu là nhân tố duy nhất có IC
dương (t = +2,16) – đây chỉ là gợi ý, nên cần kiểm định trên dữ liệu chưa từng xem.

**Dữ liệu:** toàn bộ các phiên ghi bằng `ghi_du_lieu_trong_phien.py` từ 17/11/2026 đến hết
24/11/2026, 30 mã VN30. Phiên nào bị gián đoạn ghi > 10 phút sẽ được báo cáo (không tự loại bỏ).

**Thời gian khớp lệnh liên tục HOSE:** 09:15–11:30 và 13:00–14:30 (loại ATO 09:00–09:15,
nghỉ trưa, ATC 14:30–14:45).

**Biến:**
- Ảnh chụp sổ lệnh tại mốc phút m: bản ghi quote cuối cùng có thời gian ≤ m và không cũ hơn 60 giây;
  yêu cầu bid1 > 0, ask1 > 0.
- `OBI_m = (Σ_{i=1..3} KL mua_i − Σ_{i=1..3} KL bán_i) / (Σ KL mua_i + Σ KL bán_i)`
- `mid_m = (bid1 + ask1) / 2`
- Biến mục tiêu: `R = mid_{m+5} / mid_m − 1` (5 phút sau), cả hai mốc phải cùng một khối liên tục
  (không vắt qua 11:30 hoặc vào ATC).

**Mốc lấy mẫu (không chồng lấn):** 09:20, 09:25, …, 11:25 và 13:05, 13:10, …, 14:25.

**Thước đo chính:** tại mỗi mốc, IC = tương quan hạng Spearman giữa OBI và R trên các mã có đủ
dữ liệu (≥ 15 mã). IC trung bình trên tất cả các mốc, t = IC_tb / (độ lệch chuẩn / √n).

**Kiểm tra độ vững:** IC trung bình theo từng ngày; tỷ lệ ngày có IC trung bình > 0.

**Tiêu chí đạt:** IC trung bình > 0, t ≥ 2 VÀ IC trung bình dương ở ≥ 60% số ngày.

**Ý nghĩa kinh tế (báo cáo bắt buộc):** so sánh chênh lệch R giữa nhóm 20% OBI cao nhất và thấp
nhất với nửa chênh lệch giá mua–bán (half-spread). Dự báo được về mặt thống kê KHÔNG đồng nghĩa
với giao dịch có lãi sau chi phí.

---

## H2 – Độ biến động dự báo được (dữ liệu ngày)

**Cơ sở:** tính tập trung của biến động (volatility clustering, nền tảng của ARCH/GARCH).

**Biến dự báo (cố định trước):** (a) độ lệch chuẩn lợi suất ngày 20 phiên (vol20, đã có trong
mô hình); (b) EWMA với λ = 0,94 (RiskMetrics).

**Biến mục tiêu:** độ lệch chuẩn của lợi suất ngày trong 5 phiên t+1…t+5 (cần ≥ 4 lợi suất).

**Thiết kế:** các kỳ 5 phiên không chồng lấn như backtest phiên bản 1; chia trong mẫu (2/3 đầu) và
ngoài mẫu (1/3 sau) theo thời gian.

**Thước đo:** IC Spearman theo mặt cắt; tỷ lệ trùng khớp giữa 5 mã dự báo rủi ro nhất và 5 mã rủi
ro nhất thực tế (kỳ vọng nếu ngẫu nhiên: 5 × 5/30 ≈ 0,83 mã).

**Tiêu chí đạt:** IC > 0 với t ≥ 2 ở CẢ trong mẫu và ngoài mẫu.

**Lưu ý trung thực:** dữ liệu ngày đã có sẵn nhưng chưa được phân tích theo giả thuyết này.

---

## H3 – Trọng số thích ứng theo IC quá khứ (walk-forward, dữ liệu ngày)

**Công bố:** ý tưởng hình thành SAU khi xem kết quả phiên bản 1. Chỉ thử đúng cấu hình dưới đây.

**Quy tắc:** tại kỳ tín hiệu t, với mỗi nhân tố k, tính IC trung bình của 26 kỳ gần nhất đã KẾT
THÚC trước t (ngày ra ≤ ngày tín hiệu t). Cần ≥ 12 kỳ, nếu chưa đủ thì kỳ đó không được đánh giá.
Trọng số `w_k = IC_tb_k` (giữ dấu), điểm tổng = `Σ w_k · z_k / Σ |w_k|`.

**Đánh giá:** IC của điểm tổng với lợi suất kỳ sau trên các kỳ được đánh giá; Top 5 sau phí so với
bình quân cả rổ và chỉ số VN30.

**Tiêu chí đạt:** IC trung bình > 0 với t ≥ 2.
