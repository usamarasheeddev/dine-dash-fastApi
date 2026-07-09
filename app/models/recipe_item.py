from sqlalchemy import String, Integer, ForeignKey, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional
from .base import Base, TimestampMixin

class RecipeItem(Base, TimestampMixin):
    __tablename__ = "RecipeItems"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    companyId: Mapped[int] = mapped_column(Integer, ForeignKey("Companies.id"))
    productId: Mapped[int] = mapped_column(Integer, ForeignKey("Products.id"))
    inventoryItemId: Mapped[int] = mapped_column(Integer, ForeignKey("InventoryItems.id"))
    quantity: Mapped[float] = mapped_column(DECIMAL(12, 4))
    variationName: Mapped[Optional[str]] = mapped_column(String)
    addonName: Mapped[Optional[str]] = mapped_column(String)

    # Relationships
    product = relationship("Product", back_populates="recipe_items")
    inventoryItem = relationship("InventoryItem")
