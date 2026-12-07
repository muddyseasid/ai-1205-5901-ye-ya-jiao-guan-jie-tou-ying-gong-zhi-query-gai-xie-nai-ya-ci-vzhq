# 架构与核心设计 · 液压胶管接头英公制查询改写与耐压词典换版 (`hydraulic_hose_query`)

- **运行栈**：Python 3.11 标准库（CLI + HTTP JSON API + SQLite WAL）

## 子系统与模块边界

| 子系统 | 核心职责 | 核心源码 | 单元测试 |
| --- | --- | --- | --- |
| `hose_fitting_lexer` | JIC/BSPP/SAE/公制螺纹与通径分词、全角/零宽清洗与 UTF-8 字节偏移表 | `src/hydraulic_hose_query/hose_fitting_lexer/__init__.py` `src/hydraulic_hose_query/hose_fitting_lexer/contracts.py` `src/hydraulic_hose_query/hose_fitting_lexer/fitting_scanner.py` `src/hydraulic_hose_query/hose_fitting_lexer/service.py` | `tests/test_hose_fitting_lexer.py` |
| `pressure_class_norm` | EN853/EN856/SAE100R 工作压力（MPa/PSI/bar）与 4:1 爆破比换算归一 | `src/hydraulic_hose_query/pressure_class_norm/__init__.py` `src/hydraulic_hose_query/pressure_class_norm/contracts.py` `src/hydraulic_hose_query/pressure_class_norm/pressure_mapper.py` `src/hydraulic_hose_query/pressure_class_norm/service.py` | `tests/test_pressure_class_norm.py` |
| `crimp_syngraph` | 扣压同义词典 Tarjan SCC 拆环、受限束搜索改写树、低耐压错代阻断与发版失效 | `src/hydraulic_hose_query/crimp_syngraph/__init__.py` `src/hydraulic_hose_query/crimp_syngraph/contracts.py` `src/hydraulic_hose_query/crimp_syngraph/crimp_graph.py` `src/hydraulic_hose_query/crimp_syngraph/service.py` | `tests/test_crimp_syngraph.py` |
| `burst_safety_gate` | 矿区召回/停用半开 UTC 时间窗 `start <= t < end`、脉冲爆破底线门禁与缓存失效 | `src/hydraulic_hose_query/burst_safety_gate/__init__.py` `src/hydraulic_hose_query/burst_safety_gate/contracts.py` `src/hydraulic_hose_query/burst_safety_gate/burst_guard.py` `src/hydraulic_hose_query/burst_safety_gate/service.py` | `tests/test_burst_safety_gate.py` |
| `coupling_match_scorer` | 局部极值平移 LogSumExp/Softmax（兼容 `±500` logits）与 Decimal 校验 + 自由能 OOD 拒识 | `src/hydraulic_hose_query/coupling_match_scorer/__init__.py` `src/hydraulic_hose_query/coupling_match_scorer/contracts.py` `src/hydraulic_hose_query/coupling_match_scorer/coupling_scorer.py` `src/hydraulic_hose_query/coupling_match_scorer/service.py` | `tests/test_coupling_match_scorer.py` |
| `hose_dict_deploy` | SQLite WAL `BEGIN IMMEDIATE` 乐观锁发版/回滚与 `config_hash` 广播失效 | `src/hydraulic_hose_query/hose_dict_deploy/__init__.py` `src/hydraulic_hose_query/hose_dict_deploy/contracts.py` `src/hydraulic_hose_query/hose_dict_deploy/edition_registry.py` `src/hydraulic_hose_query/hose_dict_deploy/service.py` | `tests/test_hose_dict_deploy.py` |
| `hose_trace_journal` | 改写树、低耐压阻断单与快照哈希绑定汇总缓存及原子 JSON 导出 | `src/hydraulic_hose_query/hose_trace_journal/__init__.py` `src/hydraulic_hose_query/hose_trace_journal/contracts.py` `src/hydraulic_hose_query/hose_trace_journal/trace_ledger.py` `src/hydraulic_hose_query/hose_trace_journal/service.py` | `tests/test_hose_trace_journal.py` |

## 关键工程约束与不变量

