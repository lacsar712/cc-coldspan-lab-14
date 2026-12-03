# -*- coding: utf-8 -*-
"""冷链跨段 · 廊道名册服务。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def _row(r: Any) -> dict[str, Any]:
    return dict(r)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM lane_zone ORDER BY id DESC LIMIT ?", (limit,))
        return [_row(x) for x in cur.fetchall()]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM lane_zone WHERE id=?", (item_id,)).fetchone()
        return _row(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '停用')
    data.setdefault("note", '')
    if data.get("lane_code") in (None, ""):
        raise ValueError("lane_code不能为空")
    if data.get("zone_name") in (None, ""):
        raise ValueError("zone_name不能为空")
    if data.get("temp_set_c") in (None, ""):
        raise ValueError("temp_set_c不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["temp_set_c"] = float(data["temp_set_c"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    cols = ['lane_code', 'zone_name', 'temp_set_c', 'status', 'note', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    with connect() as conn:
        cur = conn.execute("INSERT INTO lane_zone (lane_code, zone_name, temp_set_c, status, note, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", values)
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("lane_zone", item_id, "create", "廊道名册写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("lane_zone", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute("UPDATE lane_zone SET status=?, updated_at=? WHERE id=?", (status, now_iso(), item_id))
        conn.commit()
    audit("lane_zone", item_id, "status", transition_note("lane_zone", str(old.get("status")), status), actor)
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
    return {"title": "廊道名册", "total": len(rows), "by_status": by_status}


def assert_business_note() -> str:
    return "廊道名册写口归属本服务；跨表联检须显式调用邻服务，禁止单点冒充齐套。"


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
        "service": "lane_svc.py",
        "title": "廊道名册",
        "table": "lane_zone",
        "summary": summarize(),
        "risks": list_open_risks(),
        "note": assert_business_note(),
    }


def checklist_item_01() -> str:
    """值班检查项 1：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查1: total={s['total']} status={s['by_status']}"

def checklist_item_02() -> str:
    """值班检查项 2：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查2: total={s['total']} status={s['by_status']}"

def checklist_item_03() -> str:
    """值班检查项 3：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查3: total={s['total']} status={s['by_status']}"

def checklist_item_04() -> str:
    """值班检查项 4：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查4: total={s['total']} status={s['by_status']}"

def checklist_item_05() -> str:
    """值班检查项 5：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查5: total={s['total']} status={s['by_status']}"

def checklist_item_06() -> str:
    """值班检查项 6：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查6: total={s['total']} status={s['by_status']}"

def checklist_item_07() -> str:
    """值班检查项 7：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查7: total={s['total']} status={s['by_status']}"

def checklist_item_08() -> str:
    """值班检查项 8：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查8: total={s['total']} status={s['by_status']}"

def checklist_item_09() -> str:
    """值班检查项 9：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查9: total={s['total']} status={s['by_status']}"

