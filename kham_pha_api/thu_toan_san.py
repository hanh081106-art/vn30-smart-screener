"""Thử nhận WebSocket toàn sàn HOSE + HNX trong 40 giây (2 cách)."""
import os, time
import requests
from dotenv import load_dotenv
from ssi_sdk import Auth, Config, Stream
from ssi_sdk.enums import Board

load_dotenv()
KEY, SECRET = os.getenv("SSI_API_KEY"), os.getenv("SSI_API_SECRET")
cfg = Config(client_id="", api_key=KEY, api_secret=SECRET)
dem, ma = {"n": 0}, set()
def nhan(msg):
    dem["n"] += 1
    s = getattr(msg, "symbol", None)
    if s:
        ma.add(s)

def danh_sach_ma():
    base = "https://api.ssi.com.vn/api/v3"
    tk = requests.post(f"{base}/auth/token", json={"apiKey": KEY, "apiSecret": SECRET}, timeout=30).json()
    tk = tk.get("accessToken") or tk["data"]["accessToken"]
    tat_ca = []
    for san in ("HOSE", "HNX"):
        r = requests.get(f"{base}/data/securitiesByBoard", params={"board": san},
                         headers={"Authorization": f"Bearer {tk}"}, timeout=30).json()
        r = r if isinstance(r, list) else r.get("data", [])
        tat_ca += [x["symbol"] for x in r if x.get("stockType") == "Stock" and len(x["symbol"]) == 3]
        time.sleep(1)
    return tat_ca

try:
    with Auth(cfg) as auth:
        auth.authenticate()
        with Stream(auth) as stream:
            s = stream.streaming
            s.on_data = nhan
            s.connect()
            try:
                s.subscribe_board([Board.HOSE, Board.HNX])
                print(">>> Cách 1: subscribe_board OK")
            except Exception as e:
                print(">>> Cách 1 lỗi:", repr(e), "-> chuyển sang cách 2")
                ds = danh_sach_ma()
                print(f">>> Cách 2: đăng ký {len(ds)} mã theo nhóm 100")
                for i in range(0, len(ds), 100):
                    s.subscribe_symbol(ds[i:i + 100])
                    time.sleep(0.5)
            t0 = time.time()
            while time.time() - t0 < 40:
                time.sleep(10)
                print(f"{int(time.time() - t0)} giây: {dem['n']} thông điệp, {len(ma)} mã khác nhau")
except Exception as e:
    print("LỖI:", type(e).__name__, e)