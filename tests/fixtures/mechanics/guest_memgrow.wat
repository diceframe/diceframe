(module
  (memory (export "memory") 1 512)
  (func (export "df_alloc") (param i32) (result i32) (memory.grow (i32.const 256)))
  (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
)
