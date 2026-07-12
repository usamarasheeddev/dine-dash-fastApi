from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, and_, or_, literal_column, text
from sqlalchemy.orm import selectinload, joinedload
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
import traceback
from app.core.database import get_db
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.models.inventory_item import InventoryItem
from app.models.company import Company
from app.models.user import User
from app.api.deps import get_current_user
from app.schemas.dashboard import DashboardResponse
import pytz

router = APIRouter()

@router.get("/stats", response_model=DashboardResponse)
async def get_dashboard_stats(
    timeframe: str = Query("daily"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        company_id = current_user.company_id
        
        # Get company timezone
        company_res = await db.execute(select(Company.timezone).where(Company.id == company_id))
        tz_name = company_res.scalar() or "UTC"
        local_tz = pytz.timezone(tz_name)
        
        # 1. Today Stats (Local to the company's timezone)
        now_local = datetime.now(local_tz)
        today_start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        today_end_local = today_start_local + timedelta(days=1, microseconds=-1)
        
        # Convert local boundaries back to UTC for the query
        today_start = today_start_local.astimezone(pytz.UTC).replace(tzinfo=None)
        today_end = today_end_local.astimezone(pytz.UTC).replace(tzinfo=None)
        
        today_query = select(
            func.count(Order.id).label("count"),
            func.sum(Order.final_total).label("revenue")
        ).where(
            Order.company_id == company_id,
            Order.status == "completed",
            Order.created_at.between(today_start, today_end)
        )
        today_res = await db.execute(today_query)
        today_stats = today_res.mappings().first()
        
        today_revenue = float(today_stats["revenue"] or 0)
        today_orders_count = int(today_stats["count"] or 0)
        
        # 2. All Time Stats
        all_time_query = select(
            func.count(Order.id).label("count"),
            func.sum(Order.final_total).label("revenue")
        ).where(
            Order.company_id == company_id,
            Order.status == "completed"
        )
        all_time_res = await db.execute(all_time_query)
        all_time_stats = all_time_res.mappings().first()
        
        total_revenue = float(all_time_stats["revenue"] or 0)
        total_completed_count = int(all_time_stats["count"] or 0)
        
        total_orders_count_res = await db.execute(select(func.count(Order.id)).where(Order.company_id == company_id))
        total_orders_count = total_orders_count_res.scalar() or 0
        
        avg_order_value = total_revenue / total_completed_count if total_completed_count > 0 else 0
        
        # 3. Orders by Status
        status_query = select(
            Order.status, func.count(Order.id).label("count")
        ).where(Order.company_id == company_id).group_by(Order.status)
        status_res = await db.execute(status_query)
        status_groups = status_res.mappings().all()
        
        orders_by_status = {"new": 0, "preparing": 0, "pending": 0, "completed": 0, "cancelled": 0}
        for g in status_groups:
            if g["status"] in orders_by_status:
                orders_by_status[g["status"]] = g["count"]
                
        # 4. Inventory Stats
        # Use selectinload to eagerly load linked_product to avoid MissingGreenlet
        # errors when Pydantic serializes the relationship outside the async context
        low_stock_query = select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            InventoryItem.current_stock > 0,
            InventoryItem.current_stock <= InventoryItem.min_stock
        ).options(selectinload(InventoryItem.products))
        low_stock_res = await db.execute(low_stock_query)
        low_stock_items = low_stock_res.scalars().all()
        
        out_of_stock_query = select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            InventoryItem.current_stock <= 0
        ).options(selectinload(InventoryItem.products))
        out_of_stock_res = await db.execute(out_of_stock_query)
        out_of_stock_items = out_of_stock_res.scalars().all()
        
        inventory_summary_query = select(
            func.sum(InventoryItem.current_stock * InventoryItem.cost_price).label("totalValue"),
            func.count(InventoryItem.id).label("count")
        ).where(InventoryItem.company_id == company_id)
        inv_summary_res = await db.execute(inventory_summary_query)
        inv_summary = inv_summary_res.mappings().first()
        
        total_stock_value = float(inv_summary["totalValue"] or 0)
        total_inventory_items = int(inv_summary["count"] or 0)
        
        # 5. Top Selling Products
        top_products_query = select(
            Product.name,
            func.sum(OrderItem.quantity).label("qty"),
            func.sum(OrderItem.total).label("revenue")
        ).join(OrderItem.product).join(OrderItem.order).where(
            Order.company_id == company_id,
            Order.status == "completed"
        ).group_by(Product.id, Product.name).order_by(text("revenue DESC")).limit(5)
        
        top_products_res = await db.execute(top_products_query)
        top_products = top_products_res.mappings().all()
        
        # 6. Graph Data (Simplified version for SQLite compatibility if needed, but we targeting Postgres patterns)
        graph_data = []
        if timeframe == "daily":
            since = datetime.utcnow() - timedelta(hours=24)
            trunc = "hour"
        elif timeframe == "weekly":
            since = datetime.utcnow() - timedelta(days=7)
            trunc = "day"
        else: # monthly
            since = datetime.utcnow() - timedelta(days=30)
            trunc = "day"
            
        # Using positional GROUP BY to avoid PostgreSQL treating repeated date_trunc calls
        # We convert Order.created_at (UTC) to Company Timezone for grouping
        graph_query = select(
            func.date_trunc(trunc, Order.created_at.op("AT TIME ZONE")("UTC").op("AT TIME ZONE")(tz_name)).label("time"),
            func.sum(Order.final_total).label("revenue")
        ).where(
            Order.company_id == company_id,
            Order.status == "completed",
            Order.created_at >= since
        ).group_by(text("1")).order_by(text("time ASC"))
        
        graph_res = await db.execute(graph_query)
        raw_graph = graph_res.mappings().all()
        
        # Formatting graph data for frontend parity
        for g in raw_graph:
            if timeframe == "daily":
                label = g["time"].strftime("%I %p") # e.g. 02 PM
            elif timeframe == "weekly":
                label = g["time"].strftime("%a") # Sat
            else:
                label = g["time"].strftime("%b %d") # Oct 12
            
            graph_data.append({"day": label, "revenue": float(g["revenue"] or 0)})
            
        # 7. Recent Orders
        recent_orders_query = select(Order).where(
            Order.company_id == company_id
        ).options(
            selectinload(Order.customer),
            selectinload(Order.items).selectinload(OrderItem.product),
            selectinload(Order.table),
            selectinload(Order.waiter)
        ).order_by(Order.created_at.desc()).limit(8)
        recent_orders_res = await db.execute(recent_orders_query)
        recent_orders = recent_orders_res.scalars().all()
        
        return {
            "stats": {
                "today_revenue": today_revenue,
                "today_orders_count": today_orders_count,
                "total_revenue": total_revenue,
                "total_orders_count": total_orders_count,
                "total_completed_count": total_completed_count,
                "avg_order_value": avg_order_value
            },
            "orders_by_status": orders_by_status,
            "inventory": {
                "low_stock_items": low_stock_items,
                "out_of_stock_items": out_of_stock_items,
                "total_stock_value": total_stock_value,
                "total_inventory_items": total_inventory_items
            },
            "top_products": top_products,
            "graph_data": graph_data,
            "recent_orders": recent_orders
        }
        
    except Exception as e:
        traceback.print_exc()  # Full stack trace in server logs
        raise HTTPException(status_code=500, detail=f"Dashboard Stats Error: {str(e)}")


