(module
  (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
  (memory (export "memory") 1 256)
  (global $bump (mut i32) (i32.const 4096))
  (data (i32.const 1024) "{\"derived\":{\"demo.a\":\"0x00000000\",\"demo.b\":\"0x00000000\"},\"ok\":true}")

  (func (export "df_alloc") (param $size i32) (result i32)
    (local $p i32)
    (local.set $p (global.get $bump))
    (global.set $bump
      (i32.add (local.get $p)
        (i32.and (i32.add (local.get $size) (i32.const 7)) (i32.const -8))))
    (local.get $p)
  )

  (func $write_hex (param $offset i32) (param $value i32)
    (local $i i32)
    (local $n i32)
    (local $c i32)
    (local.set $i (i32.const 0))
    (block $done
      (loop $loop
        (br_if $done (i32.ge_u (local.get $i) (i32.const 8)))
        (local.set $n
          (i32.and
            (i32.shr_u (local.get $value)
              (i32.mul (i32.sub (i32.const 7) (local.get $i)) (i32.const 4)))
            (i32.const 15)))
        (if (i32.lt_u (local.get $n) (i32.const 10))
          (then (local.set $c (i32.add (local.get $n) (i32.const 48))))
          (else (local.set $c (i32.add (local.get $n) (i32.const 87)))))
        (i32.store8 (i32.add (local.get $offset) (local.get $i)) (local.get $c))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $loop)
      )
    )
  )
  (func (export "df_dispatch") (param $ptr i32) (param $len i32) (result i64)
    (call $write_hex (i32.const 1048) (call $rng (i32.const 1) (i32.const 20)))
    (call $write_hex (i32.const 1070) (call $rng (i32.const 2) (i32.const 6)))
    (i64.or (i64.shl (i64.const 1024) (i64.const 32)) (i64.const 67)))
)
