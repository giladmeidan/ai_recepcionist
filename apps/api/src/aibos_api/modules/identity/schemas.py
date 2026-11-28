"""identity's public response models."""

from uuid import UUID

from pydantic import BaseModel

from aibos_api.modules.identity.businesses import BusinessView


class MeResponse(BaseModel):
    """Who the database says the caller is (`auth.uid()` and the `email` claim)."""

    id: UUID
    email: str | None


class BusinessList(BaseModel):
    """The body of `GET /v1/businesses`: the caller's businesses, oldest first."""

    businesses: list[BusinessView]
