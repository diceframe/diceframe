"""Shared limits for a single DF Agent run, separate from reply size."""

DEFAULT_TASK_MAX_TOKENS = 256_000
MIN_TASK_MAX_TOKENS = 16_000
MAX_TASK_MAX_TOKENS = 2_000_000
DEFAULT_RUN_STEPS = 24

# 单次模型输出的 max_tokens。思考模式模型的 reasoning 与正文共用这一个上限，
# 4096 在实测供应商（LongCat-2.5）上几乎每轮都被 reasoning 占满（4095/4096），
# 于是每次工具往返都要走截断重试；重试不是多花一点输出，而是把整包输入
# 再发一遍。上限取 8192：实测单轮 reasoning + 正文约 7k，仍低于截断重试
# 阶梯会达到的值，因此不会引入新的档位。
DEFAULT_ASSISTANT_AGENT_MAX_TOKENS = 8_192
