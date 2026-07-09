from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, or_
from sqlalchemy.orm import joinedload
from datetime import datetime, timedelta
import json

from app.api import deps
from app.models.orders import Order, OrderItem
from app.models.products import Product
from app.models.customers import Customer, CustomerLedger
from app.models.inventory import InventoryItem, InventoryLedger
from app.models.core import Table, User, Company
from app.models.recipe_item import RecipeItem
from app.schemas.business import Order as OrderSchema, OrderCreate, OrderUpdate
from app.schemas.order import OrdersResponse, OrderPay

router = APIRouter()

@router.get("/", response_model=OrdersResponse)
async def get_orders(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    search: Optional[str] = None,
    status: Optional[str] = None,
    orderType: Optional[str] = Query(None, alias="orderType"),
    startDate: Optional[str] = Query(None, alias="startDate"),
    endDate: Optional[str] = Query(None, alias="endDate")
) -> Any:
    offset = (page - 1) * limit
    
    query = select(Order).where(Order.companyId == current_user.companyId)
    
    if status and status != "all":
        query = query.where(Order.status == status)
        
    if orderType and orderType != "all":
        query = query.where(Order.orderType == orderType)
        
    if startDate and endDate:
        try:
            start_dt = datetime.fromisoformat(startDate.replace('Z', '+00:00')).replace(tzinfo=None)
            end_dt = datetime.fromisoformat(endDate.replace('Z', '+00:00')).replace(tzinfo=None)
            query = query.where(and_(Order.createdAt >= start_dt, Order.createdAt <= end_dt))
        except Exception as e:
            print(f"Error parsing date filter: {e}")
            
    if search:
        # Complex search matching Node Controller logic
        # join with customer to search by name
        query = query.outerjoin(Customer).where(
            or_(
                Order.id.cast(str).like(f"%{search}%"),
                Customer.name.like(f"%{search}%")
            )
        )
        
    # include associations
    query = query.options(
        joinedload(Order.items).joinedload(OrderItem.product),
        joinedload(Order.customer),
        joinedload(Order.waiter),
        joinedload(Order.table)
    ).order_by(Order.createdAt.desc())
    
    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total_count = await db.scalar(count_query)
    
    # Get rows
    result = await db.execute(query.offset(offset).limit(limit))
    orders = result.unique().scalars().all()
    
    return {
        "orders": orders,
        "totalCount": total_count,
        "totalPages": (total_count + limit - 1) // limit,
        "currentPage": page
    }

