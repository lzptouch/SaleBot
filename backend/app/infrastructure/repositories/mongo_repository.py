"""轻量 Motor 泛型仓库：替代 SaleHelper 基于 langchain 的 MongoRepository 接口。"""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from app.infrastructure.connector.mongo_manager import get_collection

T = TypeVar("T", bound=BaseModel)


class MongoRepository(Generic[T]):
    def __init__(self, model_class: type[T], collection_name: str) -> None:
        self.model_class = model_class
        self.collection_name = collection_name

    async def create(self, obj: T) -> T:
        data = obj.model_dump(mode="json")
        data.pop("_id", None)
        await get_collection(self.collection_name).insert_one(data)
        return obj

    async def get_by_id(self, id: str) -> T | None:
        doc = await get_collection(self.collection_name).find_one({"id": id})
        if not doc:
            return None
        doc.pop("_id", None)
        return self.model_class(**doc)

    async def update_by_id(self, id: str, update_data: dict[str, Any]) -> T | None:
        await get_collection(self.collection_name).update_one({"id": id}, {"$set": update_data})
        return await self.get_by_id(id)

    async def delete_by_id(self, id: str) -> bool:
        result = await get_collection(self.collection_name).delete_one({"id": id})
        return result.deleted_count > 0

    async def find_all(self, limit: int = 100, skip: int = 0) -> list[T]:
        return await self.find_by_filter({}, limit=limit, skip=skip)

    async def find_by_filter(self, filter_dict: dict[str, Any], limit: int = 100, skip: int = 0) -> list[T]:
        cursor = get_collection(self.collection_name).find(filter_dict).skip(skip).limit(limit)
        items = []
        async for doc in cursor:
            doc.pop("_id", None)
            items.append(self.model_class(**doc))
        return items
