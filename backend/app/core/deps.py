import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_access_token
from app.repositories.user_repo import UserRepo


def parse_uuid(value: str, error_code: str, http_status: int = 404) -> uuid.UUID:
    """Parse a UUID string; raise 404 HTTPException on invalid format."""
    try:
        return uuid.UUID(value)
    except ValueError:
        raise HTTPException(
            status_code=http_status,
            detail={"code": error_code, "message": "Not found", "details": {}},
        )

bearer = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: AsyncSession = Depends(get_db),
):
    token = credentials.credentials
    try:
        user_id = decode_access_token(token)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_TOKEN_INVALID", "message": "Token invalid or expired", "details": {}},
        )
    user = await UserRepo.get_by_id(db, user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_TOKEN_INVALID", "message": "User not found", "details": {}},
        )
    return user
