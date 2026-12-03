#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_cs_14 · 延苗柜04 同箱双廊道占用 · 两席并发双请求竞速脚本。

默认模式（http）：
  1. 用临时 COLDSPAN_DATA 自启一个 uvicorn 服务（干净库 + seed）；
  2. dispatcher 登录，建好 RACE-14A / RACE-14B 两条启用廊道；
  3. 两个线程用 Barrier 同时向 POST /api/intake 发出延苗柜04 的占廊请求
     （一席占 A 廊、一席占 B 廊）——即「两席同时给延苗柜04占廊道」；
  4. 核验：恰好一席 200、一席 400 且拒因含箱号/第二廊道；
     /api/occupations 与 /api/occupation-reconcile 两轨联查同时见到
     获胜正式边与第二廊「拒占·双廊戳」影子行；第二条廊道详情可读拒因；
     铅封/记录仪/扣留匣对延苗柜04 零新增。
  5. 打印中文核验报告，全部成立退出 0，否则退出 1。

用法：
  python scripts/race_cs_14.py                 # 自启服务跑 HTTP 竞速
  python scripts/race_cs_14.py --mode service  # 不起服务，进程内线程直打服务层
  python scripts/race_cs_14.py --url http://127.0.0.1:13100
                                               # 打已有服务（需干净/可重复环境）
环境：
  CS14_RACE_PYTHON  指定自启服务使用的 Python 解释器（须装好 litestar/uvicorn）
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

BOX = "延苗柜04"
LANE_A = "RACE-14A"
LANE_B = "RACE-14B"


class Report:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failures: list[str] = []

    def check(self, ok: bool, label: str, detail: str = "") -> bool:
        mark = "[PASS]" if ok else "[FAIL]"
        line = f"{mark} {label}" + (f" —— {detail}" if detail else "")
        self.lines.append(line)
        print(line)
        if not ok:
            self.failures.append(label)
        return ok

    def out(self, text: str = "") -> None:
        self.lines.append(text)
        print(text)

    def finish(self) -> int:
        verdict = "PASS" if not self.failures else "FAIL"
        banner = f"RACE_CS_14_RESULT={verdict}（{len(self.failures)} 项失败）"
        self.out("=" * 72)
        self.out(banner)
        return 0 if not self.failures else 1


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


def _pick_python() -> str:
    forced = os.environ.get("CS14_RACE_PYTHON")
    candidates = [forced] if forced else []
    candidates += [
        sys.executable,
        "/workspace/.venv/bin/python",
        "/tmp/cs14venv/bin/python",
        "python3",
    ]
    for py in candidates:
        if not py:
            continue
        try:
            r = subprocess.run(
                [py, "-c", "import uvicorn, litestar, itsdangerous"],
                capture_output=True, timeout=15,
            )
            if r.returncode == 0:
                return py
        except (OSError, subprocess.SubprocessError):
            continue
    return sys.executable


def _http_request(opener, method: str, url: str, body: dict | None = None,
                  timeout: float = 20.0):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        status = e.code
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        parsed = {"_raw": raw}
    return status, parsed


