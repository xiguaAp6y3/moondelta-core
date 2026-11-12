fn main {
  let root = "verified-table"
  let schema = "{\"type\":\"struct\",\"fields\":[{\"name\":\"id\",\"type\":\"long\",\"nullable\":false,\"metadata\":{}}]}"
  let v0 = @delta.create_table(root, schema, []) catch { e => abort("create: \{e}") }
  let cols : Array[@delta.ReadColumn] = [{ name: "id", type_: @delta.Int64Type, cells: [@delta.CellI64(7L)] }]
  let (v1, txn) = @delta.append_rows_with_txn(root, cols, 1750000000000L) catch { e => abort("append: \{e}") }
  let table = @delta.DeltaTable::open(root) catch { e => abort("open: \{e}") }
  let snapshot = table.snapshot() catch { e => abort("snapshot: \{e}") }
  let rows = @delta.read_snapshot(root, snapshot, None) catch { e => abort("read: \{e}") }
  guard v0 == 0 && v1 == 1 && snapshot.total_rows == 1L else { abort("version/rows mismatch") }
  guard @delta.cell_to_display(rows.columns[0].cells[0]) == "7" else { abort("content mismatch") }
  guard txn.length() == 32 else { abort("transaction id mismatch") }
  println("ok: registry 0.4.0 v0->v1 rows=1 id=7 txn_id_length=\{txn.length()}")
}
