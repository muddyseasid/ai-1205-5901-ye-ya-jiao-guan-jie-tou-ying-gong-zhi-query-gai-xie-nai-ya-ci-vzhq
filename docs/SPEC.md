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

## 3. 核心算法与版本生效协议

### 3.1 SQLite WAL 乐观锁与版本广播

- 数据库连接强制启用 `PRAGMA journal_mode=WAL`、`PRAGMA synchronous=NORMAL`、`PRAGMA busy_timeout=5000`。
- 词典发布（`deploy_edition`）与回滚（`rollback_to_edition`）通过 `BEGIN IMMEDIATE` 事务执行 `UPDATE hose_dict_state SET revision = ?, ... WHERE slot_name = 'primary' AND revision = ?`。
- 若 `rowcount != 1`，抛出 `RevisionConflictError`（HTTP `409 Conflict`）并回滚事务。
- 提交成功后对规范化词典载荷计算 SHA-256 `config_hash`，并调用 `fanout_invalidation` 同步刷新 `crimp_syngraph`、`burst_safety_gate` 与 `hose_trace_journal` 内存缓存。

### 3.2 HTTP 与 CLI 契约

- HTTP 服务基于标准库 `http.server.ThreadingHTTPServer`，监听 `--host`/`--port`，暴露 `/healthz`、`/routes`、`/api/v1/hose/rewrite`、`/api/v1/hose/dict/deploy`、`/api/v1/hose/dict/rollback`、`/api/v1/hose/audit/recent`。
- CLI 提供 `demo`、`degraded`、`rewrite`、`deploy-dict` 四个子命令，均以 UTF-8 JSON 输出结构化执行凭证。
