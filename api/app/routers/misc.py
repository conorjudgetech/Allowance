import allowance_rules
from fastapi import APIRouter

from .. import __version__
from ..schemas import Health, Version
from ..service import Svc

router = APIRouter()


@router.get("/healthz", tags=["ops"], summary="Health check")
def healthz() -> Health:
    return Health(status="ok")


@router.get("/version", tags=["ops"], summary="Running version")
def version(s: Svc) -> Version:
    commit = s.settings.git_commit
    return Version(
        api=__version__, allowance_rules=allowance_rules.__version__, commit=commit, image=f"sha-{commit[:7]}"
    )
