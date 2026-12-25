(module
  (import "wasi_snapshot_preview1" "fd_write" (func $fd_write (param i32 i32 i32 i32) (result i32)))
  (memory (export "memory") 1)
  (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
  (func (export "df_dispatch") (param i32 i32) (result i64)
    (drop (call $fd_write (i32.const 0) (i32.const 0) (i32.const 0) (i32.const 0)))
    (i64.const 0))
)
