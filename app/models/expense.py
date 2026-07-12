from sqlalchemy import Integer, String, ForeignKey, DateTime, DECIMAL, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional
from datetime import datetime
from .base import Base, TimestampMixin

class Expense(Base, TimestampMixin):
    __tablename__ = "Expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sessionId: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("RegisterSessions.id"), nullable=True)
    companyId: Mapped[int] = mapped_column(Integer, ForeignKey("Companies.id"), nullable=False)
    userId: Mapped[int] = mapped_column(Integer, ForeignKey("Users.id"), nullable=False)
    
    category: Mapped[str] = mapped_column(String, default="Other")
    amount: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expenseDate: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    session = relationship("RegisterSession", back_populates="expenses")
    user = relationship("User")
