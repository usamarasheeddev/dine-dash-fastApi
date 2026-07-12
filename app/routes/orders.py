from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload, joinedload
from sqlalchemy import or_, and_, update
from typing import List, Optional, Dict, Any
from datetime import datetime, time
import json
from app.core.database import get_db
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.models.customer import Customer
from app.models.inventory_item import InventoryItem
from app.models.inventory_ledger import InventoryLedger
from app.models.table import Table
from app.models.user import User
from app.schemas.order import (
    OrderCreate, OrderOut, OrderUpdateStatus, OrderPay, OrderReportOut, OrdersResponse
)
from app.api.deps import get_current_user

router = APIRouter()

@router.get("/", response_model=OrdersResponse)
async def get_orders(
    search: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    offset = (page - 1) * limit
    
    query = select(Order).where(Order.company_id == current_user.company_id)
    if status:
        query = query.where(Order.status == status)
        
    if search:
        # Complex search for ID or Customer Name
        # Note: Customer name search requires a join or subquery
        query = query.outerjoin(Customer).where(
            or_(
                Order.id.cast(status).like(f"%{search}%"), # cast to string if needed, or stick to simpler
                Customer.name.ilike(f"%{search}%")
            )
        )
        
    # Get count and rows
    # We can do two queries for simplicity in async
    total_count_result = await db.execute(select(Order.id).where(Order.company_id == current_user.company_id))
    total_count = len(total_count_result.scalars().all()) # Simplified count
    
    result = await db.execute(
        query.options(
            selectinload(Order.items).selectinload(OrderItem.product),
            selectinload(Order.customer),
            selectinload(Order.table),
            selectinload(Order.waiter)
        )
        .order_by(Order.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    orders = result.scalars().all()
    
    return {
        "orders": orders,
        "total_count": total_count,
        "total_pages": (total_count + limit - 1) // limit if limit > 0 else 1,
        "current_page": page
    }

@router.post("/", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def create_order(
    order_data: OrderCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        new_order = Order(
            order_type=order_data.order_type,
            sub_total=order_data.sub_total,
            discount=order_data.discount,
            tax=order_data.tax,
            final_total=order_data.final_total,
            status=order_data.status or "pending",
            payment_method=order_data.payment_method,
            waiter_id=order_data.waiter_id,
            table_id=order_data.table_id,
            customer_id=order_data.customer_id,
            branch_id=order_data.branch_id,
            company_id=current_user.company_id,
            is_uploaded=True
        )
        db.add(new_order)
        await db.flush() # Get new_order.id
        
        for item in order_data.items:
            new_item = OrderItem(
                order_id=new_order.id,
                product_id=item.product_id,
                quantity=item.quantity,
                price=item.price,
                total=item.total,
                variations=item.variations,
                addons=item.addons
            )
            db.add(new_item)
            
            # Update product stock
            # (In-place update is better but here we fetch and update)
            prod_result = await db.execute(select(Product).where(Product.id == item.product_id))
            product = prod_result.scalars().first()
            if product:
                product.stock_quantity = (product.stock_quantity or 0) - item.quantity
                
                if product.inventory_item_id:
                    inv_result = await db.execute(
                        select(InventoryItem).where(
                            InventoryItem.id == product.inventory_item_id,
                            InventoryItem.company_id == current_user.company_id
                        )
                    )
                    inv_item = inv_result.scalars().first()
                    if inv_item:
                        previous_stock = float(inv_item.current_stock or 0)
                        new_stock = previous_stock - float(item.quantity)
                        inv_item.current_stock = new_stock
                    
                        ledger = InventoryLedger(
                            inventory_item_id=inv_item.id,
                            company_id=current_user.company_id,
                            user_id=current_user.id,
                            type="deduction",
                            quantity_change=-float(item.quantity),
                            previous_stock=previous_stock,
                            new_stock=new_stock,
                            note=f"Auto-deducted for POS Order (Product: {product.name})"
                        )
                        db.add(ledger)
                    
        # Update Table status
        if order_data.order_type == "dine-in" and order_data.table_id:
            await db.execute(
                update(Table)
                .where(Table.id == order_data.table_id, Table.company_id == current_user.company_id)
                .values(status="occupied")
            )
            
        await db.commit()
        
        # Reload for response
        res_query = select(Order).where(Order.id == new_order.id).options(
            selectinload(Order.items).selectinload(OrderItem.product),
            selectinload(Order.customer),
            selectinload(Order.table),
            selectinload(Order.waiter)
        )
        final_order = await db.execute(res_query)
        return final_order.scalars().first()
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Error creating order: {str(e)}")

@router.put("/{id}/status", response_model=OrderOut)
async def update_order_status(
    id: int,
    status_data: OrderUpdateStatus,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Order).where(Order.id == id, Order.company_id == current_user.company_id)
    )
    order = result.scalars().first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
        
    order.status = status_data.status
    
    if (status_data.status == "completed" or status_data.status == "cancelled") and order.table_id:
        await db.execute(
            update(Table)
            .where(Table.id == order.table_id, Table.company_id == current_user.company_id)
            .values(status="available")
        )
        
    await db.commit()
    await db.refresh(order)
    
    # Reload for response
    res_query = select(Order).where(Order.id == order.id).options(
        selectinload(Order.items).selectinload(OrderItem.product),
        selectinload(Order.customer),
        selectinload(Order.table),
        selectinload(Order.waiter)
    )
    final_order = await db.execute(res_query)
    return final_order.scalars().first()

@router.put("/{id}/pay", response_model=OrderOut)
async def pay_order(
    id: int,
    pay_data: OrderPay,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(Order).where(Order.id == id, Order.company_id == current_user.company_id)
    )
    order = result.scalars().first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
        
    order.payment_method = pay_data.payment_method
    if pay_data.discount is not None: order.discount = pay_data.discount
    if pay_data.final_total is not None: order.final_total = pay_data.final_total
    order.status = pay_data.status or "completed"
    
    if (order.status == "completed" or order.status == "cancelled") and order.table_id:
        await db.execute(
            update(Table)
            .where(Table.id == order.table_id, Table.company_id == current_user.company_id)
            .values(status="available")
        )
        
    await db.commit()
    await db.refresh(order)
    
    # Reload for response
    res_query = select(Order).where(Order.id == order.id).options(
        selectinload(Order.items).selectinload(OrderItem.product),
        selectinload(Order.customer),
        selectinload(Order.table),
        selectinload(Order.waiter)
    )
    final_order = await db.execute(res_query)
    return final_order.scalars().first()

# --- Report Implementation ---
@router.get("/report")
async def get_report(
    startDate: str,
    endDate: str,
    search: Optional[str] = None,
    status: Optional[str] = None,
    orderType: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        start_dt = datetime.fromisoformat(startDate.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(endDate.replace("Z", "+00:00"))
        
        query = select(Order).where(
            Order.company_id == current_user.company_id,
            Order.created_at >= start_dt,
            Order.created_at <= end_dt
        )
        
        if status: query = query.where(Order.status == status)
        if orderType: query = query.where(Order.order_type == orderType)
        query = query.outerjoin(Customer)
        if search:
            query = query.where(
                or_(
                    Order.id.cast(Order.status).like(f"%{search}%"),
                    Customer.name.ilike(f"%{search}%")
                )
            )
            
        result = await db.execute(
            query.options(
                selectinload(Order.items).selectinload(OrderItem.product),
                selectinload(Order.customer)
            ).order_by(Order.created_at.desc())
        )
        all_orders = result.scalars().all()
        completed_orders = [o for o in all_orders if o.status == "completed"]
        
        total_revenue = sum(float(o.final_total or o.sub_total or 0) for o in completed_orders)
        total_tax = sum(float(o.tax or 0) for o in completed_orders)
        total_discount = sum(float(o.discount or 0) for o in completed_orders)
        avg_order_value = total_revenue / len(completed_orders) if completed_orders else 0
        
        offset = (page - 1) * limit
        paginated_orders = all_orders[offset : offset + limit]
        
        return {
            "summary": {
                "totalRevenue": total_revenue,
                "totalOrders": len(all_orders),
                "completedOrders": len(completed_orders),
                "avgOrderValue": avg_order_value,
                "totalTax": total_tax,
                "totalDiscount": total_discount
            },
            "orders": paginated_orders,
            "productStats": [],
            "categoryStats": [],
            "customerStats": [],
            "staffStats": [],
            "ledger": {"entries": [], "totalCredit": 0, "totalCount": 0},
            "pagination": {
                "totalCount": len(all_orders),
                "totalPages": (len(all_orders) + limit - 1) // limit,
                "currentPage": page,
                "limit": limit
            }
        }
        
    except Exception as e:
        print(f"Reports API Error: {str(e)}")
        raise HTTPException(status_code=500, detail="Server error retrieving reports")


# ── Shared date filter helper ──────────────────────────────────────────────
def _build_date_filter(start_dt: datetime, end_dt: datetime, current_user: User):
    return [
        Order.company_id == current_user.company_id,
        Order.created_at >= start_dt,
        Order.created_at <= end_dt,
    ]


# ── /report/orders ────────────────────────────────────────────────────────
@router.get("/report/orders")
async def get_report_orders(
    startDate: str,
    endDate: str,
    search: Optional[str] = None,
    status: Optional[str] = None,
    orderType: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        start_dt = datetime.fromisoformat(startDate.replace("Z", "+00:00"))
        end_dt   = datetime.fromisoformat(endDate.replace("Z", "+00:00"))
        filters  = _build_date_filter(start_dt, end_dt, current_user)
        if status:    filters.append(Order.status == status)
        if orderType: filters.append(Order.order_type == orderType)

        base_q = select(Order).where(*filters).outerjoin(Customer)
        if search:
            base_q = base_q.where(or_(Customer.name.ilike(f"%{search}%")))

        count_result = await db.execute(select(Order.id).where(*filters))
        total_count  = len(count_result.scalars().all())

        offset = (page - 1) * limit
        rows_result = await db.execute(
            base_q.options(
                selectinload(Order.items).selectinload(OrderItem.product),
                selectinload(Order.customer)
            ).order_by(Order.created_at.desc()).offset(offset).limit(limit)
        )
        rows = rows_result.scalars().all()

        # Summary from all completed (without pagination)
        all_completed_result = await db.execute(
            select(Order).where(*filters, Order.status == "completed")
        )
        all_completed = all_completed_result.scalars().all()
        total_revenue   = sum(float(o.final_total or o.sub_total or 0) for o in all_completed)
        total_tax       = sum(float(o.tax or 0) for o in all_completed)
        total_discount  = sum(float(o.discount or 0) for o in all_completed)
        avg_order_value = total_revenue / len(all_completed) if all_completed else 0

        return {
            "summary": {
                "totalRevenue": total_revenue,
                "totalOrders": total_count,
                "completedOrders": len(all_completed),
                "avgOrderValue": avg_order_value,
                "totalTax": total_tax,
                "totalDiscount": total_discount
            },
            "orders": rows,
            "pagination": {
                "totalCount": total_count,
                "totalPages": (total_count + limit - 1) // limit,
                "currentPage": page,
                "limit": limit
            }
        }
    except Exception as e:
        print(f"getReportOrders error: {e}")
        raise HTTPException(status_code=500, detail="Server error")


# ── /report/products ──────────────────────────────────────────────────────
@router.get("/report/products")
async def get_report_products(
    startDate: str,
    endDate: str,
    status: Optional[str] = None,
    orderType: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        start_dt = datetime.fromisoformat(startDate.replace("Z", "+00:00"))
        end_dt   = datetime.fromisoformat(endDate.replace("Z", "+00:00"))
        filters  = _build_date_filter(start_dt, end_dt, current_user)
        filters.append(Order.status == "completed")
        if orderType: filters.append(Order.order_type == orderType)

        result = await db.execute(
            select(Order).where(*filters).options(
                selectinload(Order.items).selectinload(OrderItem.product)
            )
        )
        orders = result.scalars().all()

        product_map: Dict[str, Any] = {}
        for o in orders:
            for i in o.items:
                name = i.product.name if i.product else "Unknown Product"
                if name not in product_map:
                    product_map[name] = {"name": name, "qty": 0, "revenue": 0}
                product_map[name]["qty"]     += float(i.quantity)
                product_map[name]["revenue"] += float(i.total)

        all_products = sorted(product_map.values(), key=lambda x: x["revenue"], reverse=True)
        offset = (page - 1) * limit

        return {
            "productStats": all_products[offset: offset + limit],
            "pagination": {
                "totalCount": len(all_products),
                "totalPages": (len(all_products) + limit - 1) // limit,
                "currentPage": page,
                "limit": limit
            }
        }
    except Exception as e:
        print(f"getReportProducts error: {e}")
        raise HTTPException(status_code=500, detail="Server error")


# ── /report/categories ────────────────────────────────────────────────────
@router.get("/report/categories")
async def get_report_categories(
    startDate: str,
    endDate: str,
    orderType: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        start_dt = datetime.fromisoformat(startDate.replace("Z", "+00:00"))
        end_dt   = datetime.fromisoformat(endDate.replace("Z", "+00:00"))
        filters  = _build_date_filter(start_dt, end_dt, current_user)
        filters.append(Order.status == "completed")
        if orderType: filters.append(Order.order_type == orderType)

        result = await db.execute(select(Order).where(*filters))
        orders = result.scalars().all()

        category_map: Dict[str, Any] = {}
        for o in orders:
            t = o.order_type or "unknown"
            if t not in category_map:
                category_map[t] = {"name": t, "orders": 0, "revenue": 0}
            category_map[t]["orders"]  += 1
            category_map[t]["revenue"] += float(o.final_total or o.sub_total or 0)

        category_stats = sorted(category_map.values(), key=lambda x: x["revenue"], reverse=True)
        return {"categoryStats": category_stats}
    except Exception as e:
        print(f"getReportCategories error: {e}")
        raise HTTPException(status_code=500, detail="Server error")


# ── /report/customers ─────────────────────────────────────────────────────
@router.get("/report/customers")
async def get_report_customers(
    startDate: str,
    endDate: str,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        start_dt = datetime.fromisoformat(startDate.replace("Z", "+00:00"))
        end_dt   = datetime.fromisoformat(endDate.replace("Z", "+00:00"))
        filters  = _build_date_filter(start_dt, end_dt, current_user)
        filters.append(Order.status == "completed")

        result = await db.execute(
            select(Order).where(*filters).options(selectinload(Order.customer))
        )
        orders = result.scalars().all()

        customer_map: Dict[str, Any] = {}
        for o in orders:
            name = o.customer.name if o.customer else "Walk-in"
            if name not in customer_map:
                customer_map[name] = {"name": name, "orders": 0, "spent": 0}
            customer_map[name]["orders"] += 1
            customer_map[name]["spent"]  += float(o.final_total or o.sub_total or 0)

        all_customers = sorted(customer_map.values(), key=lambda x: x["spent"], reverse=True)
        offset = (page - 1) * limit

        return {
            "customerStats": all_customers[offset: offset + limit],
            "pagination": {
                "totalCount": len(all_customers),
                "totalPages": (len(all_customers) + limit - 1) // limit,
                "currentPage": page,
                "limit": limit
            }
        }
    except Exception as e:
        print(f"getReportCustomers error: {e}")
        raise HTTPException(status_code=500, detail="Server error")


# ── /report/staff ─────────────────────────────────────────────────────────
@router.get("/report/staff")
async def get_report_staff(
    startDate: str,
    endDate: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        start_dt = datetime.fromisoformat(startDate.replace("Z", "+00:00"))
        end_dt   = datetime.fromisoformat(endDate.replace("Z", "+00:00"))
        filters  = _build_date_filter(start_dt, end_dt, current_user)
        filters.append(Order.status == "completed")

        result = await db.execute(
            select(Order).where(*filters).options(selectinload(Order.waiter))
        )
        orders = result.scalars().all()

        staff_map: Dict[Any, Any] = {}
        for o in orders:
            staff_id = o.waiter_id or 0
            name = (o.waiter.full_name or o.waiter.username) if o.waiter else "Unknown Staff"
            if staff_id not in staff_map:
                staff_map[staff_id] = {"id": staff_id, "name": name, "orders": 0, "revenue": 0}
            staff_map[staff_id]["orders"]  += 1
            staff_map[staff_id]["revenue"] += float(o.final_total or o.sub_total or 0)

        staff_stats = sorted(staff_map.values(), key=lambda x: x["revenue"], reverse=True)
        return {"staffStats": staff_stats}
    except Exception as e:
        print(f"getReportStaff error: {e}")
        raise HTTPException(status_code=500, detail="Server error")


# ── /report/ledger ────────────────────────────────────────────────────────
@router.get("/report/ledger")
async def get_report_ledger(
    startDate: str,
    endDate: str,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        start_dt = datetime.fromisoformat(startDate.replace("Z", "+00:00"))
        end_dt   = datetime.fromisoformat(endDate.replace("Z", "+00:00"))
        filters  = _build_date_filter(start_dt, end_dt, current_user)
        filters.append(Order.payment_method == "credit")

        result = await db.execute(
            select(Order).where(*filters).options(selectinload(Order.customer))
            .order_by(Order.created_at.desc())
        )
        orders = result.scalars().all()

        all_entries = [
            {
                "id":       o.id,
                "customer": o.customer.name if o.customer else "Walk-in",
                "amount":   float(o.final_total or o.sub_total or 0),
                "date":     o.created_at.isoformat() if o.created_at else None,
                "status":   o.status,
            }
            for o in orders
        ]
        total_credit = sum(e["amount"] for e in all_entries)
        offset = (page - 1) * limit

        return {
            "ledger": {
                "entries":     all_entries[offset: offset + limit],
                "totalCredit": total_credit,
                "totalCount":  len(all_entries)
            },
            "pagination": {
                "totalCount": len(all_entries),
                "totalPages": (len(all_entries) + limit - 1) // limit,
                "currentPage": page,
                "limit": limit
            }
        }
    except Exception as e:
        print(f"getReportLedger error: {e}")
        raise HTTPException(status_code=500, detail="Server error")
