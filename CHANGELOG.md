# Changelog

本项目遵循语义化版本；格式参考 Keep a Changelog。

## [Unreleased]

### Fixed

- Delta 日志与 Checkpoint 中的文件路径在 percent 解码后会校验为表目录内的相对路径，拒绝绝对路径、URI scheme 前缀、`.` / `..` 段、反斜杠、重复分隔符与控制字符。读取时再次验证公开 `Snapshot` 中的路径，并拒绝通过现存符号链接组件打开数据文件。

## [0.5.0] - 2026-12-21

> **SemVer 说明**：本版本包含三处公开类型签名调整（`AddFile.partition_values`、`ScanFilter.partitions`、`ColumnPredicate.value`），按语义化版本升至 **0.5.0**。双平台 GitHub Actions CI 已通过：`run 50825164834`（`246d854`）与 `run 50826671635`（`99e8df6`）。

### Added

- R1–R6 `null`/空字符串分区与精确 `Int64` 统计/剪枝（验证基线：`moon 0.1.20261207` / `moonc v1.0.0-rc2+ca74ebe6d` / `moonrun 0.1.20261207`）：
  - **R1 (`src/json_util.mbt`)**：新增 `json_object_pairs_nullable` 保留 `Json::Null => None` 与 `Json::String(s) => Some(s)`；新增 `ExactNumber`（`ExactInt(Int64) | ExactFloat(Double) | ExactOutOfRange`）与 `json_as_exact_number`；`json_as_int64`/`json_as_int` 改为直接解析 JSON 十进制 `repr`（拒绝小数、指数与溢出），消除大整数经 `Double` 的精度丢失
  - **R2 (`src/types.mbt`, `src/actions.mbt`, `src/checkpoint.mbt`, `src/snapshot.mbt`)**：`parse_add` 保留 `null` 分区值；`cp_map_pairs` 返回 `Array[(String, String?)]?`，使 Parquet map value 在 `def < max_def` 时映射为 `None` 而非 `""`；`finalize_snapshot` 对 `nullable=false` 分区列出现 `null` 返回 `DeltaError::ParseError`；修复 `src/checkpoint.mbt` 中 `cp_find_list`/`cp_find_map` 仅匹配 2-level 路径导致无法解析 `delta-rs 1.6.6` 标准 3-level Parquet Map/List checkpoint 路径（如 `add.partitionValues.key_value.{key,value}`、`metaData.partitionColumns.list.element`）的问题
  - **R3 (`src/read.mbt`, `src/shred.mbt`)**：引入三态 `PartitionLookup { Missing; Null; Value(String) }`，在扁平与嵌套读取两条路径上统一区分“缺键”、“SQL `NULL`”、“空字符串 `""`”与非空字面值；`Null` 分区在 `nullable=true` 时直接回填 `CellNull`（不再回退查找 Parquet 物理列），`nullable=false` 返回 `ParseError`；非分区缺列仍返回 `Unsupported`
  - **R4 (`src/scan.mbt`)**：`partition_matches` 改为精确 `Option[String]` 匹配（`None` 仅匹配 `null`，`Some("")` 仅匹配 `""`，`Some("null")` 仅匹配字面 `"null"`，缺键不匹配）；引入 `PredicateValue { IntVal(Int64); FloatVal(Double) }` 与精确 `Int64`/混合 `Int64`-`Double` 比较，对缺失/`null`/非数值/`ExactOutOfRange`/`NaN`/`Infinity`/`-0.0`/`min > max` 及嵌套列路径保守不剪枝（零假阴性）
  - **R5 (`src/write.mbt`)**：整数列（`Byte`/`Short`/`Int32`/`Int64`）输出精确十进制 `Int64` `minValues`/`maxValues` JSON（不再经 `Double`）；浮点列含 `NaN`/`Infinity`/`-Infinity` 时省略该列统计边界
  - **CLI (`src/cmd/delta/main.mbt`)**：`scan` 新增 `--partition-null <col>`（匹配 SQL `NULL`），保留 `--partition k=v` 精确匹配字面字符串（支持 `k=` 与 `k=null`）；`parse_where` 直接解析纯十进制整数为 `Int64`（溢出向 stderr 报错并以退出码 1 结束）
  - **R6 测试与外部引擎夹具**：`src/delta_wbtest.mbt` 新增 12 个回归测试（A.1–A.6 分区边界与负例、B.1–B.6 全 8 个 `Int64` 边界 × 5 运算符、混合比较、大整数元数据、保守回退、写侧精确 stats、250 例种子化差分属性测试），单元测试 **56 → 68（68/68 passed）**；新增真实 `delta-rs 1.6.6` / `DuckDB 1.5.6` 夹具 `artifacts/interop-null-bigint/` 与校验脚本 `artifacts/acceptance/interop_null_bigint.py`（`--verify` 含 40/40 精确 `big-int64` 扫描矩阵与 `--verify-written` 写回对拍全过）
  - **CI 与文档**：`.github/workflows/ci.yml` 的 Linux/Windows `moon check` 升级为 `--deny-warn`、Linux 增加 `moon fmt --check`、双平台增加 `interop_null_bigint.py --verify`；同步更新 `README.md`、`CHANGELOG.md`、`docs/协议兼容性与互操作范围.md` 与 `docs/测试说明.md`

