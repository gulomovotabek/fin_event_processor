from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    InvalidTokenError,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.repositories.user_repository import UserRepository


class AuthService:
    def __init__(self, user_repo: UserRepository) -> None:
        self.user_repo = user_repo

    async def register(self, db: AsyncSession, *, email: str, password: str) -> User:
        existing = await self.user_repo.get_by_email(db, email)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )
        hashed = hash_password(password)
        return await self.user_repo.create(db, email=email, password_hash=hashed)

    async def login(self, db: AsyncSession, *, email: str, password: str) -> dict:
        user = await self.user_repo.get_by_email(db, email)
        if not user or not verify_password(password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive",
            )
        return self._create_token_pair(user)

    async def refresh(self, db: AsyncSession, *, refresh_token: str) -> dict:
        try:
            payload = decode_refresh_token(refresh_token)
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token",
            ) from exc
        user = await self.user_repo.get_by_id(db, payload["sub"])
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token",
            )
        return self._create_token_pair(user)

    @staticmethod
    def _create_token_pair(user: User) -> dict:
        user_id = str(user.id)
        return {
            "access_token": create_access_token(user_id, user.role),
            "refresh_token": create_refresh_token(user_id, user.role),
            "token_type": "bearer",
        }