def _race_http(base_url: str, rep: Report, box: str, lane_a: str, lane_b: str) -> int:
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    status, login = _http_request(opener, "POST", f"{base_url}/api/login",
                                  {"username": "dispatcher", "password": "coldspan"})
    rep.check(200 <= status < 300 and login.get("ok") is True,
              "dispatcher 登录", f"status={status}")

    for code, name, temp in ((lane_a, "竞速甲廊", 4.0), (lane_b, "竞速乙廊", 6.0)):
        st, _ = _http_request(opener, "POST", f"{base_url}/api/lanes", {
            "lane_code": code, "zone_name": name, "temp_set_c": temp,
            "status": "启用", "note": "race_cs_14 并发争用廊道",
        })
        rep.check(st in (200, 201, 400), f"廊道 {code} 就绪（已存在则容忍）", f"status={st}")

    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, str, int, dict]] = []
    olock = threading.Lock()

    def seat(seat_name: str, lane: str, lot: str):
        barrier.wait(timeout=15)
        st, body = _http_request(
            opener, "POST", f"{base_url}/api/intake",
            {"lot_no": lot, "box_code": box, "lane_code": lane,
             "product_sku": "SKU-RACE-14", "qty": 12, "status": "正式收货"},
            timeout=30,
        )
        with olock:
            outcomes.append((seat_name, lane, st, body))

    t1 = threading.Thread(target=seat, args=("席甲", lane_a, f"RACE-LOT-A-{uuid.uuid4().hex[:6]}"), name="race-seat-A")
    t2 = threading.Thread(target=seat, args=("席乙", lane_b, f"RACE-LOT-B-{uuid.uuid4().hex[:6]}"), name="race-seat-B")
    t0 = time.perf_counter()
    t1.start(); t2.start()
    t1.join(timeout=40); t2.join(timeout=40)
    elapsed = time.perf_counter() - t0
    rep.out(f"两席并发请求完成，耗时 {elapsed:.2f}s；结局：")
    for seat_name, lane, st, body in sorted(outcomes, key=lambda x: x[0]):
        detail = body.get("detail") if isinstance(body, dict) else body
        rep.out(f"  {seat_name} -> {lane}: HTTP {st} {str(detail)[:120]}")

    rep.check(len(outcomes) == 2 and not t1.is_alive() and not t2.is_alive(),
              "两席请求均返回")
    oks = [o for o in outcomes if 200 <= o[2] < 300]
    refused = [o for o in outcomes if o[2] == 400]
    rep.check(len(oks) == 1, "恰好一席占廊成功", f"success={len(oks)}")
    rep.check(len(refused) == 1, "恰好一席被拒（第二廊道占不上）", f"refused={len(refused)}")
    if len(oks) == 1 and len(refused) == 1:
        won_lane = oks[0][1]
        lost_lane = refused[0][1]
        rep.check({won_lane, lost_lane} == {lane_a, lane_b},
                  "胜/负廊道正是两条竞争廊", f"won={won_lane} lost={lost_lane}")
        reason = str(refused[0][3].get("detail") or "")
        rep.check(box in reason and ("第二廊道" in reason or "双占" in reason or "双廊" in reason),
                  "HTTP 400 拒因含箱号与第二廊道语义", reason[:160])
        # 打开落败（第二）廊道详情：名册仍启用，且详情内嵌拒因边
        st, detail_lost = _http_request(
            opener, "GET", f"{base_url}/api/lane-edges/{urllib.parse.quote(lost_lane)}")
        rep.check(st == 200 and detail_lost.get("lane", {}).get("status") == "启用",
                  f"打开第二廊道 {lost_lane} 详情：名册仍启用（第二条亮）", f"status={st}")
        edges_lost = detail_lost.get("edges") or []
        rep.check(any(e.get("state") == "拒占" and e.get("refuse_reason") for e in edges_lost),
                  f"第二廊道 {lost_lane} 详情内嵌拒因占用边")
    else:
        lost_lane = lane_b

    st, occ = _http_request(opener, "GET", f"{base_url}/api/occupations?box={urllib.parse.quote(box)}")
    rep.check(st == 200, "占用列表 /api/occupations 可读", f"status={st}")
    rec = occ.get("reconcile") or {}
    summary = rec.get("summary") or {}
    rep.check(summary.get("official_occupations") == 1,
              "正式占用集合同箱仅一行（单廊占用键）", json.dumps(summary, ensure_ascii=False))
    rep.check(summary.get("dual_lane_refusals") == 1,
              "对账含恰好一条第二廊双廊拒占影子", json.dumps(summary, ensure_ascii=False))
    rows = rec.get("rows") or occ.get("items") or []
    second_rows = [r for r in rows if r.get("lane_code") in (lane_a, lane_b)
                   and r.get("state") == "拒占"]
    rep.check(len(second_rows) == 1 and second_rows[0].get("refuse_reason"),
              "对账/占用列表不再漏掉第二廊那行且带拒因",
              json.dumps([{k: r.get(k) for k in ("lane_code", "state", "stamp", "refuse_reason")}
                          for r in second_rows], ensure_ascii=False)[:240])
    rep.check(rec.get("reconciled") is True and summary.get("official_multi_lane_boxes") == [],
              "对账判定 reconciled 且无同箱多廊正式占用")

    for api, label in (("/api/seals", "路段铅封"), ("/api/loggers", "记录仪绑箱"),
                       ("/api/holds", "扣留匣")):
        st, data = _http_request(opener, "GET", f"{base_url}{api}")
        items = data.get("items") if isinstance(data, dict) else []
        hit = [it for it in items if str(it.get("box_code")) == box]
        rep.check(st == 200 and len(hit) == 0, f"{label} 未为 {box} 新增行", f"hit={len(hit)}")
    return rep.finish()


