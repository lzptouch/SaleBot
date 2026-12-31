"""本地确定性视觉 Provider Stub（仅用于离线/CI E2E，不是生产实现）。

用途：当前开发机未配置真实视觉模型时，为 `image_extract` / `vision_ocr` 场景提供
可复现的 OpenAI 兼容响应，使「会话图片消息 → 订单截图识别 → 回复包含订单号」链路可验收。

启动：
    python -m scripts.mock_vision_stub --port 18091
配合：
    APP_PORT=8124 RAG_BASE_URL=http://127.0.0.1:18090 python -m scripts.run_e2e_backend
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EXTRACT = {
    "scene_type": "order",
    "product_name": "SaleBot 标准版",
    "order_no": "SO20261212001",
    "sku": "标准版",
    "amount": 699.0,
    "currency": "人民币",
    "payment_status": "已支付",
    "tracking_no": "SF1234567890",
    "issue_type": "",
    "description": "订单截图，订单号 SO20261212001，实付 699 元",
    "ocr_text": "ORDER SO20261212001 REFUND 699 CNY",
    "urgency": "normal",
    "reply_points": ["核对订单号与订单状态", "提供后续处理路径"],
    "needs_review": False,
    "confidence": 0.99,
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D102 - 静默 stub 请求日志
        return

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        body = {
            "id": "chatcmpl-mock-vision",
            "object": "chat.completion",
            "created": 0,
            "model": "mock-vision",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(EXTRACT, ensure_ascii=False)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')


def main() -> None:
    parser = argparse.ArgumentParser(description="SaleBot E2E mock vision provider")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18091)
    args = parser.parse_args()
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
