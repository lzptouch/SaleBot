"""可选 Langfuse 接入点；未配置密钥时不启用。"""



def report_score(name: str, value: float, *, trace_id: str | None = None, comment: str = "") -> None:
    return None