# ── Shared helper ─────────────────────────────────────────────────────────────
async def _get_base(current_user: User, db: AsyncSession):
    """Returns (company_id, is_admin, tz_name, today_start_utc, today_end_utc)."""
    company_id = current_user.company_id
    is_admin   = current_user.role in ("admin", "superadmin")
    tz_name_res = await db.execute(select(Company.timezone).where(Company.id == company_id))
    tz_name     = tz_name_res.scalar() or "UTC"
    local_tz    = pytz.timezone(tz_name)
    now_local   = datetime.now(local_tz)
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(pytz.UTC).replace(tzinfo=None)
    today_end   = (now_local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1, microseconds=-1)).astimezone(pytz.UTC).replace(tzinfo=None)
    return company_id, is_admin, tz_name, today_start, today_end


# ── /dashboard/stats/summary ──────────────────────────────────────────────────
@router.get("/stats/summary")
async def get_dashboard_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        company_id, is_admin, _, today_start, today_end = await _get_base(current_user, db)
        uid_filter = [] if is_admin else [Order.waiter_id == current_user.id]

        today_res = await db.execute(
            select(
                func.coalesce(func.sum(Order.final_total), 0).label("revenue"),
                func.coalesce(func.sum(
                    func.case((Order.payment_method == "credit", Order.final_total), else_=0)
                ), 0).label("credit")
            ).where(Order.company_id == company_id, Order.status == "completed",
                    Order.created_at.between(today_start, today_end), *uid_filter)
        )
        today = today_res.mappings().first()

        all_time_res = await db.execute(
            select(
                func.coalesce(func.sum(Order.final_total), 0).label("revenue"),
                func.coalesce(func.count(Order.id), 0).label("count"),
                func.coalesce(func.sum(
                    func.case((Order.payment_method == "credit", Order.final_total), else_=0)
                ), 0).label("credit")
            ).where(Order.company_id == company_id, Order.status == "completed", *uid_filter)
        )
        all_time = all_time_res.mappings().first()

        today_orders_res = await db.execute(
            select(func.count(Order.id)).where(
                Order.company_id == company_id,
                Order.created_at.between(today_start, today_end), *uid_filter
            )
        )
        today_orders_count = today_orders_res.scalar() or 0

        total_orders_res = await db.execute(
            select(func.count(Order.id)).where(Order.company_id == company_id, *uid_filter)
        )
        total_orders_count = total_orders_res.scalar() or 0

        total_completed = int(all_time["count"] or 0)
        total_revenue   = float(all_time["revenue"] or 0)

        return {
            "todayRevenue":        float(today["revenue"] or 0),
            "todayCredit":         float(today["credit"] or 0),
            "todayOrdersCount":    int(today_orders_count),
            "totalRevenue":        total_revenue,
            "totalCredit":         float(all_time["credit"] or 0),
            "totalOrdersCount":    int(total_orders_count),
            "totalCompletedCount": total_completed,
            "avgOrderValue":       total_revenue / total_completed if total_completed > 0 else 0,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ── /dashboard/stats/orders-status ───────────────────────────────────────────
@router.get("/stats/orders-status")
async def get_dashboard_orders_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        company_id, is_admin, _, _, _ = await _get_base(current_user, db)
        uid_filter = [] if is_admin else [Order.waiter_id == current_user.id]

        status_res = await db.execute(
            select(Order.status, func.count(Order.id).label("count"))
            .where(Order.company_id == company_id, *uid_filter)
            .group_by(Order.status)
        )
        groups = status_res.mappings().all()
        orders_by_status = {"new": 0, "preparing": 0, "pending": 0, "completed": 0, "cancelled": 0}
        for g in groups:
            if g["status"] in orders_by_status:
                orders_by_status[g["status"]] = int(g["count"])

        return {"ordersByStatus": orders_by_status}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ── /dashboard/stats/inventory ────────────────────────────────────────────────
@router.get("/stats/inventory")
async def get_dashboard_inventory(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        company_id = current_user.company_id

        low_res = await db.execute(
            select(InventoryItem).where(
                InventoryItem.company_id == company_id,
                InventoryItem.current_stock > 0,
                InventoryItem.current_stock <= InventoryItem.min_stock
            ).options(selectinload(InventoryItem.products))
        )
        low_stock_items = low_res.scalars().all()

        out_res = await db.execute(
            select(InventoryItem).where(
                InventoryItem.company_id == company_id,
                InventoryItem.current_stock <= 0
            ).options(selectinload(InventoryItem.products))
        )
        out_of_stock_items = out_res.scalars().all()

        summary_res = await db.execute(
            select(
                func.coalesce(func.sum(InventoryItem.current_stock * InventoryItem.cost_price), 0).label("totalValue"),
                func.count(InventoryItem.id).label("count")
            ).where(InventoryItem.company_id == company_id)
        )
        summary = summary_res.mappings().first()

        return {
            "lowStockItems":       [i.__dict__ for i in low_stock_items],
            "outOfStockItems":     [i.__dict__ for i in out_of_stock_items],
            "totalStockValue":     float(summary["totalValue"] or 0),
            "totalInventoryItems": int(summary["count"] or 0),
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ── /dashboard/stats/top-products ─────────────────────────────────────────────
@router.get("/stats/top-products")
async def get_dashboard_top_products(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        company_id, is_admin, _, _, _ = await _get_base(current_user, db)
        uid_filter = [] if is_admin else [Order.waiter_id == current_user.id]

        res = await db.execute(
            select(
                Product.name,
                func.sum(OrderItem.quantity).label("qty"),
                func.sum(OrderItem.total).label("revenue")
            )
            .join(OrderItem.product)
            .join(OrderItem.order)
            .where(Order.company_id == company_id, Order.status == "completed", *uid_filter)
            .group_by(Product.id, Product.name)
            .order_by(text("revenue DESC"))
            .limit(5)
        )
        rows = res.mappings().all()
        top_products = [{"name": r["name"], "qty": float(r["qty"] or 0), "revenue": float(r["revenue"] or 0)} for r in rows]
        return {"topProducts": top_products}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ── /dashboard/stats/graph ────────────────────────────────────────────────────
@router.get("/stats/graph")
async def get_dashboard_graph(
    timeframe: str = Query("daily"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        company_id, is_admin, tz_name, _, _ = await _get_base(current_user, db)
        uid_filter = [] if is_admin else [Order.waiter_id == current_user.id]

        if timeframe == "daily":
            since = datetime.utcnow() - timedelta(hours=24)
            trunc = "hour"
        elif timeframe == "weekly":
            since = datetime.utcnow() - timedelta(days=7)
            trunc = "day"
        else:
            since = datetime.utcnow() - timedelta(days=30)
            trunc = "day"

        graph_res = await db.execute(
            select(
                func.date_trunc(trunc, Order.created_at.op("AT TIME ZONE")("UTC").op("AT TIME ZONE")(tz_name)).label("time"),
                func.coalesce(func.sum(Order.final_total), 0).label("revenue"),
                func.coalesce(func.sum(
                    func.case((Order.payment_method == "credit", Order.final_total), else_=0)
                ), 0).label("credit")
            )
            .where(Order.company_id == company_id, Order.status == "completed",
                   Order.created_at >= since, *uid_filter)
            .group_by(text("1"))
            .order_by(text("time ASC"))
        )
        raw_graph = graph_res.mappings().all()

        graph_data = []
        data_map: Dict[str, Any] = {}
        for g in raw_graph:
            t = g["time"]
            if timeframe == "daily":
                label = t.strftime("%-I %p") if hasattr(t, "strftime") else str(t)
            elif timeframe == "weekly":
                label = t.strftime("%a") if hasattr(t, "strftime") else str(t)
            else:
                label = t.strftime("%b %d") if hasattr(t, "strftime") else str(t)
            data_map[label] = {"day": label, "revenue": float(g["revenue"] or 0), "credit": float(g["credit"] or 0)}

        # Fill missing slots
        local_tz = pytz.timezone(tz_name)
        if timeframe == "daily":
            now_utc = datetime.utcnow()
            for i in range(23, -1, -1):
                d     = now_utc - timedelta(hours=i)
                label = d.astimezone(local_tz).strftime("%-I %p") if hasattr(d, "astimezone") else d.strftime("%-I %p")
                if label not in [x["day"] for x in graph_data]:
                    graph_data.append(data_map.get(label, {"day": label, "revenue": 0, "credit": 0}))
        elif timeframe == "weekly":
            for i in range(6, -1, -1):
                from datetime import date
                d     = date.today() - timedelta(days=i)
                label = d.strftime("%a")
                graph_data.append(data_map.get(label, {"day": label, "revenue": 0, "credit": 0}))
        else:
            for i in range(29, -1, -1):
                from datetime import date
                d     = date.today() - timedelta(days=i)
                label = d.strftime("%b %-d")
                graph_data.append(data_map.get(label, {"day": label, "revenue": 0, "credit": 0}))

        return {"graphData": graph_data}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ── /dashboard/stats/recent-orders ────────────────────────────────────────────
@router.get("/stats/recent-orders")
async def get_dashboard_recent_orders(
    limit: int = Query(8, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        company_id, is_admin, _, _, _ = await _get_base(current_user, db)
        uid_filter = [] if is_admin else [Order.waiter_id == current_user.id]

        res = await db.execute(
            select(Order)
            .where(Order.company_id == company_id, *uid_filter)
            .options(
                selectinload(Order.customer),
                selectinload(Order.items).selectinload(OrderItem.product),
                selectinload(Order.table),
                selectinload(Order.waiter)
            )
            .order_by(Order.created_at.desc())
            .limit(limit)
        )
        recent_orders = res.scalars().all()
        return {"recentOrders": recent_orders}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

