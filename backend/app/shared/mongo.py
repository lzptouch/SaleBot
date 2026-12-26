from __future__ import annotations

from motor.motor_asyncio import AsyncIOMotorClient

from app.shared.config import settings

mongo_client = AsyncIOMotorClient(settings.mongo_uri, serverSelectionTimeoutMS=3000)
mongo_db = mongo_client[settings.mongo_db]


def collection(name: str):
    return mongo_db[name]


async def ping_mongo() -> bool:
    try:
        await mongo_db.command("ping")
        return True
    except Exception:
        return False
