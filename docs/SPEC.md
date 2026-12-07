# 技术规格说明书（SPEC）

## 1. 系统定位与核心链路

`hydraulic_hose_query` 面向矿山机械液压维修场景，解决英制（JIC 37°、BSPP G 系列、SAE 100R）与公制（DIN M 系列、DN 通径、EN 853/856）接头及胶管混写检索查询的词法清洗、耐压换算、同义改写、矿区时间窗拦截、耦合打分与词典版本生效控制问题。

## 2. 模块 DAG 拓扑与边界约束

```text
M1 hose_fitting_lexer ──┐
                        ├──▶ M3 crimp_syngraph ──┐
M2 pressure_class_norm ─┼──▶ M4 burst_safety_gate┼──▶ M7 hose_trace_journal ──┐
                        └──▶ M5 coupling_scorer  │                             ├──▶ M6 hose_dict_deploy
                                                 └─────────────────────────────┘
```

- 所有跨模块调用仅经 `__init__.py`、`contracts.py` 或 `service.py` 公开接口。
- 严格无环依赖（拓扑序：`M1 -> M2 -> M3 -> M4 -> M5 -> M7 -> M6`）。

### 2.1 急修替代件推荐（M5）

典型链路：M1 分词 → M2 耐压归一 → M3 改写树（携带停用标记，不剪枝）→ M4 矿区停用判定 → M5 替代件排序 → M7 审计。

- **停用等价系列**：矿区停用规则无论写成英制（`SAE100R1AT`/`4SH`）还是公制（`EN853_1SN`/`EN856_4SH`），均经 `pressure_class_norm.pressure_mapper.series_equivalence_key` 归一到同一等价键，命中结果一致。
- **改写分支保留**：M3 束搜索对命中停用的终节点仅标记 `RewriteBranch.suspended=True`，不剪掉分支；穿越停用中间节点的后续分支保留为 `downstream_clue`（后继线索可见），但该分支的扣压权重不得作为任何候选的加分依据。
- **停用门禁**：改写分支与目录 SKU 都必须通过 `BurstSafetyGateService.is_suspended`/`suspended_series`；停用条目进入 `SubstituteResult.excluded`（`SUSPENDED_SERIES`），绝不进入排名。
- **概率归一**：仅对通过门禁的候选做平移 Softmax，`SubstituteResult.candidates` 的 `probability` 之和恒为 1（`decimal_sum_ok`），即使 logit 跨度达 `±500` 也不下溢丢项。
- **换版一致性**：停用时间窗随词典发版/回滚一次性刷新；排名所用的 `edition_id`/`config_hash` 与审计凭证同源，切换后排名与审计同时生效。

## 3. 核心算法与版本生效协议

### 3.1 SQLite WAL 乐观锁与版本广播

- 数据库连接强制启用 `PRAGMA journal_mode=WAL`、`PRAGMA synchronous=NORMAL`、`PRAGMA busy_timeout=5000`。
- 词典发布（`deploy_edition`）与回滚（`rollback_to_edition`）通过 `BEGIN IMMEDIATE` 事务执行 `UPDATE hose_dict_state SET revision = ?, ... WHERE slot_name = 'primary' AND revision = ?`。
- 若 `rowcount != 1`，抛出 `RevisionConflictError`（HTTP `409 Conflict`）并回滚事务。
- 提交成功后对规范化词典载荷计算 SHA-256 `config_hash`，并调用 `fanout_invalidation` 同步刷新 `crimp_syngraph`、`burst_safety_gate` 与 `hose_trace_journal` 内存缓存。

### 3.2 HTTP 与 CLI 契约

- HTTP 服务基于标准库 `http.server.ThreadingHTTPServer`，监听 `--host`/`--port`，暴露 `/healthz`、`/routes`、`/api/v1/hose/rewrite`、`/api/v1/hose/substitutes`、`/api/v1/hose/dict/deploy`、`/api/v1/hose/dict/rollback`、`/api/v1/hose/audit/recent`。
- CLI 提供 `demo`、`degraded`、`rewrite`、`substitutes`、`deploy-dict` 五个子命令，均以 UTF-8 JSON 输出结构化执行凭证。
