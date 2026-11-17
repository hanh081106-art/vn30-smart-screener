# Kế hoạch kiểm định đăng ký trước – bổ sung H4 (kiểm định ngoài mẫu theo mặt cắt)

**Ngày lập: 17/11/2026, TRƯỚC KHI tải dữ liệu lịch sử của các mã ngoài VN30.**
Thời điểm commit tệp này lên GitHub là bằng chứng kế hoạch có trước dữ liệu.
Không sửa đổi các giả thuyết H1–H3 trong `ke_hoach_kiem_dinh.md`. Mọi kết quả, kể cả không đạt, đều được báo cáo.

## Bối cảnh
Mô hình 5 nhân tố (V1) và mô hình dự báo rủi ro EWMA (H2) được xây dựng và kiểm định trên 30 mã VN30.
Sản phẩm được mở rộng ra toàn bộ cổ phiếu HOSE + HNX. Các mã ngoài VN30 **chưa từng được xem** khi thiết kế,
nên áp nguyên mô hình (không đổi bất kỳ tham số nào) lên các mã này là một phép kiểm định ngoài mẫu độc lập.

## Phạm vi dữ liệu H4
- Cổ phiếu phổ thông (`stockType = Stock`, mã 3 ký tự) niêm yết trên HOSE và HNX theo danh sách
  `securitiesByBoard` tại thời điểm tải, **loại trừ 30 mã VN30** (danh sách ngày 17/11/2026).
- Giai đoạn: 05/05/2025 đến phiên mới nhất khi phân tích.
- Điều kiện xếp hạng tại mỗi phiên t (chỉ dùng dữ liệu ≤ t): ADTV20 ≥ 10 tỷ đồng, đủ 3 nhân tố bắt buộc,
  và ≥ 10 mã đủ điều kiện trong phiên. Điểm z tính theo mặt cắt **trong phạm vi H4**.
- Tham số giữ nguyên như V1/H2: cửa sổ 20/20/10/5 phiên, cắt z ±3, trọng số "Cân bằng", EWMA λ = 0,94,
  kỳ 5 phiên không chồng lấn, vào lệnh đóng cửa t+1, phí 0,15%/chiều + thuế bán 0,1%.

## H4a – Điểm 5 nhân tố dự báo lợi suất 5 phiên tới (trên mã ngoài VN30)
- Thước đo chính: IC Spearman giữa điểm tại t và lợi suất từ đóng cửa t+1 đến đóng cửa t+6, trung bình trên các kỳ;
  t = IC_tb / (độ lệch chuẩn / √n).
- Mô tả bổ sung: chênh lệch lợi suất nhóm 20% điểm cao nhất − 20% thấp nhất (sau phí cho nhóm cao nhất).
- Tiêu chí đạt: IC trung bình > 0 và t ≥ 2 trên toàn giai đoạn; báo cáo riêng 1/3 thời gian cuối.

## H4b – Rủi ro tuần tới dự báo được (trên mã ngoài VN30)
- Biến dự báo: EWMA λ = 0,94 tại t. Biến mục tiêu: độ lệch chuẩn lợi suất ngày t+1…t+5 (≥ 4 lợi suất).
- Thước đo: IC Spearman theo mặt cắt; tỷ lệ trùng nhóm 20% rủi ro nhất dự báo với thực tế.
- Tiêu chí đạt: IC > 0 và t ≥ 2 ở cả 2/3 đầu và 1/3 cuối giai đoạn.

## Kiểm định đa giả thuyết
Tổng cộng 5 giả thuyết (H1, H2, H3, H4a, H4b): ngoài ngưỡng danh nghĩa |t| ≥ 2 sẽ báo cáo thêm ngưỡng hiệu chỉnh
Bonferroni α = 0,05/5 → |t| ≥ 2,6.

## Giới hạn đã biết trước
- Thiên lệch sống sót: danh sách SSI chỉ gồm mã đang niêm yết, mã đã hủy niêm yết trong giai đoạn không có mặt.
- Không gồm UPCoM (thanh khoản thấp, biên độ ±15%, chuẩn công bố thông tin khác).
