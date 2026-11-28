"""identity's public response models."""

from uuid import UUID

from pydantic import BaseModel


class MeResponse(BaseModel):
    """Who the database says the caller is (`auth.uid()` and the `email` claim)."""

    id: UUID
    email: str | None
