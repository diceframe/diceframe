(module
  (memory (export "memory") 1)
  (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
  (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
  (func (export "df_free") (param i32 i32))
)
