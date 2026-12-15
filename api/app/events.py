from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from .models import Event


def emit(db: Session, owner_id: UUID, kind: str, /, request_id: UUID | None = None, **payload: Any) -> None:
    db.add(Event(owner_id=owner_id, kind=kind, request_id=request_id, payload=jsonable_encoder(payload)))
