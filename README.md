# moondelta-core

[![CI](https://github.com/xiguaAp6y3/moondelta-core/actions/workflows/ci.yml/badge.svg)](https://github.com/xiguaAp6y3/moondelta-core/actions/workflows/ci.yml)

A Delta Lake transaction-log and Parquet table-format implementation in MoonBit. It replays `_delta_log`, builds snapshots, supports time travel and scan planning, reads flat and nested data, and appends new versions on supported native local filesystems.

The project targets a deliberately bounded subset of the Delta Transaction Log Protocol: reader version 1 and writer version 2 for tables whose required features and physical types are supported here. Fixture-based interoperability with delta-rs and DuckDB is evidence for those fixtures, not a claim of complete compatibility with every standard Delta table.

The current release version is **0.5.0** (December 21, 2026; supersedes the historical **0.4.0** release from November 12, 2026, whose consumer verification is archived in [`artifacts/acceptance/mooncakes-0.4.0/README.md`](artifacts/acceptance/mooncakes-0.4.0/README.md)). It targets `moonc >= 1.0.0-rc2` (verified with zero errors and zero warnings on `moonc v1.0.0-rc2+ca74ebe6d`) and adds null/empty-string partition handling (including 3-level Parquet checkpoints) plus exact `Int64` JSON/stats/pruning support, with breaking API refinements documented in [CHANGELOG](CHANGELOG.md). See the [Chinese project proposal](申报书.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

## Current Status

The **0.5.0** release includes:

- Delta JSON log replay for supported actions, snapshots, history, time travel, null and empty-string partition filtering (`--partition-null <col>` vs `--partition k=v`), and exact `Int64` / conservative scalar `min`/`max` file pruning (zero false negatives around `±2^53` and `Int64::MIN`/`MAX`).
- Flat and nested (`struct`, standard three-level `list`, and `map`) Parquet reads and writes for the supported primitive types, including null and empty nested values and null partition values.
- Single-file classic Parquet checkpoint recovery (including standard 2-level and 3-level Parquet list/map paths and `null` partition values). Multi-part checkpoints and unsupported protocol states fail explicitly.
- A reader 1 / writer 2 protocol gate. Reader versions above 1, unsupported writer features, deletion vectors, and unsupported types or codecs are rejected.
- Native append transactions with OS-generated transaction IDs, durable intent records, exclusive version publication, outcome queries, and conservative recovery.
- A dry-run-first recovery API. Automatic cleanup is restricted to explicitly managed tables and files whose transaction ownership and lack of historical references can be established.
- POSIX `flock` and Windows `LockFileEx` maintenance locks. The lock primitives have same-process multithread contention tests; concurrent full write workflows from multiple threads in one process are outside the support contract. Callers must serialize writes to the same table.

Both Linux and Windows CI jobs passed on `moonc v1.0.0-rc2+ca74ebe6d` for commit `246d854` ([run 50825164834](https://github.com/xiguaAp6y3/moondelta-core/actions/runs/50825164834)) and `99e8df6` ([run 50826671635](https://github.com/xiguaAp6y3/moondelta-core/actions/runs/50826671635)), covering `moon check --deny-warn` (native/js/wasm on Linux, native on Windows), `moon fmt --check`, unit tests (68/68), builds, `interop_null_bigint.py --verify`, verifier gap checks, POSIX `lock_threads`, `test_atomic_commit`, `test_recover_interrupts`, and the Windows intent/recovery/`LockFileEx` matrix. (The earlier `0.4.0` baseline CI run on `5acf66c` is [run 43178199048](https://github.com/xiguaAp6y3/moondelta-core/actions/runs/43178199048).) Local verification on `2026-12-21` (`moon 0.1.20261207`, `moonc v1.0.0-rc2+ca74ebe6d`, `moonrun 0.1.20261207`, `.tools/pyenv` with `deltalake 1.6.6` / `pyarrow 26.0.0` / `duckdb 1.5.6`) also passed `interop_null_bigint.py --verify` (including 40/40 exact `big-int64` scans and written `Int64` boundary readback via `delta-rs` and `DuckDB`), `d2_verify.py` (17/17), `d3_verify.py` (40/40), and `all_types_verify.py`. Windows CI validates the Windows transaction and recovery contract, not power-loss durability.

## Power-Loss Model Evidence

The S5 matrix completed 100/100 valid cuts with content checks enabled: [run 43176818126](https://github.com/xiguaAp6y3/moondelta-core/actions/runs/43176818126). Each round checks the expected schema, row content, existing data-file digests, and agreement between the project reader and delta-rs.

This is a **user-space volatile-cache model** using a QEMU guest, ext4 data image, and volatile NBD device. It verifies the tested writer against that recorded configuration. It is not a physical device or whole-machine power-loss experiment, and it does not establish guarantees for real hardware caches, Windows/NTFS, WSL `/mnt/*`, network filesystems, other filesystems, or other device models. Windows currently claims process-crash consistency only.

Evidence and exact environment details: [`artifacts/acceptance/powerloss/ci-2026-11-12-content/`](artifacts/acceptance/powerloss/ci-2026-11-12-content/). The earlier run [`ci-2026-11-12/`](artifacts/acceptance/powerloss/ci-2026-11-12/) predates content comparison and must not be cited as proof of content equality.

## Quick Start

Requirements: the MoonBit toolchain (`moonc >= 1.0.0-rc2`; verified with `moonc v1.0.0-rc2+ca74ebe6d`, zero warnings).

Install version 0.5.0:

```bash
moon add xiguaAp6y3/moondelta-core@0.5.0
```

To run the unit tests, runnable examples, and CLI from a repository checkout:

```bash
moon check --target native --deny-warn
moon test --target native

# Runnable example: inspect and read the COVID-19 Delta fixture
moon run --target native src/examples/read_covid

# CLI subcommands
moon run --target native src/cmd/delta -- version
moon run --target native src/cmd/delta -- inspect fixtures/delta/table_a
moon run --target native src/cmd/delta -- history fixtures/delta/table_a
moon run --target native src/cmd/delta -- scan fixtures/delta/table_a --where 'id>=60'
moon run --target native src/cmd/delta -- scan artifacts/interop-null-bigint/string-null-empty --partition-null dt
moon run --target native src/cmd/delta -- scan artifacts/interop-null-bigint/string-null-empty --partition dt=
moon run --target native src/cmd/delta -- scan artifacts/interop-null-bigint/big-int64 --where 'id=9007199254740993'
moon run --target native src/cmd/delta -- read fixtures/delta/covid --limit 5
```

Partition filter flags in `scan`:

- `--partition-null <col>` matches SQL `NULL` partition values (`(col, None)`).
- `--partition k=v` matches exact literal string values (`(k, Some(v))`), so `--partition dt=` matches the empty string `""` and `--partition dt=null` matches the literal string `"null"` without ambiguity.
- `--where <col><op><num>` parses pure decimal integer literals directly as exact `Int64` (failing on overflow to stderr with exit code 1) instead of converting through `Double`.

Additional runnable examples in `src/examples/` cover writing all 11 supported primitive types (`src/examples/write_all_types`), writing nested `struct`/`list`/`map` tables (`src/examples/write_nested`), and fault-injected transaction commit testing (`src/examples/atomic_commit_worker`).

The CLI also provides `create`, `recover`, `query`, and `manage` commands. Recovery is a dry run by default. `manage` explicitly opts a table into the managed cleanup policy.

## Library Example

> **Breaking API note (`0.5.0` vs `0.4.0`):** `AddFile.partition_values` changed from `Array[(String, String)]` to `Array[(String, String?)]`, `ScanFilter.partitions` changed from `Array[(String, String)]` to `Array[(String, String?)]`, and `ColumnPredicate.value` changed from `Double` to `PredicateValue` (`IntVal(Int64) | FloatVal(Double)`). Callers pinned to `@0.4.0` use plain `String` and `Double`.

```moonbit
let table = @delta.DeltaTable::open("path/to/table")
let snapshot = table.snapshot()
let old = table.snapshot_at(1)
let report = @delta.scan(snapshot, {
  partitions: [("dt", Some("2026-10-18"))],
  predicate: Some({ column: "id", op: GeV, value: IntVal(60L) }),
})
let null_report = @delta.scan(snapshot, {
  partitions: [("dt", None)],
  predicate: None,
})
let rows = @delta.read_snapshot("path/to/table", snapshot, Some(100))
```

Create and append to a supported, non-partitioned table:

```moonbit
@delta.create_table(root, schema_json, [])
let columns : Array[@delta.ReadColumn] = [
  { name: "id", type_: Int64Type, cells: [CellI64(1L), CellI64(2L)] },
  { name: "name", type_: StringType, cells: [CellStr("a"), CellStr("b")] },
]
let (version, txn_id) = @delta.append_rows_with_txn(root, columns, 1750000000000L)
```

An uncertain commit result must be queried before retrying; do not blindly replay an append:

```moonbit
let status = @delta.query_transaction(root, txn_id)
println(@delta.txn_state_name(status.state))
let preview = @delta.recover_table(root, true)
for entry in preview.entries {
  println(entry.action + " " + entry.path + " (" + entry.reason + ")")
}
```

## Compatibility Boundaries

| Area | Supported and tested subset | Explicitly unsupported or not claimed |
|---|---|---|
| Delta protocol | Read `minReaderVersion = 1`; write `minReaderVersion = 1`, `minWriterVersion = 2` | Arbitrary reader-v1 tables; reader versions above 1; unsupported writer features |
| Log and checkpoints | Continuous JSON versions from 0; single-file classic checkpoint recovery | Multi-part checkpoints; missing required checkpoint state; unknown required actions |
| Schema | 11 primitive types plus `struct`, standard three-level `list`, and `map` | Decimal, UUID, `timestamp_ntz`, and timestamp millis/nanos |
| Compression | UNCOMPRESSED and SNAPPY | ZSTD, GZIP, BROTLI, and LZ4 |
| Writes | Non-partitioned append; name, type, and `NOT NULL` validation; put-if-absent version publication | Partitioned append; MERGE, UPDATE, DELETE, CDF, and deletion vectors |
| Recovery | Transaction ID and intent query; dry-run and explicit managed cleanup; history protection | Cross-request exactly-once operation IDs; VACUUM and log expiration |
| Storage and runtime | Native local filesystems with the required hard-link and sync operations | Object storage (S3/R2); JS/Wasm writes; untested filesystems |
| Durability | The recorded S5 volatile-cache model only | Physical power-loss guarantees; Windows/NTFS, WSL `/mnt/*`, NFS/SMB/FUSE, or other device models |

Full protocol limits and fixture-level comparisons are documented in [the compatibility audit](docs/协议兼容性与互操作范围.md), [flat interoperability evidence](artifacts/interop-flat/README.md), and the [nested read/write evidence](artifacts/acceptance/m2/README.md) and [`m4`](artifacts/acceptance/m4/README.md).

## Fixtures and Third-Party Code

`fixtures/` contains test data only. Sources, licenses, and hashes are listed in [`fixtures/README.md`](fixtures/README.md). The vendored Parquet implementation is based on `mizchi/parquet@0.2.2` and extended under Apache-2.0; details are in [`src/vendor/parquet/NOTICE.md`](src/vendor/parquet/NOTICE.md) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Repository Structure

- `src/`: Core Delta Lake kernel (`actions.mbt`, `log.mbt`, `snapshot.mbt`, `checkpoint.mbt`, `scan.mbt`, `schema.mbt`, `read.mbt`, `shred.mbt`, `write.mbt`, `writenested.mbt`, `txn.mbt`, `recover.mbt`, `atomic_file.mbt`, `atomic_file_native.c`, `powerloss_probe.c`, `sha256.mbt`, `types.mbt`, `json_util.mbt`, and `delta_wbtest.mbt`).
- `src/vendor/parquet/`: Vendored and extended Apache-2.0 Parquet codec (based on `mizchi/parquet@0.2.2`; see [`src/vendor/parquet/NOTICE.md`](src/vendor/parquet/NOTICE.md)).
- `src/cmd/delta/`: CLI executable (`inspect`, `history`, `scan`, `read`, `create`, `recover`, `query`, `manage`, `version`).
- `src/examples/`: Runnable examples (`read_covid`, `write_all_types`, `write_nested`, `interop_flat_writer`, `atomic_commit_worker`).
- `fixtures/` & `artifacts/`: Protocol/interoperability fixtures and acceptance evidence.
- `docs/`: Detailed Chinese design, roadmap, compatibility, and test documentation.

## Development and Documentation

```bash
moon check --target native --deny-warn
moon check --target js --deny-warn
moon check --target wasm --deny-warn
moon fmt --check
moon test --target native
```

CI is configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml). The manually triggered S5 model matrix is in [`.github/workflows/s5-powerloss.yml`](.github/workflows/s5-powerloss.yml).

The repository keeps its detailed project and acceptance documents in Chinese. The [proposal](申报书.md), [S1-S5 transaction roadmap](docs/S1-S5事务验收路线图.md), [cleanup and durability plan](docs/残留清理与断电持久性解决方案.md), and [test guide](docs/测试说明.md) remain Chinese; this README is the English overview.

## License

Apache-2.0. The Delta Lake protocol is referenced from the [Delta Lake project](https://github.com/delta-io/delta), also under Apache-2.0. This project is an independent implementation and does not copy upstream Delta Lake engine code.
