# -*- coding: utf-8 -*-
"""冷链跨段 · 到件收货服务。"""
from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from db import audit, connect, now_iso
from services import hold_svc


def _row(r: Any) -> dict[str, Any]:
    return dict(r)


# ==== cs_f14 · 收货口同箱双廊道占用写口 ====
class OccupationRefused(ValueError):
    """同箱试图占第二条廊道时的业务拒绝（路由层按 ValueError 转 400）。

    拒绝发生时，第二廊道的影子已在同一占廊事务内写入中转旁路账册，
    对账与占用详情都能读到拒因，而正式占用集合仍只有被选的一条廊。
    """

    def __init__(
        self,
        message: str,
        *,
        box_code: str,
        lane_code: str,
        official_lane_code: str,
        shadow: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.box_code = box_code
        self.lane_code = lane_code
        self.official_lane_code = official_lane_code
        self.shadow = shadow


def dual_lane_refusal_reason(
    box_code: str,
    first_lane_code: str,
    first_lane_name: str,
    second_lane_code: str,
    second_lane_name: str,
) -> str:
    return (
        f"同箱不得双占廊道：{box_code} 已选定第一条廊道 "
        f"{first_lane_code}（{first_lane_name}）；本次试图占用的第二廊道 "
        f"{second_lane_code}（{second_lane_name}）即同箱第二条廊道，占不上；"
        f"正式占用集合只展示被选的一条廊。本次第二廊尝试的影子已记入"
        f"中转旁路账册（双廊戳），占用列表与对账保留第二行及本拒因。"
    )


def _occupation_fingerprint(box_code: str, lane_code: str) -> str:
    return f"FP-{box_code}-{lane_code}-{now_iso()}-{uuid.uuid4().hex[:10]}"


def _insert_shadow(
    conn: sqlite3.Connection,
    *,
    fingerprint: str,
    box_code: str,
    lane_code: str,
    lane_name: str,
    official_lane_code: str,
    stamp: str,
    result: str,
    refuse_reason: str,
    actor: str,
    ts: str,
) -> int:
    cur = conn.execute(
        "INSERT INTO occupation_shadow"
        "(fingerprint, box_code, lane_code, lane_name, official_lane_code, "
        "stamp, track, result, refuse_reason, actor, created_at) "
        "VALUES (?,?,?,?,?,?, '中转旁路', ?, ?, ?, ?)",
        (
            fingerprint, box_code, lane_code, lane_name, official_lane_code,
            stamp, result, refuse_reason, actor, ts,
        ),
    )
    return int(cur.lastrowid)


def occupy_lane(
    *,
    box_code: str,
    lane_code: str,
    actor: str,
    source: str = "收货口",
) -> dict[str, Any]:
    """收货口占廊写口（本段唯一的同箱占廊入口）。

    工程形态（cs_f14 敲定）：
    1. 单廊占用键 ``OCC:<box>`` 钉进冷链快照正式表 ``lane_occupation``，
       ``box_code`` 与 ``occ_key`` 双 UNIQUE —— 同箱正式集合只许一条廊；
    2. 占廊临界区走 ``hold_svc.occupation_lock``（同箱互斥），并发两席
       也只有一席能完成 check-then-insert，UNIQUE 约束再兜底；
    3. 每次占廊在同一连接/事务内双写两轨：正式键 + ``occupation_shadow``
       旁路指纹集；首次为「单廊戳/占上」，同箱第二廊为「双廊戳/拒占」
       并带中文拒因，影子落账后抛 ``OccupationRefused``；
    4. 同廊重复提交幂等返回既有正式占用，不新增键、不制造双占。
    """
    box = str(box_code or "").strip()
    lane = str(lane_code or "").strip()
    actor = str(actor or "unknown")
    source = str(source or "收货口")
    if not box:
        raise ValueError("box_code不能为空")
    if not lane:
        raise ValueError("lane_code不能为空")

    with hold_svc.occupation_lock_ctx(box):
        with connect() as conn:
            lane_row = conn.execute(
                "SELECT lane_code, zone_name, status FROM lane_zone WHERE lane_code=?",
                (lane,),
            ).fetchone()
            if lane_row is None:
                raise ValueError(f"廊道 {lane} 不在廊道名册，无法为 {box} 占廊")
            lane_name = str(lane_row["zone_name"] or lane)
            ts = now_iso()

            existing = conn.execute(
                "SELECT * FROM lane_occupation WHERE box_code=? AND status='占用中' "
                "ORDER BY id DESC LIMIT 1",
                (box,),
            ).fetchone()

            # 同廊重复请求：幂等，不重复钉键
            if existing is not None and existing["lane_code"] == lane:
                return {
                    "accepted": True,
                    "idempotent": True,
                    "occupation": dict(existing),
                    "shadow": None,
                    "reason": None,
                }

            # 同箱已有另一条廊的正式占用 → 第二廊拒绝，影子先落账再拒
            if existing is not None:
                first_code = str(existing["lane_code"])
                first_name = str(existing["lane_name"] or first_code)
                reason = dual_lane_refusal_reason(
                    box, first_code, first_name, lane, lane_name)
                fp = _occupation_fingerprint(box, lane)
                shadow_id = _insert_shadow(
                    conn, fingerprint=fp, box_code=box, lane_code=lane,
                    lane_name=lane_name, official_lane_code=first_code,
                    stamp="双廊戳", result="拒占", refuse_reason=reason,
                    actor=actor, ts=ts,
                )
                conn.commit()
                shadow = dict(conn.execute(
                    "SELECT * FROM occupation_shadow WHERE id=?", (shadow_id,)
                ).fetchone())
                audit("occupation_shadow", shadow_id, "dual_lane_refused", reason, actor)
                raise OccupationRefused(
                    reason, box_code=box, lane_code=lane,
                    official_lane_code=first_code, shadow=shadow,
                )

            # 首次占廊：钉单廊占用键（UNIQUE 兜底并发），同事务双写旁路指纹轨
            occ_key = f"OCC:{box}"
            try:
                cur_occ = conn.execute(
                    "INSERT INTO lane_occupation"
                    "(occ_key, box_code, lane_code, lane_name, status, track, "
                    "actor, source, created_at, updated_at) "
                    "VALUES (?,?,?,?, '占用中','正式集合', ?,?,?,?)",
                    (occ_key, box, lane, lane_name, actor, source, ts, ts),
                )
            except sqlite3.IntegrityError as exc:
                # 唯一约束失效兜底已不可能双写：锁外竞争时另一席已钉键，
                # 本席改走第二廊拒绝 + 影子落账。
                conn.rollback()
                winner = conn.execute(
                    "SELECT * FROM lane_occupation WHERE box_code=? AND status='占用中' "
                    "ORDER BY id DESC LIMIT 1",
                    (box,),
                ).fetchone()
                if winner is None:
                    raise ValueError(f"占用键冲突且读不到 {box} 的正式占用") from exc
                first_code = str(winner["lane_code"])
                first_name = str(winner["lane_name"] or first_code)
                reason = dual_lane_refusal_reason(
                    box, first_code, first_name, lane, lane_name)
                fp = _occupation_fingerprint(box, lane)
                shadow_id = _insert_shadow(
                    conn, fingerprint=fp, box_code=box, lane_code=lane,
                    lane_name=lane_name, official_lane_code=first_code,
                    stamp="双廊戳", result="拒占", refuse_reason=reason,
                    actor=actor, ts=now_iso(),
                )
                conn.commit()
                shadow = dict(conn.execute(
                    "SELECT * FROM occupation_shadow WHERE id=?", (shadow_id,)
                ).fetchone())
                audit("occupation_shadow", shadow_id, "dual_lane_refused", reason, actor)
                raise OccupationRefused(
                    reason, box_code=box, lane_code=lane,
                    official_lane_code=first_code, shadow=shadow,
                ) from exc

            occ_id = int(cur_occ.lastrowid)
            fp = _occupation_fingerprint(box, lane)
            _insert_shadow(
                conn, fingerprint=fp, box_code=box, lane_code=lane,
                lane_name=lane_name, official_lane_code=lane,
                stamp="单廊戳", result="占上",
                refuse_reason="首次占廊：单廊占用键已钉入冷链快照正式集合",
                actor=actor, ts=ts,
            )
            conn.commit()
            occupation = dict(conn.execute(
                "SELECT * FROM lane_occupation WHERE id=?", (occ_id,)
            ).fetchone())
            shadow = dict(conn.execute(
                "SELECT * FROM occupation_shadow WHERE fingerprint=?", (fp,)
            ).fetchone())

        audit(
            "lane_occupation", occ_id, "occupy",
            f"{box} 占第一条廊道 {lane}（{lane_name}）；单廊占用键 {occ_key} 钉入冷链快照，"
            f"正式集合与旁路指纹轨同事务双写",
            actor,
        )
        return {
            "accepted": True,
            "idempotent": False,
            "occupation": occupation,
            "shadow": shadow,
            "reason": None,
        }


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM intake_lot ORDER BY id DESC LIMIT ?", (limit,))
        return [_row(x) for x in cur.fetchall()]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM intake_lot WHERE id=?", (item_id,)).fetchone()
        return _row(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '影收')
    if data.get("lot_no") in (None, ""):
        raise ValueError("lot_no不能为空")
    if data.get("box_code") in (None, ""):
        raise ValueError("box_code不能为空")
    if data.get("lane_code") in (None, ""):
        raise ValueError("lane_code不能为空")
    if data.get("product_sku") in (None, ""):
        raise ValueError("product_sku不能为空")
    if data.get("qty") in (None, ""):
        raise ValueError("qty不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["qty"] = int(data["qty"])
    data["actor"] = actor
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    # cs_f14：收货口写口先过同箱单廊占用关——第二廊道在此被拒（含影子落账），
    # 拒绝时不会写入 intake_lot 正式收货台账。
    occupy = occupy_lane(
        box_code=str(data["box_code"]),
        lane_code=str(data["lane_code"]),
        actor=actor,
        source="收货口",
    )
    cols = ['lot_no', 'box_code', 'lane_code', 'product_sku', 'qty', 'status', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    with connect() as conn:
        cur = conn.execute("INSERT INTO intake_lot (lot_no, box_code, lane_code, product_sku, qty, status, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("intake_lot", item_id, "create", "到件收货写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    item["occupation"] = occupy.get("occupation")
    item["occupation_idempotent"] = bool(occupy.get("idempotent"))
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("intake_lot", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute("UPDATE intake_lot SET status=?, updated_at=? WHERE id=?", (status, now_iso(), item_id))
        conn.commit()
    audit("intake_lot", item_id, "status", transition_note("intake_lot", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by_status: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by_status[st] = by_status.get(st, 0) + 1
    return {"title": "到件收货", "total": len(rows), "by_status": by_status}


def assert_business_note() -> str:
    return "到件收货写口归属本服务；跨表联检须显式调用邻服务，禁止单点冒充齐套。"


def cross_check_notes(box_code: str) -> dict[str, Any]:
    with connect() as conn:
        binds = conn.execute("SELECT logger_no, status FROM logger_bind WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        exc = conn.execute("SELECT peak_c, status FROM excursion WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        holds = conn.execute("SELECT reason, status FROM hold_box WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        seals = conn.execute("SELECT seal_no, status FROM route_seal WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        certs = conn.execute("SELECT cert_no, status FROM release_cert WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
    return {
        "box_code": box_code,
        "loggers": [dict(r) for r in binds],
        "excursions": [dict(r) for r in exc],
        "holds": [dict(r) for r in holds],
        "seals": [dict(r) for r in seals],
        "certs": [dict(r) for r in certs],
        "note": assert_business_note(),
    }


def list_open_risks() -> list[str]:
    risks: list[str] = []
    for row in list_items(300):
        st = str(row.get("status") or "")
        if st in ("停用", "未关", "扣留中", "断封", "影收", "草案", "未齐", "待贯验"):
            risks.append(f"{row.get('id')}:{st}")
    return risks[:50]


def describe_for_page() -> dict[str, Any]:
    return {
        "service": "intake_svc.py",
        "title": "到件收货",
        "table": "intake_lot",
        "summary": summarize(),
        "risks": list_open_risks(),
        "note": assert_business_note(),
    }


def checklist_item_01() -> str:
    """值班检查项 1：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查1: total={s['total']} status={s['by_status']}"

def checklist_item_02() -> str:
    """值班检查项 2：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查2: total={s['total']} status={s['by_status']}"

def checklist_item_03() -> str:
    """值班检查项 3：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查3: total={s['total']} status={s['by_status']}"

def checklist_item_04() -> str:
    """值班检查项 4：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查4: total={s['total']} status={s['by_status']}"

def checklist_item_05() -> str:
    """值班检查项 5：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查5: total={s['total']} status={s['by_status']}"

def checklist_item_06() -> str:
    """值班检查项 6：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查6: total={s['total']} status={s['by_status']}"

def checklist_item_07() -> str:
    """值班检查项 7：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查7: total={s['total']} status={s['by_status']}"

def checklist_item_08() -> str:
    """值班检查项 8：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查8: total={s['total']} status={s['by_status']}"

def checklist_item_09() -> str:
    """值班检查项 9：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查9: total={s['total']} status={s['by_status']}"

def checklist_item_10() -> str:
    """值班检查项 10：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查10: total={s['total']} status={s['by_status']}"

def checklist_item_11() -> str:
    """值班检查项 11：到件收货台账与邻表对照。"""
    s = summarize()
    return f"到件收货检查11: total={s['total']} status={s['by_status']}"