async def deduct_recipe_ingredients(db: AsyncSession, product, item, company_id: int, user_id: int, order_id: int, is_edit=False):
    recipe_items_res = await db.execute(select(RecipeItem).where(
        RecipeItem.productId == product.id,
        RecipeItem.companyId == company_id
    ))
    recipe_items = recipe_items_res.scalars().all()
    
    if recipe_items:
        for recipe_item in recipe_items:
            # Check variation matching
            if recipe_item.variationName:
                variations = item.variations or []
                has_variation = False
                recipe_var = recipe_item.variationName.strip().lower()
                for v in variations:
                    if isinstance(v, dict):
                        v_name = v.get("variationName", "").strip().lower()
                        o_label = v.get("optionLabel", "").strip().lower()
                        if ":" in recipe_var:
                            parts = recipe_var.split(":")
                            p0 = parts[0].strip().lower()
                            p1 = parts[1].strip().lower()
                            if v_name == p0 and o_label == p1:
                                has_variation = True
                                break
                        else:
                            if o_label == recipe_var or v_name == recipe_var:
                                has_variation = True
                                break
                    elif isinstance(v, str):
                        if v.strip().lower() == recipe_var:
                            has_variation = True
                            break
                if not has_variation:
                    continue
                    
            # Check addon matching
            if recipe_item.addonName:
                addons = item.addons or []
                has_addon = False
                recipe_addon = recipe_item.addonName.strip().lower()
                for a in addons:
                    if isinstance(a, dict):
                        a_name = a.get("name", "").strip().lower()
                        if a_name == recipe_addon:
                            has_addon = True
                            break
                    elif isinstance(a, str):
                        if a.strip().lower() == recipe_addon:
                            has_addon = True
                            break
                if not has_addon:
                    continue
            
            deduct_amount = float(recipe_item.quantity) * float(item.quantity)
            
            ing_res = await db.execute(select(InventoryItem).where(
                InventoryItem.id == recipe_item.inventoryItemId,
                InventoryItem.companyId == company_id
            ))
            ingredient = ing_res.scalar_one_or_none()
            if ingredient:
                prev_stock = float(ingredient.quantity or 0)
                new_stock = max(0.0, prev_stock - deduct_amount)
                ingredient.quantity = new_stock
                db.add(ingredient)
                
                note = f"Auto-deducted for POS Order #{order_id} (Product: {product.name})"
                if is_edit:
                    note = f"Deducted for Order Edit (Order #{order_id})"
                    
                ledger = InventoryLedger(
                    inventoryItemId=ingredient.id,
                    companyId=company_id,
                    userId=user_id,
                    type='sale' if not is_edit else 'deduction',
                    quantityChange=-deduct_amount,
                    previousStock=prev_stock,
                    newStock=new_stock,
                    note=note,
                    date=datetime.utcnow()
                )
                db.add(ledger)
    else:
        # Fallback to direct product inventory item deduction
        inv_res = await db.execute(select(InventoryItem).where(
            InventoryItem.productId == product.id, 
            InventoryItem.companyId == company_id
        ))
        inv_item = inv_res.scalar_one_or_none()
        if inv_item:
            prev_stock = float(inv_item.quantity or 0)
            new_stock = prev_stock - float(item.quantity)
            inv_item.quantity = new_stock
            db.add(inv_item)
            
            note = f"Auto-deducted for POS Order (Product: {product.name})"
            if is_edit:
                note = f"Deducted for Order Edit (Order #{order_id})"
                
            ledger = InventoryLedger(
                inventoryItemId=inv_item.id,
                companyId=company_id,
                userId=user_id,
                type='deduction',
                quantityChange=-float(item.quantity),
                previousStock=prev_stock,
                newStock=new_stock,
                note=note,
                date=datetime.utcnow()
            )
            db.add(ledger)

async def revert_recipe_ingredients(db: AsyncSession, product, old_item, company_id: int, user_id: int, order_id: int):
    recipe_items_res = await db.execute(select(RecipeItem).where(
        RecipeItem.productId == product.id,
        RecipeItem.companyId == company_id
    ))
    recipe_items = recipe_items_res.scalars().all()
    
    if recipe_items:
        for recipe_item in recipe_items:
            # Check variation matching
            if recipe_item.variationName:
                variations = old_item.variations or []
                has_variation = False
                recipe_var = recipe_item.variationName.strip().lower()
                for v in variations:
                    if isinstance(v, dict):
                        v_name = v.get("variationName", "").strip().lower()
                        o_label = v.get("optionLabel", "").strip().lower()
                        if ":" in recipe_var:
                            parts = recipe_var.split(":")
                            p0 = parts[0].strip().lower()
                            p1 = parts[1].strip().lower()
                            if v_name == p0 and o_label == p1:
                                has_variation = True
                                break
                        else:
                            if o_label == recipe_var or v_name == recipe_var:
                                has_variation = True
                                break
                    elif isinstance(v, str):
                        if v.strip().lower() == recipe_var:
                            has_variation = True
                            break
                if not has_variation:
                    continue
                    
            # Check addon matching
            if recipe_item.addonName:
                addons = old_item.addons or []
                has_addon = False
                recipe_addon = recipe_item.addonName.strip().lower()
                for a in addons:
                    if isinstance(a, dict):
                        a_name = a.get("name", "").strip().lower()
                        if a_name == recipe_addon:
                            has_addon = True
                            break
                    elif isinstance(a, str):
                        if a.strip().lower() == recipe_addon:
                            has_addon = True
                            break
                if not has_addon:
                    continue
            
            revert_amount = float(recipe_item.quantity) * float(old_item.quantity)
            
            ing_res = await db.execute(select(InventoryItem).where(
                InventoryItem.id == recipe_item.inventoryItemId,
                InventoryItem.companyId == company_id
            ))
            ingredient = ing_res.scalar_one_or_none()
            if ingredient:
                prev_stock = float(ingredient.quantity or 0)
                new_stock = prev_stock + revert_amount
                ingredient.quantity = new_stock
                db.add(ingredient)
                
                ledger = InventoryLedger(
                    inventoryItemId=ingredient.id,
                    companyId=company_id,
                    userId=user_id,
                    type='adjustment',
                    quantityChange=revert_amount,
                    previousStock=prev_stock,
                    newStock=new_stock,
                    note=f"Reverted for Order Edit (Order #{order_id})",
                    date=datetime.utcnow()
                )
                db.add(ledger)
    else:
        # Fallback to direct product inventory item revert
        inv_res = await db.execute(select(InventoryItem).where(
            InventoryItem.productId == product.id, 
            InventoryItem.companyId == company_id
        ))
        inv_item = inv_res.scalar_one_or_none()
        if inv_item:
            prev_stock = float(inv_item.quantity or 0)
            new_stock = prev_stock + float(old_item.quantity)
            inv_item.quantity = new_stock
            db.add(inv_item)
            
            ledger = InventoryLedger(
                inventoryItemId=inv_item.id,
                companyId=company_id,
                userId=user_id,
                type='adjustment',
                quantityChange=float(old_item.quantity),
                previousStock=prev_stock,
                newStock=new_stock,
                note=f"Reverted for Order Edit (Order #{order_id})",
                date=datetime.utcnow()
            )
            db.add(ledger)