### Breaking Changes (vs `0.4.0`)

- `AddFile.partition_values`: `Array[(String, String)]` → `Array[(String, String?)]`
- `ScanFilter.partitions`: `Array[(String, String)]` → `Array[(String, String?)]`
- `ColumnPredicate.value`: `Double` → `PredicateValue` (`IntVal(Int64) | FloatVal(Double)`)

### Changed

- `moonc >= 1.0.0-rc1` 工具链兼容与零警告清理（初始基线 2026-11-27：`moon 0.1.20261126` / `moonc v1.0.0-rc1+3c0520448` / `moonrun 0.1.20261126`；随后在 `moonc v1.0.0-rc2+ca74ebe6d` 上通过双平台 CI `50825164834` / `50826671635`）：
  - 核心包与 CLI/示例（`src/`）：移除 `src/moon.pkg` 未使用的 `moonbitlang/core/env` 导入，将 `src/cmd/delta/moon.pkg` 与 `src/cmd/delta/main.mbt` 中的包别名改为 `@moondelta` 以消除重复别名警告；迁移 `derive(...)` → `#derive(...)`、`not(...)` → `!expr`、`base=10` → `radix=10`、`.substring(...)` → 切片、`.to_string()` → `.to_owned()`、`Map::new()` → `{}`；收敛 `RecoverySink`/`ReplayState`/`TxnIntent`/`NestWriteCtx`/`TxnFault` 为 `priv`（`src/pkg.generated.mbti` 仅移除此 5 个内部类型，公开 API 不变）；修复 `src/txn.mbt` 中 `final` 保留字命名、`src/atomic_file.mbt` target 条件门控与 `#warnings` 注解、以及 `src/delta_wbtest.mbt` 未使用绑定与字符串插值，并执行 `moon fmt`
  - Vendored Parquet（`src/vendor/parquet/`）：移除 `moon.pkg` 未使用导入并对 `moonbitlang/x/fs` 按目标平台门控，迁移 `#derive(...)`，移除未使用的私有函数（`decode_delta_binary_packed`、`build_rows`、`collect_write_leaves`）与 `writer.mbt` 不可达分支，执行 `moon fmt`（详见 `src/vendor/parquet/NOTICE.md` 第 4 项）
  - 验证与文档：`moon check --target native/js/wasm --deny-warn`、`moon fmt --check` 均为 0 errors / 0 warnings，`moon test --target native` 56/56 通过，5 个 native 二进制构建、CLI/示例冒烟、`selfcheck.py` 与 `test_transactions_windows.py` 本地通过（`test_verifier.py` 与 `check_verifier_gaps_closed.py` 需 `deltalake`/`pyarrow`，本机 Windows Python 未安装）；同步更新 `申报书.md`、`README.md`、`CHANGELOG.md`、`THIRD_PARTY_NOTICES.md` 与 `docs/测试说明.md`

## [0.4.0] - 2026-11-12

已通过 MoonBit CLI 发布到 mooncakes.io（Server 200 OK）；Native 56/56 测试通过，空工程安装与读写验证见 `artifacts/acceptance/mooncakes-0.4.0/`。

### S5 内容一致性门槛

### Added

