# Hẹn giờ ghi dữ liệu trong phiên bằng cron-job.org (không cần mở máy)

**Vì sao cần:** lịch `schedule` của GitHub Actions không đảm bảo chạy đúng giờ (có thể trễ hàng giờ
hoặc bị bỏ qua khi máy chủ đông). Chạy tay (`workflow_dispatch`) thì chạy ngay. cron-job.org là dịch vụ
hẹn giờ miễn phí, đúng từng phút, dùng để **gọi lệnh chạy tay** qua GitHub API vào 08:50 và 12:50.

## Bước 1 – Tạo token GitHub giới hạn quyền (chỉ cho phép chạy workflow của kho này)
1. GitHub → ảnh đại diện → **Settings** → **Developer settings** (cuối cột trái) → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**.
2. Token name: `hen-gio-ghi-trong-phien` · Expiration: **Custom** → `2026-12-31`.
3. Repository access: **Only select repositories** → chọn `vn30-smart-screener`.
4. Permissions → Repository permissions → **Actions: Read and write** (không cấp quyền nào khác).
5. **Generate token** → copy token (chỉ hiện một lần). Không dán token vào mã nguồn, chat hay báo cáo.

## Bước 2 – Tạo 2 lịch trên cron-job.org
1. Đăng ký miễn phí tại https://cron-job.org → **Settings** của tài khoản: Timezone = **Asia/Ho_Chi_Minh**.
2. **Create cronjob** – lịch buổi sáng:
   - Title: `Ghi phien sang`
   - URL: `https://api.github.com/repos/hanh081106-art/vn30-smart-screener/actions/workflows/ghi_trong_phien.yml/dispatches`
   - Execution schedule → **Custom**: Minutes `50`, Hours `8`, Days of week: **Mon–Fri** (bỏ Sat, Sun).
   - Tab **Advanced**:
     - Request method: **POST**
     - Headers (bấm Add từng dòng):
       - `Accept` = `application/vnd.github+json`
       - `Authorization` = `Bearer <dán token ở Bước 1>`
       - `X-GitHub-Api-Version` = `2022-11-28`
       - `Content-Type` = `application/json`
     - Request body: `{"ref":"main","inputs":{"den_gio":"11:35","tu_dong":"1"}}`
   - **Create**.
3. Tạo lịch thứ hai giống hệt, chỉ đổi: Title `Ghi phien chieu`, Hours `12`, Minutes `50`,
   Request body `{"ref":"main","inputs":{"den_gio":"14:35","tu_dong":"1"}}`.

## Bước 3 – Thử ngay
- Trong danh sách cronjob, bấm **Test run** (hoặc biểu tượng chạy thử) của một lịch → kết quả đúng là **HTTP 204**.
- Mở tab **Actions** trên GitHub → thấy lượt chạy mới. Nếu đang ngoài khung giờ của buổi đó, lượt chạy sẽ in
  "Đã quá … bỏ qua" và kết thúc sau vài giây (đúng thiết kế, không tốn phút chạy).

## Xử lý lỗi
| Mã trả về | Nguyên nhân |
|---|---|
| 401 | Token sai / hết hạn – kiểm tra header `Authorization: Bearer ...` |
| 403 | Token thiếu quyền **Actions: Read and write** hoặc không chọn đúng kho |
| 404 | Sai đường dẫn URL (tên tài khoản, tên kho, tên file workflow) |
| 422 | Sai body: `ref` phải là `main`, tên input phải là `den_gio`, `tu_dong` |

## Sau ngày 24/11/2026
Workflow tự bỏ qua các lượt do hẹn giờ gọi (`tu_dong = 1`). Nên tắt (Disable) 2 lịch trên cron-job.org và xóa token.
