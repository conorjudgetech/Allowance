import allowance_rules
from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .. import __version__
from ..db import Db
from ..errors import Refusal
from ..schemas import Health, Ready, Version
from ..service import Svc

router = APIRouter()


@router.get("/healthz", tags=["ops"], summary="Health check")
def healthz() -> Health:
    return Health(status="ok")


@router.get("/readyz", tags=["ops"], summary="Readiness check")
def readyz(request: Request, db: Db) -> Ready:
    try:
        current = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    except SQLAlchemyError as e:
        raise Refusal(503, "NOT_READY", "Database unavailable.") from e
    head = request.app.state.migration_head
    if current != head:
        raise Refusal(503, "NOT_READY", f"Database at migration {current}, expected {head}.")
    return Ready(status="ok", migration=current)


@router.get("/version", tags=["ops"], summary="Running version")
def version(s: Svc) -> Version:
    commit = s.settings.git_commit
    return Version(
        api=__version__, allowance_rules=allowance_rules.__version__, commit=commit, image=f"sha-{commit[:7]}"
    )
