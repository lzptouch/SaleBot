from __future__ import annotations

import contextvars

trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")
account_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("account_id", default="")
# W1-1：当前调用绑定的提示词版本（sales/actor@v1 形态），由 shared.prompts.prompt_scope 设置，
# LLM 网关 _record 写入 llm_usage 落库，支撑漏斗按 prompt 版本归因（W1-6）
prompt_ref_var: contextvars.ContextVar[str] = contextvars.ContextVar("prompt_ref", default="")
