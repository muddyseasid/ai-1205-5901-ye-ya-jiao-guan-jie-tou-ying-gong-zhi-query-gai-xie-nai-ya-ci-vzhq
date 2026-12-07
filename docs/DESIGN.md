# 系统设计文档 · 液压胶管接头英公制查询改写与耐压词典换版（`hydraulic_hose_query`）

## 1. 系统定位与架构概览

- **领域**：AI/ML - 搜索与推荐
- **形态**：CLI/API（纯后端标准库）
- **业务对象与输出**：对象：矿山维修液压胶管英公制接头混写查询与耐压词典版本；结果：扣压兼容改写树与低耐压错代拦截凭证
- **运行与存储基线**：零第三方运行时依赖；持久化采用本地 SQLite WAL 事务与原子 JSON 快照写入，支持只读目录挂载下自动回退临时运行目录。

## 2. 子系统职责与模块边界

各功能子系统采用物理子包隔离，仅通过公开契约（`contracts.py` / `service.py` / `__init__.py`）交互，模块依赖保持严格有向无环图（DAG）。

| 子系统 | 核心职责 | 调用入口 | 关键源码 | 对应测试 |
| --- | --- | --- | --- | --- |
| `hose_fitting_lexer` | JIC/BSPP/SAE/公制螺纹与通径分词、全角/零宽清洗与 UTF-8 字节偏移表 | 模块门面 `service.py` | `src/hydraulic_hose_query/hose_fitting_lexer/__init__.py`, `src/hydraulic_hose_query/hose_fitting_lexer/contracts.py`, `src/hydraulic_hose_query/hose_fitting_lexer/fitting_scanner.py`, `src/hydraulic_hose_query/hose_fitting_lexer/service.py` | `tests/test_hose_fitting_lexer.py` |
| `pressure_class_norm` | EN853/EN856/SAE100R 工作压力（MPa/PSI/bar）与 4:1 爆破比换算归一 | 模块门面 `service.py` | `src/hydraulic_hose_query/pressure_class_norm/__init__.py`, `src/hydraulic_hose_query/pressure_class_norm/contracts.py`, `src/hydraulic_hose_query/pressure_class_norm/pressure_mapper.py`, `src/hydraulic_hose_query/pressure_class_norm/service.py` | `tests/test_pressure_class_norm.py` |
| `crimp_syngraph` | 扣压同义词典 Tarjan SCC 拆环、受限束搜索改写树、低耐压错代阻断与发版失效 | 模块门面 `service.py` | `src/hydraulic_hose_query/crimp_syngraph/__init__.py`, `src/hydraulic_hose_query/crimp_syngraph/contracts.py`, `src/hydraulic_hose_query/crimp_syngraph/crimp_graph.py`, `src/hydraulic_hose_query/crimp_syngraph/service.py` | `tests/test_crimp_syngraph.py` |
| `burst_safety_gate` | 矿区召回/停用半开 UTC 时间窗 `start <= t < end`、脉冲爆破底线门禁与缓存失效 | 模块门面 `service.py` | `src/hydraulic_hose_query/burst_safety_gate/__init__.py`, `src/hydraulic_hose_query/burst_safety_gate/contracts.py`, `src/hydraulic_hose_query/burst_safety_gate/burst_guard.py`, `src/hydraulic_hose_query/burst_safety_gate/service.py` | `tests/test_burst_safety_gate.py` |
| `coupling_match_scorer` | 局部极值平移 LogSumExp/Softmax（兼容 `±500` logits）与 Decimal 校验 + 自由能 OOD 拒识 | 模块门面 `service.py` | `src/hydraulic_hose_query/coupling_match_scorer/__init__.py`, `src/hydraulic_hose_query/coupling_match_scorer/contracts.py`, `src/hydraulic_hose_query/coupling_match_scorer/coupling_scorer.py`, `src/hydraulic_hose_query/coupling_match_scorer/service.py` | `tests/test_coupling_match_scorer.py` |
| `hose_dict_deploy` | SQLite WAL `BEGIN IMMEDIATE` 乐观锁发版/回滚与 `config_hash` 广播失效 | 模块门面 `service.py` | `src/hydraulic_hose_query/hose_dict_deploy/__init__.py`, `src/hydraulic_hose_query/hose_dict_deploy/contracts.py`, `src/hydraulic_hose_query/hose_dict_deploy/edition_registry.py`, `src/hydraulic_hose_query/hose_dict_deploy/service.py` | `tests/test_hose_dict_deploy.py` |
| `hose_trace_journal` | 改写树、低耐压阻断单与快照哈希绑定汇总缓存及原子 JSON 导出 | 模块门面 `service.py` | `src/hydraulic_hose_query/hose_trace_journal/__init__.py`, `src/hydraulic_hose_query/hose_trace_journal/contracts.py`, `src/hydraulic_hose_query/hose_trace_journal/trace_ledger.py`, `src/hydraulic_hose_query/hose_trace_journal/service.py` | `tests/test_hose_trace_journal.py` |

