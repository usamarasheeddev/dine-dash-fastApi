from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_
from typing import List, Optional
from app.core.database import get_db
from app.models.user import User
from app.schemas.user import UserStaffCreate, UserStaffUpdate, UserStaffOut
from app.api.deps import get_current_user, RoleChecker
from app.core.security import get_password_hash

router = APIRouter()

@router.get("/")
async def get_staff(
    page: Optional[int] = Query(None, ge=1),
    limit: Optional[int] = Query(None, ge=1),
    search: Optional[str] = Query(None),
    role: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    paginate: Optional[bool] = Query(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    should_paginate = page is not None or paginate is True
    
    query = select(User).where(User.company_id == current_user.company_id)
    total_query = select(func.count(User.id)).where(User.company_id == current_user.company_id)
    
    if role and role != "all":
        query = query.where(User.role == role)
        total_query = total_query.where(User.role == role)
        
    if status and status != "all":
        query = query.where(User.status == status)
        total_query = total_query.where(User.status == status)
        
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                User.fullName.ilike(term),
                User.username.ilike(term),
                User.email.ilike(term)
            )
        )
        total_query = total_query.where(
            or_(
                User.fullName.ilike(term),
                User.username.ilike(term),
                User.email.ilike(term)
            )
        )
        
    query = query.order_by(User.fullName.asc(), User.username.asc())
    
    if should_paginate:
        page_num = page or 1
        limit_num = limit or 10
        offset = (page_num - 1) * limit_num
        
        total_result = await db.execute(total_query)
        total_count = total_result.scalar() or 0
        
        result = await db.execute(query.offset(offset).limit(limit_num))
        staff = result.scalars().all()
        
        return {
            "staff": staff,
            "totalCount": total_count,
            "totalPages": (total_count + limit_num - 1) // limit_num if limit_num > 0 else 1,
            "currentPage": page_num
        }
    else:
        result = await db.execute(query)
        return result.scalars().all()

@router.post("/", response_model=UserStaffOut, status_code=status.HTTP_201_CREATED)
async def create_staff(
    staff_data: UserStaffCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Check if email exists
    result = await db.execute(select(User).where(User.email == staff_data.email))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="Email already exists")
        
    new_staff = User(
        username=staff_data.username,
        email=staff_data.email,
        password=get_password_hash(staff_data.password),
        role=staff_data.role,
        fullName=staff_data.fullName,
        phone=staff_data.phone,
        company_id=current_user.company_id
    )
    db.add(new_staff)
    await db.commit()
    await db.refresh(new_staff)
    return new_staff

@router.put("/{id}", response_model=UserStaffOut)
async def update_staff(
    id: int,
    staff_data: UserStaffUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User).where(User.id == id, User.company_id == current_user.company_id)
    )
    staff = result.scalars().first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff member not found")
        
    if staff_data.email and staff_data.email != staff.email:
        email_check = await db.execute(select(User).where(User.email == staff_data.email))
        if email_check.scalars().first():
            raise HTTPException(status_code=400, detail="Email already exists")
            
    update_dict = staff_data.dict(exclude_unset=True)
    if "password" in update_dict and update_dict["password"]:
        update_dict["password"] = get_password_hash(update_dict["password"])
    elif "password" in update_dict:
        del update_dict["password"]
        
    for key, value in update_dict.items():
        setattr(staff, key, value)
        
    await db.commit()
    await db.refresh(staff)
    return staff

@router.delete("/{id}")
async def delete_staff(
    id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User).where(User.id == id, User.company_id == current_user.company_id)
    )
    staff = result.scalars().first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff member not found")
        
    await db.delete(staff)
    await db.commit()
    return {"message": "Staff member removed successfully"}
