fn main {
  // (a) Write & scan exact Int64 (> 2^53) via published 0.5.0 package
  let root = "verified-table"
  let schema = "{\"type\":\"struct\",\"fields\":[{\"name\":\"id\",\"type\":\"long\",\"nullable\":false,\"metadata\":{}}]}"
  let v0 = @delta.create_table(root, schema, []) catch {
    e => abort("create: \{e}")
  }
  let target = 9007199254740993L
  let threshold = 9007199254740992L
  let cols : Array[@delta.ReadColumn] = [
    { name: "id", type_: @delta.Int64Type, cells: [@delta.CellI64(target)] },
  ]
  let (v1, txn) = @delta.append_rows_with_txn(root, cols, 1750000000000L) catch {
    e => abort("append: \{e}")
  }
  let table = @delta.DeltaTable::open(root) catch { e => abort("open: \{e}") }
  let snapshot = table.snapshot() catch { e => abort("snapshot: \{e}") }
  let keep = @delta.scan(snapshot, {
    partitions: [],
    predicate: Some({ column: "id", op: @delta.GtV, value: @delta.IntVal(threshold) }),
  })
  let skip = @delta.scan(snapshot, {
    partitions: [],
    predicate: Some({ column: "id", op: @delta.EqV, value: @delta.IntVal(threshold) }),
  })
  let rows = @delta.read_snapshot(root, snapshot, None) catch {
    e => abort("read: \{e}")
  }
  guard v0 == 0 && v1 == 1 && snapshot.total_rows == 1L else {
    abort("version/rows mismatch")
  }
  guard keep.files.length() == 1 && keep.skipped_stats == 0 else {
    abort("expected id>2^53 to keep 1 file")
  }
  guard skip.files.length() == 0 && skip.skipped_stats == 1 else {
    abort("expected id=2^53 to skip 1 file")
  }
  guard @delta.cell_to_display(rows.columns[0].cells[0]) == "9007199254740993" else {
    abort("content mismatch")
  }
  guard txn.length() == 32 else { abort("transaction id mismatch") }

  // (b) Read real delta-rs checkpoint-only table with null partitions
  let cp_root = "../../interop-null-bigint/checkpoint-only-null-partition"
  let cp_table = @delta.DeltaTable::open(cp_root) catch {
    e => abort("cp open: \{e}")
  }
  let cp_snap = cp_table.snapshot() catch { e => abort("cp snapshot: \{e}") }
  let cp_null_scan = @delta.scan(cp_snap, {
    partitions: [("dt", None)],
    predicate: None,
  })
  let cp_rows = @delta.read_snapshot(cp_root, cp_snap, None) catch {
    e => abort("cp read: \{e}")
  }
  guard cp_snap.files.length() == 2 && cp_null_scan.files.length() == 1 else {
    abort("checkpoint null scan mismatch")
  }
  guard cp_rows.row_count == 2 else { abort("checkpoint row count mismatch") }
  let mut dt_idx = -1
  let mut pint_idx = -1
  for i = 0; i < cp_rows.columns.length(); i = i + 1 {
    if cp_rows.columns[i].name == "dt" {
      dt_idx = i
    }
    if cp_rows.columns[i].name == "p_int" {
      pint_idx = i
    }
  }
  guard dt_idx >= 0 && pint_idx >= 0 else {
    abort("checkpoint partition columns missing")
  }
  let mut saw_both_null = false
  let mut saw_non_null = false
  for r = 0; r < cp_rows.row_count; r = r + 1 {
    match (cp_rows.columns[dt_idx].cells[r], cp_rows.columns[pint_idx].cells[r]) {
      (@delta.CellNull, @delta.CellNull) => saw_both_null = true
      (@delta.CellStr("2026-01-01"), @delta.CellI32(42)) => saw_non_null = true
      _ => abort("unexpected checkpoint partition cell pair")
    }
  }
  guard saw_both_null && saw_non_null else {
    abort("checkpoint null/non-null rows mismatch")
  }
  println(
    "ok: registry 0.5.0 v0->v1 id=9007199254740993 keep=1 skip=1 txn_id_length=\{txn.length()} cp_rows=2 cp_null_scan=1",
  )
}