- 验收器内容一致性门槛：`verify_round.record_baseline()` 在干净基线 boot 后记录版本、Schema、逐行规范化内容摘要与数据文件 SHA-256；`compare_content()` 按“提交存活/丢失”选取预期结果，强制项目 reader 与 delta-rs 返回相同的行数、逐行内容摘要与 Schema，并核对既有数据文件摘要；任一读取失败、输出无法解析、必需字段缺失或差异均判该轮 `FAILED`
- `run_powerloss.expected_append_row()`：目标行 `id = payload + 1000 + round` 由 host 端先于切断算出，`guest/init` 用同一公式（`selfcheck.py` 校验两侧一致）；`atomic_commit_worker append` 增加可选第 4 个参数（显式 id），使每行内容唯一
- `judge_round` 判决加严：必须有内容对照，且 project / deltaRs / expected / inspect 的行数与内容摘要必须互相一致（此前只要求 `deltaRs.status == PASSED`，伪造行数可通过）
- `test_verifier.py` 新反例：同长度 payload 篡改、Schema 变更、数据文件摘要不符、伪造 delta-rs 行数、缺少内容对照的轮次
- `artifacts/acceptance/transaction-2026-11-12-review/check_verifier_gaps_closed.py`：把两处漏检做成闭合回归
- `artifacts/acceptance/lock_threads.c`：同进程真实多线程锁竞争矩阵（S2），直接驱动 writer/恢复器所用的 C 锁原语
- `artifacts/acceptance/powerloss/test_recover_interrupts.py`：S3 恢复器自身中断矩阵，在 `cleanup-unlinked`/`cleanup-dir-fsynced` 边界 SIGKILL `recover --apply` 后重复收敛
- `ci.yml` 增加验收器内容回归、漏检闭合回归、POSIX 线程锁矩阵与 S3 中断矩阵步骤
- S5 内容门槛生效后的 100 轮重跑（2026-11-12，run 43176818126，提交 `5fad340`，seed `1748647336`）：100/100 PASS、`failed=0`、`invalid=0`，17 个边界全覆盖，每轮核对 Schema/行值/数据文件摘要并双引擎逐行对照，`survived` 6 / `lost` 94；`commit-publish-dir-fsynced` 之后切断的 6 轮 6/6 存活。证据见 `artifacts/acceptance/powerloss/ci-2026-11-12-content/`（首轮 `ci-2026-11-12/` 更正为历史记录，其断言不含内容对照）
- 同进程多线程锁矩阵与 S3 恢复器中断矩阵在 Linux CI 首次实跑通过（run 43175755157，日志见 `artifacts/acceptance/transaction-2026-11-12-review/ci-43175755157/`）

### Changed

- `delta read` 打印所有实际读取到的行（此前固定只打印前 10 行），使验收器能取整表内容；`--limit` 仍限制读入行数
- 文档口径更新：S5 的 100 轮实跑只证明版本/结构/引用长度/双引擎可读性，未核对内容；补齐门槛后需重跑，完整事务验收当前为 `NOT_PASSED`；路线图 S2/S4 的“远端 CI 未运行”、测试说明的“工作区未推送”等现时声明同步为事实

### 事务实现（2026-11-11 纳入本版本）

### Added

