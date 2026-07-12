from sqlalchemy import Integer, String, ForeignKey, DateTime, DECIMAL, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, List
from datetime import datetime
from .base import Base, TimestampMixin

class RegisterSession(Base, TimestampMixin):
    __tablename__ = "RegisterSessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    companyId: Mapped[int] = mapped_column(Integer, ForeignKey("Companies.id"), nullable=False)
    openedByUserId: Mapped[int] = mapped_column(Integer, ForeignKey("Users.id"), nullable=False)
    closedByUserId: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("Users.id"), nullable=True)
    
    openingBalance: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    closingBalance: Mapped[Optional[float]] = mapped_column(DECIMAL(10, 2), nullable=True)
    expectedBalance: Mapped[Optional[float]] = mapped_column(DECIMAL(10, 2), nullable=True)
    difference: Mapped[Optional[float]] = mapped_column(DECIMAL(10, 2), nullable=True)
    
    totalCashSales: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    totalCardSales: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    totalExpenses: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String, default="open")
    
    openedAt: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closedAt: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Relationships
    openedBy = relationship("User", foreign_keys=[openedByUserId])
    closedBy = relationship("User", foreign_keys=[closedByUserId])
    expenses = relationship("Expense", back_populates="session", cascade="all, delete-orphan")
