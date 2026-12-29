(module
  (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
  (memory (export "memory") 6)
  ;; Pre-encoded canonical JSON responses (synthetic, no game content).
  (data (i32.const 1024) "{\"derived\":{\"strike_bonus\":2},\"ok\":true}")  ;; derive (40B)
  (data (i32.const 2048) "{\"actions\":[{\"id\":\"strike\",\"intent_schema\":{\"additionalProperties\":false,\"properties\":{\"target\":{\"type\":\"string\"}},\"required\":[\"target\"],\"type\":\"object\"}}],\"ok\":true}")  ;; available_actions (166B)
  (data (i32.const 4096) "{\"ok\":true,\"state\":[{\"scope\":\"game\",\"value\":{\"events\":1}}],\"view\":{\"note\":\"event\"}}")  ;; on_event (83B)
  (data (i32.const 8192) "{\"effects\":[],\"ok\":true,\"state\":[{\"scope\":\"game\",\"value\":{\"strikes\":1}}],\"view\":{\"note\":\"strike\"}}")  ;; no-op fallback (98B)
  ;; resolve response is assembled in page 5 from prefix (53B) + params.target + suffix (88B).
  (data (i32.const 10240) "{\"effects\":[{\"amount\":2,\"op\":\"deal_damage\",\"target\":\"")
  (data (i32.const 11264) "\"}],\"ok\":true,\"state\":[{\"scope\":\"game\",\"value\":{\"strikes\":1}}],\"view\":{\"note\":\"strike\"}}")
  (data (i32.const 12288) "\"params\":{\"target\":\"")  ;; needle (20B)
  (data (i32.const 6144) "\"hook\":\"")  ;; hook key (8B)
  (global $req_ptr (mut i32) (i32.const 0))
  (global $req_len (mut i32) (i32.const 0))

  ;; Input buffer sits in pages 0..4 (16384..); output buffer sits in page 5 (327680).
  (func (export "df_alloc") (param $size i32) (result i32)
    (i32.const 16384))

  ;; Return absolute pointer of needle in [from, req_ptr + req_len), or -1.
  (func $find_from (param $from i32) (param $needle i32) (param $nlen i32) (result i32)
    (local $p i32) (local $j i32) (local $end i32)
    (local.set $end (i32.add (global.get $req_ptr) (global.get $req_len)))
    (local.set $p (local.get $from))
    (block $done
      (loop $outer
        (br_if $done (i32.gt_u (i32.add (local.get $p) (local.get $nlen)) (local.get $end)))
        (local.set $j (i32.const 0))
        (block $next
          (loop $inner
            (br_if $next (i32.ge_u (local.get $j) (local.get $nlen)))
            (if (i32.ne
                  (i32.load8_u (i32.add (local.get $p) (local.get $j)))
                  (i32.load8_u (i32.add (local.get $needle) (local.get $j))))
              (then (br $next)))
            (local.set $j (i32.add (local.get $j) (i32.const 1)))
            (br $inner)))
        (if (i32.ge_u (local.get $j) (local.get $nlen))
          (then (return (local.get $p))))
        (local.set $p (i32.add (local.get $p) (i32.const 1)))
        (br $outer)))
    (i32.const -1))

  (func $copy (param $dst i32) (param $src i32) (param $n i32)
    (local $i i32)
    (block $done
      (loop $loop
        (br_if $done (i32.ge_u (local.get $i) (local.get $n)))
        (i32.store8
          (i32.add (local.get $dst) (local.get $i))
          (i32.load8_u (i32.add (local.get $src) (local.get $i))))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $loop))))

  (func $ret_bytes (param $ptr i32) (param $len i32) (result i64)
    (i64.or
      (i64.shl (i64.extend_i32_u (local.get $ptr)) (i64.const 32))
      (i64.extend_i32_u (local.get $len))))

  ;; Deal 2 damage to the target ref chosen by the caller in params.target.
  ;; Canonical JSON writes params as {"target":"<ref>"} with no extra spaces.
  (func $resolve (result i64)
    (local $m i32) (local $vstart i32) (local $vend i32) (local $tlen i32)
    (local.set $m (call $find_from (global.get $req_ptr) (i32.const 12288) (i32.const 20)))
    (if (i32.lt_s (local.get $m) (i32.const 0))
      (then (return (call $ret_bytes (i32.const 8192) (i32.const 98)))))
    (local.set $vstart (i32.add (local.get $m) (i32.const 20)))
    (local.set $vend (local.get $vstart))
    (block $scan_done
      (loop $scan
        (br_if $scan_done (i32.ge_u (local.get $vend) (i32.add (global.get $req_ptr) (global.get $req_len))))
        (br_if $scan_done (i32.ge_u (i32.sub (local.get $vend) (local.get $vstart)) (i32.const 200)))
        (br_if $scan_done (i32.eq (i32.load8_u (local.get $vend)) (i32.const 34)))
        (local.set $vend (i32.add (local.get $vend) (i32.const 1)))
        (br $scan)))
    ;; Require a non-empty target terminated by '"' inside the input buffer.
    (if (i32.or
          (i32.eq (local.get $vend) (i32.add (global.get $req_ptr) (global.get $req_len)))
          (i32.eq (local.get $vend) (local.get $vstart)))
      (then (return (call $ret_bytes (i32.const 8192) (i32.const 98)))))
    (if (i32.ne (i32.load8_u (local.get $vend)) (i32.const 34))
      (then (return (call $ret_bytes (i32.const 8192) (i32.const 98)))))
    (local.set $tlen (i32.sub (local.get $vend) (local.get $vstart)))
    (call $copy (i32.const 327680) (i32.const 10240) (i32.const 53))
    (call $copy (i32.const 327733) (local.get $vstart) (local.get $tlen))
    (call $copy
      (i32.add (i32.const 327733) (local.get $tlen))
      (i32.const 11264)
      (i32.const 88))
    (call $ret_bytes (i32.const 327680) (i32.add (i32.const 141) (local.get $tlen))))

  (func (export "df_dispatch") (param $ptr i32) (param $len i32) (result i64)
    (local $m i32) (local $hook i32)
    (global.set $req_ptr (local.get $ptr))
    (global.set $req_len (local.get $len))
    (local.set $m (call $find_from (local.get $ptr) (i32.const 6144) (i32.const 8)))
    (if (i32.lt_s (local.get $m) (i32.const 0))
      (then (return (i64.const 0))))
    (local.set $hook (i32.load8_u (i32.add (local.get $m) (i32.const 8))))
    ;; derive
    (if (i32.eq (local.get $hook) (i32.const 100))
      (then (return (call $ret_bytes (i32.const 1024) (i32.const 40)))))
    ;; available_actions
    (if (i32.eq (local.get $hook) (i32.const 97))
      (then (return (call $ret_bytes (i32.const 2048) (i32.const 166)))))
    ;; resolve
    (if (i32.eq (local.get $hook) (i32.const 114))
      (then
        ;; One RNG draw per strike: the host records the receipt for replay.
        (drop (call $rng (i32.const 1) (i32.const 6)))
        (return (call $resolve))))
    ;; on_event
    (if (i32.eq (local.get $hook) (i32.const 111))
      (then (return (call $ret_bytes (i32.const 4096) (i32.const 83)))))
    (i64.const 0))

  (func (export "df_free") (param $ptr i32) (param $len i32))
)