- 事务身份：每次 `create_table` / `append_rows` 使用操作系统随机源生成 32 位十六进制事务 ID；数据文件名包含该 ID，`commitInfo` 记录 `moondeltaTxnId`（不新增非标准 Delta action）
- 持久 intent：在创建任何被管理文件前原子发布不可变 intent（格式版本、txn ID、目标版本、临时/正式相对路径、长度、数据与 JSON commit 的 SHA-256），临时名由 intent 预先固定并排他创建
- 只读事务查询 `query_transaction(root, txn_id)`：返回 committed / committed-unconfirmed / conflict / not-committed / unresolved；比较 intent 摘要与正式 commit 内容，重新同步成功后才升级为确认持久
- 受管安全恢复：`recover_table(root, dry_run=true)`、CLI `delta recover <root> [--apply]`、`delta query`、`delta manage`；默认 dry-run，只有显式受管表才自动删除
- Windows 维护锁：固定 `.moondelta.lock` 句柄 + `LockFileEx`（共享/独占/非阻塞独占、句柄不继承、进程退出释放），与 POSIX `flock` 对齐
- 保守恢复门禁：多部分 checkpoint、checkpoint-only、reader v2+ / 未知 action / 状态不可判定的表一律只报告不删除；受影响路径会单独列出原因
- S5 掉电前置门禁 `artifacts/acceptance/powerloss/`：环境不满足时输出 `BLOCKED`，脚本永不输出 PASS
- S5 掉电矩阵在 CI 实跑通过（2026-11-12，run 43157333594）：KVM 加速 QEMU guest + 可丢弃 ext4 + 易失 NBD 模型，100/100 轮有效切断满足不变量并由本项目 reader 与 delta-rs 逐轮读回；`commit-publish-dir-fsynced` 之后切断的 6 轮提交全部存活、此前切断的提交全部丢失。证据见 `artifacts/acceptance/powerloss/ci-2026-11-12/`；强持久性只对该记录配置声明，Windows 仍不支持。同一 seed 在提交 `9c4988f` 上重跑（run 43160174168）结果逐项一致，切断计划与逐边界存活/丢失分布完全相同
- S5 掉电装置（在 CI 实跑之前的历史记录）：边界探针 `src/powerloss_probe.c`（`MOONDELTA_POWERLOSS_AT` 命中时向串口通告并阻塞，插在 `moondelta_publish_pinned`/`moondelta_unlink_sync` 的系统调用边界，未启用时空转）、最小 guest 构建 `mk_initramfs.py` + `guest/init`、17 个边界的单一事实来源 `boundaries.json`、100 轮编排器 `run_powerloss.py`（QEMU→NBD 顺序 SIGKILL、逐轮拷贝 + `fsck` + 只读挂载 + 校验）、主机侧结构校验 `verify_round.py`（日志连续/引用文件长度/遗留 intent 摘要互证/双引擎读回）、离线自检 `selfcheck.py`
- 手动触发 workflow `.github/workflows/s5-powerloss.yml`（`workflow_dispatch`，固定 `ubuntu-24.04`）：装依赖 → 构建 → 取 guest kernel/modules → 构建 initramfs → 自检 → 门禁 → 边界 trace → 100 轮矩阵 → 产物上传；`rounds < 100` 降级为 `INVALID`，`check_environment.py` 的 KVM 改为 advisory（TCG 语义相同）
- S5 装置冒烟验证（WSL2，`smokeTest: true`，恒为 `INVALID`，非证据）：边界 trace 一轮通告 23 个边界、9 个必需边界全部命中且顺序符合持久化语义；20 轮真实切断矩阵 20/20 通过（切断 → `fsck` → 只读挂载 → `delta inspect/read`），17 个边界全覆盖，观测到提交存活与提交丢失两种合法结果；新增 `test_verifier.py`（正例 + 4 反例 + 2 个合法残留形状）
- 修掉冒烟中暴露的装置缺陷：NBD simple reply 字段顺序应为 `magic,error,handle`（原先写成 `magic,handle,error`，QEMU 报 `unexpected cookie value`）、未知选项需回 `NBD_REP_ERR_UNSUP` 继续协商、`cpio` 未喂文件列表且二进制流误用文本模式、initramfs 缺 `/proc` 导致 cmdline 参数被静默忽略、guest 调 `append` 少传表路径、`mk_initramfs` 把 `modprobe` 的 `builtin` 行误判为“没有模块”、`verify_round` 把 intent 临时文件与“输给其它事务”的 intent 误判为损坏
- Windows 事务验收脚本 `artifacts/acceptance/test_transactions_windows.py`（intent/查询/恢复/未知文件/跨进程锁/并发 txn ID）
- 纯 MoonBit SHA-256（FIPS 180-4）与事务、恢复、锁相关单元测试；测试数 39 → 56

### Changed

- 写入持久化顺序固定为：intent 文件与目录同步 → 数据文件 fsync → 数据 link → 数据目录 fsync → JSON 文件 fsync → JSON link → `_delta_log` fsync；成功返回后再清理临时名与 intent
- `PublishOutcomeUnknown` / `CommitOutcomeUnknown` 扩展为携带 txn ID、目标版本、路径与阶段；新增 `append_rows_with_txn` / `create_table_with_txn`
- 恢复保护集合来自全部可保留 JSON 历史与 checkpoint；未知文件、旧命名临时文件与软链接一律保留并报告，不做通配符删除
- Linux 集成脚本扩展到 23 项故障注入（20 个 syscall/intent + 3 个建表）、SIGKILL 残留恢复、恢复策略/幂等/历史保护/日志缺口/锁忙/未知文件/跨进程 txn ID 唯一性
- README、测试说明、事务路线图、残留清理方案与申报书同步为 S1–S3 本机通过、S5 与远端 CI 未关闭的口径

