# Vendored dependency: mizchi/parquet

- Upstream: https://github.com/mizchi/parquet
- Version: 0.2.2 (published 2026-09-24)
- License: Apache-2.0 (see LICENSE in this directory)

## Why vendored

`mizchi/parquet@0.2.2` declares `mizchi/duckdb@0.6.4` as a module dependency. That
package still ships the legacy `moon.mod.json` manifest, which the current MoonBit
toolchain (`moonc >= 0.10.15`) rejects ("no longer supported"). The dependency is only
used by the upstream `src/cmd/duckdb_e2e` and `src/playground_bridge` sub-packages, so
this vendored copy drops those two sub-packages and all DuckDB-related code. The reader
implementation is unchanged; the writer was extended in this repository (see below).

## Modifications vs upstream

1. Removed `src/cmd/duckdb_e2e` and `src/playground_bridge` (DuckDB interoperability demos).
2. Added `shredded.mbt` (leaf value + definition/repetition-level slot streams for
   nested reads) and `writer_shredded.mbt` (nested schema tree and slot-stream
   writer). Fixed the definition-level increment rule so both OPTIONAL and REPEATED
   levels increment, as required by the Parquet specification.
3. Extended `writer.mbt` to support `BOOLEAN`, `FLOAT` and `DOUBLE` columns
   (plain encoding) plus `DATE` and `TIMESTAMP_MICROS` logical annotations.
   Upstream only wrote `INT32` / `INT64` / `BYTE_ARRAY` columns.
4. Applied `moonc >= 1.0.0-rc1` compatibility and warning fixes (`2026-11-27`):
   - `moon.pkg`: removed unused `moonbitlang/core/bench` import and gated
     `moonbitlang/x/fs` behind `#cfg(any(target="native", target="wasm", target="wasm-gc"))`
     to match `lib_io_default.mbt` (avoiding unused-import warnings on `js`).
   - `error.mbt`, `types.mbt`: migrated trailing `} derive(...)` syntax to
     leading `#derive(...)` attributes (`pkg.generated.mbti` unchanged).
   - `encodings.mbt`, `reader.mbt`, `writer_shredded.mbt`: removed unused private
     functions `decode_delta_binary_packed`, `build_rows`, and `collect_write_leaves`.
   - `writer.mbt`: removed unreachable wildcard arm in `writer_type_code`.
   - Formatted `src/vendor/parquet/` with `moon fmt`.

## License compliance

This directory is a redistribution of Apache-2.0 licensed code; the original LICENSE is
kept as `LICENSE`. Attribution to the upstream project is kept in this NOTICE file and in
the project README.
