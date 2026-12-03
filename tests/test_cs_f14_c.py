# -*- coding: utf-8 -*-
"""cs_f14 · 失败测丙（hold_svc 占用锁 + 两席并发争用）。

红相（改动前）：没有占用锁，两席同时给延苗柜04 占两条廊道，两个写口
各自成功、占用键各写一次，双占都留下（并发下唯一约束也无人钉住）。

验收（转绿后）：
- hold_svc.occupation_lock 提供同箱互斥锁（同箱同一把、异箱不同把），
  持锁期间另一线程必须等待；
- 两个线程用 Barrier 同时为延苗柜04 占 L-F14A / L-F14B：
  恰好一席成功、一席收到 OccupationRefused；
- lane_occupation 正式键只有获胜廊一行；occupation_shadow 恰有一条
  第二廊「拒占·双廊戳」影子；对账 summary 与之一致。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from db import connect  # noqa: E402
from services import hold_svc, intake_svc, lane_svc  # noqa: E402

BOX = "延苗柜04"
LANE_A = "L-F14A"
LANE_B = "L-F14B"


def test_c_occupation_lock_is_per_box_and_mutually_exclusive():
    lock_a1 = hold_svc.occupation_lock(BOX)
    lock_a2 = hold_svc.occupation_lock(BOX)
    assert lock_a1 is lock_a2, "同一箱必须复用同一把占用锁"
    lock_other = hold_svc.occupation_lock("BOX-OTHER-9")
    assert lock_other is not lock_a1, "不同箱的占用锁不得互相阻塞"

    entered = threading.Event()
    release = threading.Event()
    contender_got = threading.Event()

    def holder():
        with hold_svc.occupation_lock_ctx(BOX):
            entered.set()
            release.wait(timeout=5)

    def contender():
        with hold_svc.occupation_lock_ctx(BOX):
            contender_got.set()

    t_hold = threading.Thread(target=holder, name="seat-hold")
    t_contend = threading.Thread(target=contender, name="seat-contend")
    t_hold.start()
    assert entered.wait(timeout=5)
    t_contend.start()
    assert not contender_got.wait(timeout=0.3), "持锁期间同箱第二席不得进入临界区"
    release.set()
    t_hold.join(timeout=5)
    t_contend.join(timeout=5)
    assert not t_hold.is_alive() and not t_contend.is_alive()
    assert contender_got.is_set(), "锁释放后竞争席必须能获得锁"


def _make_lanes():
    lane_svc.create_item(
        {"lane_code": LANE_A, "zone_name": "延苗甲廊", "temp_set_c": 4.0,
         "status": "启用", "note": "争用甲"}, "dispatcher")
    lane_svc.create_item(
        {"lane_code": LANE_B, "zone_name": "延苗乙廊", "temp_set_c": 6.0,
         "status": "启用", "note": "争用乙"}, "dispatcher")


def test_c_two_seats_concurrent_dual_lane_exactly_one_wins(f14_db):
    _make_lanes()
    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, str, object]] = []
    outcomes_lock = threading.Lock()

    def seat(lane_code: str, lot_no: str, seat_name: str):
        barrier.wait(timeout=10)
        try:
            item = intake_svc.create_item({
                "lot_no": lot_no,
                "box_code": BOX,
                "lane_code": lane_code,
                "product_sku": "SKU-YM-04",
                "qty": 24,
                "status": "正式收货",
            }, seat_name)
            with outcomes_lock:
                outcomes.append(("ok", lane_code, item))
        except Exception as exc:  # noqa: BLE001
            with outcomes_lock:
                outcomes.append(("refused", lane_code, exc))

    t1 = threading.Thread(target=seat, args=(LANE_A, "LOT-F14-C-A", "席甲"), name="seat-A")
    t2 = threading.Thread(target=seat, args=(LANE_B, "LOT-F14-C-B", "席乙"), name="seat-B")
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert not t1.is_alive() and not t2.is_alive(), "并发占用线程超时未结束"

    oks = [o for o in outcomes if o[0] == "ok"]
    refused = [o for o in outcomes if o[0] == "refused"]
    assert len(outcomes) == 2, f"两席都必须有结局，实际 {outcomes}"
    assert len(oks) == 1, f"争用下只能有一席占成功：{[o[2] for o in outcomes]}"
    assert len(refused) == 1, f"另一席必须被拒：{[o[2] for o in outcomes]}"
    assert isinstance(refused[0][2], intake_svc.OccupationRefused)
    won_lane = oks[0][1]
    lost_lane = refused[0][1]
    assert {won_lane, lost_lane} == {LANE_A, LANE_B}

    with connect() as conn:
        occ = conn.execute(
            "SELECT lane_code FROM lane_occupation WHERE box_code=? AND status='占用中'",
            (BOX,)).fetchall()
        assert [r["lane_code"] for r in occ] == [won_lane], "正式占用键双占残留"
        shadows = conn.execute(
            "SELECT lane_code, result, stamp FROM occupation_shadow "
            "WHERE box_code=? AND result='拒占'", (BOX,)).fetchall()
        assert len(shadows) == 1
        assert shadows[0]["lane_code"] == lost_lane
        assert shadows[0]["stamp"] == "双廊戳"
        lots = conn.execute(
            "SELECT lane_code FROM intake_lot WHERE box_code=? ORDER BY id", (BOX,)).fetchall()
        assert [r["lane_code"] for r in lots] == [won_lane]

    rec = lane_svc.reconcile_occupations(BOX)
    assert rec["summary"]["official_occupations"] == 1
    assert rec["summary"]["dual_lane_refusals"] == 1
    assert rec["reconciled"] is True
