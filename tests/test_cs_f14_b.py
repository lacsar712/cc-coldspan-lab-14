# -*- coding: utf-8 -*-
"""cs_f14 · 失败测乙（lane_svc 廊道边 / 占用边对账）。

红相（改动前）：没有廊道占用边联查，对账只能看见正式集合里的第一条廊，
第二条廊道（被拒尝试）在对账中漏行，却仍被当作「对账齐」。

验收（转绿后）：
- reconcile_occupations 同事务双写后的两轨联查，rows 同时含第一廊正式边
  与第二廊中转旁路影子边；
- 第二廊边 state=拒占、stamp=双廊戳、拒因可读；
- lane_edge_detail("L-F14B") 打开第二条廊道详情：名册仍为「启用」（第二条亮），
  且占用边里带着拒因；
- lane_occupancy_lights 名册亮灯：第一廊 occupied，第二廊 dual_attempt。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from services import intake_svc, lane_svc  # noqa: E402

BOX = "延苗柜04"
LANE_A = "L-F14A"
LANE_B = "L-F14B"


def _dual_attempt():
    lane_svc.create_item(
        {"lane_code": LANE_A, "zone_name": "延苗甲廊", "temp_set_c": 4.0,
         "status": "启用", "note": "第一条"}, "dispatcher")
    lane_svc.create_item(
        {"lane_code": LANE_B, "zone_name": "延苗乙廊", "temp_set_c": 6.0,
         "status": "启用", "note": "第二条"}, "dispatcher")
    intake_svc.create_item({
        "lot_no": "LOT-F14-B-A", "box_code": BOX, "lane_code": LANE_A,
        "product_sku": "SKU-YM-04", "qty": 24, "status": "正式收货",
    }, "dispatcher")
    with pytest.raises(intake_svc.OccupationRefused):
        intake_svc.create_item({
            "lot_no": "LOT-F14-B-B", "box_code": BOX, "lane_code": LANE_B,
            "product_sku": "SKU-YM-04", "qty": 24, "status": "正式收货",
        }, "dispatcher")


def test_b_reconcile_does_not_miss_second_lane_row(f14_db):
    _dual_attempt()
    rec = lane_svc.reconcile_occupations(BOX)
    rows = rec["rows"]
    assert rows, "对账边不得为空"
    second = [r for r in rows if r["lane_code"] == LANE_B]
    assert len(second) == 1, "对账必须补上被漏的第二廊那一行，而不是藏起来"
    edge = second[0]
    assert edge["track"] == "中转旁路"
    assert edge["state"] == "拒占"
    assert edge["stamp"] == "双廊戳"
    assert edge["refuse_reason"] and BOX in edge["refuse_reason"]
    assert edge["official_lane_code"] == LANE_A
    # 第一廊正式边也在
    first = [r for r in rows if r["lane_code"] == LANE_A and r["track"] == "正式集合"]
    assert len(first) == 1 and first[0]["state"] == "占上"
    # 正式集合每箱仅一廊
    official_box_lanes = {
        r["box_code"]: set() for r in rec["official_set"]
    }
    for r in rec["official_set"]:
        official_box_lanes.setdefault(r["box_code"], set()).add(r["lane_code"])
    assert official_box_lanes[BOX] == {LANE_A}
    assert rec["summary"]["second_lane_rows_visible"] >= 1
    assert rec["summary"]["official_multi_lane_boxes"] == []
    assert rec["reconciled"] is True


def test_b_open_second_lane_detail_shows_refusal(f14_db):
    _dual_attempt()
    detail = lane_svc.lane_edge_detail(LANE_B)
    assert detail["lane"] is not None
    assert detail["lane"]["lane_code"] == LANE_B
    assert detail["lane"]["status"] == "启用", "廊道名册对第二条仍应亮（启用）"
    refused = [e for e in detail["edges"] if e["state"] == "拒占"]
    assert len(refused) == 1
    assert refused[0]["refuse_reason"] and "第二廊道" in refused[0]["refuse_reason"]
    # 不存在的廊道返回 None 由路由层转 404
    assert lane_svc.lane_edge_detail("L-NOPE-9")["lane"] is None


def test_b_lane_roster_lights_mark_dual_stamp(f14_db):
    _dual_attempt()
    lights = {item["lane_code"]: item for item in lane_svc.lane_occupancy_lights()}
    assert lights[LANE_A]["occupied"] is True
    assert BOX in lights[LANE_A]["official_boxes"]
    assert lights[LANE_B]["occupied"] is False
    assert lights[LANE_B]["dual_attempt"] is True
    assert any(BOX in (r.get("box_code") or "") for r in lights[LANE_B]["refused_rows"])


def test_b_reconcile_empty_before_any_occupation(f14_db):
    rec = lane_svc.reconcile_occupations(BOX)
    assert rec["rows"] == []
    assert rec["reconciled"] is True
    assert rec["summary"]["edge_rows"] == 0