### Fixed

- 提交成功后的尾部清理失败不再改变已确认提交结果；清理不完整时保留 intent 供下次恢复
- 受管 writer 在每次操作前尝试一次非阻塞恢复独占锁，锁忙则跳过而不等待或强制清理

### Notes

- 本版本于 2026-11-12 发布到 mooncakes.io；上述实现与内容一致性门槛均包含在 0.4.0 中。
- S5 掉电持久性已于 2026-11-12 在指定 CI 配置下通过 100 轮（证据见 `artifacts/acceptance/powerloss/ci-2026-11-12/`）；Windows 仍仅声明进程崩溃一致性，不声明 NTFS 断电持久性

## [0.3.1] - 2026-10-31

### Fixed

- `remove.path` 与 `add.path` 统一 percent-decode；JSON 与 checkpoint 回放不再因编码路径漏删文件
- checkpoint 恢复检测并拒绝 `add.deletionVector`，修复其绕过 JSON 路径删除向量防护的问题
- checkpoint 仅拒绝当前记录中真实出现的未知 action，不再误伤预声明为空列的合法 schema
- checkpoint 缺失 protocol/metaData 时按损坏拒绝，不再回退到默认 reader v1 或空 schema
- 非字符串 `add.stats` 结构化报错，不再静默按 0 行处理
- append 拒绝非空 `writerFeatures`，不生成数据文件或新 commit
- `timestamp_ntz` 在保留时区语义前显式拒绝，不再与 UTC timestamp 混淆
- flat 与 nested 叶读取校验 Delta 逻辑类型与 Parquet 物理类型，类型错配不再读出错误值
- 写入补齐 11 种基础类型；`float`、`date`、`timestamp` 增加正确的 Parquet 物理编码与 logical annotation
- 分区值回填补齐 11 种基础类型，`date` 支持 `YYYY-MM-DD` 与 epoch 天数
- reader v1 / writer v2 门控收紧：读取端同样拒绝 writer>2 与非空 `writerFeatures`

### Changed

- 单元测试保持 37 个；新增场景合并进既有用例，不增加测试计数
- README、申报书、使用/测试说明及第三方声明同步为“已验证子集”口径

## [0.3.0] - 2026-10-22

（0.3.0 = 完全兼容冲刺发布：M1 已单独发 0.2.0；本版并入 M2/M3/M4 + M5 收尾）

路线图 M4（嵌套写入 + 统计，2026-10-22 完成，较排期提前）：测试数 36 → 37；
七项门槛 7/7 全部达成（嵌套读、嵌写、双外部引擎双向对拍、checkpoint 嵌套解析）。

### Added

- **嵌套写入**：`append_rows` 支持 `struct` / 标准 3-level `list` / `map`
  （LIST/MAP 注解；NULL、空集合、null 元素/值边界），写出表经 delta-rs 1.6.6
  与 DuckDB 回读逐行逐字段一致（`artifacts/acceptance/m4/`）；新增示例
  `src/examples/write_nested`
- vendored parquet 新增 shredded 写入口（叶级槽位流 + schema 树 → parquet）
- 嵌套字段不写 min/max 统计（放弃剪枝、保证正确读取）

### Fixed

- MAP 注解 converted_type 应为 1（误用 4=ENUM 导致 pyarrow 拒读）；
  map 的 repeated 中间组名用 `entries`（pyarrow/delta-rs 兼容的实际形态）

路线图 M3（checkpoint 恢复，2026-10-22 完成，较排期提前）：测试数 32 → 36。

### Added

- **checkpoint 恢复**：单文件经典 checkpoint parquet 解析（按 shredded 叶列的
  def/rep levels 逐记录解析，兼容 Spark 经典与 delta-rs 两种可空性标注）；
  日志不完整（顶端截断 / checkpoint-only）时从最新 checkpoint 恢复基底并叠加
  其后 JSON commit——不再静默读旧版本；`current_version` = max(JSON 最新,
  checkpoint 最新)；多部分 checkpoint 显式拒绝
