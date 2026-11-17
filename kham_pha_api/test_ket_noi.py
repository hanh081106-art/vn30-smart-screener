import os, json
import requests
from dotenv import load_dotenv

load_dotenv()  # đọc key từ file .env
API_KEY = os.getenv("SSI_API_KEY")
API_SECRET = os.getenv("SSI_API_SECRET")
BASE = "https://api.ssi.com.vn/api/v3"

if not API_KEY or not API_SECRET:
    raise SystemExit("Chưa đọc được key. Kiểm tra lại file .env")

# 1) Đổi API Key + Secret lấy access token (không cần OTP với dữ liệu)
r = requests.post(f"{BASE}/auth/token",
                  json={"apiKey": API_KEY, "apiSecret": API_SECRET}, timeout=30)
print("Lấy token - mã trạng thái:", r.status_code)
if r.status_code != 200:
    print(r.text)
    raise SystemExit("Lấy token thất bại")
body = r.json()
token = body.get("accessToken") or (body.get("data") or {}).get("accessToken")
print("Đã nhận token:", "CÓ" if token else "KHÔNG")  # không in token ra màn hình

# 2) Thử lần lượt các định dạng ngày để tìm định dạng SSI chấp nhận
headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
cac_dinh_dang = [
    ("2026/11/03", "2026/11/14"),
    ("2026/11/03 00:00:00", "2026/11/14 23:59:59"),
    ("03/11/2026", "14/11/2026"),
]
for tu_ngay, den_ngay in cac_dinh_dang:
    params = {"symbol": "FPT", "from": tu_ngay, "to": den_ngay,
              "pageNumber": 1, "pageSize": 10}
    r2 = requests.get(f"{BASE}/data/securitiesSummary", headers=headers,
                      params=params, timeout=30)
    print(f"\nThử định dạng '{tu_ngay}' -> mã trạng thái: {r2.status_code}")
    if r2.status_code == 200:
        print(json.dumps(r2.json(), ensure_ascii=False, indent=2)[:4000])
        break
    else:
        print(r2.text[:300])