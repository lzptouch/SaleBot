"""集中注册全部 HTTP / WebSocket 路由（保持 /api/v1 与 /ws 契约不变）。"""

from __future__ import annotations

from fastapi import FastAPI

from app.api import agent, auth, mall, miniapp, mobile, reviewer, system, user, user_images, widget, ws
from app.api.admin import mall_router, platform_router, sales_router, service_router, vision_router


def register_routers(app: FastAPI) -> None:
    for router in (
        auth.router,
        mobile.router,
        miniapp.router,
        user.router,
        user_images.router,
        agent.router,
        reviewer.router,
        service_router,
        sales_router,
        vision_router,
        platform_router,
        mall.router,
        mall_router,
        widget.router,
        ws.router,
        system.router,
    ):
        app.include_router(router)
