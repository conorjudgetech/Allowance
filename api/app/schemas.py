from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Name = Annotated[str, Field(min_length=1, max_length=40, pattern=r"\S")]
WebAuthnJSON = Annotated[dict[str, Any], Field(description="A WebAuthn object as JSON (base64url for bytes).")]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Problem(BaseModel):
    code: str = Field(examples=["REFUSED_BY_DATABASE"])
    message: str
    errors: list[str] = Field(default=[], description="All errors, when there is more than one.")


class RegisterOptionsIn(In):
    display_name: str = Field(min_length=1, max_length=60, description="Ignored when signed in (adds a passkey).")


class CeremonyOptions(BaseModel):
    public_key: WebAuthnJSON = Field(description="Pass to navigator.credentials.create() or .get().")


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
