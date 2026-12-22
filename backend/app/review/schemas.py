from typing import Any

from pydantic import BaseModel, Field


class EditFieldsRequest(BaseModel):
    version: int = Field(ge=1)
    changes: dict[str, Any] = Field(default_factory=dict)


class ApproveRequest(BaseModel):
    version: int = Field(ge=1)
    override_reason: str | None = Field(default=None, max_length=1000)


class RejectRequest(BaseModel):
    version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=1000)
