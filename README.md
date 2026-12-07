> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 液压胶管接头英公制查询改写与耐压词典换版 (`hydraulic_hose_query`)

面向矿山采煤机、掘进机及液压支架维修备件检索的 **Python 3.11 纯标准库** 工程系统，聚焦「查询改写与词典版本生效」阶段：输入矿山维修人员混写的英制/公制液压胶管与接头检索串，输出可追溯原串字符/UTF-8字节偏移的分词结果、Tarjan 拆环且阻断高耐压向低耐压错代的扣压兼容改写树、半开 UTC 矿区召回门禁校验、极值平移耦合打分与 OOD 拒识结果，以及基于 SQLite WAL 乐观锁发版/回滚与 `config_hash` 联动失效的审计凭证。

## 架构概览（严格有向无环图 DAG）

1. `hose_fitting_lexer`：JIC/BSPP/SAE/公制螺纹与通径分词，全角/零宽字符清洗并维护原串字符与 UTF-8 字节偏移表。
2. `pressure_class_norm`：EN853/EN856/SAE100R 工作压力（MPa/PSI/bar）与 4:1 爆破比换算归一。
3. `crimp_syngraph`：扣压同义词典 Tarjan SCC 拆环、受限束搜索改写树、阻断高耐压向低耐压错代并监听词典发版失效。
4. `burst_safety_gate`：矿区召回/停用半开 UTC 时间窗 `start <= t < end` 与脉冲爆破底线门禁，监听词典换版失效。
5. `coupling_match_scorer`：局部极值平移 LogSumExp/Softmax（兼容 `±500` logits）与 `Decimal` 校验 + 自由能 OOD 非液压域拒识。
6. `hose_dict_deploy`：SQLite WAL `BEGIN IMMEDIATE` 乐观锁发版/回滚，计算 `config_hash` 并广播失效至 `crimp_syngraph`、`burst_safety_gate`、`hose_trace_journal`。
7. `hose_trace_journal`：改写树、低耐压阻断单与快照哈希绑定汇总缓存及原子 JSON 导出。

## 快速运行

### 运行单元测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
```

### CLI 命令

```bash
PYTHONPATH=src python3 -m hydraulic_hose_query.cli demo
PYTHONPATH=src python3 -m hydraulic_hose_query.cli degraded
PYTHONPATH=src python3 -m hydraulic_hose_query.cli rewrite --query "ＪＩＣ　３／４－１６　4SH-12　35MPa" --zone mine-shanxi-01
PYTHONPATH=src python3 -m hydraulic_hose_query.cli substitutes --query "泵站低压回油 SAE100R1AT ＪＩＣ ３／４－１６ 16MPa" --zone mine-shanxi-01
PYTHONPATH=src python3 -m hydraulic_hose_query.cli deploy-dict --edition v2026.12.01 --operator chief-eng
```

### 启动 HTTP 诊断服务

```bash
PYTHONPATH=src python3 -m hydraulic_hose_query.server --host 0.0.0.0 --port 8000
```

### 容器化运行

```bash
docker compose up --build
curl -s http://127.0.0.1:18701/healthz
```

## HTTP 接口列表

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/healthz` | 服务存活与当前激活词典 `config_hash` 检查 |
| `GET` | `/routes` | 已注册诊断路由清单 |
| `POST` | `/api/v1/hose/rewrite` | 执行英公制分词、耐压归一、改写树生成、时间窗门禁与耦合打分 |
| `POST` | `/api/v1/hose/substitutes` | 输出通过停用门禁与耐压门禁的急修替代件排名（概率归一） |
| `POST` | `/api/v1/hose/dict/deploy` | 基于乐观锁版本号发布新耐压词典并广播 `config_hash` 失效 |
| `POST` | `/api/v1/hose/dict/rollback` | 回滚至指定历史词典版本并广播缓存失效 |
| `GET` | `/api/v1/hose/audit/recent` | 查询最近一次改写凭证与低耐压错代拦截汇总 |
