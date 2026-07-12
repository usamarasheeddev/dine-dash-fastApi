from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import joinedload
from datetime import datetime

from app.api import deps
from app.models.core import User
from app.models.expense import Expense
from app.models.registersession import RegisterSession

router = APIRouter()

@router.get("/")
async def get_expenses(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    query = select(Expense).where(
        Expense.companyId == current_user.companyId
    ).options(joinedload(Expense.user)).order_by(Expense.expenseDate.desc())
    
    result = await db.execute(query)
    expenses = result.scalars().all()
    
    expenses_list = []
    for e in expenses:
        expenses_list.append({
            "id": e.id,
            "sessionId": e.sessionId,
            "companyId": e.companyId,
            "userId": e.userId,
            "category": e.category,
            "amount": float(e.amount),
            "description": e.description,
            "expenseDate": e.expenseDate,
            "user": {
                "id": e.user.id,
                "fullName": e.user.fullName if hasattr(e.user, "fullName") else getattr(e.user, "full_name", ""),
                "username": e.user.username
            } if e.user else None
        })
    return expenses_list

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_expense(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    payload: dict
) -> Any:
    # Find active session
    sess_query = select(RegisterSession).where(
        and_(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
    )
    sess_result = await db.execute(sess_query)
    active_session = sess_result.scalar_one_or_none()
    
    amount = float(payload.get("amount", 0))
    category = payload.get("category", "Other")
    description = payload.get("description")
    expense_date_str = payload.get("expenseDate")
    
    if expense_date_str:
        expense_date = datetime.fromisoformat(expense_date_str.replace("Z", ""))
    else:
        expense_date = datetime.utcnow()
        
    expense = Expense(
        companyId=current_user.companyId,
        userId=current_user.id,
        category=category,
        amount=amount,
        description=description,
        expenseDate=expense_date,
        sessionId=active_session.id if active_session else None
    )
    
    db.add(expense)
    await db.commit()
    await db.refresh(expense)
    
    # Reload to include user
    query = select(Expense).where(
        Expense.id == expense.id
    ).options(joinedload(Expense.user))
    
    result = await db.execute(query)
    e = result.scalar_one()
    
    return {
        "id": e.id,
        "sessionId": e.sessionId,
        "companyId": e.companyId,
        "userId": e.userId,
        "category": e.category,
        "amount": float(e.amount),
        "description": e.description,
        "expenseDate": e.expenseDate,
        "user": {
            "id": e.user.id,
            "fullName": e.user.fullName if hasattr(e.user, "fullName") else getattr(e.user, "full_name", ""),
            "username": e.user.username
        } if e.user else None
    }
