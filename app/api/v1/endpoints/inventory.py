from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import joinedload
from datetime import datetime

from app.api import deps
from app.models import InventoryItem, InventoryLedger, InventoryCategory
from app.models.products import Product
from app.models.core import User
from app.schemas.business import Inventory as InventorySchema, InventoryCreate, InventoryLedger as LedgerSchema
from app.schemas.inventory import (
    InventoryCategoryOut, InventoryCategoryCreate, InventoryCategoryUpdate,
    InventoryMovementResponse, InventoryItemOut, InventoryLedgerOut,
    PaginatedInventoryLedgerResponse
)

router = APIRouter()

from sqlalchemy import select, func
from sqlalchemy.orm import joinedload

@router.get("/", response_model=List[InventorySchema])
async def get_items(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    # Subquery to calculate total waste
    waste_subquery = (
        select(func.coalesce(func.sum(func.abs(InventoryLedger.quantityChange)), 0))
        .where(InventoryLedger.inventoryItemId == InventoryItem.id)
        .where(InventoryLedger.type == 'waste')
        .scalar_subquery()
    )
    
    query = select(
        InventoryItem, 
        waste_subquery.label("totalWaste")
    ).where(
        InventoryItem.companyId == current_user.companyId
    ).options(
        joinedload(InventoryItem.linkedProduct)
    ).order_by(InventoryItem.createdAt.desc())
    
    result = await db.execute(query)
    items_with_waste = []
    for item, total_waste in result.all():
        item.totalWaste = float(total_waste)
        items_with_waste.append(item)
        
    return items_with_waste

@router.post("/", response_model=InventorySchema)
async def create_item(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    item_in: InventoryCreate
) -> Any:
    new_item = InventoryItem(
        **item_in.model_dump(exclude={"companyId"}),
        companyId=current_user.companyId
    )
    db.add(new_item)
    await db.commit()
    await db.refresh(new_item)
    return new_item

@router.put("/{id}", response_model=InventorySchema)
async def update_item(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    item_in: dict
) -> Any:
    result = await db.execute(select(InventoryItem).where(InventoryItem.id == id, InventoryItem.companyId == current_user.companyId))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
        
    for field, value in item_in.items():
        if hasattr(item, field):
            setattr(item, field, value)
            
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item

@router.post("/{id}/movement", response_model=InventoryMovementResponse)
async def add_stock_movement(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    movement_in: dict
) -> Any:
    result = await db.execute(select(InventoryItem).where(InventoryItem.id == id, InventoryItem.companyId == current_user.companyId))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
        
    m_type = movement_in.get("type") # addition, deduction, adjustment
    quantity = abs(float(movement_in.get("quantity", 0)))
    
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="Invalid quantity")
        
    previous_stock = float(item.quantity or 0)
    quantity_change = 0
    new_stock = previous_stock
    
    if m_type == 'addition':
        quantity_change = quantity
        new_stock = previous_stock + quantity
    elif m_type == 'deduction' or m_type == 'waste':
        quantity_change = -quantity
        new_stock = previous_stock - quantity
        if new_stock < 0: new_stock = 0
    elif m_type == 'adjustment':
        new_stock = quantity
        quantity_change = new_stock - previous_stock
    else:
        raise HTTPException(status_code=400, detail="Invalid movement type")
        
    item.quantity = new_stock
    
    ledger = InventoryLedger(
        inventoryItemId=item.id,
        companyId=current_user.companyId,
        userId=current_user.id,
        type=m_type,
        quantityChange=quantity_change,
        previousStock=previous_stock,
        newStock=new_stock,
        note=movement_in.get("note", ""),
        date=datetime.utcnow()
    )
    
    db.add(item)
    db.add(ledger)
    await db.commit()
    await db.refresh(item)
    await db.refresh(ledger)
    
    # Eagerly attach user for response serialization
    ledger.user = current_user
    
    return {"item": item, "ledger": ledger}

@router.get("/{id}/ledger", response_model=PaginatedInventoryLedgerResponse)
async def get_inventory_ledger(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1)
) -> Any:
    # Verify item access
    result = await db.execute(select(InventoryItem).where(InventoryItem.id == id, InventoryItem.companyId == current_user.companyId))
    if not result.scalar_one_or_none():
         raise HTTPException(status_code=404, detail="Inventory item not found")
         
    query = select(InventoryLedger).where(
        InventoryLedger.inventoryItemId == id, 
        InventoryLedger.companyId == current_user.companyId
    ).options(joinedload(InventoryLedger.user)).order_by(InventoryLedger.createdAt.desc())
    
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_count = await db.scalar(count_query) or 0
    
    # Get page rows
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    ledger_entries = result.unique().scalars().all()
    
    return {
        "ledger": ledger_entries,
        "totalCount": total_count,
        "totalPages": (total_count + limit - 1) // limit if total_count > 0 else 1,
        "currentPage": page
    }

@router.get("/categories", response_model=List[InventoryCategoryOut])
async def get_categories(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    result = await db.execute(
        select(InventoryCategory)
        .where(InventoryCategory.companyId == current_user.companyId)
        .order_by(InventoryCategory.name.asc())
    )
    return result.scalars().all()

@router.post("/categories", response_model=InventoryCategoryOut)
async def add_category(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    category_in: InventoryCategoryCreate
) -> Any:
    new_cat = InventoryCategory(
        name=category_in.name,
        companyId=current_user.companyId
    )
    db.add(new_cat)
    await db.commit()
    await db.refresh(new_cat)
    return new_cat

@router.put("/categories/{id}", response_model=InventoryCategoryOut)
async def update_category(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    category_in: InventoryCategoryUpdate
) -> Any:
    result = await db.execute(
        select(InventoryCategory)
        .where(InventoryCategory.id == id, InventoryCategory.companyId == current_user.companyId)
    )
    category = result.scalar_one_or_none()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
        
    if category_in.name is not None:
        category.name = category_in.name
        
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return category

@router.delete("/categories/{id}", response_model=dict)
async def delete_category(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int
) -> Any:
    result = await db.execute(
        select(InventoryCategory)
        .where(InventoryCategory.id == id, InventoryCategory.companyId == current_user.companyId)
    )
    category = result.scalar_one_or_none()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
        
    await db.delete(category)
    await db.commit()
    return {"message": "Category deleted successfully"}
