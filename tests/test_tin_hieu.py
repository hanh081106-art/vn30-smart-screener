"""Nhóm điểm cao (MỚI/RỜI) và ngoài khoảng dự báo."""
import numpy as np
import pandas as pd

from src.finance import tin_hieu as th


def test_top_va_so_sanh():
    bx = pd.DataFrame({"diem": [float(i) for i in range(10)] + [np.nan],
                       "qua_ho_so": [i != 9 for i in range(10)] + [True]}, index=[f"M{i}" for i in range(10)] + ["X"])
    assert th.top_cua_nhom(bx) == ["M8", "M7"]          # k = 20% của 10 mã xếp hạng; M9 bị ẩn theo hồ sơ
    assert th.so_sanh_top(["M9", "M8"], ["M8", "M7"]) == (["M7"], ["M9"])


def test_ngoai_khoang():
    bd = th.bien_do_thuc_te(pd.DataFrame({"cao": [103.0, 100.5, 101.0], "thap": [99.0, 96.0, 99.5]},
                                         index=["A", "B", "C"]), pd.Series({"A": 100.0, "B": 100.0, "C": 100.0}))
    v, ty_le, n = th.ngoai_khoang(bd, pd.Series({"A": 0.02, "B": 0.05, "C": 0.005, "D": 0.01}))
    assert list(v.index) == ["C", "A"] and n == 3 and abs(ty_le - 2 / 3) < 1e-12
    assert abs(v.loc["A", "vuot"] - 1.5) < 1e-12
