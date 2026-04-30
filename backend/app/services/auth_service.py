from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.user import User
from app.repositories.user_repo import UserRepo


from app.core.exceptions import AppError


class AuthError(AppError):
    pass


class AuthService:
    @staticmethod
    async def register(db: AsyncSession, email: str, password: str) -> User:
        if len(password) < 8 or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
            raise AuthError("AUTH_WEAK_PASSWORD", "Password must be at least 8 chars with letters and digits", 400)

        existing = await UserRepo.get_by_email(db, email)
        if existing:
            raise AuthError("AUTH_EMAIL_EXISTS", "Email already registered", 409)

        pw_hash = hash_password(password)
        user = await UserRepo.create(db, email, pw_hash)
        await db.commit()
        return user

    @staticmethod
    async def login(db: AsyncSession, email: str, password: str) -> dict:
        user = await UserRepo.get_by_email(db, email)
        if not user or not verify_password(password, user.password_hash):
            raise AuthError("AUTH_INVALID_CREDENTIALS", "Invalid email or password", 401)
        if not user.is_active:
            raise AuthError("AUTH_ACCOUNT_DISABLED", "Account is disabled", 403)

        access_token = create_access_token(str(user.id))
        refresh_raw = generate_refresh_token()
        refresh_hash = hash_refresh_token(refresh_raw)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=604800)
        await UserRepo.create_refresh_token(db, user.id, refresh_hash, expires_at)
        await db.commit()

        return {
            "access_token": access_token,
            "refresh_token": refresh_raw,
            "token_type": "bearer",
            "expires_in": 3600,
        }

    @staticmethod
    async def refresh(db: AsyncSession, refresh_token: str) -> dict:
        token_hash = hash_refresh_token(refresh_token)
        rt = await UserRepo.get_refresh_token(db, token_hash)
        if not rt:
            raise AuthError("AUTH_REFRESH_TOKEN_INVALID", "Refresh token invalid", 401)
        if rt.revoked_at:
            raise AuthError("AUTH_REFRESH_TOKEN_REVOKED", "Refresh token revoked", 401)
        if rt.expires_at < datetime.now(timezone.utc):
            raise AuthError("AUTH_REFRESH_TOKEN_INVALID", "Refresh token expired", 401)

        access_token = create_access_token(str(rt.user_id))
        return {"access_token": access_token, "token_type": "bearer", "expires_in": 3600}

    @staticmethod
    async def logout(db: AsyncSession, refresh_token: str, user_id: str) -> bool:
        import uuid
        token_hash = hash_refresh_token(refresh_token)
        revoked = await UserRepo.revoke_refresh_token(db, token_hash, uuid.UUID(user_id))
        await db.commit()
        return revoked
