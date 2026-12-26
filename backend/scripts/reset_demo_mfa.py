from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.bootstrap.models import Account
from app.shared.db import SessionLocal
from app.shared.redis_client import redis_client


async def main() -> None:
    async with SessionLocal() as db:
        accounts = (await db.execute(select(Account).where(Account.username.in_(["reviewer01", "admin"])))).scalars().all()
        for account in accounts:
            account.mfa_enabled = False
            account.mfa_secret = ""
            await redis_client.delete(f"mfa:recovery:{account.id}")
        await db.commit()
    print("demo MFA reset: reviewer01, admin")


if __name__ == "__main__":
    asyncio.run(main())
