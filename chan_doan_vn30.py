"""Chẩn đoán: in ra cách thư viện chính thức của SSI lấy danh sách mã theo chỉ số.
Chỉ dùng khi thu_thap_lich_su.py báo không lấy được danh sách VN30."""
import os

import ssi_sdk

goc = os.path.dirname(ssi_sdk.__file__)
for thu_muc, _, cac_file in os.walk(goc):
    for ten in cac_file:
        if not ten.endswith(".py"):
            continue
        with open(os.path.join(thu_muc, ten), encoding="utf-8", errors="ignore") as f:
            dong = f.readlines()
        for i, d in enumerate(dong):
            if "def get_securities_info_by_index" in d or "def get_securities_info(" in d:
                print(f"\n===== {ten}:{i + 1} =====")
                print("".join(dong[i:i + 45]))
