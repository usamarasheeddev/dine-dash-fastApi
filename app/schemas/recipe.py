from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from typing import Optional, List
from datetime import datetime
from decimal import Decimal

class RecipeItemBase(BaseModel):
    product_id: Optional[int] = Field(None, alias="productId")
    inventory_item_id: Optional[int] = Field(None, alias="inventoryItemId")
    ingredient_id: Optional[int] = Field(None, alias="ingredientId")
    quantity: float
    variation_name: Optional[str] = Field(None, alias="variationName")
    addon_name: Optional[str] = Field(None, alias="addonName")
    company_id: Optional[int] = Field(None, alias="companyId")

    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=to_camel
    )

class RecipeItemCreate(RecipeItemBase):
    pass

class RecipeUpsertRequest(BaseModel):
    items: List[RecipeItemCreate]

class RecipeItemOut(BaseModel):
    id: int
    product_id: int = Field(..., alias="productId")
    inventory_item_id: int = Field(..., alias="inventoryItemId")
    quantity: float
    variation_name: Optional[str] = Field(None, alias="variationName")
    addon_name: Optional[str] = Field(None, alias="addonName")
    company_id: int = Field(..., alias="companyId")
    created_at: datetime
    updated_at: datetime

    class InventoryItemOut(BaseModel):
        id: int
        name: str
        unit: str
        cost_per_unit: Decimal = Field(Decimal("0.00"), validation_alias="cost_price", alias="costPerUnit")
        
        model_config = ConfigDict(
            from_attributes=True,
            populate_by_name=True,
            alias_generator=to_camel
        )

    inventory_item: Optional[InventoryItemOut] = Field(None, validation_alias="inventoryItem", alias="inventoryItem")

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        alias_generator=to_camel
    )

class RecipeUpsertResponse(BaseModel):
    message: str
    items: List[RecipeItemOut]
