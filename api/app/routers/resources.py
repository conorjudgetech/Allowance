from fastapi import APIRouter

from .. import views
from ..schemas import Size
from ..service import Svc

router = APIRouter()


@router.get("/v1/catalogue", tags=["catalogue"], summary="List sizes and prices")
async def get_catalogue(s: Svc) -> list[Size]:
    return [views.size(item, price) for item, price in (await s.prices.all()).items()]
