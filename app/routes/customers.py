from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload, joinedload
from sqlalchemy import or_, and_, func
from typing import List, Optional
from app.core.database import get_db
from app.models.customer import Customer
from app.models.customer_ledger import CustomerLedger
from app.models.order import Order
from app.models.user import User
from app.schemas.customer import CustomerCreate, CustomerUpdate, CustomerLedgerCreate
from app.api.deps import get_current_user
from app.utils.cache import cache
from datetime import datetime

router = APIRouter()

@router.get("/")
async def get_customers(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    search: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    cache_key = f"customers:{current_user.company_id}:{search or ''}:{page}:{limit}"
    cached_data = cache.get(cache_key)
    if cached_data:
        return cached_data

    offset = (page - 1) * limit
    
    # Subqueries for counts
    orders_count_subquery = (
        select(func.count(Order.id))
        .where(Order.customer_id == Customer.id)
        .scalar_subquery()
    )
    
    ledger_count_subquery = (
        select(func.count(CustomerLedger.id))
        .where(CustomerLedger.customer_id == Customer.id)
        .scalar_subquery()
    )

    query = select(
        Customer,
        orders_count_subquery.label("orders_count"),
        ledger_count_subquery.label("ledger_count")
    ).where(Customer.company_id == current_user.company_id)

    total_count_query = select(func.count(Customer.id)).where(Customer.company_id == current_user.company_id)

    if search:
        terms = [f"%{term.strip()}%" for term in search.split() if term.strip()]
        if terms:
            conditions = []
            for term in terms:
                conditions.append(
                    or_(
                        Customer.name.ilike(term),
                        Customer.phone.ilike(term),
                        Customer.address.ilike(term)
                    )
                )
            query = query.where(and_(*conditions))
            total_count_query = total_count_query.where(and_(*conditions))

    # Executing queries
    total_count_result = await db.execute(total_count_query)
    total_count = total_result_count = total_count_result.scalar() or 0

    result = await db.execute(
        query.order_by(Customer.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = result.all()

    formatted = []
    for row in rows:
        c, orders_count, ledger_count = row
        formatted.append({
            "id": c.id,
            "name": c.name,
            "phone": c.phone,
            "email": c.email or '',
            "address": c.address,
            "balance": float(c.current_balance or 0),
            "orders": int(orders_count or 0),
            "ledgerCount": int(ledger_count or 0),
            "createdAt": c.created_at
        })

    outstanding_query = select(func.coalesce(func.sum(Customer.current_balance), 0)).where(Customer.company_id == current_user.company_id)
    outstanding_result = await db.execute(outstanding_query)
    total_outstanding = outstanding_result.scalar() or 0

    response_data = {
        "customers": formatted,
        "totalCount": total_count,
        "totalPages": (total_count + limit - 1) // limit if limit > 0 else 1,
        "currentPage": page,
        "totalOutstanding": float(total_outstanding)
    }

    cache.set(cache_key, response_data, 60)
    return response_data

@router.get("/ledgers")
async def get_all_ledger_entries(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    search: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    offset = (page - 1) * limit
    
    query = select(CustomerLedger).where(CustomerLedger.company_id == current_user.company_id)
    total_query = select(func.count(CustomerLedger.id)).where(CustomerLedger.company_id == current_user.company_id)
    
    if search:
        terms = [f"%{term.strip()}%" for term in search.split() if term.strip()]
        if terms:
            conditions = []
            for term in terms:
                conditions.append(
                    or_(
                        Customer.name.ilike(term),
                        Customer.phone.ilike(term)
                    )
                )
            query = query.join(Customer).where(and_(*conditions))
            total_query = total_query.join(Customer).where(and_(*conditions))
            
    total_result = await db.execute(total_query)
    total_count = total_result.scalar() or 0
    
    result = await db.execute(
        query.options(joinedload(CustomerLedger.customer))
        .order_by(CustomerLedger.date.desc(), CustomerLedger.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    ledgers = result.scalars().all()
    
    formatted_ledgers = []
    for ledger in ledgers:
        formatted_ledgers.append({
            "id": ledger.id,
            "customerId": ledger.customer_id,
            "companyId": ledger.company_id,
            "date": ledger.date,
            "type": ledger.type,
            "amount": float(ledger.amount),
            "note": ledger.note,
            "createdAt": ledger.created_at,
            "customer": {
                "id": ledger.customer.id,
                "name": ledger.customer.name,
                "phone": ledger.customer.phone
            } if ledger.customer else None
        })
        
    return {
        "ledgers": formatted_ledgers,
        "totalCount": total_count,
        "totalPages": (total_count + limit - 1) // limit if limit > 0 else 1,
        "currentPage": page
    }

@router.get("/{id}/ledger")
async def get_customer_ledger(
    id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    offset = (page - 1) * limit
    
    query = select(CustomerLedger).where(
        CustomerLedger.customer_id == id,
        CustomerLedger.company_id == current_user.company_id
    )
    
    total_query = select(func.count(CustomerLedger.id)).where(
        CustomerLedger.customer_id == id,
        CustomerLedger.company_id == current_user.company_id
    )
    
    total_result = await db.execute(total_query)
    total_count = total_result.scalar() or 0
    
    result = await db.execute(
        query.order_by(CustomerLedger.date.desc(), CustomerLedger.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    ledger = result.scalars().all()
    
    formatted_ledger = []
    for entry in ledger:
        formatted_ledger.append({
            "id": entry.id,
            "customerId": entry.customer_id,
            "companyId": entry.company_id,
            "date": entry.date,
            "type": entry.type,
            "amount": float(entry.amount),
            "note": entry.note,
            "createdAt": entry.created_at
        })
        
    return {
        "ledger": formatted_ledger,
        "totalCount": total_count,
        "totalPages": (total_count + limit - 1) // limit if limit > 0 else 1,
        "currentPage": page
    }

@router.get("/{id}")
async def get_customer_by_id(
    id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Customer).where(Customer.id == id, Customer.company_id == current_user.company_id)
    )
    customer = result.scalars().first()
    
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
        
    return {
        "id": customer.id,
        "name": customer.name,
        "phone": customer.phone,
        "email": customer.email or '',
        "address": customer.address,
        "balance": float(customer.current_balance or 0),
        "createdAt": customer.created_at
    }

@router.post("/", status_code=status.HTTP_201_CREATED)
async def add_customer(
    customer_data: CustomerCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    new_customer = Customer(
        name=customer_data.name,
        phone=customer_data.phone,
        address=customer_data.address,
        email=customer_data.email,
        initial_balance=customer_data.initial_balance,
        current_balance=customer_data.initial_balance,
        company_id=current_user.company_id
    )
    db.add(new_customer)
    await db.commit()
    await db.refresh(new_customer)
    
    cache.invalidate_customer_cache(current_user.company_id)
    
    return {
        "id": new_customer.id,
        "name": new_customer.name,
        "phone": new_customer.phone,
        "email": new_customer.email or '',
        "address": new_customer.address,
        "balance": float(new_customer.current_balance or 0),
        "createdAt": new_customer.created_at
    }

@router.put("/{id}")
async def update_customer(
    id: int,
    customer_data: CustomerUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Customer).where(Customer.id == id, Customer.company_id == current_user.company_id)
    )
    customer = result.scalars().first()
    
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    
    if customer_data.name is not None:
        customer.name = customer_data.name
    if customer_data.phone is not None:
        customer.phone = customer_data.phone
    if customer_data.address is not None:
        customer.address = customer_data.address
    if customer_data.email is not None:
        customer.email = customer_data.email
        
    await db.commit()
    await db.refresh(customer)
    
    cache.invalidate_customer_cache(current_user.company_id)
    
    return {
        "id": customer.id,
        "name": customer.name,
        "phone": customer.phone,
        "email": customer.email or '',
        "address": customer.address,
        "balance": float(customer.current_balance or 0),
        "createdAt": customer.created_at
    }

@router.delete("/{id}")
async def delete_customer(
    id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Customer).where(Customer.id == id, Customer.company_id == current_user.company_id)
    )
    customer = result.scalars().first()
    
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
        
    # Check outstanding balance
    if float(customer.current_balance or 0) > 0:
        raise HTTPException(status_code=400, detail="Cannot delete a customer with a non-zero outstanding balance.")
        
    # Check ledger history
    ledger_count_query = select(func.count(CustomerLedger.id)).where(
        CustomerLedger.customer_id == id,
        CustomerLedger.company_id == current_user.company_id
    )
    ledger_count_result = await db.execute(ledger_count_query)
    if (ledger_count_result.scalar() or 0) > 0:
        raise HTTPException(status_code=400, detail="Cannot delete a customer with ledger history.")

    await db.delete(customer)
    await db.commit()
    
    cache.invalidate_customer_cache(current_user.company_id)
    return {"message": "Customer deleted"}

@router.post("/{id}/ledger")
async def add_ledger_entry(
    id: int,
    entry_data: CustomerLedgerCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Customer).where(Customer.id == id, Customer.company_id == current_user.company_id)
    )
    customer = result.scalars().first()
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    
    if entry_data.amount <= 0:
        raise HTTPException(status_code=400, detail="Invalid amount")
        
    new_entry = CustomerLedger(
        customer_id=customer.id,
        company_id=current_user.company_id,
        type=entry_data.type,
        amount=entry_data.amount,
        note=entry_data.note,
        date=datetime.utcnow()
    )
    db.add(new_entry)
    
    balance_change = 0
    if entry_data.type == "debit":
        balance_change = entry_data.amount
    else:
        balance_change = -entry_data.amount
        
    customer.current_balance = float(customer.current_balance or 0) + float(balance_change)
    if customer.current_balance < 0:
        customer.current_balance = 0
        
    await db.commit()
    await db.refresh(customer)
    await db.refresh(new_entry)
    
    cache.invalidate_customer_cache(current_user.company_id)
    
    return {
        "customer": {
            "id": customer.id,
            "name": customer.name,
            "current_balance": float(customer.current_balance)
        },
        "entry": {
            "id": new_entry.id,
            "type": new_entry.type,
            "amount": float(new_entry.amount),
            "note": new_entry.note,
            "date": new_entry.date
        }
    }
