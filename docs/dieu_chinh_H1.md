# Điều chỉnh kế hoạch kiểm định H1 – chốt sớm giai đoạn thu thập

**Ngày lập:** 17/11/2026. Quyết định được đưa ra trong giờ giao dịch (14:55) và commit lên GitHub **trước khi chạy
bất kỳ phân tích H1 nào**; thời điểm commit được xác nhận qua lịch sử commit trên GitHub.

## Nội dung điều chỉnh
| Mục | Kế hoạch gốc (`ke_hoach_kiem_dinh.md`) | Sau điều chỉnh |
|---|---|---|
| Giai đoạn dữ liệu | 17/11/2026 → hết 24/11/2026 | **Hết ngày 17/11/2026** |
| Thời điểm phân tích | Sau 15:00 ngày 24/11/2026 | Sau 15:00 ngày 17/11/2026, phân tích **một lần** |
| Biến, mốc lấy mẫu, thước đo, tiêu chí đạt | — | **Giữ nguyên, không đổi** |

## Lý do
Việc ghi dữ liệu trong phiên cần một tiến trình chạy suốt giờ giao dịch. Lịch tự động của GitHub Actions không kích hoạt
trong thực tế (chỉ chạy được khi bấm tay), còn người thực hiện không thể trực máy hằng ngày đến 24/11. Lý do chốt sớm là
**giới hạn nguồn lực**, hoàn toàn không dựa trên kết quả.

## Vì sao điều chỉnh này không gây sai lệch do dừng tùy ý (optional stopping)
- Quyết định dừng được đưa ra **trước** khi xem kết quả. Trên web, kết quả H1 bị che cho đến 15:00 ngày chốt.
- Ngày chốt cố định, không phụ thuộc kết quả. Không có lần phân tích thử nào trước đó.
- Dữ liệu ghi sau ngày chốt (khi mở web trong giờ giao dịch) **không** được đưa vào H1.

## Hệ quả cần nêu trong báo cáo
- Cỡ mẫu nhỏ (chỉ một hoặc vài phiên), nên **độ mạnh kiểm định thấp**. Nếu H1 không đạt, kết luận đúng là
  "chưa đủ bằng chứng", không phải "OBI không có tác dụng". Nếu đạt, kết quả chỉ mang tính sơ bộ, vì một phiên
  là một trạng thái thị trường duy nhất.
- Kết quả này là bằng chứng phụ. Các kết luận chính của đồ án dựa trên V1, H2, H3 và H4 (dữ liệu ngày, hơn 6 tháng).
