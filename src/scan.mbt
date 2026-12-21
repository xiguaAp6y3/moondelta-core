///|
/// 比较运算符（用于文件级 min/max 统计剪枝）
#derive(Eq, Debug)
pub(all) enum CompareOp {
  EqV
  GtV
  GeV
  LtV
  LeV
}

///|
/// 谓词字面量（保留 Int64 精确值，避免 > 2^53 的整数经由 Double 舍入）
#derive(Eq, Debug)
pub(all) enum PredicateValue {
  IntVal(Int64)
  FloatVal(Double)
}

///|
#derive(Eq, Debug)
pub(all) struct ColumnPredicate {
  column : String
  op : CompareOp
  value : PredicateValue
}

///|
/// 扫描过滤条件：分区等值过滤（None 表示 SQL NULL）+ 单列统计剪枝
#derive(Eq, Debug)
pub(all) struct ScanFilter {
  partitions : Array[(String, String?)]
  predicate : ColumnPredicate?
}

///|
/// 扫描结果（不读数据文件，只做文件级规划）
#derive(Eq, Debug)
pub(all) struct ScanReport {
  files : Array[AddFile]
  skipped_partition : Int32
  skipped_stats : Int32
  matched_rows : Int64
  matched_bytes : Int64
}

///|
fn partition_matches(f : AddFile, wanted : Array[(String, String?)]) -> Bool {
  for pair in wanted {
    let (key, value) = pair
    let mut found = false
    for pv in f.partition_values {
      let (pk, pval) = pv
      if pk == key && pval == value {
        found = true
      }
    }
    if !found {
      return false
    }
  }
  true
}

///|
fn is_unsafe_double(d : Double) -> Bool {
  d.is_nan() || d.is_inf() || (d == 0.0 && 1.0 / d < 0.0)
}

///|
/// 数学精确的 Int64 vs Double 比较；遇到 NaN / Inf / -0.0 返回 None（保守不剪枝）。
fn cmp_int64_double(i : Int64, d : Double) -> Int32? {
  if is_unsafe_double(d) {
    return None
  }
  // -2^63 与 +2^63 均可精确表示为 IEEE 754 Double
  if d < -9223372036854775808.0 {
    return Some(1)
  }
  if d >= 9223372036854775808.0 {
    return Some(-1)
  }
  let t = d.trunc()
  let ti = t.to_int64()
  if i < ti {
    Some(-1)
  } else if i > ti {
    Some(1)
  } else if d == t {
    Some(0)
  } else if t < d {
    Some(-1)
  } else {
    Some(1)
  }
}

///|
fn cmp_exact(a : ExactNumber, b : ExactNumber) -> Int32? {
  match (a, b) {
    (ExactInt(x), ExactInt(y)) => Some(x.compare(y))
    (ExactFloat(x), ExactFloat(y)) =>
      if is_unsafe_double(x) || is_unsafe_double(y) {
        None
      } else {
        Some(x.compare(y))
      }
    (ExactInt(x), ExactFloat(y)) => cmp_int64_double(x, y)
    (ExactFloat(x), ExactInt(y)) =>
      match cmp_int64_double(y, x) {
        Some(c) => Some(-c)
        None => None
      }
    (ExactOutOfRange, _) | (_, ExactOutOfRange) => None
  }
}

///|
fn cmp_exact_pred(stat : ExactNumber, pred : PredicateValue) -> Int32? {
  match (stat, pred) {
    (ExactInt(a), IntVal(b)) => Some(a.compare(b))
    (ExactFloat(a), FloatVal(b)) =>
      if is_unsafe_double(a) || is_unsafe_double(b) {
        None
      } else {
        Some(a.compare(b))
      }
    (ExactInt(a), FloatVal(b)) => cmp_int64_double(a, b)
    (ExactFloat(a), IntVal(b)) =>
      match cmp_int64_double(b, a) {
        Some(c) => Some(-c)
        None => None
      }
    (ExactOutOfRange, _) => None
  }
}

///|
fn min_max_for_column(
  stats : String?,
  column : String,
) -> (ExactNumber?, ExactNumber?) {
  if column.contains(".") {
    return (None, None)
  }
  match stats {
    Some(text) => {
      let j = @json.parse(text) catch { _ => return (None, None) }
      let min_v = match json_field(j, "minValues") {
        Some(m) =>
          match json_field(m, column) {
            Some(v) => json_as_exact_number(v)
            None => None
          }
        None => None
      }
      let max_v = match json_field(j, "maxValues") {
        Some(m) =>
          match json_field(m, column) {
            Some(v) => json_as_exact_number(v)
            None => None
          }
        None => None
      }
      (min_v, max_v)
    }
    None => (None, None)
  }
}

///|
fn stats_prunes(f : AddFile, pred : ColumnPredicate) -> Bool {
  let (min_v, max_v) = min_max_for_column(f.stats, pred.column)
  match (min_v, max_v) {
    (Some(mn), Some(mx)) => {
      // 要求 min <= max；若统计异常（或含 NaN/Inf/-0.0/越界整数），保守保留文件
      match cmp_exact(mn, mx) {
        Some(order) => if order > 0 { return false }
        None => return false
      }
      match (cmp_exact_pred(mn, pred.value), cmp_exact_pred(mx, pred.value)) {
        (Some(c_mn), Some(c_mx)) =>
          match pred.op {
            EqV => c_mx < 0 || c_mn > 0
            GtV => c_mx <= 0
            GeV => c_mx < 0
            LtV => c_mn >= 0
            LeV => c_mn > 0
          }
        _ => false
      }
    }
    _ => false
  }
}

///|
/// 文件级扫描规划：分区过滤 + min/max 统计剪枝。
/// 不读取数据文件，因此可离线测试、也可用于"改动了多少行"这类审计场景。
/// stats 损坏时显式报错（不静默失真）。
pub fn scan(
  snapshot : Snapshot,
  filter : ScanFilter,
) -> ScanReport raise DeltaError {
  let files : Array[AddFile] = []
  let mut skipped_partition = 0
  let mut skipped_stats = 0
  let mut matched_rows = 0L
  let mut matched_bytes = 0L
  for f in snapshot.files {
    if !partition_matches(f, filter.partitions) {
      skipped_partition = skipped_partition + 1
      continue
    }
    let pruned = match filter.predicate {
      Some(pred) => stats_prunes(f, pred)
      None => false
    }
    if pruned {
      skipped_stats = skipped_stats + 1
      continue
    }
    let rows = stats_num_records(f.stats)
    matched_rows = matched_rows + rows
    matched_bytes = matched_bytes + f.size
    files.push(f)
  }
  { files, skipped_partition, skipped_stats, matched_rows, matched_bytes, }
}
