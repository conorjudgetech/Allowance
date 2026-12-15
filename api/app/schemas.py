from typing import Literal

from pydantic import BaseModel, Field


class Problem(BaseModel):
    code: str = Field(examples=["REFUSED_BY_DATABASE"])
    message: str
    errors: list[str] = Field(default=[], description="All errors, when there is more than one.")


class Health(BaseModel):
    status: Literal["ok"]


class Ready(BaseModel):
    status: Literal["ok"]
    migration: str


class Version(BaseModel):
    api: str
    allowance_rules: str
    commit: str
    image: str
