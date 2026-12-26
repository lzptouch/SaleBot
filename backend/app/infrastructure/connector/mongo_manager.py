from app.shared.mongo import mongo_db


def get_collection(name: str):
    return mongo_db[name]
