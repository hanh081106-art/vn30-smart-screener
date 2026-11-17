import os, time, requests, ssi_sdk
from dotenv import load_dotenv

# 1) Đọc mã nguồn thư viện SSI, in ra các dòng chứa đường dẫn API dữ liệu
goc = os.path.dirname(ssi_sdk.__file__)
print("Thu muc thu vien:", goc)
for thu_muc, _, cac_file in os.walk(goc):
    for ten_file in cac_file:
        if not ten_file.endswith(".py"):
            continue
        duong_dan = os.path.join(thu_muc, ten_file)
        with open(duong_dan, encoding="utf-8", errors="ignore") as f:
            for so_dong, dong in enumerate(f, 1):
                if "data/" in dong or "%Y" in dong or "index" in dong.lower() and "/" in dong:
                    print(f"{ten_file}:{so_dong}: {dong.strip()[:160]}")

# 2) Thử lại tổng hợp sàn HOSE với ngày giao dịch thật (thứ Sáu 13/11)
load_dotenv()
BASE = "https://api.ssi.com.vn/api/v3"
r = requests.post(f"{BASE}/auth/token", timeout=30,
                  json={"apiKey": os.getenv("SSI_API_KEY"), "apiSecret": os.getenv("SSI_API_SECRET")})
body = r.json()
token = body.get("accessToken") or (body.get("data") or {}).get("accessToken")
H = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
time.sleep(1)
res = requests.get(f"{BASE}/data/indexSummary", headers=H, timeout=30,
                   params={"board": "HOSE", "tradingDate": "2026/11/13"})
print("\n===== Tong hop HOSE 13/11 ->", res.status_code)
print(res.text[:1200])