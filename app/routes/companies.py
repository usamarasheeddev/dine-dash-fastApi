from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from app.core.database import get_db
from app.models.company import Company
from app.models.user import User
from app.models.service_request import ServiceRequest
from app.schemas.company import CompanyCreate, CompanyUpdate, CompanyOut, DashboardStats
from app.api.deps import get_current_user, RoleChecker
from app.core.security import get_password_hash
from app.core.license import verify_and_parse_license

router = APIRouter()

@router.post("/create", response_model=dict, status_code=status.HTTP_201_CREATED)
async def create_company(
    reg_data: CompanyCreate,
    current_user: User = Depends(RoleChecker(["superadmin"])),
    db: AsyncSession = Depends(get_db)
):
    # Check if company already exists
    result = await db.execute(select(Company).where(Company.email == reg_data.companyEmail))
    existing_company = result.scalars().first()
    if existing_company:
        raise HTTPException(status_code=400, detail="Company with this email already exists")
    
    # Check if admin user already exists
    result = await db.execute(select(User).where(User.email == reg_data.adminEmail))
    existing_user = result.scalars().first()
    if existing_user:
        raise HTTPException(status_code=400, detail="User with this email already exists")
    
    price_map = {"basic": 50, "premium": 150, "enterprise": 500}
    expiry = datetime.utcnow() + timedelta(days=30)
    
    new_company = Company(
        name=reg_data.companyName,
        email=reg_data.companyEmail,
        status="active",
        subscription_plan=reg_data.subscriptionPlan,
        subscription_price=price_map.get(reg_data.subscriptionPlan, 50),
        expiry_date=expiry
    )
    db.add(new_company)
    await db.flush() # To get the company ID
    
    new_user = User(
        username=reg_data.adminName,
        email=reg_data.adminEmail,
        password=get_password_hash(reg_data.adminPassword),
        role="admin",
        company_id=new_company.id
    )
    db.add(new_user)
    await db.commit()
    
    return {
        "message": "Company and Admin created successfully",
        "company": new_company,
        "admin": {"id": new_user.id, "username": new_user.username, "email": new_user.email}
    }

@router.get("/all", response_model=List[CompanyOut])
async def get_all_companies(
    current_user: User = Depends(RoleChecker(["superadmin"])),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Company).order_by(Company.created_at.desc()))
    return result.scalars().all()

@router.get("/stats", response_model=DashboardStats)
async def get_dashboard_stats(
    current_user: User = Depends(RoleChecker(["superadmin"])),
    db: AsyncSession = Depends(get_db)
):
    total_companies = await db.scalar(select(func.count(Company.id)))
    active_companies = await db.scalar(select(func.count(Company.id)).where(Company.status == "active"))
    disabled_companies = await db.scalar(select(func.count(Company.id)).where(Company.status == "disabled"))
    total_revenue = await db.scalar(select(func.sum(Company.subscription_price))) or 0
    
    seven_days_from_now = datetime.utcnow() + timedelta(days=7)
    expiring_soon = await db.scalar(
        select(func.count(Company.id)).where(
            Company.expiry_date <= seven_days_from_now,
            Company.expiry_date >= datetime.utcnow()
        )
    )
    
    pending_requests = await db.scalar(select(func.count(ServiceRequest.id)).where(ServiceRequest.status == "pending"))
    total_users = await db.scalar(select(func.count(User.id)).where(User.role != "superadmin"))
    
    return {
        "totalCompanies": total_companies,
        "activeCompanies": active_companies,
        "disabledCompanies": disabled_companies,
        "totalRevenue": float(total_revenue),
        "expiringSoon": expiring_soon,
        "pendingRequests": pending_requests,
        "totalUsers": total_users
    }

@router.get("/my-settings", response_model=CompanyOut)
async def get_my_settings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Company).where(Company.id == current_user.company_id))
    company = result.scalars().first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company

