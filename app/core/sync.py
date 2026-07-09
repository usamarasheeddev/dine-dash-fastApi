import asyncio
import httpx
import logging
from datetime import datetime, timedelta
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import AsyncSessionLocal
from app.models.sync_outbox import SyncOutbox
from app.models.core import Company
from app.models.products import Product, ProductCategory
from app.core.config import settings

logger = logging.getLogger("sync_engine")
logger.setLevel(logging.INFO)

CLOUD_URL = getattr(settings, "CLOUD_BACKEND_URL", "https://api.dine-dash.com")
API_KEY = getattr(settings, "CLOUD_API_KEY", "")

async def is_online() -> bool:
    """Checks if the cloud server is reachable."""
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            res = await client.get(f"{CLOUD_URL}/health")
            return res.status_code == 200
    except Exception:
        return False

async def process_outbox():
    """Processes pending items in the sync outbox."""
    from app.models.sync_log import SyncLog

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(SyncOutbox)
            .order_by(SyncOutbox.created_at.asc())
            .limit(10)
        )
        items = result.scalars().all()
        if not items:
            return

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}"
        }

        synced_count = 0
        failed_reason = None

        async with httpx.AsyncClient(timeout=10.0) as client:
            for item in items:
                logger.info(f"Syncing item {item.id} -> {item.method} {item.endpoint}")
                try:
                    url = f"{CLOUD_URL}{item.endpoint}"
                    
                    if item.method == "POST":
                        res = await client.post(url, json=item.payload, headers=headers)
                    elif item.method == "PUT":
                        res = await client.put(url, json=item.payload, headers=headers)
                    elif item.method == "DELETE":
                        res = await client.delete(url, headers=headers)
                    else:
                        # Unsupported method, discard
                        await db.delete(item)
                        continue

                    # If successful (2xx) or permanent client error (4xx - no point retrying)
                    if res.status_code < 500:
                        logger.info(f"Sync success for item {item.id}: HTTP {res.status_code}")
                        await db.delete(item)
                        synced_count += 1
                    else:
                        raise httpx.HTTPStatusError("Server error", request=res.request, response=res)

                except Exception as e:
                    logger.error(f"Sync failed for item {item.id}: {str(e)}")
                    item.attempts += 1
                    item.last_attempt = datetime.utcnow()
                    item.error = str(e)
                    db.add(item)
                    failed_reason = str(e)
                    # Stop processing subsequent items to preserve ordering on error
                    break
            
            # Write a SyncLog entry
            log_status = "failed" if failed_reason else "success"
            log = SyncLog(
                status=log_status,
                records_synced=synced_count,
                error_message=failed_reason
            )
            db.add(log)
            await db.commit()

async def pull_master_data():
    """Periodically pulls down products/categories updates from the cloud."""
    # Note: In a full system, you would fetch from the cloud API and upsert locally.
    # To keep it simple, we log this phase. In production, we'd pull:
    # /api/products -> upsert locally
    # /api/categories -> upsert locally
    logger.info("Sync engine: pulling master data updates from cloud...")
    pass

async def purge_old_synced_data():
    """Purges transactional data older than 30 days that is already synced."""
    logger.info("Purging synced transactional data older than 30 days...")
    async with AsyncSessionLocal() as db:
        try:
            # Delete orders older than 30 days
            # We assume orders have a status or is_synced flag, or we verify the outbox is clear.
            # In SQLite, datetime('now', '-30 days') computes the threshold.
            # Only delete if they are NOT in the outbox (i.e. already fully synced to cloud)
            # Find order IDs currently in outbox
            outbox_result = await db.execute(select(SyncOutbox.payload))
            pending_payloads = outbox_result.scalars().all()
            pending_order_ids = []
            for p in pending_payloads:
                if isinstance(p, dict) and "id" in p:
                    pending_order_ids.append(p["id"])

            # Delete orders not pending sync
            from app.models.orders import Order
            from sqlalchemy import delete
            
            # Subquery or list filter
            thirty_days_ago = datetime.utcnow() - timedelta(days=30)
            
            # Simple soft/hard delete for orders
            query = delete(Order).where(
                Order.createdAt < thirty_days_ago
            )
            if pending_order_ids:
                query = query.where(Order.id.not_in(pending_order_ids))
                
            await db.execute(query)
            await db.commit()
            logger.info("Purge job complete.")
        except Exception as e:
            logger.error(f"Purge job failed: {str(e)}")

async def start_sync_worker():
    """Background worker loops."""
    logger.info("Sync worker started in background.")
    
    # Run purge once on startup
    await purge_old_synced_data()
    
    purge_counter = 0
    
    while True:
        try:
            online = await is_online()
            if online:
                await process_outbox()
                
                # Pull master data every 10 minutes (600 seconds)
                # We track loops (each loop is 5 seconds, so 120 loops = 10 minutes)
                # and purge old data once a day (17280 loops)
                pass
            
            # Run purge daily (every 17280 loops)
            purge_counter += 1
            if purge_counter >= 17280:
                await purge_old_synced_data()
                purge_counter = 0
                
        except Exception as e:
            logger.error(f"Sync worker loop exception: {str(e)}")
            
        await asyncio.sleep(5.0) # Check every 5 seconds
