"""注册各业务域的隐私数据擦除处理器。"""

from __future__ import annotations

from app.modules.mall import purge as mall
from app.modules.sales import service as sales
from app.modules.service import service
from app.modules.vision import service as image_analysis
from app.platform import memory
from app.platform.push import service as mobile_push
from app.shared import privacy


def register_default_purge_handlers() -> None:
    privacy.register_purge_handler("service", service.purge_account_data)
    privacy.register_purge_handler("sales", sales.purge_account_data)
    privacy.register_purge_handler("vision", image_analysis.purge_account_data)
    privacy.register_purge_handler("memory", memory.purge_account_data)
    privacy.register_purge_handler("mall", mall.purge_account_data)
    privacy.register_purge_handler("mobile_push", mobile_push.purge_account_data)
