# 数据字典（DATA-DICTIONARY）

## 1. SQLite WAL 表结构

### 1.1 `hose_dict_state`（激活版本槽位表）

| 字段名 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `slot_name` | `TEXT` | `PRIMARY KEY` | 固定为 `'primary'` |
| `revision` | `INTEGER` | `NOT NULL` | 单调递增乐观锁版本号 |
| `active_edition_id` | `TEXT` | `NOT NULL` | 当前生效词典版本标识 |
| `config_hash` | `TEXT` | `NOT NULL` | 规范化词典载荷 SHA-256 摘要 |
| `updated_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 更新时间戳 |

### 1.2 `hose_dict_editions`（历史版本快照表）

| 字段名 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `edition_id` | `TEXT` | `PRIMARY KEY` | 词典版本编号 |
| `revision` | `INTEGER` | `NOT NULL` | 对应发布版本号 |
| `config_hash` | `TEXT` | `NOT NULL` | 版本载荷 SHA-256 摘要 |
| `operator` | `TEXT` | `NOT NULL` | 发布操作人 |
| `payload_json` | `TEXT` | `NOT NULL` | 完整同义边、时间窗与目录 JSON |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 创建时间 |

### 1.3 `hose_deploy_events` 与 `hose_rewrite_audit`

- `hose_deploy_events` 记录每次 `SEED`、`DEPLOY`、`ROLLBACK` 的 `from_revision -> to_revision`、`config_hash` 与操作原因。
- `hose_rewrite_audit` 记录 `audit_id`、`query_id`、`raw_query`、`zone_id`、`edition_id`、`config_hash`、`decision` 与完整凭证 `payload_json`。

## 2. 样例数据与配置契约

- `sample_data/hose_fitting_catalog.json`：定义矿用液压胶管 SKU（`sku`, `series`, `dash`, `dn_mm`, `thread_spec`, `metric_equiv`, `working_mpa`, `burst_mpa`, `impulse_cycles`, `crimp_sleeve`）及扣压同义边。
- `sample_data/mining_queries.json`：定义矿山采煤机、掘进机、液压支架查询样本与非液压域 OOD 样本。
- `sample_data/dirty_hose_edges.json`：定义同义词环、高耐压向低耐压错代边、半开 UTC 边界查询与 `±500` 极端 logits 样本。

## 3. 急修替代件输出契约

- `SubstituteResult`：`decision` 取 `RECOMMEND` / `NO_ELIGIBLE_SUBSTITUTE` / `REJECT_OOD`；`candidates` 仅含通过停用与耐压门禁的 SKU，`probability` 之和恒为 1；`excluded` 记录被拒条目及原因（`SUSPENDED_SERIES` / `BELOW_REQUIRED_PRESSURE` / `BURST_RATIO_FLOOR` / `IMPULSE_CYCLE_FLOOR`）。
- `RewriteBranch.suspended`：标记分支终节点是否被活动停用窗禁用；停用分支仍保留在改写树中以传递后续线索，但不参与加分。
- 审计凭证 `hose_rewrite_audit.payload_json` 增加 `substitute_result` 字段，与 `rewrite_tree`、`gate_decision`、`score_result` 共用同一 `edition_id`/`config_hash`。
