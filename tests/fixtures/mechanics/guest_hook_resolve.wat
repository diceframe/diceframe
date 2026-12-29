(module
  (memory (export "memory") 1 256)
  (data (i32.const 1024) "{\"effects\":[{\"amount\":3,\"op\":\"deal_damage\",\"target\":\"npc:goblin\"}],\"ok\":true,\"state\":[{\"scope\":\"game\",\"value\":{\"counter\":1}}],\"view\":{\"note\":\"struck\"}}")
  (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
  (func (export "df_dispatch") (param i32 i32) (result i64)
    (i64.or (i64.shl (i64.const 1024) (i64.const 32)) (i64.const 151)))
)
