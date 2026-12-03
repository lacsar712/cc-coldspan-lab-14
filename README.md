# cc-coldspan-lab · 冷链跨段中转台

其他垂类 · 冷链药品中转合规。

- 后端：Litestar + Uvicorn + SQLite  
- 前端：多 HTML 真翻页 + 右侧冰青抽屉  
- 端口：**13100**  
- 账号：`dispatcher` / `coldspan`（写）或 `observer` / `coldspan`（只读）

## 主链八页

廊道名册 → 到件收货 → 记录仪绑箱 → 超温事件 → 扣留匣 → 放行证 → 路段铅封 → 交班贯验

跨表联检读口走 `/api/linkage/*` 与页面「跨表联检」面板，禁止单点冒充齐套。

## 本地

```powershell
cd claude-workspace\scripts
python _smoke_lab_access.py --dir ..\cc-coldspan-lab --keep-up
# http://127.0.0.1:13100/login
```

## cs_f14 · 同箱双廊道占用（双写两轨修复）

同一箱（如 `延苗柜04`）只允许在正式集合中占用一条廊道；试图占进第二条廊道时就地拒回，并把第二廊的影子记入中转旁路账册，占用列表与对账补出被漏的第二行而不是藏起它。

- 正式轨道 `lane_occupation`：单廊占用键 `OCC:<箱号>` 钉进冷链快照表，`occ_key` 与 `box_code` 双 UNIQUE 硬兜底，同箱活跃占用至多一条廊。
- 旁路轨道 `occupation_shadow`：第二廊尝试同事务落账，指纹 `FP-*` UNIQUE，盖 `双廊戳 / 拒占` 并写中文拒因（含「第二廊道」）；首占成功另写 `单廊戳 / 占上` 指纹。
- 三层各负其责：`services/intake_svc.py`（占用写口、双写事务、`OccupationRefused`）、`services/hold_svc.py`（按箱 `occupation_lock` 串行化 check-then-insert，UNIQUE 冲突转拒占影子）、`services/lane_svc.py`（两轨联查占用边、对账、名册亮灯、廊道详情）。
- 读口：`GET /api/occupations?box=&lane=`、`GET /api/occupation-reconcile`、`GET /api/lane-edges/{lane_code}`、`GET /api/lane-lights`；前端「到件收货」的廊道占用册面板与「廊道名册」的占用边亮灯面板消费这些读口。
- 范围约束：仅拒绝同箱占进**不同的第二条廊道**；同廊重复提交幂等返回，其余页面与主链流程不变；不新打路段铅封、不改绑记录仪、不重锁扣留匣。

验证（TDD 三红先行）：

```bash
pytest tests/test_cs_f14_a.py tests/test_cs_f14_b.py tests/test_cs_f14_c.py -v
pytest tests/ -q
python race_cs_14.py            # 真实 uvicorn + Barrier 双席并发；--mode service 直打服务
```

`race_cs_14.py` 退出码 0 且末行打印 `RACE_CS_14_RESULT=PASS` 表示：两席恰一成一拒、正式占用仅获胜廊、第二廊拒占影子与对账第二行可见、第二廊详情可开、铅封/记录仪/扣留匣对该箱零新增。
