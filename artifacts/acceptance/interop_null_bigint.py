#!/usr/bin/env python3
"""Generate and verify real external-engine (delta-rs 1.6.6 / DuckDB 1.5.6) Delta tables
covering null/empty-string partitions, typed null partitions, single-file Parquet
checkpoints with null partitions, nested columns with null partitions, and exact Int64
boundary values around +-2^53 and Int64::MIN/MAX.

Usage:
  python artifacts/acceptance/interop_null_bigint.py --generate
  python artifacts/acceptance/interop_null_bigint.py --verify --delta-cli <path>
  python artifacts/acceptance/interop_null_bigint.py --verify-written <table-dir> [--expected-ids a,b,c]
"""
from __future__ import annotations

import argparse
import datetime as dt_mod
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from deltalake import DeltaTable, write_deltalake

try:
    import duckdb  # type: ignore
except ImportError:
    duckdb = None

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "artifacts" / "interop-null-bigint"
ORACLE_PATH = FIXTURE_ROOT / "oracle.json"

BIGINT_BOUNDARIES: list[tuple[int, str]] = [
    (-9223372036854775808, "int64_min"),
    (-9007199254740993, "neg_2p53_m1"),
    (-9007199254740992, "neg_2p53"),
    (9007199254740991, "pos_2p53_m1"),
    (9007199254740992, "pos_2p53"),
    (9007199254740993, "pos_2p53_p1"),
    (9007199254740994, "pos_2p53_p2"),
    (9223372036854775807, "int64_max"),
]

OPS = ["=", ">", ">=", "<", "<="]


def _eval_op(lhs: int, op: str, rhs: int) -> bool:
    if op == "=":
        return lhs == rhs
    if op == ">":
        return lhs > rhs
    if op == ">=":
        return lhs >= rhs
    if op == "<":
        return lhs < rhs
    if op == "<=":
        return lhs <= rhs
    raise ValueError(f"unknown op: {op}")


def _clean_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def _duckdb_connect() -> Any:
    if duckdb is None:
        return None
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    try:
        con.execute("LOAD delta;")
    except Exception:
        con.execute("INSTALL delta; LOAD delta;")
    return con


def _read_log_adds(table_dir: Path) -> list[dict[str, Any]]:
    log_dir = table_dir / "_delta_log"
    adds: list[dict[str, Any]] = []
    for p in sorted(log_dir.glob("*.json")):
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "add" in obj:
                adds.append({"log_file": p.name, "add": obj["add"]})
    return adds


def _read_checkpoint_adds(table_dir: Path) -> list[dict[str, Any]]:
    log_dir = table_dir / "_delta_log"
    cps = sorted(log_dir.glob("*.checkpoint.parquet"))
    if not cps:
        return []
    table = pq.read_table(cps[-1])
    adds: list[dict[str, Any]] = []
    for row in table.to_pylist():
        if row.get("add") is not None:
            adds.append({"checkpoint_file": cps[-1].name, "add": row["add"]})
    return adds


def _extract_raw_stats_bounds(stats_str: str, col: str) -> tuple[str | None, str | None, dict[str, Any]]:
    """Parse add.stats preserving raw JSON tokens for minValues[col]/maxValues[col]."""
    raw_min: str | None = None
    raw_max: str | None = None

    def _capture_section(section: str) -> str | None:
        m_sec = re.search(rf'"{section}"\s*:\s*\{{([^}}]*)\}}', stats_str)
        if not m_sec:
            return None
        body = m_sec.group(1)
        m_val = re.search(rf'"{re.escape(col)}"\s*:\s*([^,\s\}}]+)', body)
        return m_val.group(1) if m_val else None

    raw_min = _capture_section("minValues")
    raw_max = _capture_section("maxValues")
    parsed = json.loads(stats_str)
    return raw_min, raw_max, parsed


def _is_pure_decimal_int(token: str) -> bool:
    return bool(re.fullmatch(r"-?(0|[1-9][0-9]*)", token))


def _json_default(obj: Any) -> Any:
    if isinstance(obj, dt_mod.date):
        return obj.isoformat()
    return str(obj)


