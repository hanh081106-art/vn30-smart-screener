"""Thử nhận dữ liệu thời gian thực qua WebSocket của SSI trong 30 giây."""
import os
import time

from dotenv import load_dotenv
from ssi_sdk import Auth, Config, Stream

load_dotenv()
config = Config(client_id=os.getenv("SSI_CLIENT_ID", ""),
                api_key=os.getenv("SSI_API_KEY"),
                api_secret=os.getenv("SSI_API_SECRET"))
dem = {"n": 0}

def khi_co_du_lieu(msg):
    dem["n"] += 1
    if dem["n"] <= 15:                      # chỉ in 15 thông điệp đầu cho gọn
        print(f"[{dem['n']}] {type(msg).__name__}: {msg}")

def khi_doi_ket_noi(trang_thai):
    print(">>> Trạng thái kết nối:", trang_thai)

try:
    with Auth(config) as auth:
        auth.authenticate()                  # dữ liệu thị trường: không cần OTP
        with Stream(auth) as stream:
            s = stream.streaming
            s.on_data = khi_co_du_lieu       # đăng ký hàm nhận dữ liệu TRƯỚC khi kết nối
            s.on_connection = khi_doi_ket_noi
            s.connect()
            s.subscribe_symbol(["FPT", "HPG", "VCB"])
            bat_dau = time.time()
            while time.time() - bat_dau < 30:
                time.sleep(1)
            print("\nTổng số thông điệp nhận được trong 30 giây:", dem["n"])
except Exception as e:
    print("LỖI:", type(e).__name__, e)