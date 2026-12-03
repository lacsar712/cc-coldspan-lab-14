# -*- coding: utf-8 -*-
"""cs_f14 测试共享夹具：每个用例独立临时库，patch db 模块的库路径。

注意：db.DB_PATH 在导入时由 COLDSPAN_DATA 计算，旧测试里 monkeypatch
环境变量对已绑定的常量无效；这里直接 patch db.DATA_DIR / db.DB_PATH，
所有服务经 `from db import connect` 调用时按 db 模块全局查找，因而生效。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from seed import seed_data  # noqa: E402


@pytest.fixture()
def f14_db(tmp_path, monkeypatch):
    data_dir = tmp_path / "coldspan_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(db, "DATA_DIR", data_dir)
    monkeypatch.setattr(db, "DB_PATH", data_dir / "coldspan.sqlite3")
    db.ensure_db()
    seed_data()
    return {
        "data_dir": data_dir,
        "box": "延苗柜04",
        "lane_a": "L-F14A",
        "lane_b": "L-F14B",
    }
