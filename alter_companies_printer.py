import asyncio
import sys
import os

sys.path.append(os.path.dirname(__file__))

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from app.core.config import settings

async def alter_table():
    print(f"Connecting to database: {settings.DATABASE_URL.split('@')[-1]}")
    engine = create_async_engine(settings.DATABASE_URL, echo=True)
    async with engine.begin() as conn:
        try:
            print("Altering Companies table...")
            # We must use double quotes for "Companies" because of capitalized table name in PostgreSQL
            await conn.execute(text('ALTER TABLE "Companies" ADD COLUMN IF NOT EXISTS "silentPrintingEnabled" BOOLEAN DEFAULT FALSE;'))
            await conn.execute(text('ALTER TABLE "Companies" ADD COLUMN IF NOT EXISTS "selectedPrinter" VARCHAR DEFAULT \'\';'))
            print("Successfully added columns to Companies table!")
        except Exception as e:
            print("Alter table failed:", e)

if __name__ == "__main__":
    asyncio.run(alter_table())
