from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, or_
from sqlalchemy.orm import joinedload

from app.api import deps
from app.models.customers import Customer, CustomerLedger
from app.models.orders import Order
from app.models.core import User
from app.schemas.customer import CustomerOut as CustomerSchema, CustomerCreate, CustomerLedgerOut as LedgerSchema

router = APIRouter()

@router.get("/", response_model=dict)
async def get_customers(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    search: Optional[str] = Query(None)
) -> Any:
    offset = (page - 1) * limit
    
    query = select(Customer).where(Customer.companyId == current_user.companyId)
    
    if search:
        terms = [f"%{term.strip()}%" for term in search.split() if term.strip()]
        for term in terms:
            query = query.where(
                or_(
                    Customer.name.like(term),
                    Customer.phone.like(term),
                    Customer.address.like(term)
                )
            )
            
    query = query.options(
        joinedload(Customer.ledger_entries),
        joinedload(Customer.orders)
    ).order_by(Customer.createdAt.desc())
    
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_count = await db.scalar(count_query) or 0
    
    # Get total outstanding balance sum
    outstanding_query = select(func.sum(Customer.current_balance)).where(
        Customer.companyId == current_user.companyId
    )
    total_outstanding = await db.scalar(outstanding_query) or 0.0
    
    # Get page rows
    result = await db.execute(query.offset(offset).limit(limit))
    customers = result.unique().scalars().all()
    
    formatted = []
    for c in customers:
        formatted.append({
            "id": c.id,
            "name": c.name,
            "phone": c.phone,
            "email": c.email or '',
            "address": c.address,
            "balance": float(c.current_balance or 0.0),
            "orders": len(c.orders) if c.orders else 0,
            "ledger": [
                {
                    "id": l.id,
                    "type": l.type,
                    "amount": float(l.amount or 0.0),
                    "note": l.note,
                    "date": l.date
                } for l in c.ledger_entries
            ] if c.ledger_entries else [],
            "createdAt": c.createdAt
        })
        
    return {
        "customers": formatted,
        "totalCount": total_count,
        "totalPages": (total_count + limit - 1) // limit if total_count > 0 else 1,
        "currentPage": page,
        "totalOutstanding": float(total_outstanding)
    }

@router.post("/", response_model=CustomerSchema)
async def create_customer(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    customer_in: dict
) -> Any:
    new_customer = Customer(
        name=customer_in.get("name"),
        phone=customer_in.get("phone"),
        email=customer_in.get("email"),
        address=customer_in.get("address"),
        initial_balance=customer_in.get("initial_balance", 0),
        current_balance=customer_in.get("initial_balance", 0),
        companyId=current_user.companyId
    )
    db.add(new_customer)
    await db.commit()
    await db.refresh(new_customer)
    
    return {
        "id": new_customer.id,
        "name": new_customer.name,
        "phone": new_customer.phone,
        "email": new_customer.email or '',
        "address": new_customer.address,
        "initialBalance": float(new_customer.initial_balance),
        "currentBalance": float(new_customer.current_balance),
        "orders": 0,
        "ledger": [],
        "createdAt": new_customer.createdAt
    }

@router.put("/{id}", response_model=CustomerSchema)
async def update_customer(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    customer_in: dict
) -> Any:
    result = await db.execute(
        select(Customer)
        .where(Customer.id == id, Customer.companyId == current_user.companyId)
        .options(
            joinedload(Customer.orders),
            joinedload(Customer.ledger_entries)
        )
    )
    customer = result.scalar_one_or_none()
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
        
    for field, value in customer_in.items():
        if hasattr(customer, field):
            setattr(customer, field, value)
            
    db.add(customer)
    await db.commit()
    await db.refresh(customer)
    
    return {
        "id": customer.id,
        "name": customer.name,
        "phone": customer.phone,
        "email": customer.email or '',
        "address": customer.address,
        "initialBalance": float(customer.initial_balance),
        "currentBalance": float(customer.current_balance),
        "orders": len(customer.orders) if customer.orders else 0,
        "ledger": [
            {
                "id": l.id,
                "type": l.type,
                "amount": float(l.amount or 0.0),
                "note": l.note,
                "date": l.date,
                "customerId": l.customerId,
                "companyId": l.companyId,
                "createdAt": l.createdAt
            } for l in customer.ledger_entries
        ] if customer.ledger_entries else [],
        "createdAt": customer.createdAt
    }

@router.post("/{id}/ledger")
async def add_ledger_entry(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    entry_in: dict
) -> Any:
    result = await db.execute(select(Customer).where(Customer.id == id, Customer.companyId == current_user.companyId))
    customer = result.scalar_one_or_none()
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
        
    amount = float(entry_in.get("amount", 0))
    entry_type = entry_in.get("type") # debit, credit, payment
    
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Invalid amount")
        
    # Create entry
    entry = CustomerLedger(
        customerId=customer.id,
        companyId=current_user.companyId,
        type=entry_type,
        amount=amount,
        note=entry_in.get("note", ""),
        date=datetime.utcnow()
    )
    
    # Balance logic matching Node controller lines 129-141
    if entry_type == 'debit':
        balance_change = amount
    else:
        balance_change = -amount
        
    customer.current_balance = float(customer.current_balance) + balance_change
    if customer.current_balance < 0:
        customer.current_balance = 0
        
    db.add(entry)
    db.add(customer)
    await db.commit()
    await db.refresh(entry)
    await db.refresh(customer)
    
    return {"customer": customer, "entry": entry}
