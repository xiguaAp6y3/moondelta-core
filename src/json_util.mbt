///|
/// JSON 访问小工具。核心 json 包以 prelude 形式导出类型与构造子，
/// 这里统一用模式匹配读取，避免 deprecated accessor。
pub fn json_as_object(j : Json) -> Map[String, Json]? {
  match j {
    Object(m) => Some(m)
    _ => None
  }
}

///|
pub fn json_as_array(j : Json) -> Array[Json]? {
  match j {
    Array(a) => Some(a)
    _ => None
  }
}

///|
pub fn json_as_string(j : Json) -> String? {
  match j {
    String(s) => Some(s)
    _ => None
  }
}

///|
pub fn json_as_double(j : Json) -> Double? {
  match j {
    Number(n, repr=_) => Some(n)
    _ => None
  }
}

///|
/// JSON 数值的精确表示，避免超过 2^53 的 Int64 经由 Double 静默舍入。
#derive(Eq, Debug)
pub(all) enum ExactNumber {
  ExactInt(Int64)
  ExactFloat(Double)
  ExactOutOfRange
}

///|
fn is_pure_decimal_int(raw : String) -> Bool {
  if raw.length() == 0 {
    return false
  }
  let mut i = 0
  if raw[0] == '-' {
    if raw.length() == 1 {
      return false
    }
    i = 1
  }
  while i < raw.length() {
    let code = raw[i].to_int()
    if code < 48 || code > 57 {
      return false
    }
    i = i + 1
  }
  true
}

///|
fn parse_exact_int64(raw : String) -> Int64? {
  if !is_pure_decimal_int(raw) {
    return None
  }
  let neg = raw[0] == '-'
  let start = if neg { 1 } else { 0 }
  let limit = if neg { -9223372036854775808L } else { -9223372036854775807L }
  let multmin = limit / 10L
  let mut acc = 0L
  let mut i = start
  while i < raw.length() {
    let digit = (raw[i].to_int() - 48).to_int64()
    if acc < multmin {
      return None
    }
    acc = acc * 10L
    if acc < limit + digit {
      return None
    }
    acc = acc - digit
    i = i + 1
  }
  Some(if neg { acc } else { -acc })
}

///|
pub fn json_as_exact_number(j : Json) -> ExactNumber? {
  match j {
    Number(n, repr=Some(raw)) =>
      if is_pure_decimal_int(raw) {
        match parse_exact_int64(raw) {
          Some(v) => Some(ExactInt(v))
          None => Some(ExactOutOfRange)
        }
      } else {
        Some(ExactFloat(n))
      }
    Number(n, repr=None) => Some(ExactFloat(n))
    _ => None
  }
}

///|
pub fn json_as_int(j : Json) -> Int32? {
  match json_as_int64(j) {
    Some(v) =>
      if v >= -2147483648L && v <= 2147483647L {
        Some(v.to_int())
      } else {
        None
      }
    None => None
  }
}

///|
pub fn json_as_int64(j : Json) -> Int64? {
  match j {
    Number(_, repr=Some(raw)) => parse_exact_int64(raw)
    Number(n, repr=None) =>
      if !n.is_nan() &&
        !n.is_inf() &&
        n.floor() == n &&
        n >= -9007199254740992.0 &&
        n <= 9007199254740992.0 {
        Some(n.to_int64())
      } else {
        None
      }
    _ => None
  }
}

///|
pub fn json_as_bool(j : Json) -> Bool? {
  match j {
    True => Some(true)
    False => Some(false)
    _ => None
  }
}

///|
/// 读取对象字段
pub fn json_field(j : Json, key : String) -> Json? {
  match json_as_object(j) {
    Some(m) => m.get(key)
    None => None
  }
}

///|
/// 读取对象字段为字符串
pub fn json_field_string(j : Json, key : String) -> String? {
  match json_field(j, key) {
    Some(v) => json_as_string(v)
    None => None
  }
}

///|
/// 读取对象字段为 Int64
pub fn json_field_int64(j : Json, key : String) -> Int64? {
  match json_field(j, key) {
    Some(v) => json_as_int64(v)
    None => None
  }
}

///|
/// 读取对象字段为 Int
pub fn json_field_int(j : Json, key : String) -> Int32? {
  match json_field(j, key) {
    Some(v) => json_as_int(v)
    None => None
  }
}

///|
/// 读取对象字段为 Bool
pub fn json_field_bool(j : Json, key : String) -> Bool? {
  match json_field(j, key) {
    Some(v) => json_as_bool(v)
    None => None
  }
}

///|
/// 读取对象字段为数组
pub fn json_field_array(j : Json, key : String) -> Array[Json]? {
  match json_field(j, key) {
    Some(v) => json_as_array(v)
    None => None
  }
}

///|
/// JSON 对象 → (key, value-string) 列表（用于 configuration / operationParameters）
pub fn json_object_pairs_string(j : Json) -> Array[(String, String)] {
  let out : Array[(String, String)] = []
  match json_as_object(j) {
    Some(m) =>
      for k, v in m {
        match json_as_string(v) {
          Some(s) => out.push((k, s))
          None =>
            match json_as_double(v) {
              Some(d) => out.push((k, d.to_string()))
              None => ()
            }
        }
      }
    None => ()
  }
  out
}

///|
/// JSON 对象 → (key, value?) 列表（用于 partitionValues，保留 JSON null 为 None）
pub fn json_object_pairs_nullable(j : Json) -> Array[(String, String?)] {
  let out : Array[(String, String?)] = []
  match json_as_object(j) {
    Some(m) =>
      for k, v in m {
        match v {
          Null => out.push((k, None))
          String(s) => out.push((k, Some(s)))
          _ => ()
        }
      }
    None => ()
  }
  out
}
