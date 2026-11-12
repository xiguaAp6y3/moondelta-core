# mooncakes.io 0.4.0 发布与安装验证（2026-11-12）

- 包：`xiguaAp6y3/moondelta-core@0.4.0`
- 发布源码基线：`49874eb`；发布前另在 `.gitignore` 排除本机 `artifacts/acl-recovery/`，已检查最终 ZIP 不含该目录。
- CLI：`moon 0.1.20261104 (940aa18 2026-11-04)`，Windows Native。
- `moon test --target native`：56/56 通过。
- `moon publish --dry-run`：检查通过，Server status: 202 Accepted。
- `moon publish`：检查通过，Server status: 200 OK。
- 空工程显式安装 `moon add xiguaAp6y3/moondelta-core@0.4.0`，从 registry 下载成功。
- `moon run --target native src`：退出码 0，建表 v0、追加 v1、重新打开、快照行数和读取值 id=7 均通过；新事务 API 返回 32 字符事务 ID。
- 编译仍有既有警告；本记录不扩大协议或持久性支持边界。

安装与运行输出见 `install-log.txt`、`run-log.txt`；同目录保留空工程清单与验证源码。复跑时应使用新目录，避免已有测试表。

发布包内 README 是发布前的版本，因此其中“0.4.0 尚未发布”的句子属于发布时历史状态；仓库文档在发布确认后更新。
