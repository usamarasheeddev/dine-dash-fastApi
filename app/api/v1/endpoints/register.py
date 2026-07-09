from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from sqlalchemy.orm import joinedload
from datetime import datetime

from app.api import deps
from app.models import RegisterSession, Expense, Order
from app.models.core import User
from app.schemas.register import (
    RegisterSessionOut,
    RegisterSessionOpen,
    RegisterSessionClose,
    ExpenseCreate,
    ExpenseOut
)

router = APIRouter()

@router.get("/active", response_model=Optional[RegisterSessionOut])
async def get_active_session(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    # Query active open session
    query = (
        select(RegisterSession)
        .where(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
        .options(joinedload(RegisterSession.openedBy))
    )
    result = await db.execute(query)
    active_session = result.scalar_one_or_none()
    
    if active_session:
        # Sum cash sales since openedAt
        cash_sales = await db.scalar(
            select(func.coalesce(func.sum(Order.finalTotal), 0.0))
            .where(
                Order.companyId == current_user.companyId,
                Order.status == "completed",
                Order.paymentMethod == "cash",
                Order.createdAt >= active_session.openedAt
            )
        )
        
        # Sum card sales since openedAt
        card_sales = await db.scalar(
            select(func.coalesce(func.sum(Order.finalTotal), 0.0))
            .where(
                Order.companyId == current_user.companyId,
                Order.status == "completed",
                Order.paymentMethod == "card",
                Order.createdAt >= active_session.openedAt
            )
        )
        
        # Sum expenses during this session
        expenses = await db.scalar(
            select(func.coalesce(func.sum(Expense.amount), 0.0))
            .where(
                Expense.companyId == current_user.companyId,
                Expense.sessionId == active_session.id
            )
        )
        
        # Populate computed properties
        active_session.live_cash_sales = float(cash_sales or 0.0)
        active_session.live_card_sales = float(card_sales or 0.0)
        active_session.live_expenses = float(expenses or 0.0)
        active_session.live_expected_balance = (
            float(active_session.openingBalance) + float(cash_sales or 0.0) - float(expenses or 0.0)
        )
        
        return active_session
        
    return None

@router.post("/open", response_model=RegisterSessionOut)
async def open_register(
    payload: RegisterSessionOpen,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    # Check if a session is already open
    existing = await db.scalar(
        select(RegisterSession).where(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A register session is already open."
        )
        
    new_session = RegisterSession(
        companyId=current_user.companyId,
        openedByUserId=current_user.id,
        openingBalance=payload.opening_balance,
        status="open",
        openedAt=datetime.utcnow()
    )
    db.add(new_session)
    await db.commit()
    
    # Reload to populate openedBy relations
    res = await db.execute(
        select(RegisterSession)
        .where(RegisterSession.id == new_session.id)
        .options(joinedload(RegisterSession.openedBy))
    )
    return res.scalar_one()

@router.post("/close", response_model=RegisterSessionOut)
async def close_register(
    payload: RegisterSessionClose,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    # Find active session
    query = (
        select(RegisterSession)
        .where(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
        .options(joinedload(RegisterSession.openedBy))
    )
    result = await db.execute(query)
    active_session = result.scalar_one_or_none()
    
    if not active_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active register session found."
        )
        
    closed_at = datetime.utcnow()
    
    # Sum cash sales since openedAt
    cash_sales = await db.scalar(
        select(func.coalesce(func.sum(Order.finalTotal), 0.0))
        .where(
            Order.companyId == current_user.companyId,
            Order.status == "completed",
            Order.paymentMethod == "cash",
            Order.createdAt >= active_session.openedAt
        )
    )
    
    # Sum card sales since openedAt
    card_sales = await db.scalar(
        select(func.coalesce(func.sum(Order.finalTotal), 0.0))
        .where(
            Order.companyId == current_user.companyId,
            Order.status == "completed",
            Order.paymentMethod == "card",
            Order.createdAt >= active_session.openedAt
        )
    )
    
    # Sum expenses during this session
    expenses = await db.scalar(
        select(func.coalesce(func.sum(Expense.amount), 0.0))
        .where(
            Expense.companyId == current_user.companyId,
            Expense.sessionId == active_session.id
        )
    )
    
    cash_val = float(cash_sales or 0.0)
    card_val = float(card_sales or 0.0)
    exp_val = float(expenses or 0.0)
    
    expected_balance = float(active_session.openingBalance) + cash_val - exp_val
    difference = float(payload.closing_balance) - expected_balance
    
    active_session.closedByUserId = current_user.id
    active_session.closingBalance = payload.closing_balance
    active_session.expectedBalance = expected_balance
    active_session.difference = difference
    active_session.totalCashSales = cash_val
    active_session.totalCardSales = card_val
    active_session.totalExpenses = exp_val
    active_session.notes = payload.notes
    active_session.status = "closed"
    active_session.closedAt = closed_at
    
    db.add(active_session)
    await db.commit()
    
    # Reload relation fields
    res = await db.execute(
        select(RegisterSession)
        .where(RegisterSession.id == active_session.id)
        .options(
            joinedload(RegisterSession.openedBy),
            joinedload(RegisterSession.closedBy)
        )
    )
    return res.scalar_one()

@router.get("/history", response_model=List[RegisterSessionOut])
async def get_session_history(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    query = (
        select(RegisterSession)
        .where(RegisterSession.companyId == current_user.companyId)
        .options(
            joinedload(RegisterSession.openedBy),
            joinedload(RegisterSession.closedBy)
        )
        .order_by(RegisterSession.createdAt.desc())
    )
    result = await db.execute(query)
    return result.scalars().all()

@router.get("/history/{id}", response_model=RegisterSessionOut)
async def get_session_detail(
    id: int,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    query = (
        select(RegisterSession)
        .where(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.id == id
        )
        .options(
            joinedload(RegisterSession.openedBy),
            joinedload(RegisterSession.closedBy),
            joinedload(RegisterSession.expenses).joinedload(Expense.user)
        )
    )
    result = await db.execute(query)
    session = result.scalar_one_or_none()
    
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Register session not found"
        )
        
    return session
