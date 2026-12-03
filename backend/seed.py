# -*- coding: utf-8 -*-
"""Seed sample cold-chain lots for 冷链跨段."""
from __future__ import annotations

from db import connect, ensure_db, now_iso


def _seed_occupation_tracks(conn, ts: str, boxes, lane_names: dict[str, str]) -> None:
    """cs_f14：为种子到件箱补正式占用轨（一箱一廊单键）与旁路指纹轨。"""
    for box, lane in boxes:
        lane_name = lane_names.get(lane, lane)
        conn.execute(
            "INSERT INTO lane_occupation"
            "(occ_key, box_code, lane_code, lane_name, status, track, actor, source, "
            "created_at, updated_at) VALUES (?,?,?,?, '占用中','正式集合','seed','seed',?,?)",
            (f"OCC:{box}", box, lane, lane_name, ts, ts),
        )
        conn.execute(
            "INSERT INTO occupation_shadow"
            "(fingerprint, box_code, lane_code, lane_name, official_lane_code, stamp, "
            "track, result, refuse_reason, actor, created_at) "
            "VALUES (?,?,?,?,?, '单廊戳','中转旁路','占上', ?, 'seed', ?)",
            (
                f"FP-SEED-{box}-{lane}", box, lane, lane_name, lane,
                "种子数据：单廊占用键已钉入冷链快照正式集合", ts,
            ),
        )


def _backfill_occupation_tracks(conn, ts: str) -> None:
    """旧库升级：为已有到件箱幂等补钉单廊占用键与指纹轨。"""
    rows = conn.execute(
        "SELECT DISTINCT i.box_code AS box_code, i.lane_code AS lane_code, "
        "l.zone_name AS lane_name FROM intake_lot i "
        "LEFT JOIN lane_zone l ON l.lane_code = i.lane_code "
        "WHERE NOT EXISTS (SELECT 1 FROM lane_occupation o "
        "WHERE o.box_code = i.box_code AND o.status = '占用中')"
    ).fetchall()
    for r in rows:
        lane_name = r["lane_name"] or r["lane_code"]
        conn.execute(
            "INSERT INTO lane_occupation"
            "(occ_key, box_code, lane_code, lane_name, status, track, actor, source, "
            "created_at, updated_at) VALUES (?,?,?,?, '占用中','正式集合','seed','backfill',?,?)",
            (f"OCC:{r['box_code']}", r["box_code"], r["lane_code"], lane_name, ts, ts),
        )
        conn.execute(
            "INSERT INTO occupation_shadow"
            "(fingerprint, box_code, lane_code, lane_name, official_lane_code, stamp, "
            "track, result, refuse_reason, actor, created_at) "
            "VALUES (?,?,?,?,?, '单廊戳','中转旁路','占上', ?, 'seed', ?)",
            (
                f"FP-BF-{r['box_code']}-{r['lane_code']}-{ts}", r["box_code"],
                r["lane_code"], lane_name, r["lane_code"],
                "旧库回填：单廊占用键已钉入冷链快照正式集合", ts,
            ),
        )


def seed_data() -> None:
    ensure_db()
    with connect() as conn:
        n = conn.execute("SELECT COUNT(*) AS c FROM lane_zone").fetchone()["c"]
        ts = now_iso()
        if n:
            _backfill_occupation_tracks(conn, ts)
            conn.commit()
            return
        lanes = [
            ("L-A2", "A2冷冻廊", -20.0, "启用", "疫苗主廊"),
            ("L-B5", "B5冷藏廊", 2.0, "启用", "普通冷藏"),
            ("L-C1", "C1停用廊", 5.0, "停用", "检修中"),
            ("L-D9", "D9深冷廊", -70.0, "启用", "超低温"),
            ("L-E3", "E3过渡廊", 8.0, "启用", "短驳"),
        ]
        for code, name, temp, st, note in lanes:
            conn.execute(
                "INSERT INTO lane_zone(lane_code, zone_name, temp_set_c, status, note, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (code, name, temp, st, note, ts, ts),
            )
        boxes = [
            ("BOX-海岚01", "L-A2", "SKU-VAX-9", 120, "正式收货", "LOG-9001"),
            ("BOX-远航18", "L-B5", "SKU-VAX-2", 80, "影收", "LOG-9002"),
            ("BOX-浙甬7", "L-D9", "SKU-VAX-U70", 40, "正式收货", "LOG-9003"),
            ("BOX-霜桥3", "L-E3", "SKU-VAX-T", 60, "正式收货", None),
            ("BOX-冰港9", "L-A2", "SKU-VAX-9", 90, "正式收货", "LOG-9005"),
            ("BOX-寒汀2", "L-B5", "SKU-VAX-2", 50, "影收", None),
        ]
        for i, (box, lane, sku, qty, st, logger) in enumerate(boxes, 1):
            conn.execute(
                "INSERT INTO intake_lot(lot_no, box_code, lane_code, product_sku, qty, status, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"LOT-{i:03d}", box, lane, sku, qty, st, "seed", ts, ts),
            )
            if logger:
                conn.execute(
                    "INSERT INTO logger_bind(box_code, logger_no, status, bound_at, unbound_at, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (box, logger, "有效", ts, None, "seed", ts, ts),
                )
        # open excursion for one box (差一步违规料)
        conn.execute(
            "INSERT INTO excursion(box_code, peak_c, threshold_c, status, opened_at, closed_at, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("BOX-霜桥3", 12.5, 8.0, "未关", ts, None, "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO hold_box(box_code, reason, status, placed_at, released_at, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("BOX-寒汀2", "到件温区可疑", "扣留中", ts, None, "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO release_cert(cert_no, box_code, cert_kind, status, issued_at, void_reason, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("RC-DRAFT-01", "BOX-远航18", "草案", "草案", None, None, "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO release_cert(cert_no, box_code, cert_kind, status, issued_at, void_reason, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("RC-FORM-01", "BOX-海岚01", "正式", "正式", ts, None, "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO route_seal(seal_no, box_code, route_seg, status, sealed_at, broken_at, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("SEAL-1001", "BOX-海岚01", "仓A→站北", "完好", ts, None, "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO route_seal(seal_no, box_code, route_seg, status, sealed_at, broken_at, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("SEAL-1002", "BOX-浙甬7", "仓D→站东", "断封", ts, ts, "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO handoff_survey(survey_no, box_code, kit_light, status, concluded_at, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("SV-01", "BOX-海岚01", "齐套", "已贯验", ts, "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO handoff_survey(survey_no, box_code, kit_light, status, concluded_at, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("SV-02", "BOX-霜桥3", "未齐", "待贯验", None, "seed", ts, ts),
        )
        lane_names = {code: name for code, name, _temp, _st, _note in lanes}
        _seed_occupation_tracks(conn, ts, [(b[0], b[1]) for b in boxes], lane_names)
        conn.commit()
