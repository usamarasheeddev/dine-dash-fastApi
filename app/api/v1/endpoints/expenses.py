from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import joinedload
from datetime import datetime

from app.api import deps
from app.models import Expense, RegisterSession
from app.models.core import User
from app.schemas.register import ExpenseCreate, ExpenseOut

router = APIRouter()

@router.get("/", response_model=List[ExpenseOut])
async def get_expenses(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    query = (
        select(Expense)
        .where(Expense.companyId == current_user.companyId)
        .options(joinedload(Expense.user))
        .order_by(Expense.createdAt.desc())
    )
    result = await db.execute(query)
    return result.scalars().all()

@router.post("/", response_model=ExpenseOut)
async def create_expense(
    payload: ExpenseCreate,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    # Look for active open register session to link this expense to
    session = await db.scalar(
        select(RegisterSession).where(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
    )
    
    new_expense = Expense(
        sessionId=session.id if session else None,
        companyId=current_user.companyId,
        userId=current_user.id,
        category=payload.category,
        amount=payload.amount,
        description=payload.description,
        expenseDate=payload.expense_date
    )
    db.add(new_expense)
    await db.commit()
    
    # Reload relation fields
    res = await db.execute(
        select(Expense)
        .where(Expense.id == new_expense.id)
        .options(joinedload(Expense.user))
    )
    return res.scalar_one()

@router.put("/{id}", response_model=ExpenseOut)
async def update_expense(
    id: int,
    payload: dict,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    result = await db.execute(
        select(Expense)
        .where(Expense.id == id, Expense.companyId == current_user.companyId)
    )
    expense = result.scalar_one_or_none()
    if not expense:
        raise HTTPException(status_code=404, detail="Expense not found")
        
    for field, value in payload.items():
        if field in Expense.__mapper__.column_attrs.keys() and field not in {"id", "companyId", "createdAt", "updatedAt", "created_at", "updated_at"}:
            setattr(expense, field, value)
            
    db.add(expense)
    await db.commit()
    
    # Reload relation fields
    res = await db.execute(
        select(Expense)
        .where(Expense.id == expense.id)
        .options(joinedload(Expense.user))
    )
    return res.scalar_one()

@router.delete("/{id}", response_model=dict)
async def delete_expense(
    id: int,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    result = await db.execute(
        select(Expense)
        .where(Expense.id == id, Expense.companyId == current_user.companyId)
    )
    expense = result.scalar_one_or_none()
    if not expense:
        raise HTTPException(status_code=404, detail="Expense not found")
        
    await db.delete(expense)
    await db.commit()
    return {"message": "Expense deleted successfully"}
