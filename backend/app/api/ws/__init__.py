"""统一 WebSocket 路由包：保留连接鉴权与安全工具的兼容导出。"""

from starlette.websockets import WebSocketDisconnected

from app.api.ws.common import _ws_role_allowed, safe_call, tag_inbound_injection, ws_account
from app.api.ws.router import router
from app.shared.ws import manager

__all__ = ["WebSocketDisconnected", "_ws_role_allowed", "manager", "router", "safe_call", "tag_inbound_injection", "ws_account"]
