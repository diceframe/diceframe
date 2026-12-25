(module
  (memory (export "memory") 1 256)
  (data (i32.const 1024) "{\"error\":{\"code\":\"demo_failed\",\"message_key\":\"demo.failed\"},\"ok\":false}")
  (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
  (func (export "df_dispatch") (param i32 i32) (result i64)
    (i64.or (i64.shl (i64.const 1024) (i64.const 32)) (i64.const 71)))
)
