import os, time
import requests
from dotenv import load_dotenv

load_dotenv()
BASE = "https://api.ssi.com.vn/api/v3"

r = requests.post(f"{BASE}/auth/token", timeout=30,
                  json={"apiKey": os.getenv("SSI_API_KEY"),
                        "apiSecret": os.getenv("SSI_API_SECRET")})
body = r.json()
token = body.get("accessToken") or (body.get("data") or {}).get("accessToken")
H = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

def thu(ten, duong_dan, params):
    time.sleep(1)  # nghỉ 1 giây giữa các lần gọi để không vượt giới hạn tần suất
    try:
        res = requests.get(f"{BASE}{duong_dan}", headers=H, params=params, timeout=30)
    except Exception as e:
        print(f"\n===== [{ten}] LỖI KẾT NỐI: {e}")
        return
    print(f"\n===== [{ten}] {duong_dan} {params} -> {res.status_code}")
    print(res.text[:700])

# 1) Lịch sử 12 tháng (quan trọng nhất cho backtest)
thu("Tong hop ma 12 thang", "/data/securitiesSummary",
    {"symbol": "FPT", "from": "2025/11/01", "to": "2026/11/14", "pageNumber": 1, "pageSize": 3})
thu("OHLC ngay 12 thang", "/data/ohlc",
    {"symbol": "FPT", "from": "2025/11/01", "to": "2026/11/14", "timeFrame": "1d", "pageIndex": 1, "pageSize": 3})
# 2) Tong hop san / chi so
thu("Tong hop san HOSE (gach ngang)", "/data/indexSummary", {"board": "HOSE", "tradingDate": "2026-11-14"})
thu("Tong hop san HOSE (gach cheo)", "/data/indexSummary", {"board": "HOSE", "tradingDate": "2026/11/14"})
thu("Tong hop VN30", "/data/indexSummary", {"index": "VN30", "tradingDate": "2026/11/14"})
# 3) Danh sach ma VN30 - thu nhieu duong dan
thu("DS VN30 cach 1", "/data/securitiesInfo", {"index": "VN30"})
thu("DS VN30 cach 2", "/data/securitiesByIndex", {"index": "VN30"})
thu("DS VN30 cach 3", "/data/indexComponents", {"index": "VN30"})
thu("DS ma san HOSE", "/data/securitiesByBoard", {"board": "HOSE"})
# 4) Gia tran / san / tham chieu
thu("Master data", "/data/masterData", {"symbol": "FPT"})