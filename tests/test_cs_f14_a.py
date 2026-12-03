# -*- coding: utf-8 -*-
"""cs_f14 · 失败测甲（intake_svc 占用写口）。

场景：延苗柜04 一只冷藏箱在收货口先占第一条廊道 L-F14A，再试图占第二条
廊道 L-F14B。

红相（改动前）：两次 intake_svc.create_item 都成功，intake_lot 占用行变多，
同一箱在正式集合里出现两条廊道。

验收（本文件转绿后必须成立）：
- 第一条占上；第二条被占用写口拒绝，抛 OccupationRefused（ValueError）；
- 拒因中文写明箱号、被选第一条廊、被拒第二条廊与「同箱/双廊」语义；
- 正式占用键表 lane_occupation 中同箱只有一行（单廊占用键 + UNIQUE 钉死）；
- 被拒的第二廊不进正式收货台账 intake_lot；
- 第二廊影子（含拒因、双廊戳、旁路指纹）落入中转旁路账册 occupation_shadow；
- 路段铅封 / 记录仪绑箱 / 扣留匣 均不为延苗柜04 新增任何行。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from db import connect  # noqa: E402
from services import intake_svc, lane_svc  # noqa: E402


def _seed_two_lanes() -> None:
    lane_svc.create_item(
        {"lane_code": "L-F14A", "zone_name": "延苗甲廊", "temp_set_c": 4.0,
         "status": "启用", "note": "延苗柜04 第一条廊道"},
        "dispatcher",
    )
    lane_svc.create_item(
        {"lane_code": "L-F14B", "zone_name": "延苗乙廊", "temp_set_c": 6.0,
         "status": "启用", "note": "延苗柜04 第二条廊道"},
        "dispatcher",
    )


def _lot_payload(lot_no: str, lane_code: str) -> dict:
    return {
        "lot_no": lot_no,
        "box_code": "延苗柜04",
        "lane_code": lane_code,
        "product_sku": "SKU-YM-04",
        "qty": 24,
        "status": "正式收货",
    }


def _dual_attempt():
    """先占第一廊，再试第二廊；返回 (first_item, refusal_exc_or_None)。"""
    _seed_two_lanes()
    first = intake_svc.create_item(_lot_payload("LOT-F14-A", "L-F14A"), "dispatcher")
    try:
        intake_svc.create_item(_lot_payload("LOT-F14-B", "L-F14B"), "dispatcher")
    except Exception as exc:  # noqa: BLE001 - 测试要核验具体拒绝类型
        return first, exc
    return first, None


def test_a_second_lane_is_refused_with_chinese_reason(f14_db):
    first, refusal = _dual_attempt()
    assert first["lane_code"] == "L-F14A"
    assert refusal is not None, "第二条廊道必须占不上（基线缺陷：双成功）"
    assert isinstance(refusal, intake_svc.OccupationRefused)
    reason = str(refusal)
    assert "延苗柜04" in reason
    assert "L-F14A" in reason and "L-F14B" in reason
    assert ("双占" in reason or "双廊" in reason or "第二廊道" in reason)
    assert getattr(refusal, "official_lane_code", None) == "L-F14A"
    assert getattr(refusal, "lane_code", None) == "L-F14B"


def test_a_official_occupation_set_keeps_one_lane_per_box(f14_db):
    _, refusal = _dual_attempt()
    assert isinstance(refusal, intake_svc.OccupationRefused)
    with connect() as conn:
        occ = conn.execute(
            "SELECT * FROM lane_occupation WHERE box_code=? ORDER BY id",
            ("延苗柜04",),
        ).fetchall()
        assert len(occ) == 1, "正式占用集合中同一箱只能有一条占用键"
        assert occ[0]["lane_code"] == "L-F14A"
        assert occ[0]["status"] == "占用中"
        # 单廊占用键的唯一约束必须真实钉在快照表上
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO lane_occupation"
                "(occ_key, box_code, lane_code, lane_name, status, track, actor, source, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("OCC:延苗柜04", "延苗柜04", "L-F14X", "X", "占用中", "正式集合",
                 "tester", "收货口", "t", "t"),
            )
        lots = conn.execute(
            "SELECT lane_code FROM intake_lot WHERE box_code=? ORDER BY id",
            ("延苗柜04",),
        ).fetchall()
        assert [r["lane_code"] for r in lots] == ["L-F14A"], (
            "被拒的第二廊不得写进正式收货台账")


def test_a_refusal_is_recorded_as_bypass_shadow_with_fingerprint(f14_db):
    _, refusal = _dual_attempt()
    assert isinstance(refusal, intake_svc.OccupationRefused)
    shadow = getattr(refusal, "shadow", None)
    assert shadow is not None and shadow["lane_code"] == "L-F14B"
    assert shadow["result"] == "拒占"
    assert shadow["stamp"] == "双廊戳"
    assert shadow["official_lane_code"] == "L-F14A"
    assert shadow["refuse_reason"] and "延苗柜04" in shadow["refuse_reason"]
    assert shadow["fingerprint"].startswith("FP-")
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM occupation_shadow WHERE box_code=? AND lane_code=? "
            "AND result='拒占'",
            ("延苗柜04", "L-F14B"),
        ).fetchall()
        assert len(rows) == 1
        # 旁路指纹集的指纹唯一
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO occupation_shadow"
                "(fingerprint, box_code, lane_code, stamp, track, result, refuse_reason, actor, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (rows[0]["fingerprint"], "延苗柜04", "L-F14B", "双廊戳", "中转旁路",
                 "拒占", "重复指纹", "tester", "t"),
            )


def test_a_no_new_seal_logger_hold_for_box(f14_db):
    _dual_attempt()
    with connect() as conn:
        for table in ("route_seal", "logger_bind", "hold_box", "release_cert", "excursion"):
            n = conn.execute(
                f"SELECT COUNT(*) AS c FROM {table} WHERE box_code=?",
                ("延苗柜04",),
            ).fetchone()["c"]
            assert n == 0, f"本段只做同箱双廊占用，{table} 不得为延苗柜04 新增行"