def _race_service(rep: Report, box: str, lane_a: str, lane_b: str) -> int:
    data_dir = Path(tempfile.mkdtemp(prefix="cs14-race-svc-"))
    os.environ["COLDSPAN_DATA"] = str(data_dir)
    sys.path.insert(0, str(BACKEND))
    from db import connect  # noqa: E402
    from seed import seed_data  # noqa: E402
    from services import intake_svc, lane_svc  # noqa: E402

    seed_data()
    lane_svc.create_item({"lane_code": lane_a, "zone_name": "竞速甲廊", "temp_set_c": 4.0,
                          "status": "启用"}, "race")
    lane_svc.create_item({"lane_code": lane_b, "zone_name": "竞速乙廊", "temp_set_c": 6.0,
                          "status": "启用"}, "race")
    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, str, object]] = []
    olock = threading.Lock()

    def seat(name: str, lane: str, lot: str):
        barrier.wait(timeout=15)
        try:
            item = intake_svc.create_item(
                {"lot_no": lot, "box_code": box, "lane_code": lane,
                 "product_sku": "SKU-RACE-14", "qty": 12, "status": "正式收货"}, name)
            with olock:
                outcomes.append(("ok", lane, item))
        except Exception as exc:  # noqa: BLE001
            with olock:
                outcomes.append(("refused", lane, exc))

    threads = [
        threading.Thread(target=seat, args=("席甲", lane_a, f"RACE-SVC-A-{uuid.uuid4().hex[:6]}")),
        threading.Thread(target=seat, args=("席乙", lane_b, f"RACE-SVC-B-{uuid.uuid4().hex[:6]}")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    oks = [o for o in outcomes if o[0] == "ok"]
    refs = [o for o in outcomes if o[0] == "refused"]
    rep.check(len(oks) == 1 and len(refs) == 1, "服务层两席并发：一胜一拒",
              f"ok={len(oks)} refused={len(refs)}")
    if refs:
        rep.check(isinstance(refs[0][2], intake_svc.OccupationRefused),
                  "败席收到 OccupationRefused", str(refs[0][2])[:160])
    rec = lane_svc.reconcile_occupations(box)
    s = rec["summary"]
    rep.check(s["official_occupations"] == 1 and s["dual_lane_refusals"] == 1,
              "服务层对账：正式 1 行、双廊拒影 1 行", json.dumps(s, ensure_ascii=False))
    with connect() as conn:
        n_occ = conn.execute("SELECT COUNT(*) c FROM lane_occupation WHERE box_code=?", (box,)).fetchone()["c"]
        n_shd = conn.execute("SELECT COUNT(*) c FROM occupation_shadow WHERE box_code=? AND result='拒占'", (box,)).fetchone()["c"]
    rep.check(n_occ == 1 and n_shd == 1, "落库：lane_occupation=1 且拒占影子=1", f"occ={n_occ} shadow={n_shd}")
    return rep.finish()


def _spawn_server(port: int, data_dir: Path, log_path: Path):
    py = _pick_python()
    env = dict(os.environ)
    env["COLDSPAN_DATA"] = str(data_dir)
    env["COLDSPAN_FRONTEND"] = str(FRONTEND)
    env["PYTHONPATH"] = str(BACKEND) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    log_f = open(log_path, "wb")  # noqa: SIM115 - 进程生命周期内保留
    proc = subprocess.Popen(
        [py, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND), env=env, stdout=log_f, stderr=subprocess.STDOUT,
    )
    return proc, log_f


def _wait_ready(base_url: str, timeout: float = 60.0) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/login", timeout=5) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError, ConnectionError):
            time.sleep(0.4)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="cs_f14 延苗柜04 同箱双廊并发竞速")
    parser.add_argument("--mode", choices=("http", "service"), default="http")
    parser.add_argument("--url", default="", help="已有服务地址（http 模式，不自动起服务）")
    parser.add_argument("--box", default=BOX)
    parser.add_argument("--lane-a", default=LANE_A)
    parser.add_argument("--lane-b", default=LANE_B)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)

    rep = Report()
    rep.out("=" * 72)
    rep.out("race_cs_14 · 延苗柜04 同箱双廊道占用 · 两席并发双请求")
    rep.out(f"mode={args.mode} box={args.box} lanes={args.lane_a}/{args.lane_b}")
    rep.out("=" * 72)

    if args.mode == "service":
        return _race_service(rep, args.box, args.lane_a, args.lane_b)

    if args.url:
        base = args.url.rstrip("/")
        if not _wait_ready(base, timeout=10):
            rep.check(False, f"目标服务就绪 {base}", "GET /login 失败")
            return rep.finish()
        return _race_http(base, rep, args.box, args.lane_a, args.lane_b)

    port = args.port or _free_port()
    data_dir = Path(tempfile.mkdtemp(prefix="cs14-race-http-"))
    log_path = data_dir / "server.log"
    rep.out(f"自启服务：127.0.0.1:{port} 数据目录 {data_dir}（解释器 {_pick_python()}）")
    proc, log_f = _spawn_server(port, data_dir, log_path)
    try:
        base = f"http://127.0.0.1:{port}"
        if not _wait_ready(base):
            rep.check(False, "自启 uvicorn 就绪", f"见 {log_path}")
            try:
                rep.out(log_path.read_text(encoding="utf-8", errors="replace")[-3000:])
            except OSError:
                pass
            return rep.finish()
        rep.check(True, "自启 uvicorn /login 200")
        return _race_http(base, rep, args.box, args.lane_a, args.lane_b)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
        log_f.close()


if __name__ == "__main__":
    raise SystemExit(main())