@router.put("/my-settings")
async def update_my_settings(
    update_data: Dict[str, Any],
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Logic: Only admin, superadmin, or cashier (for testing per Node.js controller) can update
    if current_user.role not in ["admin", "superadmin", "cashier"]:
        raise HTTPException(status_code=403, detail="Not authorized to update company settings")
        
    result = await db.execute(select(Company).where(Company.id == current_user.company_id))
    company = result.scalars().first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    
    allowed_fields = [
        "name", "address", "phone", "phone2",
        "currency", "timezone", "taxRate",
        "receiptHeader", "receiptFooter",
        "orderTypes", "kitchenEnabled"
    ]
    
    # Mapping JS camelCase to Python snake_case if needed, 
    # but the model has snake_case. Let's handle both or stick to what's in allowFields.
    # The Node.js code used: taxRate, receiptHeader, receiptFooter, orderTypes, kitchenEnabled
    field_map = {
        "taxRate": "tax_rate",
        "receiptHeader": "receipt_header",
        "receiptFooter": "receipt_footer",
        "orderTypes": "order_types",
        "kitchenEnabled": "kitchen_enabled"
    }

    for field in allowed_fields:
        if field in update_data:
            model_field = field_map.get(field, field)
            setattr(company, model_field, update_data[field])
            
    await db.commit()
    await db.refresh(company)
    return {"message": "Company settings updated successfully", "company": company}

@router.put("/{id}")
async def update_company(
    id: int,
    update_data: Dict[str, Any],
    current_user: User = Depends(RoleChecker(["superadmin"])),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Company).where(Company.id == id))
    company = result.scalars().first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    
    if "status" in update_data:
        company.status = update_data["status"]
        
    if "subscriptionPlan" in update_data:
        price_map = {"basic": 50, "premium": 150, "enterprise": 500}
        plan = update_data["subscriptionPlan"]
        company.subscription_plan = plan
        company.subscription_price = price_map.get(plan, 50)
        company.expiry_date = datetime.utcnow() + timedelta(days=30)
        
    await db.commit()
    await db.refresh(company)
    return {"message": "Company updated successfully", "company": company}
@router.post("/renew")
async def renew_subscription(
    current_user: User = Depends(RoleChecker(["admin", "superadmin"])),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Company).where(Company.id == current_user.company_id))
    company = result.scalars().first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
        
    price_map = {"basic": 50, "premium": 150, "enterprise": 500}
    price = price_map.get(company.subscription_plan, 50)
    
    # Logic: If already expired, start from now. If not, append to current expiry.
    now = datetime.utcnow()
    new_expiry = now
    
    if company.expiry_date and company.expiry_date > now:
        new_expiry = company.expiry_date
        
    new_expiry = new_expiry + timedelta(days=30)
    
    company.expiry_date = new_expiry
    company.subscription_price = price
    company.status = "active" # Re-activate if it was disabled due to expiry
    
    await db.commit()
    await db.refresh(company)
    
    return {
        "message": "Subscription renewed successfully", 
        "expiryDate": company.expiry_date,
        "subscriptionPlan": company.subscription_plan
    }

@router.post("/activate-license", response_model=dict)
async def activate_license(
    payload_data: Dict[str, str],
    db: AsyncSession = Depends(get_db)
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
            subscription_plan=parsed.get("subscription_plan", "basic"),
            subscription_price=parsed.get("subscription_price", 0.0),
            expiry_date=expiry_date
        )
        db.add(company)
        await db.flush()
    else:
        # Update existing
        company.subscription_plan = parsed.get("subscription_plan", "basic")
        company.subscription_price = parsed.get("subscription_price", 0.0)
        company.expiry_date = expiry_date
        company.status = "active"
        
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
                company_id=company.id
            )
            db.add(admin_user)
            
    await db.commit()
    
    return {
        "message": "License activated successfully",
        "company": {
            "id": company.id,
            "name": company.name,
            "subscription_plan": company.subscription_plan,
            "expiry_date": company.expiry_date.isoformat()
        }
    }

