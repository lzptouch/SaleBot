"""管理端路由：按客服、销售、图像分析、平台、商城五个业务域拆分，由组合根扁平挂载。"""

from app.api.admin.mall import router as mall_router
from app.api.admin.platform import router as platform_router
from app.api.admin.sales import router as sales_router
from app.api.admin.service import router as service_router
from app.api.admin.vision import router as vision_router

__all__ = ["mall_router", "platform_router", "sales_router", "service_router", "vision_router"]