@router.post("/", response_model=OrderSchema)
async def create_order(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    order_in: OrderCreate
) -> Any:
    try:
        new_order = Order(
            orderType=order_in.orderType,
            subTotal=order_in.subTotal,
            discount=order_in.discount,
            tax=order_in.tax,
            finalTotal=order_in.finalTotal,
            status=order_in.status or "pending",
            paymentMethod=order_in.paymentMethod,
            waiterId=order_in.waiterId,
            tableId=order_in.tableId,
            customerId=order_in.customerId,
            branchId=order_in.branchId,
            companyId=current_user.companyId,
            isUploaded=True
        )
        db.add(new_order)
        await db.flush() # Get order ID
        
        for item in order_in.items:
            order_item = OrderItem(
                orderId=new_order.id,
                productId=item.productId,
                quantity=item.quantity,
                price=item.price,
                total=item.total,
                variations=item.variations,
                addons=item.addons
            )
            db.add(order_item)
            
            # Stock & Inventory management
            product_res = await db.execute(select(Product).where(Product.id == item.productId))
            product = product_res.scalar_one_or_none()
            if product:
                product.stock_quantity -= item.quantity
                db.add(product)
                
                # Recipe-based or legacy ingredient deduction
                await deduct_recipe_ingredients(
                    db=db,
                    product=product,
                    item=item,
                    company_id=current_user.companyId,
                    user_id=current_user.id,
                    order_id=new_order.id
                )
                    
        # Dine-in table status
        if order_in.orderType == 'dine-in' and order_in.tableId:
            table_res = await db.execute(select(Table).where(
                Table.id == order_in.tableId, 
                Table.companyId == current_user.companyId
            ))
            table = table_res.scalar_one_or_none()
            if table:
                table.status = 'reserved'
                db.add(table)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
        
    # Fetch complete order with items
    res = await db.execute(select(Order).where(Order.id == new_order.id).options(joinedload(Order.items)))
    return res.unique().scalar_one()