## 3. 边界条件与可靠性设计

下表汇总系统在数值计算、时间窗口、并发版本、数据隔离及状态同步等关键边界上的工程保护策略：

| 边界场景 | 异常风险与背景 | 工程实现方案 | 代码位置 | 验证测试 |
| --- | --- | --- | --- | --- |
| 同义图与依赖环路检测 | 同义词典存在双向或多跳环导致改写树死循环 | 通过 Tarjan SCC 凝聚强连通分量并移除回边构建有向无环图 | `src/hydraulic_hose_query/crimp_syngraph/crimp_graph.py:26` | `tests/test_crimp_syngraph.py::TestCrimpSyngraph::test_tarjan_scc_breaks_synonym_cycles` |
| 版本生效时间窗重叠控制 | 矿区召回/停用时间窗闭区间或无时区字符串导致边界误放行 | 强制 UTC 校验与严格半开区间 `start <= t < end` | `src/hydraulic_hose_query/burst_safety_gate/burst_guard.py:26` | `tests/test_burst_safety_gate.py::TestBurstSafetyGate::test_half_open_utc_window_boundaries` |
| 并发更新乐观锁冲突拦截 | 并发词典发布/回滚覆盖丢失更新 | 启用 SQLite WAL 与 `BEGIN IMMEDIATE` 版本号比对乐观锁并阻断过期写入 | `src/hydraulic_hose_query/core/hose_wal_db.py:195` | `tests/test_hose_dict_deploy.py::TestHoseDictDeploy::test_sqlite_wal_optimistic_lock_conflict` |
| 极端得分数值溢出稳定性 | `±500` 极端 logits 直接指数化导致溢出或全零下溢 | 使用局部极值平移 LogSumExp/Softmax 并执行 Decimal 和校验 | `src/hydraulic_hose_query/coupling_match_scorer/coupling_scorer.py:10` | `tests/test_coupling_match_scorer.py::TestCouplingMatchScorer::test_shifted_logsumexp_extreme_logits_and_decimal_check` |
| 置信度校准与分布外拒识 | 非液压域检索被 Softmax 强行归一化输出高分候选 | 基于 Helmholtz 自由能阈值与领域锚点联合拒识 OOD 查询 | `src/hydraulic_hose_query/coupling_match_scorer/service.py:31` | `tests/test_coupling_match_scorer.py::TestCouplingMatchScorer::test_free_energy_ood_rejects_non_hydraulic_query` |
| 多字节混排与偏移映射保真 | 全角符号与零宽字符清洗破坏原始字符及 UTF-8 字节坐标对齐 | 逐字符构建映射表并校验原串切片与字节区间一致性 | `src/hydraulic_hose_query/hose_fitting_lexer/fitting_scanner.py:125` | `tests/test_hose_fitting_lexer.py::TestHoseFittingLexer::test_fullwidth_zero_width_utf8_byte_offsets` |
| 束搜索预算与合法序列约束 | 查询改写将高压胶管/接头替换为低耐压型号引发爆管风险 | 在束搜索扩展阶段阻断 `dst_mpa < src_mpa` 边并留存拦截凭证 | `src/hydraulic_hose_query/crimp_syngraph/crimp_graph.py:138` | `tests/test_crimp_syngraph.py::TestCrimpSyngraph::test_blocks_high_to_low_pressure_downrate` |
| 版本与参数变更缓存自动失效 | 词典发版或回滚后旧缓存继续生效 | 计算规范载荷 `config_hash` 并广播失效至图谱、门禁与审计汇总模块 | `src/hydraulic_hose_query/hose_dict_deploy/service.py:83` | `tests/test_end_to_end.py::TestEndToEndPipeline::test_version_propagation_across_modules` |

## 4. 核心不变式与一致性约束

- **版本与缓存一致性**：每次策略、词典、特征契约或权限配置发生发布或回滚，均生成确定性配置指纹并同步失效关联子系统缓存。
- **并发写原子性**：所有状态切换均在 SQLite WAL 事务内执行版本校验与原子落盘，过期提交直接拒绝并保留错误码。
- **数值与边界稳定性**：概率归一化、方差归约与空集指标计算均经过极端值保护，确保无 `NaN` / `Inf` 或除零异常。

## 5. 运行边界与非目标范围

- 本系统定位为单机离线自足的检索/推荐核心引擎（CLI + 标准库 HTTP 服务），不依赖外部消息队列、分布式向量库或第三方 Python 运行时包。
- 持久化状态默认写入本地 SQLite WAL 数据库与原子 JSON 快照文件；容器部署支持纯标准库跨架构（`arm64` / `amd64`）无网运行。
