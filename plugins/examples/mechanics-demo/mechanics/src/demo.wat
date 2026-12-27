(module
  (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
  (memory (export "memory") 5)
  ;; Pre-encoded canonical JSON responses (synthetic, no game content).
  (data (i32.const 1024) "{\"derived\":{\"strike_bonus\":2},\"ok\":true}")  ;; derive
  (data (i32.const 2048) "{\"actions\":[{\"id\":\"strike\",\"intent_schema\":{\"additionalProperties\":false,\"properties\":{\"target\":{\"type\":\"string\"}},\"required\":[\"target\"],\"type\":\"object\"}}],\"ok\":true}")  ;; available_actions
  (data (i32.const 3072) "{\"effects\":[{\"amount\":2,\"op\":\"deal_damage\",\"target\":\"npc:goblin\"}],\"ok\":true,\"state\":[{\"scope\":\"game\",\"value\":{\"strikes\":1}}],\"view\":{\"note\":\"strike\"}}")  ;; resolve
  (data (i32.const 4096) "{\"ok\":true,\"state\":[{\"scope\":\"game\",\"value\":{\"events\":1}}],\"view\":{\"note\":\"event\"}}")  ;; on_event
  ;; Request routing needles (the canonical request always contains one hook name).
  (data (i32.const 6144) "hook\":\"derive\"")
  (data (i32.const 6174) "hook\":\"available_actions\"")
  (data (i32.const 6215) "hook\":\"resolve\"")
  (data (i32.const 6246) "hook\":\"on_event\"")
  (global $req_ptr (mut i32) (i32.const 0))
  (global $req_len (mut i32) (i32.const 0))

  ;; Input buffer lives above every static response (16384..).
  (func (export "df_alloc") (param $size i32) (result i32)
    (i32.const 16384))

  ;; Naive substring search over the request bytes; demo only.
  (func $contains (param $needle i32) (param $nlen i32) (result i32)
    (local $i i32) (local $j i32) (local $limit i32)
    (local.set $limit (i32.sub (global.get $req_len) (local.get $nlen)))
    (if (i32.lt_s (local.get $limit) (i32.const 0)) (then (return (i32.const 0))))
    (block $found
      (loop $outer
        (br_if $found (i32.gt_s (local.get $i) (local.get $limit)))
        (local.set $j (i32.const 0))
        (block $mismatch
          (loop $inner
            (br_if $mismatch (i32.ge_s (local.get $j) (local.get $nlen)))
            (if (i32.ne
                  (i32.load8_u (i32.add (global.get $req_ptr) (i32.add (local.get $i) (local.get $j))))
                  (i32.load8_u (i32.add (local.get $needle) (local.get $j))))
              (then (br $mismatch)))
            (local.set $j (i32.add (local.get $j) (i32.const 1)))
            (br $inner)))
        (if (i32.eq (local.get $j) (local.get $nlen))
          (then (return (i32.const 1))))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $outer)))
    (i32.const 0))

  (func (export "df_dispatch") (param $ptr i32) (param $len i32) (result i64)
    (global.set $req_ptr (local.get $ptr))
    (global.set $req_len (local.get $len))
    ;; derive
    (if (call $contains (i32.const 6144) (i32.const 14))
      (then
        (return (i64.or (i64.shl (i64.const 1024) (i64.const 32)) (i64.const 40)))))
    ;; available_actions
    (if (call $contains (i32.const 6174) (i32.const 25))
      (then
        (return (i64.or (i64.shl (i64.const 2048) (i64.const 32)) (i64.const 166)))))
    ;; resolve
    (if (call $contains (i32.const 6215) (i32.const 15))
      (then
        ;; One RNG draw per strike: the host records the receipt for replay.
        (drop (call $rng (i32.const 1) (i32.const 6)))
        (return (i64.or (i64.shl (i64.const 3072) (i64.const 32)) (i64.const 151)))))
    ;; on_event
    (if (call $contains (i32.const 6246) (i32.const 16))
      (then
        (return (i64.or (i64.shl (i64.const 4096) (i64.const 32)) (i64.const 83)))))
    (i64.const 0))

  (func (export "df_free") (param $ptr i32) (param $len i32))
)
