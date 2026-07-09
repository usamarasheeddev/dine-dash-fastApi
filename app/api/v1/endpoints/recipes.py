from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.orm import joinedload

from app.api import deps
from app.models import Product, RecipeItem, InventoryItem
from app.models.core import User
from app.schemas.recipe import RecipeItemOut, RecipeItemCreate, RecipeUpsertRequest, RecipeUpsertResponse

router = APIRouter()

@router.get("/", response_model=List[dict])
async def get_recipes(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    # Find all products and their linked recipe items with ingredients
    query = (
        select(Product)
        .where(Product.companyId == current_user.companyId)
        .options(
            joinedload(Product.recipe_items).joinedload(RecipeItem.inventoryItem)
        )
    )
    result = await db.execute(query)
    products = result.scalars().unique().all()
    
    recipes = []
    for product in products:
        base_cost = 0.0
        variation_costs = {}  # variationName -> cost sum
        option_labels = []

        if product.variations and isinstance(product.variations, list):
            for v in product.variations:
                if v.get("options") and isinstance(v.get("options"), list):
                    for opt in v.get("options"):
                        if opt.get("label"):
                            option_labels.append(opt.get("label"))
                            
        unique_variation_names = set(option_labels)
        
        items = []
        for item in product.recipe_items:
            purchase_price = float(item.inventoryItem.costPerUnit) if (item.inventoryItem and item.inventoryItem.costPerUnit) else 0.0
            qty = float(item.quantity or 0.0)
            cost = purchase_price * qty
            
            if item.variationName:
                unique_variation_names.add(item.variationName)
                
            items.append({
                "id": item.id,
                "productId": item.productId,
                "inventoryItemId": item.inventoryItemId,
                "ingredientId": item.inventoryItemId,
                "name": item.inventoryItem.name if item.inventoryItem else "Unknown Ingredient",
                "quantity": qty,
                "unit": item.inventoryItem.unit if item.inventoryItem else "",
                "purchasePrice": purchase_price,
                "cost": cost,
                "variationName": item.variationName,
                "addonName": item.addonName
            })
            
        # Group costs
        for item in items:
            if not item["variationName"] and not item["addonName"]:
                base_cost += item["cost"]
            elif item["variationName"] and not item["addonName"]:
                variation_costs[item["variationName"]] = variation_costs.get(item["variationName"], 0.0) + item["cost"]
                
        cost_price = 0.0
        if unique_variation_names:
            total_variations_cost = 0.0
            for v_name in unique_variation_names:
                has_var_items = any(
                    x["variationName"] and x["variationName"].strip().lower() == v_name.strip().lower() and not x["addonName"]
                    for x in items
                )
                if has_var_items:
                    total_variations_cost += variation_costs.get(v_name, 0.0)
                else:
                    total_variations_cost += base_cost
            cost_price = total_variations_cost / len(unique_variation_names)
        else:
            cost_price = base_cost
            
        selling_price = float(product.price or 0.0)
        total_selling_price = 0.0
        variations_count = 0
        if product.variations and isinstance(product.variations, list):
            for v in product.variations:
                if v.get("options") and isinstance(v.get("options"), list):
                    for opt in v.get("options"):
                        if opt.get("label"):
                            # priceAdjustment could be absolute or relative, match node pricing logic
                            total_selling_price += float(opt.get("priceAdjustment") or 0.0)
                            variations_count += 1
        if variations_count > 0:
            selling_price = total_selling_price / variations_count
            
        profit = selling_price - cost_price
        margin = (profit / selling_price) * 100 if selling_price > 0 else 0.0
        
        recipes.append({
            "productId": product.id,
            "productName": product.name,
            "variations": product.variations or [],
            "addons": product.addons or [],
            "sellingPrice": selling_price,
            "costPrice": cost_price,
            "theoreticalProfit": profit,
            "theoreticalMargin": margin,
            "items": items
        })
        
    return recipes

@router.get("/{productId}", response_model=List[RecipeItemOut])
async def get_recipe(
    productId: int,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    query = (
        select(RecipeItem)
        .where(
            RecipeItem.productId == productId,
            RecipeItem.companyId == current_user.companyId
        )
        .options(joinedload(RecipeItem.inventoryItem))
    )
    result = await db.execute(query)
    return result.scalars().all()

@router.put("/{productId}", response_model=RecipeUpsertResponse)
async def upsert_recipe(
    productId: int,
    payload: RecipeUpsertRequest,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    # Verify product access
    prod_check = await db.scalar(
        select(Product).where(Product.id == productId, Product.companyId == current_user.companyId)
    )
    if not prod_check:
        raise HTTPException(status_code=404, detail="Product not found")

    # Delete existing recipe items
    await db.execute(
        delete(RecipeItem).where(
            RecipeItem.productId == productId,
            RecipeItem.companyId == current_user.companyId
        )
    )
    
    # Create new recipe items
    for item in payload.items:
        item_id = item.inventory_item_id or item.ingredient_id
        if not item_id:
            raise HTTPException(status_code=400, detail="Either inventoryItemId or ingredientId is required")
            
        new_item = RecipeItem(
            productId=productId,
            inventoryItemId=item_id,
            quantity=item.quantity,
            variationName=item.variation_name,
            addonName=item.addon_name,
            companyId=current_user.companyId
        )
        db.add(new_item)
        
    await db.commit()
    
    # Fetch updated items
    query = (
        select(RecipeItem)
        .where(
            RecipeItem.productId == productId,
            RecipeItem.companyId == current_user.companyId
        )
        .options(joinedload(RecipeItem.inventoryItem))
    )
    res = await db.execute(query)
    updated_items = res.scalars().all()
    
    return {"message": "Recipe updated successfully", "items": updated_items}
