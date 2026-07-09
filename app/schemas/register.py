from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from typing import Optional, List
from datetime import datetime
from decimal import Decimal

class RegisterSessionOpen(BaseModel):
    opening_balance: float = Field(0.0, alias="openingBalance")

    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=to_camel
    )

class RegisterSessionClose(BaseModel):
    closing_balance: float = Field(..., alias="closingBalance")
    notes: Optional[str] = None

    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=to_camel
    )

class RegisterSessionOut(BaseModel):
    id: int
    company_id: int = Field(..., alias="companyId")
    opened_by_user_id: int = Field(..., alias="openedByUserId")
    closed_by_user_id: Optional[int] = Field(None, alias="closedByUserId")
    opening_balance: float = Field(..., alias="openingBalance")
    closing_balance: Optional[float] = Field(None, alias="closingBalance")
    expected_balance: Optional[float] = Field(None, alias="expectedBalance")
    difference: Optional[float] = Field(None, alias="difference")
    total_cash_sales: float = Field(0.0, alias="totalCashSales")
    total_card_sales: float = Field(0.0, alias="totalCardSales")
    total_expenses: float = Field(0.0, alias="totalExpenses")
    notes: Optional[str] = None
    status: str
    opened_at: datetime = Field(..., alias="openedAt")
    closed_at: Optional[datetime] = Field(None, alias="closedAt")
    created_at: datetime
    updated_at: datetime

    class UserOut(BaseModel):
        id: int
        username: str
        full_name: Optional[str] = Field(None, validation_alias="username", alias="fullName")
        
        model_config = ConfigDict(
            from_attributes=True,
            populate_by_name=True,
            alias_generator=to_camel
        )

    opened_by: Optional[UserOut] = Field(None, validation_alias="openedBy", alias="openedBy")
    closed_by: Optional[UserOut] = Field(None, validation_alias="closedBy", alias="closedBy")

    # Live stats computed at runtime
    live_cash_sales: Optional[float] = Field(None, alias="liveCashSales")
    live_card_sales: Optional[float] = Field(None, alias="liveCardSales")
    live_expenses: Optional[float] = Field(None, alias="liveExpenses")
    live_expected_balance: Optional[float] = Field(None, alias="liveExpectedBalance")

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        alias_generator=to_camel
    )

class ExpenseCreate(BaseModel):
    category: str = "Other"
    amount: float
    description: Optional[str] = None
    expense_date: datetime = Field(default_factory=datetime.utcnow, alias="expenseDate")

    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=to_camel
    )

class ExpenseOut(BaseModel):
    id: int
    session_id: Optional[int] = Field(None, alias="sessionId")
    company_id: int = Field(..., alias="companyId")
    user_id: int = Field(..., alias="userId")
    category: str
    amount: float
    description: Optional[str] = None
    expense_date: datetime = Field(..., alias="expenseDate")
    created_at: datetime
    updated_at: datetime

    class UserOut(BaseModel):
        id: int
        username: str
        full_name: Optional[str] = Field(None, validation_alias="username", alias="fullName")

        model_config = ConfigDict(
            from_attributes=True,
            populate_by_name=True,
            alias_generator=to_camel
        )
        
    user: Optional[UserOut] = None

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        alias_generator=to_camel
    )
