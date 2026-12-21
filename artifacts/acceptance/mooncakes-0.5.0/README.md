# mooncakes.io 0.5.0 发布与安装验证（2026-12-21）

- 包：`xiguaAp6y3/moondelta-core@0.5.0`
- 发布前提交基线：`cc81580`（CLI 版本号）、`358a00d`（`moon.mod` 版本号）、`e145a7e`（文档与发布说明）
- 工具链：`moonc v1.0.0-rc2+ca74ebe6d`（`moon 0.1.20261207`），Windows Native
- `moon check --target native/js/wasm --deny-warn` & `moon fmt --check`：均退出码 0（0 警告）
- `moon test --target native --deny-warn`：68/68 通过（0 失败）
- `moon publish --dry-run`：`Server status: 202 Accepted`（`_build/publish/xiguaAp6y3-moondelta-core-0.5.0.zip`，1088 个条目，2.33 MiB，不含 `artifacts/acl-recovery`、`.env`、`_build/`、`.tools/`）
- `moon publish`：`Server status: 200 OK`
- 干净空工程（无本地路径覆盖，在 `_build/acceptance-tmp/mooncakes-0.5.0` 中运行后已清理）执行 `moon add xiguaAp6y3/moondelta-core@0.5.0`，直接从 `mooncakes.io` 下载成功。
- `moon check --target native` + `moon run --target native src`：退出码 0，输出：
  `ok: registry 0.5.0 v0->v1 id=9007199254740993 keep=1 skip=1 txn_id_length=32 cp_rows=2 cp_null_scan=1`
  - (a) 非分区表：`create_table` → `append_rows_with_txn` 写入 `id = 9007199254740993L` → 重开 → `scan`（`id > 9007199254740992L` 保留 1 个文件，`id = 9007199254740992L` 跳过 1 个文件）→ `read_snapshot` 精确读回 `9007199254740993`，返回 32 字符事务 ID。
  - (b) 真实 `delta-rs 1.6.6` `checkpoint-only-null-partition`（复制到临时相对路径 `../../interop-null-bigint/checkpoint-only-null-partition`）：`read_snapshot` 读回 2 行，准确区分 `(CellNull, CellNull)` 与 `(CellStr("2026-01-01"), CellI32(42))`；`scan` 过滤 `("dt", None)` 选中 1/2 文件。
- 注：消费方示例 `moon.pkg` 中 `"is-main": true` 触发 1 条 `moonc` `[0027]` 弃用提示；`moondelta-core` 包本身无警告。

安装与运行日志见 `install-log.txt`、`run-log.txt`；同目录保留空工程清单（`moon.mod`、`moon.pkg`）与验证源码（`main.mbt`）。复跑时请在独立目录复制清单与源码，避免残留 `verified-table/`。
