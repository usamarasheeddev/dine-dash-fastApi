from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from sqlalchemy.orm import joinedload
from datetime import datetime

from app.api import deps
from app.models.core import User
from app.models.registersession import RegisterSession
from app.models.expense import Expense
from app.models.orders import Order

router = APIRouter()

@router.get("/active")
async def get_active_session(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    query = select(RegisterSession).where(
        and_(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
    ).options(joinedload(RegisterSession.openedBy))
    
    result = await db.execute(query)
    active_session = result.scalar_one_or_none()
    
    if active_session:
        # Calculate cash sales
        cash_query = select(func.sum(Order.finalTotal)).where(
            and_(
                Order.companyId == current_user.companyId,
                Order.status == "completed",
                Order.paymentMethod == "cash",
                Order.createdAt >= active_session.openedAt
            )
        )
        cash_result = await db.execute(cash_query)
        cash_sales = cash_result.scalar() or 0.0
        
        # Calculate card sales
        card_query = select(func.sum(Order.finalTotal)).where(
            and_(
                Order.companyId == current_user.companyId,
                Order.status == "completed",
                Order.paymentMethod == "card",
                Order.createdAt >= active_session.openedAt
            )
        )
        card_result = await db.execute(card_query)
        card_sales = card_result.scalar() or 0.0
        
        # Calculate expenses
        exp_query = select(func.sum(Expense.amount)).where(
            and_(
                Expense.companyId == current_user.companyId,
                Expense.sessionId == active_session.id
            )
        )
        exp_result = await db.execute(exp_query)
        expenses = exp_result.scalar() or 0.0
        
        session_dict = {
            "id": active_session.id,
            "companyId": active_session.companyId,
            "openedByUserId": active_session.openedByUserId,
            "closedByUserId": active_session.closedByUserId,
            "openingBalance": float(active_session.openingBalance),
            "closingBalance": float(active_session.closingBalance) if active_session.closingBalance else None,
            "expectedBalance": float(active_session.expectedBalance) if active_session.expectedBalance else None,
            "difference": float(active_session.difference) if active_session.difference else None,
            "totalCashSales": float(active_session.totalCashSales),
            "totalCardSales": float(active_session.totalCardSales),
            "totalExpenses": float(active_session.totalExpenses),
            "notes": active_session.notes,
            "status": active_session.status,
            "openedAt": active_session.openedAt,
            "closedAt": active_session.closedAt,
            "openedBy": {
                "id": active_session.openedBy.id,
                "fullName": active_session.openedBy.fullName if hasattr(active_session.openedBy, "fullName") else getattr(active_session.openedBy, "full_name", ""),
                "username": active_session.openedBy.username
            } if active_session.openedBy else None,
            "liveCashSales": float(cash_sales),
            "liveCardSales": float(card_sales),
            "liveExpenses": float(expenses),
            "liveExpectedBalance": float(active_session.openingBalance) + float(cash_sales) - float(expenses)
        }
        return session_dict
        
    return None

@router.post("/open")
async def open_register(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    payload: dict
) -> Any:
    # Check if session already open
    query = select(RegisterSession).where(
        and_(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
    )
    res = await db.execute(query)
    if res.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="A register session is already open.")
        
    opening_balance = float(payload.get("openingBalance", 0))
    session = RegisterSession(
        companyId=current_user.companyId,
        openedByUserId=current_user.id,
        openingBalance=opening_balance,
        status="open",
        openedAt=datetime.utcnow()
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session

@router.post("/close")
async def close_register(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    payload: dict
) -> Any:
    query = select(RegisterSession).where(
        and_(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.status == "open"
        )
    )
    res = await db.execute(query)
    active_session = res.scalar_one_or_none()
    if not active_session:
        raise HTTPException(status_code=404, detail="No active register session found.")
        
    closing_balance = float(payload.get("closingBalance", 0))
    notes = payload.get("notes")
    closed_at = datetime.utcnow()
    
    # Calculate cash sales
    cash_query = select(func.sum(Order.finalTotal)).where(
        and_(
            Order.companyId == current_user.companyId,
            Order.status == "completed",
            Order.paymentMethod == "cash",
            Order.createdAt >= active_session.openedAt
        )
    )
    cash_result = await db.execute(cash_query)
    cash_sales = cash_result.scalar() or 0.0
    
    # Calculate card sales
    card_query = select(func.sum(Order.finalTotal)).where(
        and_(
            Order.companyId == current_user.companyId,
            Order.status == "completed",
            Order.paymentMethod == "card",
            Order.createdAt >= active_session.openedAt
        )
    )
    card_result = await db.execute(card_query)
    card_sales = card_result.scalar() or 0.0
    
    # Calculate expenses
    exp_query = select(func.sum(Expense.amount)).where(
        and_(
            Expense.companyId == current_user.companyId,
            Expense.sessionId == active_session.id
        )
    )
    exp_result = await db.execute(exp_query)
    expenses = exp_result.scalar() or 0.0
    
    expected_balance = float(active_session.openingBalance) + float(cash_sales) - float(expenses)
    difference = closing_balance - expected_balance
    
    active_session.closedByUserId = current_user.id
    active_session.closingBalance = closing_balance
    active_session.expectedBalance = expected_balance
    active_session.difference = difference
    active_session.totalCashSales = cash_sales
    active_session.totalCardSales = card_sales
    active_session.totalExpenses = expenses
    active_session.notes = notes
    active_session.status = "closed"
    active_session.closedAt = closed_at
    
    db.add(active_session)
    await db.commit()
    await db.refresh(active_session)
    return active_session

@router.get("/history")
async def get_session_history(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    startDate: Optional[str] = Query(None),
    endDate: Optional[str] = Query(None),
    openedByUserId: Optional[str] = Query(None),
    status: Optional[str] = Query(None)
) -> Any:
    where_conditions = [RegisterSession.companyId == current_user.companyId]
    
    if status and status != "all":
        where_conditions.append(RegisterSession.status == status)
        
    if openedByUserId and openedByUserId != "all":
        where_conditions.append(RegisterSession.openedByUserId == int(openedByUserId))
        
    if startDate:
        start_str = startDate if "T" in startDate else f"{startDate}T00:00:00"
        where_conditions.append(RegisterSession.openedAt >= datetime.fromisoformat(start_str.replace("Z", "")))
        
    if endDate:
        end_str = endDate if "T" in endDate else f"{endDate}T23:59:59.999999"
        end_dt = datetime.fromisoformat(end_str.replace("Z", ""))
        if "T" in endDate:
            end_dt = end_dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        where_conditions.append(RegisterSession.openedAt <= end_dt)
        
    query = select(RegisterSession).where(and_(*where_conditions)).options(
        joinedload(RegisterSession.openedBy),
        joinedload(RegisterSession.closedBy)
    ).order_by(RegisterSession.createdAt.desc())
    
    result = await db.execute(query)
    sessions = result.scalars().all()
    
    sessions_list = []
    for s in sessions:
        sessions_list.append({
            "id": s.id,
            "companyId": s.companyId,
            "openedByUserId": s.openedByUserId,
            "closedByUserId": s.closedByUserId,
            "openingBalance": float(s.openingBalance),
            "closingBalance": float(s.closingBalance) if s.closingBalance is not None else None,
            "expectedBalance": float(s.expectedBalance) if s.expectedBalance is not None else None,
            "difference": float(s.difference) if s.difference is not None else None,
            "totalCashSales": float(s.totalCashSales),
            "totalCardSales": float(s.totalCardSales),
            "totalExpenses": float(s.totalExpenses),
            "notes": s.notes,
            "status": s.status,
            "openedAt": s.openedAt,
            "closedAt": s.closedAt,
            "openedBy": {
                "id": s.openedBy.id,
                "fullName": s.openedBy.fullName if hasattr(s.openedBy, "fullName") else getattr(s.openedBy, "full_name", ""),
                "username": s.openedBy.username
            } if s.openedBy else None,
            "closedBy": {
                "id": s.closedBy.id,
                "fullName": s.closedBy.fullName if hasattr(s.closedBy, "fullName") else getattr(s.closedBy, "full_name", ""),
                "username": s.closedBy.username
            } if s.closedBy else None
        })
    return sessions_list

@router.get("/history/{id}")
async def get_session_detail(
    id: int,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    query = select(RegisterSession).where(
        and_(
            RegisterSession.companyId == current_user.companyId,
            RegisterSession.id == id
        )
    ).options(
        joinedload(RegisterSession.openedBy),
        joinedload(RegisterSession.closedBy),
        joinedload(RegisterSession.expenses).joinedload(Expense.user)
    )
    result = await db.execute(query)
    s = result.scalar_one_or_none()
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
        
    return {
        "id": s.id,
        "companyId": s.companyId,
        "openedByUserId": s.openedByUserId,
        "closedByUserId": s.closedByUserId,
        "openingBalance": float(s.openingBalance),
        "closingBalance": float(s.closingBalance) if s.closingBalance is not None else None,
        "expectedBalance": float(s.expectedBalance) if s.expectedBalance is not None else None,
        "difference": float(s.difference) if s.difference is not None else None,
        "totalCashSales": float(s.totalCashSales),
        "totalCardSales": float(s.totalCardSales),
        "totalExpenses": float(s.totalExpenses),
        "notes": s.notes,
        "status": s.status,
        "openedAt": s.openedAt,
        "closedAt": s.closedAt,
        "openedBy": {
            "id": s.openedBy.id,
            "fullName": s.openedBy.fullName if hasattr(s.openedBy, "fullName") else getattr(s.openedBy, "full_name", ""),
            "username": s.openedBy.username
        } if s.openedBy else None,
        "closedBy": {
            "id": s.closedBy.id,
            "fullName": s.closedBy.fullName if hasattr(s.closedBy, "fullName") else getattr(s.closedBy, "full_name", ""),
            "username": s.closedBy.username
        } if s.closedBy else None,
        "expenses": [
            {
                "id": e.id,
                "amount": float(e.amount),
                "category": e.category,
                "description": e.description,
                "expenseDate": e.expenseDate,
                "user": {
                    "fullName": e.user.fullName if hasattr(e.user, "fullName") else getattr(e.user, "full_name", "")
                } if e.user else None
            } for e in s.expenses
        ]
    }
