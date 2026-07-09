from sqlalchemy import String, Integer, ForeignKey, DECIMAL, Text, DateTime, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, List
from datetime import datetime
from .base import Base, TimestampMixin

class RegisterSession(Base, TimestampMixin):
    __tablename__ = "RegisterSessions"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    companyId: Mapped[int] = mapped_column(Integer, ForeignKey("Companies.id"))
    openedByUserId: Mapped[int] = mapped_column(Integer, ForeignKey("Users.id"))
    closedByUserId: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("Users.id"))
    openingBalance: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    closingBalance: Mapped[Optional[float]] = mapped_column(DECIMAL(10, 2))
    expectedBalance: Mapped[Optional[float]] = mapped_column(DECIMAL(10, 2))
    difference: Mapped[Optional[float]] = mapped_column(DECIMAL(10, 2))
    totalCashSales: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    totalCardSales: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    totalExpenses: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="open")
    openedAt: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closedAt: Mapped[Optional[datetime]] = mapped_column(DateTime)

    # Relationships
    openedBy = relationship("User", foreign_keys=[openedByUserId])
    closedBy = relationship("User", foreign_keys=[closedByUserId])
    expenses = relationship("Expense", back_populates="session", cascade="all, delete-orphan")

class Expense(Base, TimestampMixin):
    __tablename__ = "Expenses"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sessionId: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("RegisterSessions.id"))
    companyId: Mapped[int] = mapped_column(Integer, ForeignKey("Companies.id"))
    userId: Mapped[int] = mapped_column(Integer, ForeignKey("Users.id"))
    category: Mapped[str] = mapped_column(String, default="Other")
    amount: Mapped[float] = mapped_column(DECIMAL(10, 2), default=0.00)
    description: Mapped[Optional[str]] = mapped_column(Text)
    expenseDate: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    session = relationship("RegisterSession", back_populates="expenses")
    user = relationship("User")
