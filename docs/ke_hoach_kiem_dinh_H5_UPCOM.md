# Kế hoạch kiểm định đăng ký trước – bổ sung H5 (UPCoM)

**Ngày lập:** 17/11/2026, TRƯỚC KHI tải dữ liệu lịch sử của các mã UPCoM. Thời điểm commit tệp này lên GitHub là bằng
chứng kế hoạch có trước dữ liệu. Không sửa H1–H4 (`ke_hoach_kiem_dinh.md`, `ke_hoach_kiem_dinh_H4.md`). Mọi kết quả,
kể cả không đạt, đều được công bố trên web (trang Kiểm chứng) và trong báo cáo.

## Lý do
Sản phẩm mở rộng sang sàn UPCoM: điểm xếp hạng 5 nhân tố và cảnh báo rủi ro được hiển thị cho cả mã UPCoM. Mô hình
được thiết kế trên VN30 và đã kiểm định trên HOSE + HNX; UPCoM có đặc điểm khác (biên độ ±15%, giá tham chiếu là giá
bình quân phiên trước, thanh khoản thấp hơn, chuẩn công bố thông tin thấp hơn) nên phải kiểm định riêng trước khi
khẳng định mô hình dùng được cho UPCoM.

## Phạm vi dữ liệu H5
- Cổ phiếu phổ thông (`stockType = Stock`, mã 3 ký tự) trên UPCoM theo `securitiesByBoard?board=UPCOM` tại thời điểm tải.
- Giai đoạn: 05/05/2025 đến phiên mới nhất khi phân tích (giống H4).
- Điều kiện xếp hạng tại mỗi phiên t (chỉ dùng dữ liệu ≤ t): ADTV20 ≥ 10 tỷ đồng, đủ 3 nhân tố bắt buộc, và ≥ 10 mã đủ
  điều kiện trong phiên. Điểm z tính theo mặt cắt **trong phạm vi UPCoM**.
- Tham số giữ nguyên như V1/H2/H4: cửa sổ 20/20/10/5 phiên, cắt z ±3, trọng số "Cân bằng", EWMA λ = 0,94, kỳ 5 phiên
  không chồng lấn, vào lệnh đóng cửa t+1, phí 0,15%/chiều + thuế bán 0,1%.
- Lợi suất tính trên giá đóng cửa đã điều chỉnh (close-to-close), không dùng giá tham chiếu.

## H5a – Điểm 5 nhân tố dự báo lợi suất 5 phiên tới (UPCoM)
- Thước đo: IC Spearman giữa điểm tại t và lợi suất từ đóng cửa t+1 đến đóng cửa t+6; t = IC_tb / (độ lệch chuẩn / √n).
- Tiêu chí đạt: IC trung bình > 0 và t ≥ 2 trên toàn giai đoạn; báo cáo riêng 1/3 thời gian cuối.
- Nếu có dưới 10 kỳ đủ điều kiện (ít mã UPCoM đạt ngưỡng thanh khoản): kết luận "không đủ dữ liệu", không hạ ngưỡng ADTV.

## H5b – Rủi ro tuần tới dự báo được (UPCoM)
- Biến dự báo: EWMA λ = 0,94 tại t. Biến mục tiêu: độ lệch chuẩn lợi suất ngày t+1…t+5 (≥ 4 lợi suất).
- Thước đo: IC Spearman theo mặt cắt; tỷ lệ trùng nhóm 20% rủi ro nhất dự báo với thực tế.
- Tiêu chí đạt: IC > 0 và t ≥ 2 ở cả 2/3 đầu và 1/3 cuối giai đoạn.

## Kiểm định đa giả thuyết
Tổng cộng 7 giả thuyết (H1, H2, H3, H4a, H4b, H5a, H5b): ngoài ngưỡng danh nghĩa |t| ≥ 2, báo cáo thêm ngưỡng hiệu chỉnh
Bonferroni α = 0,05/7 → |t| ≥ 2,69. Ngưỡng này thay ngưỡng 2,6 (5 giả thuyết) cho mọi kết luận "bằng chứng mạnh".

## Hệ quả với sản phẩm (quy tắc định trước)
- H5a không đạt: trang Bộ lọc vẫn hiển thị điểm của mã UPCoM nhưng ghi rõ "chưa kiểm chứng được khả năng dự báo trên UPCoM".
- H5b không đạt: cảnh báo rủi ro của mã UPCoM được ghi chú tương tự.

## Giới hạn đã biết trước
- Thiên lệch sống sót: chỉ gồm mã đang giao dịch trên UPCoM tại thời điểm tải.
- Mã chuyển sàn (UPCoM ↔ HOSE/HNX) trong giai đoạn được xếp theo sàn hiện tại.
