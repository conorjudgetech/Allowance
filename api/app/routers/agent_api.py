from fastapi import APIRouter

from .. import views
from ..auth import CurrentAgent
from ..db import Db
from ..schemas import AgentResource

router = APIRouter(tags=["agent"])


@router.get("/v1/agent/resources", summary="List the agent's resources")
def resources(db: Db, agent: CurrentAgent) -> list[AgentResource]:
    return views.agent_resources(db, agent.id)
