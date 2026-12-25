(module
  (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
  (memory (export "memory") 1 256)
  (data (i32.const 1024) "{\"ok\":true}")
  (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
  (func (export "df_dispatch") (param i32 i32) (result i64)
    (drop (call $rng (i32.const 0) (i32.const 20)))
    (i64.or (i64.shl (i64.const 1024) (i64.const 32)) (i64.const 11)))
)
