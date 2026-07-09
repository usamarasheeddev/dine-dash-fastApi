from typing import Any, List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.api import deps
from app.models.sync_outbox import SyncOutbox
from app.models.sync_log import SyncLog
from app.models.core import User
from app.core.sync import process_outbox

router = APIRouter()

@router.get("/status", response_model=dict)
async def get_sync_status(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    pending_count = await db.scalar(select(func.count(SyncOutbox.id)))
    return {
        "pending_sync_count": pending_count,
        "status": "online" if pending_count == 0 else "pending_sync"
    }

@router.get("/logs", response_model=List[dict])
async def get_sync_logs(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    result = await db.execute(
        select(SyncLog)
        .order_by(SyncLog.timestamp.desc())
        .limit(50)
    )
    logs = result.scalars().all()
    return [
        {
            "id": log.id,
            "timestamp": log.timestamp.isoformat(),
            "status": log.status,
            "records_synced": log.records_synced,
            "error_message": log.error_message
        }
        for log in logs
    ]

@router.post("/trigger", response_model=dict)
async def trigger_manual_sync(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    try:
        await process_outbox()
        return {"message": "Sync triggered successfully"}
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Sync trigger failed: {str(e)}"
        )
