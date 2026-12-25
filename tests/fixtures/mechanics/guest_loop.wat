(module
  (memory (export "memory") 1 256)
  (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
  (func (export "df_dispatch") (param i32 i32) (result i64)
    (loop $l (br $l))
    (i64.const 0))
)