def _generate_string_null_empty(root: Path) -> dict[str, Any]:
    tdir = root / "string-null-empty"
    _clean_dir(tdir)
    schema = pa.schema([
        pa.field("id", pa.int64(), nullable=True),
        pa.field("dt", pa.string(), nullable=True),
    ])
    batches = [
        pa.table({"id": pa.array([1], type=pa.int64()), "dt": pa.array([None], type=pa.string())}, schema=schema),
        pa.table({"id": pa.array([2], type=pa.int64()), "dt": pa.array([""], type=pa.string())}, schema=schema),
        pa.table({"id": pa.array([3], type=pa.int64()), "dt": pa.array(["abc"], type=pa.string())}, schema=schema),
    ]
    for i, tbl in enumerate(batches):
        write_deltalake(
            str(tdir),
            tbl,
            mode="overwrite" if i == 0 else "append",
            partition_by=["dt"],
        )

    adds = _read_log_adds(tdir)
    pv_by_id: list[dict[str, Any]] = []
    for entry in adds:
        a = entry["add"]
        pv_by_id.append({
            "log_file": entry["log_file"],
            "path": a["path"],
            "partitionValues": a.get("partitionValues"),
            "stats": a.get("stats"),
        })

    dt_rs = DeltaTable(str(tdir))
    rows_rs = sorted(dt_rs.to_pyarrow_table().to_pylist(), key=lambda r: r["id"])

    # Observe honestly whether delta-rs preserved "" or normalized "" -> None
    dt_val_for_id2 = next(r["dt"] for r in rows_rs if r["id"] == 2)
    pv_values = [x["partitionValues"].get("dt") for x in pv_by_id]

    rows_duck = None
    con = _duckdb_connect()
    if con is not None:
        res = con.execute("SELECT id, dt FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()
        rows_duck = [{"id": r[0], "dt": r[1]} for r in res]

    return {
        "path": "string-null-empty",
        "delta_rs_rows": rows_rs,
        "duckdb_rows": rows_duck,
        "log_adds": pv_by_id,
        "empty_string_preserved_in_log": ("" in pv_values),
        "empty_string_readback_by_delta_rs": dt_val_for_id2,
        "null_partition_file_count": sum(1 for v in pv_values if v is None),
        "empty_partition_file_count": sum(1 for v in pv_values if v == ""),
        "abc_partition_file_count": sum(1 for v in pv_values if v == "abc"),
    }


def _generate_typed_null_partitions(root: Path) -> dict[str, Any]:
    """Use 4 files so every of the 5 partition types (int32, int64, bool, date32, string)
    has both null and non-null files while keeping Windows path lengths well under MAX_PATH
    (5x '__HIVE_DEFAULT_PARTITION__' nested together exceeds 260 chars on Windows).
    """
    tdir = root / "typed-null-partitions"
    _clean_dir(tdir)
    schema = pa.schema([
        pa.field("val", pa.int64(), nullable=True),
        pa.field("p_int", pa.int32(), nullable=True),
        pa.field("p_long", pa.int64(), nullable=True),
        pa.field("p_bool", pa.bool_(), nullable=True),
        pa.field("p_date", pa.date32(), nullable=True),
        pa.field("p_str", pa.string(), nullable=True),
    ])
    part_cols = ["p_int", "p_long", "p_bool", "p_date", "p_str"]
    rows = [
        # val=100: p_int & p_str are NULL
        {"val": 100, "p_int": None, "p_long": 1, "p_bool": True, "p_date": dt_mod.date(2026, 1, 1), "p_str": None},
        # val=101: p_long & p_bool are NULL
        {"val": 101, "p_int": 1, "p_long": None, "p_bool": None, "p_date": dt_mod.date(2026, 1, 1), "p_str": "x"},
        # val=102: p_date is NULL
        {"val": 102, "p_int": 2, "p_long": 2, "p_bool": False, "p_date": None, "p_str": "y"},
        # val=200: all non-NULL (with p_long > 2^53 to double-check partition literal)
        {"val": 200, "p_int": 7, "p_long": 9007199254740993, "p_bool": True, "p_date": dt_mod.date(2026, 1, 2), "p_str": "ok"},
    ]
    for i, r in enumerate(rows):
        tbl = pa.table({
            "val": pa.array([r["val"]], type=pa.int64()),
            "p_int": pa.array([r["p_int"]], type=pa.int32()),
            "p_long": pa.array([r["p_long"]], type=pa.int64()),
            "p_bool": pa.array([r["p_bool"]], type=pa.bool_()),
            "p_date": pa.array([r["p_date"]], type=pa.date32()),
            "p_str": pa.array([r["p_str"]], type=pa.string()),
        }, schema=schema)
        write_deltalake(
            str(tdir), tbl,
            mode="overwrite" if i == 0 else "append",
            partition_by=part_cols,
        )

    dt_rs = DeltaTable(str(tdir))
    rows_rs = sorted(dt_rs.to_pyarrow_table().to_pylist(), key=lambda r: r["val"])
    rows_rs_json = json.loads(json.dumps(rows_rs, default=_json_default))

    rows_duck = None
    con = _duckdb_connect()
    if con is not None:
        res = con.execute(
            "SELECT val, p_int, p_long, p_bool, CAST(p_date AS VARCHAR), p_str "
            "FROM delta_scan(?) ORDER BY val",
            [str(tdir)],
        ).fetchall()
        rows_duck = [
            {"val": r[0], "p_int": r[1], "p_long": r[2], "p_bool": r[3], "p_date": r[4], "p_str": r[5]}
            for r in res
        ]

    return {
        "path": "typed-null-partitions",
        "delta_rs_rows": rows_rs_json,
        "duckdb_rows": rows_duck,
        "log_adds": [
            {"log_file": e["log_file"], "path": e["add"]["path"], "partitionValues": e["add"].get("partitionValues")}
            for e in _read_log_adds(tdir)
        ],
    }


def _generate_checkpoint_null_partition(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    tdir = root / "checkpoint-null-partition"
    only_dir = root / "checkpoint-only-null-partition"
    _clean_dir(tdir)
    schema = pa.schema([
        pa.field("id", pa.int64(), nullable=True),
        pa.field("dt", pa.string(), nullable=True),
        pa.field("p_int", pa.int32(), nullable=True),
    ])
    t1 = pa.table({
        "id": pa.array([1], type=pa.int64()),
        "dt": pa.array([None], type=pa.string()),
        "p_int": pa.array([None], type=pa.int32()),
    }, schema=schema)
    t2 = pa.table({
        "id": pa.array([2], type=pa.int64()),
        "dt": pa.array(["2026-01-01"], type=pa.string()),
        "p_int": pa.array([42], type=pa.int32()),
    }, schema=schema)
    write_deltalake(str(tdir), t1, mode="overwrite", partition_by=["dt", "p_int"])
    write_deltalake(str(tdir), t2, mode="append", partition_by=["dt", "p_int"])

    dt_rs = DeltaTable(str(tdir))
    dt_rs.create_checkpoint()

    cp_adds = _read_checkpoint_adds(tdir)
    if not cp_adds:
        raise RuntimeError(f"Expected single-file checkpoint parquet in {tdir / '_delta_log'}")
    last_cp_file = (tdir / "_delta_log" / "_last_checkpoint")
    last_cp = json.loads(last_cp_file.read_text(encoding="utf-8"))
    cp_version = int(last_cp["version"])

    # Verify checkpoint actually stores Python None (Parquet null) in add.partitionValues
    pv_list = [dict(a["add"]["partitionValues"]) for a in cp_adds]
    has_null_dt = any(pv.get("dt") is None for pv in pv_list)
    has_null_pint = any(pv.get("p_int") is None for pv in pv_list)
    if not (has_null_dt and has_null_pint):
        raise RuntimeError(f"Checkpoint did not store null partitionValues as Parquet null: {pv_list}")

    # Copy to checkpoint-only-null-partition removing JSON logs <= cp_version
    _clean_dir(only_dir)
    shutil.copytree(tdir, only_dir, dirs_exist_ok=True)
    removed_jsons = []
    for p in sorted((only_dir / "_delta_log").glob("*.json")):
        stem_digits = p.stem
        if stem_digits.isdigit() and int(stem_digits) <= cp_version:
            removed_jsons.append(p.name)
            p.unlink()

    rows_rs = sorted(DeltaTable(str(tdir)).to_pyarrow_table().to_pylist(), key=lambda r: r["id"])
    rows_only_rs = sorted(DeltaTable(str(only_dir)).to_pyarrow_table().to_pylist(), key=lambda r: r["id"])
    assert rows_rs == rows_only_rs, (rows_rs, rows_only_rs)

    rows_duck = None
    rows_only_duck = None
    con = _duckdb_connect()
    if con is not None:
        rows_duck = [
            {"id": r[0], "dt": r[1], "p_int": r[2]}
            for r in con.execute("SELECT id, dt, p_int FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()
        ]
        rows_only_duck = [
            {"id": r[0], "dt": r[1], "p_int": r[2]}
            for r in con.execute("SELECT id, dt, p_int FROM delta_scan(?) ORDER BY id", [str(only_dir)]).fetchall()
        ]

    cp_info = {
        "path": "checkpoint-null-partition",
        "checkpoint_version": cp_version,
        "checkpoint_file": cp_adds[0]["checkpoint_file"],
        "checkpoint_partition_values": pv_list,
        "delta_rs_rows": rows_rs,
        "duckdb_rows": rows_duck,
    }
    only_info = {
        "path": "checkpoint-only-null-partition",
        "checkpoint_version": cp_version,
        "checkpoint_file": cp_adds[0]["checkpoint_file"],
        "removed_json_logs": removed_jsons,
        "checkpoint_partition_values": pv_list,
        "delta_rs_rows": rows_only_rs,
        "duckdb_rows": rows_only_duck,
    }
    return cp_info, only_info


def _generate_nested_null_partition(root: Path) -> dict[str, Any]:
    tdir = root / "nested-null-partition"
    _clean_dir(tdir)
    schema = pa.schema([
        pa.field("id", pa.int64(), nullable=True),
        pa.field("profile", pa.struct([
            pa.field("name", pa.string(), nullable=True),
            pa.field("age", pa.int32(), nullable=True),
        ]), nullable=True),
        pa.field("tags", pa.list_(pa.string()), nullable=True),
        pa.field("attrs", pa.map_(pa.string(), pa.string()), nullable=True),
        pa.field("dt", pa.string(), nullable=True),
    ])
    t1 = pa.table({
        "id": pa.array([1], type=pa.int64()),
        "profile": pa.array([{"name": "alice", "age": 30}], type=schema.field("profile").type),
        "tags": pa.array([["x", "y"]], type=schema.field("tags").type),
        "attrs": pa.array([[("k", "v")]], type=schema.field("attrs").type),
        "dt": pa.array([None], type=pa.string()),
    }, schema=schema)
    t2 = pa.table({
        "id": pa.array([2], type=pa.int64()),
        "profile": pa.array([{"name": "bob", "age": 25}], type=schema.field("profile").type),
        "tags": pa.array([["z"]], type=schema.field("tags").type),
        "attrs": pa.array([[("a", "b")]], type=schema.field("attrs").type),
        "dt": pa.array(["2026-01-01"], type=pa.string()),
    }, schema=schema)
    write_deltalake(str(tdir), t1, mode="overwrite", partition_by=["dt"])
    write_deltalake(str(tdir), t2, mode="append", partition_by=["dt"])

    rows_rs = sorted(DeltaTable(str(tdir)).to_pyarrow_table().to_pylist(), key=lambda r: r["id"])
    # Convert map list-of-tuples to JSON-friendly dict
    rows_rs_norm = []
    for r in rows_rs:
        rr = dict(r)
        if rr["attrs"] is not None:
            rr["attrs"] = dict(rr["attrs"])
        rows_rs_norm.append(rr)

    rows_duck = None
    con = _duckdb_connect()
    if con is not None:
        res = con.execute("SELECT id, profile, tags, attrs, dt FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()
        rows_duck = [
            {"id": r[0], "profile": dict(r[1]), "tags": list(r[2]), "attrs": dict(r[3]), "dt": r[4]}
            for r in res
        ]

    return {
        "path": "nested-null-partition",
        "delta_rs_rows": rows_rs_norm,
        "duckdb_rows": rows_duck,
        "log_adds": [
            {"log_file": e["log_file"], "path": e["add"]["path"], "partitionValues": e["add"].get("partitionValues")}
            for e in _read_log_adds(tdir)
        ],
    }


def _generate_big_int64(root: Path) -> dict[str, Any]:
    tdir = root / "big-int64"
    _clean_dir(tdir)
    schema = pa.schema([
        pa.field("id", pa.int64(), nullable=False),
        pa.field("label", pa.string(), nullable=False),
    ])
    for i, (val, label) in enumerate(BIGINT_BOUNDARIES):
        tbl = pa.table({
            "id": pa.array([val], type=pa.int64()),
            "label": pa.array([label], type=pa.string()),
        }, schema=schema)
        write_deltalake(str(tdir), tbl, mode="overwrite" if i == 0 else "append")

    adds = _read_log_adds(tdir)
    stats_report = []
    for e in adds:
        stats_str = e["add"].get("stats") or ""
        raw_min, raw_max, parsed = _extract_raw_stats_bounds(stats_str, "id")
        if raw_min is None or raw_max is None:
            raise RuntimeError(f"Missing id min/max stats in {e['log_file']}: {stats_str}")
        if not (_is_pure_decimal_int(raw_min) and _is_pure_decimal_int(raw_max)):
            raise RuntimeError(f"Non-exact decimal int in add.stats: min={raw_min!r}, max={raw_max!r}")
        stats_report.append({
            "log_file": e["log_file"],
            "path": e["add"]["path"],
            "raw_min": raw_min,
            "raw_max": raw_max,
            "numRecords": parsed.get("numRecords"),
        })

    rows_rs = sorted(DeltaTable(str(tdir)).to_pyarrow_table().to_pylist(), key=lambda r: r["id"])
    expected_rows = [{"id": v, "label": lbl} for v, lbl in BIGINT_BOUNDARIES]
    assert rows_rs == expected_rows, (rows_rs, expected_rows)

    rows_duck = None
    con = _duckdb_connect()
    if con is not None:
        res = con.execute("SELECT id, label FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()
        rows_duck = [{"id": r[0], "label": r[1]} for r in res]
        assert rows_duck == expected_rows, (rows_duck, expected_rows)

    return {
        "path": "big-int64",
        "delta_rs_rows": rows_rs,
        "duckdb_rows": rows_duck,
        "log_stats": stats_report,
    }


def cmd_generate() -> int:
    import deltalake

    FIXTURE_ROOT.mkdir(parents=True, exist_ok=True)
    oracle: dict[str, Any] = {
        "generator": {
            "deltalake": deltalake.__version__,
            "pyarrow": pa.__version__,
            "duckdb": duckdb.__version__ if duckdb is not None else None,
        },
        "tables": {},
    }
    oracle["tables"]["string-null-empty"] = _generate_string_null_empty(FIXTURE_ROOT)
    oracle["tables"]["typed-null-partitions"] = _generate_typed_null_partitions(FIXTURE_ROOT)
    cp_info, only_info = _generate_checkpoint_null_partition(FIXTURE_ROOT)
    oracle["tables"]["checkpoint-null-partition"] = cp_info
    oracle["tables"]["checkpoint-only-null-partition"] = only_info
    oracle["tables"]["nested-null-partition"] = _generate_nested_null_partition(FIXTURE_ROOT)
    oracle["tables"]["big-int64"] = _generate_big_int64(FIXTURE_ROOT)

    ORACLE_PATH.write_text(json.dumps(oracle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Generated fixtures under {FIXTURE_ROOT}")
    print(f"Wrote oracle: {ORACLE_PATH}")

    sne = oracle["tables"]["string-null-empty"]
    print(f"NOTE string-null-empty: delta-rs {deltalake.__version__} "
          f"empty_string_preserved_in_log={sne['empty_string_preserved_in_log']}, "
          f"readback_for_id2={sne['empty_string_readback_by_delta_rs']!r}")
    for entry in sne["log_adds"]:
        print(f"  {entry['log_file']}: partitionValues={entry['partitionValues']!r} path={entry['path']}")
    print(f"checkpoint-null-partition: {cp_info['checkpoint_file']} pvs={cp_info['checkpoint_partition_values']!r}")
    print(f"checkpoint-only-null-partition: removed={only_info['removed_json_logs']}")
    print(f"big-int64: {len(oracle['tables']['big-int64']['log_stats'])} files with exact decimal min/max")
    return 0


def _run_cli(delta_cli: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(delta_cli)] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _parse_read_output(stdout: str) -> tuple[list[str], list[list[str]]]:
    lines = stdout.splitlines()
    if len(lines) < 2:
        raise ValueError(f"Unexpected read output:\n{stdout}")
    header_cols = [c.strip() for c in lines[1].split(" | ")]
    rows = []
    for line in lines[2:]:
        # Note: preserve empty strings "" cleanly around " | "
        rows.append(line.split(" | "))
    return header_cols, rows


def _parse_scan_output(stdout: str) -> dict[str, Any]:
    out: dict[str, Any] = {"files": []}
    for line in stdout.splitlines():
        if line.startswith("total files"):
            out["total_files"] = int(line.split(":", 1)[1].strip())
        elif line.startswith("selected files"):
            out["selected_files"] = int(line.split(":", 1)[1].strip())
        elif line.startswith("skipped partition"):
            out["skipped_partition"] = int(line.split(":", 1)[1].strip())
        elif line.startswith("skipped stats"):
            out["skipped_stats"] = int(line.split(":", 1)[1].strip())
        elif line.startswith("matched rows"):
            out["matched_rows"] = int(line.split(":", 1)[1].strip())
        elif line.startswith("matched bytes"):
            out["matched_bytes"] = int(line.split(":", 1)[1].strip())
        elif line.strip().startswith("- "):
            out["files"].append(line.strip()[2:])
    return out


def _col_index(header: list[str], name: str) -> int:
    for idx, h in enumerate(header):
        if h.startswith(name + " (") or h == name:
            return idx
    raise KeyError(f"Column {name!r} not found in header {header!r}")


def _check_engine_consistency(oracle: dict[str, Any], require_duckdb: bool) -> list[str]:
    failures: list[str] = []
    con = _duckdb_connect()
    if con is None and require_duckdb:
        failures.append("duckdb is not installed (--require-duckdb)")

    for name, info in oracle["tables"].items():
        tdir = FIXTURE_ROOT / info["path"]
        rows_rs = DeltaTable(str(tdir)).to_pyarrow_table().to_pylist()
        id_key = "val" if "val" in rows_rs[0] else "id"
        rows_rs = sorted(rows_rs, key=lambda r: r[id_key])
        if name == "nested-null-partition":
            norm = []
            for r in rows_rs:
                rr = dict(r)
                if rr["attrs"] is not None:
                    rr["attrs"] = dict(rr["attrs"])
                norm.append(rr)
            rows_rs_json = norm
        else:
            rows_rs_json = json.loads(json.dumps(rows_rs, default=_json_default))
        if rows_rs_json != info["delta_rs_rows"]:
            failures.append(f"[{name}] delta-rs mismatch vs oracle: {rows_rs_json} != {info['delta_rs_rows']}")

        if con is not None and info.get("duckdb_rows") is not None:
            if name == "string-null-empty":
                res = [{"id": r[0], "dt": r[1]} for r in con.execute("SELECT id, dt FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()]
            elif name == "typed-null-partitions":
                res = [
                    {"val": r[0], "p_int": r[1], "p_long": r[2], "p_bool": r[3], "p_date": r[4], "p_str": r[5]}
                    for r in con.execute(
                        "SELECT val, p_int, p_long, p_bool, CAST(p_date AS VARCHAR), p_str FROM delta_scan(?) ORDER BY val",
                        [str(tdir)],
                    ).fetchall()
                ]
            elif name in ("checkpoint-null-partition", "checkpoint-only-null-partition"):
                res = [{"id": r[0], "dt": r[1], "p_int": r[2]} for r in con.execute("SELECT id, dt, p_int FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()]
            elif name == "nested-null-partition":
                res = [
                    {"id": r[0], "profile": dict(r[1]), "tags": list(r[2]), "attrs": dict(r[3]), "dt": r[4]}
                    for r in con.execute("SELECT id, profile, tags, attrs, dt FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()
                ]
            elif name == "big-int64":
                res = [{"id": r[0], "label": r[1]} for r in con.execute("SELECT id, label FROM delta_scan(?) ORDER BY id", [str(tdir)]).fetchall()]
            else:
                res = None
            if res != info["duckdb_rows"]:
                failures.append(f"[{name}] DuckDB mismatch vs oracle: {res} != {info['duckdb_rows']}")
    return failures


def _expect_scan(
    delta_cli: Path,
    label: str,
    table_dir: Path,
    args: list[str],
    expected_files: int,
    failures: list[str],
) -> None:
    proc = _run_cli(delta_cli, ["scan", str(table_dir)] + args)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip().replace("\n", " | ")
        failures.append(f"[{label}] scan {' '.join(args)} exited {proc.returncode}: {err}")
        return
    parsed = _parse_scan_output(proc.stdout)
    got = parsed.get("selected_files")
    if got != expected_files:
        failures.append(f"[{label}] scan {' '.join(args)}: selected_files={got}, expected={expected_files}")
    else:
        print(f"PASS [{label}] scan {' '.join(args)} -> selected={got}")


def cmd_verify(delta_cli: Path, require_duckdb: bool) -> int:
    if not ORACLE_PATH.exists():
        print(f"ERROR: oracle not found at {ORACLE_PATH}; run --generate first", file=sys.stderr)
        return 2
    if not delta_cli.exists():
        print(f"ERROR: delta-cli not found at {delta_cli}", file=sys.stderr)
        return 2

    oracle = json.loads(ORACLE_PATH.read_text(encoding="utf-8"))
    failures: list[str] = []

    # 1. External engine consistency
    eng_fail = _check_engine_consistency(oracle, require_duckdb)
    if eng_fail:
        failures.extend(eng_fail)
    else:
        eng_note = "delta-rs + DuckDB" if duckdb is not None else "delta-rs (DuckDB not installed)"
        print(f"PASS external engines ({eng_note}): all {len(oracle['tables'])} tables match oracle.json")

    # 2. string-null-empty
    sne_info = oracle["tables"]["string-null-empty"]
    sne_dir = FIXTURE_ROOT / "string-null-empty"
    if not sne_info["empty_string_preserved_in_log"]:
        print("NOTE [string-null-empty]: delta-rs normalized '' to null in _delta_log")
    elif sne_info["empty_string_readback_by_delta_rs"] is None:
        print(
            "NOTE [string-null-empty]: delta-rs wrote partitionValues={'dt': ''} and dt=/ in _delta_log, "
            "but reads id=2 back as None; DuckDB 1.5.6 reads id=2 back as ''. "
            "Checking moondelta CLI against raw _delta_log / DuckDB truth."
        )
    proc = _run_cli(delta_cli, ["read", str(sne_dir), "--limit", "100"])
    if proc.returncode != 0:
        failures.append(f"[string-null-empty] read exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}")
    else:
        hdr, rows = _parse_read_output(proc.stdout)
        id_i, dt_i = _col_index(hdr, "id"), _col_index(hdr, "dt")
        got = {int(r[id_i]): r[dt_i] for r in rows}
        # Compare against raw _delta_log / DuckDB truth (preserving "" vs NULL)
        truth_rows = sne_info["duckdb_rows"] if sne_info.get("duckdb_rows") is not None else sne_info["delta_rs_rows"]
        exp = {
            r["id"]: ("NULL" if r["dt"] is None else r["dt"])
            for r in truth_rows
        }
        if got != exp:
            failures.append(f"[string-null-empty] read mismatch: got={got!r}, expected={exp!r}")
        else:
            print(f"PASS [string-null-empty] read: {got!r}")
    _expect_scan(delta_cli, "string-null-empty", sne_dir, ["--partition-null", "dt"], sne_info["null_partition_file_count"], failures)
    if sne_info["empty_string_preserved_in_log"]:
        _expect_scan(delta_cli, "string-null-empty", sne_dir, ["--partition", "dt="], sne_info["empty_partition_file_count"], failures)
    _expect_scan(delta_cli, "string-null-empty", sne_dir, ["--partition", "dt=abc"], sne_info["abc_partition_file_count"], failures)

    # 3. typed-null-partitions
    tnp_info = oracle["tables"]["typed-null-partitions"]
    tnp_dir = FIXTURE_ROOT / "typed-null-partitions"
    proc = _run_cli(delta_cli, ["read", str(tnp_dir), "--limit", "100"])
    if proc.returncode != 0:
        failures.append(f"[typed-null-partitions] read exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}")
    else:
        hdr, rows = _parse_read_output(proc.stdout)
        val_i = _col_index(hdr, "val")
        by_val = {int(r[val_i]): {hdr[j].split(" (")[0]: r[j] for j in range(len(hdr))} for r in rows}
        exp_rows = tnp_info["delta_rs_rows"]
        if len(by_val) != len(exp_rows):
            failures.append(f"[typed-null-partitions] expected {len(exp_rows)} rows, got {len(by_val)}: {by_val!r}")
        else:
            ok = True
            for er in exp_rows:
                got_r = by_val.get(er["val"], {})
                for col in ("p_int", "p_long", "p_bool", "p_date", "p_str"):
                    ev = er[col]
                    if ev is None:
                        exp_disp = "NULL"
                    elif isinstance(ev, bool):
                        exp_disp = "true" if ev else "false"
                    elif col == "p_date":
                        # moondelta displays date as integer days since epoch or ISO date
                        d = dt_mod.date.fromisoformat(ev)
                        exp_days = str((d - dt_mod.date(1970, 1, 1)).days)
                        if got_r.get(col) not in (ev, exp_days):
                            failures.append(f"[typed-null-partitions] val={er['val']} {col}: got {got_r.get(col)!r}, expected {ev!r} or {exp_days!r}")
                            ok = False
                        continue
                    else:
                        exp_disp = str(ev)
                    if got_r.get(col) != exp_disp:
                        failures.append(f"[typed-null-partitions] val={er['val']} {col}: got {got_r.get(col)!r}, expected {exp_disp!r}")
                        ok = False
            if ok:
                print(f"PASS [typed-null-partitions] read: all {len(exp_rows)} mixed null/non-null rows match")
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition-null", "p_int"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition", "p_int=7"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition-null", "p_long"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition", "p_long=9007199254740993"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition-null", "p_bool"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition-null", "p_date"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition-null", "p_str"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition-null", "p_int", "--partition-null", "p_str"], 1, failures)
    _expect_scan(delta_cli, "typed-null-partitions", tnp_dir, ["--partition", "p_int=7", "--partition-null", "p_str"], 0, failures)

    # 4. checkpoint-null-partition & checkpoint-only-null-partition
    for cp_name in ("checkpoint-null-partition", "checkpoint-only-null-partition"):
        cdir = FIXTURE_ROOT / cp_name
        proc = _run_cli(delta_cli, ["read", str(cdir), "--limit", "100"])
        if proc.returncode != 0:
            failures.append(f"[{cp_name}] read exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}")
        else:
            hdr, rows = _parse_read_output(proc.stdout)
            id_i, dt_i, pi_i = _col_index(hdr, "id"), _col_index(hdr, "dt"), _col_index(hdr, "p_int")
            got = {int(r[id_i]): (r[dt_i], r[pi_i]) for r in rows}
            exp = {1: ("NULL", "NULL"), 2: ("2026-01-01", "42")}
            if got != exp:
                failures.append(f"[{cp_name}] read mismatch: got={got!r}, expected={exp!r}")
            else:
                print(f"PASS [{cp_name}] read: {got!r}")
        _expect_scan(delta_cli, cp_name, cdir, ["--partition-null", "dt"], 1, failures)
        _expect_scan(delta_cli, cp_name, cdir, ["--partition-null", "p_int"], 1, failures)
        _expect_scan(delta_cli, cp_name, cdir, ["--partition", "dt=2026-01-01"], 1, failures)
        _expect_scan(delta_cli, cp_name, cdir, ["--partition", "p_int=42"], 1, failures)

    # 5. nested-null-partition
    nnp_dir = FIXTURE_ROOT / "nested-null-partition"
    proc = _run_cli(delta_cli, ["read", str(nnp_dir), "--limit", "100"])
    if proc.returncode != 0:
        failures.append(f"[nested-null-partition] read exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}")
    else:
        hdr, rows = _parse_read_output(proc.stdout)
        id_i, dt_i = _col_index(hdr, "id"), _col_index(hdr, "dt")
        prof_i, tags_i, attrs_i = _col_index(hdr, "profile"), _col_index(hdr, "tags"), _col_index(hdr, "attrs")
        got = {int(r[id_i]): r[dt_i] for r in rows}
        if got != {1: "NULL", 2: "2026-01-01"}:
            failures.append(f"[nested-null-partition] read dt mismatch: {got!r}")
        else:
            row1 = next(r for r in rows if int(r[id_i]) == 1)
            row2 = next(r for r in rows if int(r[id_i]) == 2)
            if "alice" not in row1[prof_i] or "x" not in row1[tags_i] or "k" not in row1[attrs_i]:
                failures.append(f"[nested-null-partition] row1 nested mismatch: {row1!r}")
            elif "bob" not in row2[prof_i] or "z" not in row2[tags_i] or "a" not in row2[attrs_i]:
                failures.append(f"[nested-null-partition] row2 nested mismatch: {row2!r}")
            else:
                print(f"PASS [nested-null-partition] read: dt={got!r}, nested values verified")
    _expect_scan(delta_cli, "nested-null-partition", nnp_dir, ["--partition-null", "dt"], 1, failures)
    _expect_scan(delta_cli, "nested-null-partition", nnp_dir, ["--partition", "dt=2026-01-01"], 1, failures)

    # 6. big-int64 read + 5 ops x 8 boundaries
    bi_dir = FIXTURE_ROOT / "big-int64"
    proc = _run_cli(delta_cli, ["read", str(bi_dir), "--limit", "100"])
    if proc.returncode != 0:
        failures.append(f"[big-int64] read exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}")
    else:
        hdr, rows = _parse_read_output(proc.stdout)
        id_i, lbl_i = _col_index(hdr, "id"), _col_index(hdr, "label")
        got = sorted((int(r[id_i]), r[lbl_i]) for r in rows)
        exp = sorted((v, lbl) for v, lbl in BIGINT_BOUNDARIES)
        if got != exp:
            failures.append(f"[big-int64] read mismatch: got={got!r}, expected={exp!r}")
        else:
            print(f"PASS [big-int64] read: all {len(exp)} exact Int64 boundaries match")

    bi_false_negatives = 0
    bi_overkeeps = 0
    for val, label in BIGINT_BOUNDARIES:
        for op in OPS:
            expr = f"id{op}{val}"
            expected = sum(1 for v, _ in BIGINT_BOUNDARIES if _eval_op(v, op, val))
            proc = _run_cli(delta_cli, ["scan", str(bi_dir), "--where", expr])
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip().replace("\n", " | ")
                failures.append(f"[big-int64] scan --where {expr} exited {proc.returncode}: {err}")
                continue
            parsed = _parse_scan_output(proc.stdout)
            got_files = parsed.get("selected_files", -1)
            got_rows = parsed.get("matched_rows", -1)
            if got_files < expected or got_rows < expected:
                bi_false_negatives += 1
                failures.append(
                    f"[big-int64] FALSE NEGATIVE on {expr} ({label}): "
                    f"selected_files={got_files}, matched_rows={got_rows}, expected={expected}"
                )
            elif got_files > expected or got_rows > expected:
                bi_overkeeps += 1
                failures.append(
                    f"[big-int64] imprecise pruning on {expr} ({label}): "
                    f"selected_files={got_files}, matched_rows={got_rows}, expected={expected}"
                )
    if bi_false_negatives == 0 and bi_overkeeps == 0:
        print(f"PASS [big-int64] scan matrix: {len(BIGINT_BOUNDARIES) * len(OPS)}/40 exact (0 false negatives, 0 over-keeps)")

    # Overflow check: Int64::MAX + 1 must fail cleanly (non-zero exit, stderr)
    ovf_proc = _run_cli(delta_cli, ["scan", str(bi_dir), "--where", "id=9223372036854775808"])
    if ovf_proc.returncode == 0:
        failures.append("[big-int64] overflow id=9223372036854775808 exited 0 (expected non-zero)")
    elif not ovf_proc.stderr.strip():
        failures.append(f"[big-int64] overflow exited {ovf_proc.returncode} but stderr was empty (stdout={ovf_proc.stdout.strip()!r})")
    else:
        print(f"PASS [big-int64] overflow rejected cleanly: exit={ovf_proc.returncode} stderr={ovf_proc.stderr.strip()!r}")

    if failures:
        print(f"\nFAIL: {len(failures)} check(s) failed:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nALL CHECKS PASSED")
    return 0


def cmd_verify_written(table_dir: Path, expected_ids: list[int] | None, col_name: str) -> int:
    if not table_dir.exists():
        print(f"ERROR: directory not found: {table_dir}", file=sys.stderr)
        return 2
    adds = _read_log_adds(table_dir)
    if not adds:
        print(f"ERROR: no add actions found in {table_dir / '_delta_log'}", file=sys.stderr)
        return 1

    # Check raw add.stats JSON exactness
    for e in adds:
        stats_str = e["add"].get("stats")
        if not stats_str:
            print(f"ERROR: missing stats in {e['log_file']}", file=sys.stderr)
            return 1
        raw_min, raw_max, _ = _extract_raw_stats_bounds(stats_str, col_name)
        if raw_min is None or raw_max is None:
            print(f"ERROR: missing {col_name} min/max in stats ({e['log_file']}): {stats_str}", file=sys.stderr)
            return 1
        if not (_is_pure_decimal_int(raw_min) and _is_pure_decimal_int(raw_max)):
            print(f"ERROR: non-exact decimal integer in {e['log_file']}: min={raw_min!r}, max={raw_max!r}", file=sys.stderr)
            return 1
        print(f"PASS raw add.stats ({e['log_file']}): {col_name} min={raw_min} max={raw_max}")

    # Verify delta-rs readback
    rows_rs = DeltaTable(str(table_dir)).to_pyarrow_table().to_pylist()
    got_ids_rs = sorted(r[col_name] for r in rows_rs)
    if expected_ids is not None:
        exp_sorted = sorted(expected_ids)
        if got_ids_rs != exp_sorted:
            print(f"ERROR: delta-rs readback mismatch: got={got_ids_rs}, expected={exp_sorted}", file=sys.stderr)
            return 1
    print(f"PASS delta-rs readback: {len(got_ids_rs)} exact int64 value(s): {got_ids_rs}")

    # Verify DuckDB readback & WHERE equality on every distinct value
    con = _duckdb_connect()
    if con is not None:
        got_ids_duck = [r[0] for r in con.execute(f"SELECT {col_name} FROM delta_scan(?) ORDER BY {col_name}", [str(table_dir)]).fetchall()]
        if got_ids_duck != got_ids_rs:
            print(f"ERROR: DuckDB readback mismatch: got={got_ids_duck}, delta-rs={got_ids_rs}", file=sys.stderr)
            return 1
        for v in sorted(set(got_ids_duck)):
            cnt = con.execute(
                f"SELECT COUNT(*) FROM delta_scan(?) WHERE {col_name} = ?",
                [str(table_dir), v],
            ).fetchone()[0]
            exp_cnt = sum(1 for x in got_ids_duck if x == v)
            if cnt != exp_cnt:
                print(f"ERROR: DuckDB WHERE {col_name}={v} returned {cnt}, expected {exp_cnt}", file=sys.stderr)
                return 1
        print(f"PASS DuckDB readback + exact WHERE filters: {len(got_ids_duck)} value(s)")
    else:
        print("NOTE: DuckDB not installed; skipped DuckDB check")

    # Also verify raw stats bounds match the exact min/max of actual rows in each file
    all_min = min(int(_extract_raw_stats_bounds(e["add"]["stats"], col_name)[0]) for e in adds)
    all_max = max(int(_extract_raw_stats_bounds(e["add"]["stats"], col_name)[1]) for e in adds)
    if all_min != min(got_ids_rs) or all_max != max(got_ids_rs):
        print(f"ERROR: global stats bounds [{all_min}, {all_max}] != actual [{min(got_ids_rs)}, {max(got_ids_rs)}]", file=sys.stderr)
        return 1
    print(f"PASS global add.stats bounds match actual data: [{all_min}, {all_max}]")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="External-engine null-partition and big-int64 interop fixtures & verifier")
    parser.add_argument("--generate", action="store_true", help="Regenerate fixtures and oracle.json")
    parser.add_argument("--verify", action="store_true", help="Verify fixtures against oracle.json and delta CLI (default)")
    parser.add_argument(
        "--delta-cli",
        type=Path,
        default=REPO_ROOT / "_build" / "native" / "debug" / "build" / "cmd" / "delta" / "delta.exe",
        help="Path to delta CLI binary",
    )
    parser.add_argument("--require-duckdb", action="store_true", help="Fail if DuckDB is not installed")
    parser.add_argument("--verify-written", type=Path, default=None, help="Verify a moondelta-core-written big-int64 table")
    parser.add_argument("--expected-ids", type=str, default=None, help="Comma-separated expected Int64 values for --verify-written")
    parser.add_argument("--col", type=str, default="id", help="Int64 column name for --verify-written (default: id)")
    args = parser.parse_args()

    if args.generate:
        return cmd_generate()
    if args.verify_written is not None:
        exp = [int(x.strip()) for x in args.expected_ids.split(",") if x.strip()] if args.expected_ids else None
        return cmd_verify_written(args.verify_written, exp, args.col)
    return cmd_verify(args.delta_cli, args.require_duckdb)


if __name__ == "__main__":
    raise SystemExit(main())