def checklist_item_10() -> str:
    """值班检查项 10：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查10: total={s['total']} status={s['by_status']}"

def checklist_item_11() -> str:
    """值班检查项 11：廊道名册台账与邻表对照。"""
    s = summarize()
    return f"廊道名册检查11: total={s['total']} status={s['by_status']}"


# ==== cs_f14 · 廊道边：正式占用集合 × 中转旁路影子 联查对账 ====
def _normalize_official_edge(r: Any) -> dict[str, Any]:
    return {
        "edge_id": f"OCC-{r['id']}",
        "track": "正式集合",
        "box_code": r["box_code"],
        "lane_code": r["lane_code"],
        "lane_name": r["lane_name"] or r["lane_code"],
        "lane_status": r["lane_status"],
        "state": "占上",
        "stamp": "单廊戳",
        "result": r["status"],
        "refuse_reason": None,
        "official_lane_code": r["lane_code"],
        "fingerprint": r["occ_key"],
        "actor": r["actor"],
        "created_at": r["created_at"],
    }


def _normalize_shadow_edge(r: Any) -> dict[str, Any]:
    return {
        "edge_id": f"SHD-{r['id']}",
        "track": r["track"] or "中转旁路",
        "box_code": r["box_code"],
        "lane_code": r["lane_code"],
        "lane_name": r["lane_name"] or r["lane_code"],
        "lane_status": r["lane_status"],
        "state": r["result"],
        "stamp": r["stamp"],
        "result": r["result"],
        "refuse_reason": r["refuse_reason"],
        "official_lane_code": r["official_lane_code"],
        "fingerprint": r["fingerprint"],
        "actor": r["actor"],
        "created_at": r["created_at"],
    }


def list_occupation_edges(
    box_code: str | None = None,
    lane_code: str | None = None,
) -> list[dict[str, Any]]:
    """廊道占用边：联查正式占用轨与中转旁路指纹轨，归一为同构边行。

    这是「占用列表 / 对账」的唯一联查读口：被拒的第二廊道以影子边
    （state=拒占、stamp=双廊戳、带拒因）出现在结果里，不会被正式集合
    折叠漏掉。
    """
    box = str(box_code or "").strip() or None
    lane = str(lane_code or "").strip() or None
    edges: list[dict[str, Any]] = []
    with connect() as conn:
        sql_occ = (
            "SELECT o.id, o.occ_key, o.box_code, o.lane_code, o.lane_name, "
            "o.status, o.actor, o.created_at, l.zone_name AS lane_name_join, "
            "l.status AS lane_status "
            "FROM lane_occupation o LEFT JOIN lane_zone l ON l.lane_code = o.lane_code "
            "WHERE o.status = '占用中'"
        )
        params: list[Any] = []
        if box:
            sql_occ += " AND o.box_code = ?"
            params.append(box)
        if lane:
            sql_occ += " AND o.lane_code = ?"
            params.append(lane)
        sql_occ += " ORDER BY o.id ASC"
        for r in conn.execute(sql_occ, params).fetchall():
            d = dict(r)
            if not d.get("lane_name"):
                d["lane_name"] = d.get("lane_name_join")
            edges.append(_normalize_official_edge(d))

        sql_shd = (
            "SELECT s.id, s.fingerprint, s.box_code, s.lane_code, s.lane_name, "
            "s.official_lane_code, s.stamp, s.track, s.result, s.refuse_reason, "
            "s.actor, s.created_at, l.zone_name AS lane_name_join, "
            "l.status AS lane_status "
            "FROM occupation_shadow s LEFT JOIN lane_zone l ON l.lane_code = s.lane_code "
            "WHERE 1=1"
        )
        sparams: list[Any] = []
        if box:
            sql_shd += " AND s.box_code = ?"
            sparams.append(box)
        if lane:
            sql_shd += " AND s.lane_code = ?"
            sparams.append(lane)
        sql_shd += " ORDER BY s.id ASC"
        for r in conn.execute(sql_shd, sparams).fetchall():
            d = dict(r)
            if not d.get("lane_name"):
                d["lane_name"] = d.get("lane_name_join")
            edges.append(_normalize_shadow_edge(d))
    edges.sort(key=lambda e: (str(e.get("created_at") or ""), str(e["edge_id"])))
    return edges


def reconcile_occupations(box_code: str | None = None) -> dict[str, Any]:
    """占用边对账：正式集合 × 旁路影子同事务双写后的联查核对。

    验收点：同一箱的第二廊道拒占行必须可见（second_lane_rows_visible），
    正式集合中同一箱至多一条廊（official_multi_lane_boxes 必须为空）。
    """
    edges = list_occupation_edges(box_code)
    official = [e for e in edges if e["track"] == "正式集合"]
    shadow = [e for e in edges if e["track"] == "中转旁路"]
    refused = [e for e in shadow if e.get("state") == "拒占"]
    accepted_fps = [e for e in shadow if e.get("state") == "占上"]

    official_lanes_by_box: dict[str, set[str]] = {}
    for e in official:
        official_lanes_by_box.setdefault(e["box_code"], set()).add(e["lane_code"])
    multi = sorted({b for b, lanes in official_lanes_by_box.items() if len(lanes) > 1})
    dual_boxes = sorted({e["box_code"] for e in refused})

    reconciled = not multi and all(e.get("refuse_reason") for e in refused)
    return {
        "box_code": box_code,
        "rows": edges,
        "official_set": official,
        "shadow_ledger": shadow,
        "second_lane_rows": refused,
        "summary": {
            "edge_rows": len(edges),
            "official_occupations": len(official),
            "shadow_rows": len(shadow),
            "accepted_fingerprints": len(accepted_fps),
            "dual_lane_refusals": len(refused),
            "second_lane_rows_visible": len(refused),
            "dual_lane_boxes": dual_boxes,
            "official_multi_lane_boxes": multi,
        },
        "reconciled": reconciled,
        "note": "同事务双写两轨；对账联查正式集合与旁路指纹集，第二廊影子带拒因不得漏行",
    }


def lane_edge_detail(lane_code: str) -> dict[str, Any]:
    """打开某条廊道详情：名册行 + 该廊全部占用边（含第二廊拒因影子）。"""
    code = str(lane_code or "").strip()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM lane_zone WHERE lane_code=?", (code,)).fetchone()
        lane = dict(row) if row else None
    edges = list_occupation_edges(lane_code=code)
    return {
        "lane": lane,
        "edges": edges,
        "official": [e for e in edges if e["track"] == "正式集合"],
        "shadows": [e for e in edges if e["track"] == "中转旁路"],
    }


def lane_occupancy_lights() -> list[dict[str, Any]]:
    """廊道名册亮灯：每条廊的正式占用箱与双廊戳争用标记。"""
    rec = reconcile_occupations()
    lights: dict[str, dict[str, Any]] = {}
    with connect() as conn:
        lanes = conn.execute("SELECT * FROM lane_zone ORDER BY id ASC").fetchall()
        for r in lanes:
            d = dict(r)
            lights[d["lane_code"]] = {
                "lane_code": d["lane_code"],
                "zone_name": d["zone_name"],
                "lane_status": d["status"],
                "occupied": False,
                "official_boxes": [],
                "dual_attempt": False,
                "refused_rows": [],
            }
    for e in rec["rows"]:
        light = lights.setdefault(e["lane_code"], {
            "lane_code": e["lane_code"], "zone_name": e["lane_name"],
            "lane_status": e.get("lane_status"), "occupied": False,
            "official_boxes": [], "dual_attempt": False, "refused_rows": [],
        })
        if e["track"] == "正式集合" and e["state"] == "占上":
            light["occupied"] = True
            if e["box_code"] not in light["official_boxes"]:
                light["official_boxes"].append(e["box_code"])
        if e["state"] == "拒占" and e.get("stamp") == "双廊戳":
            light["dual_attempt"] = True
            light["refused_rows"].append(e)
    return list(lights.values())
