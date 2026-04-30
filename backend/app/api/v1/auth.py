from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.auth import (
    AccessTokenOut,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterOut,
    RegisterRequest,
    TokenOut,
    UserOut,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201, response_model=RegisterOut)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    user = await AuthService.register(db, body.email, body.password)
    return RegisterOut(id=str(user.id), email=user.email, created_at=user.created_at)


@router.post("/login", response_model=TokenOut)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    tokens = await AuthService.login(db, body.email, body.password)
    return TokenOut(**tokens)


@router.post("/refresh", response_model=AccessTokenOut)
async def refresh(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    result = await AuthService.refresh(db, body.refresh_token)
    return AccessTokenOut(**result)


@router.post("/logout", status_code=204)
async def logout(
    body: LogoutRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await AuthService.logout(db, body.refresh_token, str(current_user.id))
    return Response(status_code=204)


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)):
    return UserOut(
        id=str(current_user.id),
        email=current_user.email,
        is_active=current_user.is_active,
        created_at=current_user.created_at,
    )
