import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from webauthn import generate_registration_options, options_to_json
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .config import Settings
from .models import Challenge, Owner, Passkey

CHALLENGE_TTL = timedelta(minutes=2)
b64, unb64 = bytes_to_base64url, base64url_to_bytes
REQUIRED = UserVerificationRequirement.REQUIRED


def issue(db: Session, purpose: str, challenge: bytes | None = None, **fields: Any) -> bytes:
    challenge = challenge or secrets.token_bytes(32)
    db.execute(delete(Challenge).where(Challenge.expires_at < func.now()))
    db.add(Challenge(challenge=challenge, purpose=purpose, expires_at=datetime.now(UTC) + CHALLENGE_TTL, **fields))
    return challenge


def owners_keys(db: Session, owner_id: UUID) -> list[Passkey]:
    return list(db.scalars(select(Passkey).where(Passkey.owner_id == owner_id).order_by(Passkey.created_at)))


# See also: https://github.com/duo-labs/py_webauthn
def register_options(db: Session, settings: Settings, owner: Owner | None, display_name: str) -> dict[str, Any]:
    user_id, name = (owner.id, owner.display_name) if owner else (uuid4(), display_name)
    challenge = issue(db, "register", owner_id=user_id, display_name=name)
    options = generate_registration_options(
        rp_id=settings.rp_id,
        rp_name="Allowance",
        user_id=user_id.bytes,
        user_name=name,
        user_display_name=name,
        challenge=challenge,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=REQUIRED
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=k.credential_id) for k in owners_keys(db, user_id)],
    )
    db.commit()
    return dict(json.loads(options_to_json(options)))
