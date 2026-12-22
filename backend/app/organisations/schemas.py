import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.auth.schemas import UserResponse

RoleType = Literal["admin", "reviewer", "viewer"]


class InviteCreateRequest(BaseModel):
    email: EmailStr
    role: RoleType


class InviteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    email: str
    role: str
    expires_at: datetime
    created_at: datetime


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=128)


class UserUpdateRequest(BaseModel):
    role: RoleType | None = None
    active: bool | None = None


class UserListResponse(BaseModel):
    items: list[UserResponse]
    next_cursor: str | None = None


class OrganisationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    gstin: str | None = Field(default=None, min_length=15, max_length=20)
