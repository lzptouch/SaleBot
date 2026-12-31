"""E2E 后端启动器：在现有 LLM_PROVIDERS 基础上追加本地 mock vision provider。

不修改 `.env`，仅对当前进程追加 `e2e-mock-vision`（scene=image_extract/vision_ocr），
其他场景继续使用原有 LLM Provider。生产/日常开发请直接使用 `python -m app.main`。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")
raw = os.getenv("LLM_PROVIDERS", "")
providers = json.loads(raw) if raw.strip() else []
providers = [p for p in providers if not isinstance(p, dict) or p.get("name") != "e2e-mock-vision"]
providers.append({
    "name": "e2e-mock-vision", "kind": "openai", "base_url": "http://127.0.0.1:18091/v1",
    "model": "mock-vision", "api_key": "mock", "priority": -100,
    "scenes": ["image_extract", "vision_ocr"], "enabled": True,
})
os.environ["LLM_PROVIDERS"] = json.dumps(providers, ensure_ascii=False)
os.environ.setdefault("APP_PORT", "8124")
os.environ.setdefault("RAG_BASE_URL", "http://127.0.0.1:18090")

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.environ["APP_PORT"]), log_level="warning")