| 约束编号 | 边界场景与工程实现 | 实现位置 | 回归测试 |
| --- | --- | --- | --- |
| INV-01 | 同义词典存在双向或多跳环导致改写树死循环，通过 Tarjan SCC 凝聚强连通分量并移除回边构建有向无环图 | `src/hydraulic_hose_query/crimp_syngraph/crimp_graph.py:26` | `tests/test_crimp_syngraph.py::TestCrimpSyngraph::test_tarjan_scc_breaks_synonym_cycles` |
| INV-02 | 矿区召回/停用时间窗闭区间或无时区字符串导致边界误放行，强制 UTC 校验与严格半开区间 `start <= t < end` | `src/hydraulic_hose_query/burst_safety_gate/burst_guard.py:26` | `tests/test_burst_safety_gate.py::TestBurstSafetyGate::test_half_open_utc_window_boundaries` |
| INV-03 | 并发词典发布/回滚覆盖丢失更新，启用 SQLite WAL 与 `BEGIN IMMEDIATE` 版本号比对乐观锁并阻断过期写入 | `src/hydraulic_hose_query/core/hose_wal_db.py:195` | `tests/test_hose_dict_deploy.py::TestHoseDictDeploy::test_sqlite_wal_optimistic_lock_conflict` |
| INV-04 | `±500` 极端 logits 直接指数化导致溢出或全零下溢，使用局部极值平移 LogSumExp/Softmax 并执行 Decimal 和校验 | `src/hydraulic_hose_query/coupling_match_scorer/coupling_scorer.py:10` | `tests/test_coupling_match_scorer.py::TestCouplingMatchScorer::test_shifted_logsumexp_extreme_logits_and_decimal_check` |
| INV-05 | 非液压域检索被 Softmax 强行归一化输出高分候选，基于 Helmholtz 自由能阈值与领域锚点联合拒识 OOD 查询 | `src/hydraulic_hose_query/coupling_match_scorer/service.py:31` | `tests/test_coupling_match_scorer.py::TestCouplingMatchScorer::test_free_energy_ood_rejects_non_hydraulic_query` |
| INV-06 | 全角符号与零宽字符清洗破坏原始字符及 UTF-8 字节坐标对齐，逐字符构建映射表并校验原串切片与字节区间一致性 | `src/hydraulic_hose_query/hose_fitting_lexer/fitting_scanner.py:125` | `tests/test_hose_fitting_lexer.py::TestHoseFittingLexer::test_fullwidth_zero_width_utf8_byte_offsets` |
| INV-07 | 查询改写将高压胶管/接头替换为低耐压型号引发爆管风险，在束搜索扩展阶段阻断 `dst_mpa < src_mpa` 边并留存拦截凭证 | `src/hydraulic_hose_query/crimp_syngraph/crimp_graph.py:138` | `tests/test_crimp_syngraph.py::TestCrimpSyngraph::test_blocks_high_to_low_pressure_downrate` |
| INV-08 | 词典发版或回滚后旧缓存继续生效，计算规范载荷 `config_hash` 并广播失效至图谱、门禁与审计汇总模块 | `src/hydraulic_hose_query/hose_dict_deploy/service.py:83` | `tests/test_end_to_end.py::TestEndToEndPipeline::test_version_propagation_across_modules` |
| INV-09 | 停用规则写成英制或公制等价系列时命中结果不一致，经共享等价键归一枚举 | `src/hydraulic_hose_query/pressure_class_norm/pressure_mapper.py` `series_equivalence_key` | `tests/test_substitute_recommender.py::TestSuspensionWindowEquivalence` |
| INV-10 | 主系列停用后剪掉整段改写丢失后续线索、沿禁用分支扣压依据错配、归一化下溢丢候选 | 改写树保留 `suspended` 分支与 downstream clue，停用分支不作加分；仅对过门禁候选做平移 Softmax 并保证概率和为 1 | `src/hydraulic_hose_query/coupling_match_scorer/service.py` `recommend_substitutes` | `tests/test_substitute_recommender.py::TestSubstituteRecommender` |
| INV-11 | 停用窗换版后排名与审计读到不同版本 | 排名输出的 `edition_id`/`config_hash` 与审计凭证同源，发版/回滚一次性切换 | `src/hydraulic_hose_query/cli.py:process_query` | `tests/test_substitute_recommender.py::TestSubstituteEditionSwitch` |
