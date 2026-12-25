(module
  (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
  (memory (export "memory") 1 256)
  (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
  (func (export "df_dispatch") (param i32 i32) (result i64)
    (loop $l
      (drop (call $rng (i32.const 1) (i32.const 20)))
      (br $l))
    (i64.const 0))
)