- 完整 JSON 日志仍走从头回放（历史/时间旅行语义与 0.1.x 一致）

路线图 M2（Parquet 嵌套读取层，2026-10-22 完成，较排期提前）：测试数 31 → 32。

### Added

- **嵌套读取**：`struct` / 标准 3-level `list` / `map` 的完整读取（NULL、空集合、
  null 元素/子字段、Delta schema 外多余列忽略）；`Cell` 新增
  `CellStruct` / `CellList` / `CellMap`，CLI 以 JSON 风格渲染嵌套值
- vendored parquet 新增 shredded 读取入口（每叶列输出值 + def/rep level 槽位流），
  `NestedType` schema 解析保留子树

### Fixed

- vendored `build_leaf_columns` 的 definition level 递增规则：Parquet 规范要求
  OPTIONAL 与 REPEATED 都递增，原实现只对 OPTIONAL 递增（扁平数据不受影响，
  嵌套列 def 全错）

## [0.2.0] - 2026-10-22

路线图 M1（协议与工程基线）：协议越界从"静默接受"转为"拒绝并说明原因"，全部有负向测试；测试数 14 → 31。

### Added

- **协议校验**：`minReaderVersion != 1` 拒绝并说明（v2/v3 门控 column mapping、
  删除向量、v2 checkpoint）；`add.deletionVector` 存在即拒绝；`readerFeatures`
  在 reader v1 上拒绝；`writerFeatures` 解析入库
- **日志完整性**：`_delta_log` 文件名严格按 20 位零填充版本号校验（`0.json`
  之类的名字此前会伪造 version 0 绕过 checkpoint-only 防护）
- **Actions 闭集**：`txn` 识别；`cdc` / `domainMetadata` 显式忽略并在 `inspect`
  输出与 `Snapshot.ignored_actions` 中提示；未知 action 结构化拒绝（不再静默跳过）
- **读取**：`byte` / `short` 类型映射与读取（delta-rs 写出的真实表回读，
  fixture `fixtures/delta/byte-short/`）；`add.path` percent-decoding（规范要求，
  此前含空格/非 ASCII 文件名的表不可读）；parquet I/O 错误带上文件路径
- **写入防护**：`create_table` 拒绝已存在的表；`append_rows` 校验列名/类型/
  NOT NULL 与 `metaData.schema` 一致；writer protocol > 2 拒绝 append；
  数据文件与 commit 文件均为 put-if-absent
- **CLI**：错误输出到 stderr、失败以退出码 1 结束；未知参数 / 缺值 / 非法
  `--where` 显式报错

### Changed

- `add.stats` 解析失败从"静默按 0 行计"改为结构化 `ParseError`
- 截断日志的报错信息不再误导为 "checkpoint-only or truncated table?"
- 测试数 14 → 31；README / 申报书能力矩阵同步到 0.2.0 现状
  （唯一残留静默缺口：截断日志 + checkpoint 读旧快照，路线图 M3）

## [0.1.1] - 2026-10-19

### Added

- **写入**：`BOOLEAN` / `DOUBLE` 列支持（扩展 vendored parquet writer，PLAIN 编码：
  布尔按位打包、双精度按 IEEE-754 小端写入）
- **读取**：分区表按 `partitionValues` 补齐分区列（数据文件里不存分区列）
- **测试**：分区表读取与分区过滤、统计剪枝边界（无 stats、min==max）、
  缺失数据文件报错、布尔/双精度写读往返；测试数 10 → 14

### Changed

- `src/vendor/parquet/NOTICE.md` 记录 writer 扩展（reader 未改动）
- README / 申报书更新能力矩阵、测试数与代码规模
- `THIRD_PARTY_NOTICES.md` 同步 vendored 修改说明

## [0.1.0] - 2026-10-18

### Added

- 首个版本：`_delta_log` 解析与回放（protocol / metaData / add / remove / commitInfo）、
  快照与时间旅行、分区 + min/max 统计剪枝、flat + UNCOMPRESSED/SNAPPY 读取、
  `create_table` / `append_rows`（Int32/Int64/String/Binary）、CLI 六个子命令、
  示例、CI 与 mooncakes.io 发布
