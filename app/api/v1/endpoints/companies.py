from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.api import deps
from app.models import Company, User, ServiceRequest, Branch, Table, Waiter, ProductCategory, Product
from app.schemas.core import Company as CompanySchema, CompanyCreate
from app.core.security import get_password_hash
from app.core.license import verify_and_parse_license
from datetime import datetime

router = APIRouter()

@router.post("/create", response_model=CompanySchema)
async def create_company(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    company_in: dict # Simplified to handle the mixed payload from Node controller
) -> Any:
    if current_user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Not authorized")
        
    # Replicating companyController.createCompany logic
    # ... logic omitted for brevity in this scratch, but I will implement fully
    pass

@router.get("/all", response_model=List[CompanySchema])
async def get_all_companies(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    if current_user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Not authorized")
    
    result = await db.execute(select(Company).order_by(Company.created_at.desc()))
    return result.scalars().all()

@router.get("/my-settings", response_model=CompanySchema)
async def get_my_settings(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    result = await db.execute(select(Company).where(Company.id == current_user.companyId))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company

@router.put("/my-settings", response_model=CompanySchema)
async def update_my_settings(
    *,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    company_in: dict
) -> Any:
    # Allow cashier as well since it's the default role for testing (matches Node controller line 171)
    if current_user.role not in ["admin", "superadmin", "cashier"]:
        raise HTTPException(status_code=403, detail="Not authorized to update company settings")
        
    result = await db.execute(select(Company).where(Company.id == current_user.companyId))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    
    allowed_fields = [
        'name', 'address', 'phone', 'phone2',
        'currency', 'timezone', 'taxRate',
        'receiptHeader', 'receiptFooter',
        'orderTypes', 'kitchenEnabled',
        'silentPrintingEnabled', 'selectedPrinter'
    ]
    
    for field in allowed_fields:
        if field in company_in:
            setattr(company, field, company_in[field])
            
    db.add(company)
    await db.commit()
    await db.refresh(company)
    return company

@router.get("/stats")
async def get_dashboard_stats(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    if current_user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Not authorized")
        
    # Replicating stats logic
    total_companies = await db.scalar(select(func.count(Company.id)))
    active_companies = await db.scalar(select(func.count(Company.id)).where(Company.status == 'active'))
    disabled_companies = await db.scalar(select(func.count(Company.id)).where(Company.status == 'disabled'))
    total_revenue = await db.scalar(select(func.sum(Company.subscriptionPrice))) or 0
    total_users = await db.scalar(select(func.count(User.id)).where(User.role != 'superadmin'))
    pending_requests = await db.scalar(select(func.count(ServiceRequest.id)).where(ServiceRequest.status == 'pending'))
    
    return {
        "totalCompanies": total_companies,
        "activeCompanies": active_companies,
        "disabledCompanies": disabled_companies,
        "totalRevenue": float(total_revenue),
        "totalUsers": total_users,
        "pendingRequests": pending_requests,
        "expiringSoon": 0
    }

@router.post("/activate-license", response_model=dict)
async def activate_license(
    payload_data: dict,
    db: AsyncSession = Depends(deps.get_db)
):
    license_key = payload_data.get("license_key")
    if not license_key:
        raise HTTPException(status_code=400, detail="License key is required")
        
    parsed = verify_and_parse_license(license_key)
    if not parsed:
        raise HTTPException(status_code=400, detail="Invalid or expired license key")
        
    company_id = parsed.get("company_id")
    result = await db.execute(select(Company).where(Company.id == company_id))
    company = result.scalars().first()
    
    expiry_date = datetime.fromisoformat(parsed.get("expiry_date"))
    
    if not company:
        # Create company
        company = Company(
            id=company_id,
            name=parsed.get("company_name"),
            email=parsed.get("company_email"),
            status="active",
            subscriptionPlan=parsed.get("subscription_plan", "basic"),
            subscriptionPrice=parsed.get("subscription_price", 0.0),
            expiryDate=expiry_date,
            mode=parsed.get("mode", "hybrid")
        )
        db.add(company)
        await db.flush()
        
        # Seed default product categories
        for name in ["Desi Food", "Fast Food", "Drinks"]:
            db.add(ProductCategory(name=name, companyId=company.id))
    else:
        # Update existing
        company.subscriptionPlan = parsed.get("subscription_plan", "basic")
        company.subscriptionPrice = parsed.get("subscription_price", 0.0)
        company.expiryDate = expiry_date
        company.status = "active"
        company.mode = parsed.get("mode", "hybrid")
        
    # Check/Create admin user
    admin_email = parsed.get("admin_email")
    if admin_email:
        user_result = await db.execute(select(User).where(User.email == admin_email))
        admin_user = user_result.scalars().first()
        if not admin_user:
            admin_user = User(
                username=parsed.get("admin_username", "admin"),
                email=admin_email,
                password=parsed.get("admin_password_hash"), # Save direct pre-hashed password
                role="admin",
                companyId=company.id
            )
            db.add(admin_user)
            
    # Sync complete company master data payload
    company_data = payload_data.get("company_data") or {}

    # 1. Sync Branches
    branches_data = company_data.get("branches") or []
    for b in branches_data:
        b_id = b.get("id")
        existing_branch = await db.scalar(select(Branch).where(Branch.id == b_id))
        if not existing_branch:
            db.add(Branch(
                id=b_id,
                name=b.get("name"),
                address=b.get("address"),
                phone=b.get("phone"),
                companyId=company_id
            ))
        else:
            existing_branch.name = b.get("name")
            existing_branch.address = b.get("address")
            existing_branch.phone = b.get("phone")

    # 2. Sync Waiters
    waiters_data = company_data.get("waiters") or []
    for w in waiters_data:
        w_id = w.get("id")
        existing_waiter = await db.scalar(select(Waiter).where(Waiter.id == w_id))
        if not existing_waiter:
            db.add(Waiter(
                id=w_id,
                name=w.get("name"),
                phone=w.get("phone"),
                email=w.get("email"),
                companyId=company_id,
                branchId=w.get("branchId")
            ))
        else:
            existing_waiter.name = w.get("name")
            existing_waiter.phone = w.get("phone")
            existing_waiter.email = w.get("email")
            existing_waiter.branchId = w.get("branchId")

    # 3. Sync Tables
    tables_data = company_data.get("tables") or []
    for t in tables_data:
        t_id = t.get("id")
        existing_table = await db.scalar(select(Table).where(Table.id == t_id))
        if not existing_table:
            db.add(Table(
                id=t_id,
                tableNo=t.get("tableNo"),
                capacity=t.get("capacity"),
                status=t.get("status", "available"),
                companyId=company_id
            ))
        else:
            existing_table.tableNo = t.get("tableNo")
            existing_table.capacity = t.get("capacity")
            existing_table.status = t.get("status", "available")

    # 4. Sync Product Categories
    categories_data = company_data.get("productCategories") or []
    for c in categories_data:
        c_id = c.get("id")
        existing_cat = await db.scalar(select(ProductCategory).where(ProductCategory.id == c_id))
        if not existing_cat:
            db.add(ProductCategory(
                id=c_id,
                name=c.get("name"),
                companyId=company_id
            ))
        else:
            existing_cat.name = c.get("name")

    # 5. Sync Products
    products_data = company_data.get("products") or []
    for p in products_data:
        p_id = p.get("id")
        existing_prod = await db.scalar(select(Product).where(Product.id == p_id))
        
        # Parse JSON fields if they are serialized
        variations = p.get("variations")
        if isinstance(variations, str):
            import json
            try:
                variations = json.loads(variations)
            except Exception:
                variations = []
        addons = p.get("addons")
        if isinstance(addons, str):
            import json
            try:
                addons = json.loads(addons)
            except Exception:
                addons = []

        if not existing_prod:
            db.add(Product(
                id=p_id,
                name=p.get("name"),
                price=float(p.get("price") or 0.0),
                cost=float(p.get("cost") or 0.0),
                stock_quantity=float(p.get("stock_quantity") or 0.0),
                categoryId=p.get("categoryId"),
                image=p.get("image"),
                isFavourite=p.get("isFavourite", False),
                companyId=company_id,
                variations=variations,
                addons=addons,
                active=p.get("active", True)
            ))
        else:
            existing_prod.name = p.get("name")
            existing_prod.price = float(p.get("price") or 0.0)
            existing_prod.cost = float(p.get("cost") or 0.0)
            existing_prod.stock_quantity = float(p.get("stock_quantity") or 0.0)
            existing_prod.categoryId = p.get("categoryId")
            existing_prod.image = p.get("image")
            existing_prod.isFavourite = p.get("isFavourite", False)
            existing_prod.variations = variations
            existing_prod.addons = addons
            existing_prod.active = p.get("active", True)
            
    await db.commit()
    
    return {
        "message": "License activated successfully",
        "company": {
            "id": company.id,
            "name": company.name,
            "subscription_plan": company.subscriptionPlan,
            "expiry_date": company.expiryDate.isoformat()
        }
    }

@router.get("/activation-status", response_model=dict)
async def get_activation_status(
    db: AsyncSession = Depends(deps.get_db)
):
    result = await db.execute(select(Company))
    company = result.scalars().first()
    return {
        "activated": company is not None,
        "company_name": company.name if company else None
    }