@router.put("/{id}/edit", response_model=OrderSchema)
async def edit_order(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    order_update: OrderUpdate
) -> Any:
    try:
        res = await db.execute(select(Order).where(
            Order.id == id, Order.companyId == current_user.companyId
        ).options(joinedload(Order.items)))
        order = res.unique().scalar_one_or_none()
        
        if not order:
             raise HTTPException(status_code=404, detail="Order not found")
        
        if order.status in ["completed", "cancelled"]:
            raise HTTPException(status_code=400, detail="Completed or cancelled orders cannot be edited.")
            
        # 1. Revert stock for old items
        for old_item in order.items:
            product_res = await db.execute(select(Product).where(Product.id == old_item.productId))
            product = product_res.scalar_one_or_none()
            if product:
                product.stock_quantity += float(old_item.quantity)
                db.add(product)
                
                # Revert recipe items or legacy inventory items
                await revert_recipe_ingredients(
                    db=db,
                    product=product,
                    old_item=old_item,
                    company_id=current_user.companyId,
                    user_id=current_user.id,
                    order_id=order.id
                )
                    
        # 2. Delete old items
        # Node handles this by Cascade or explicit delete. 
        # I'll explicit delete.
        for old_item in order.items:
            await db.delete(old_item)
            
        # 3. Create new items and deduct stock
        for item in order_update.items:
            new_item = OrderItem(
                orderId=order.id,
                productId=item.productId,
                quantity=item.quantity,
                price=item.price,
                total=item.total,
                variations=item.variations,
                addons=item.addons
            )
            db.add(new_item)
            
            product_res = await db.execute(select(Product).where(Product.id == item.productId))
            product = product_res.scalar_one_or_none()
            if product:
                product.stock_quantity -= float(item.quantity)
                db.add(product)
                
                # Deduct recipe items or legacy inventory items
                await deduct_recipe_ingredients(
                    db=db,
                    product=product,
                    item=item,
                    company_id=current_user.companyId,
                    user_id=current_user.id,
                    order_id=order.id,
                    is_edit=True
                )
                   
        # 4. Update order totals and history
        order.subTotal = order_update.subTotal
        order.tax = order_update.tax
        order.finalTotal = order_update.finalTotal
        
        history = list(order.editHistory) if order.editHistory else []
        history.append({
            "timestamp": datetime.utcnow().isoformat(),
            "changes": order_update.changes
        })
        order.editHistory = history
        db.add(order)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    
    # Return fresh state
    res = await db.execute(select(Order).where(Order.id == id).options(joinedload(Order.items)))
    return res.unique().scalar_one()

@router.put("/{id}/status")
async def update_order_status(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    status_in: dict
) -> Any:
    result = await db.execute(select(Order).where(Order.id == id, Order.companyId == current_user.companyId))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
        
    new_status = status_in.get("status")
    order.status = new_status
    
    if (new_status in ["completed", "cancelled"]) and order.tableId:
        table_res = await db.execute(select(Table).where(Table.id == order.tableId, Table.companyId == current_user.companyId))
        table = table_res.scalar_one_or_none()
        if table:
            table.status = 'available'
            db.add(table)
            
    db.add(order)
    await db.commit()
    await db.refresh(order)
    return order

@router.put("/{id}/pay", response_model=OrderSchema)
async def pay_order(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    id: int,
    pay_data: OrderPay
) -> Any:
    result = await db.execute(select(Order).where(Order.id == id, Order.companyId == current_user.companyId))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
        
    order.paymentMethod = pay_data.payment_method
    if pay_data.discount is not None:
        order.discount = pay_data.discount
    if pay_data.final_total is not None:
        order.finalTotal = pay_data.final_total
    order.status = pay_data.status or "completed"
    
    if (order.status in ["completed", "cancelled"]) and order.tableId:
        table_res = await db.execute(select(Table).where(Table.id == order.tableId, Table.companyId == current_user.companyId))
        table = table_res.scalar_one_or_none()
        if table:
            table.status = 'available'
            db.add(table)
            
    db.add(order)
    await db.commit()
    
    # Return fresh state
    res = await db.execute(select(Order).where(Order.id == id).options(
        joinedload(Order.items).joinedload(OrderItem.product),
        joinedload(Order.customer),
        joinedload(Order.waiter),
        joinedload(Order.table)
    ))
    return res.unique().scalar_one()

