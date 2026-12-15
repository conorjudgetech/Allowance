import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from webauthn import generate_registration_options, options_to_json, verify_registration_response
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .config import Settings
from .errors import Refusal
from .models import Challenge, Owner, Passkey

CHALLENGE_TTL = timedelta(minutes=2)
b64, unb64 = bytes_to_base64url, base64url_to_bytes
REQUIRED = UserVerificationRequirement.REQUIRED


def refused(message: str, status: int = 401) -> Refusal:
    return Refusal(status, "PASSKEY_REFUSED", message)


def issue(db: Session, purpose: str, challenge: bytes | None = None, **fields: Any) -> bytes:
    challenge = challenge or secrets.token_bytes(32)
    db.execute(delete(Challenge).where(Challenge.expires_at < func.now()))
    db.add(Challenge(challenge=challenge, purpose=purpose, expires_at=datetime.now(UTC) + CHALLENGE_TTL, **fields))
    return challenge


def challenge_in(credential: dict[str, Any]) -> bytes:
    try:
        return unb64(json.loads(unb64(credential["response"]["clientDataJSON"]))["challenge"])
    except (KeyError, TypeError, ValueError) as e:
        raise refused("Invalid passkey response.") from e


def consume(db: Session, challenge: bytes, purpose: str) -> Challenge:
    row = db.execute(
        delete(Challenge)
        .where(Challenge.challenge == challenge, Challenge.purpose == purpose, Challenge.expires_at > func.now())
        .returning(Challenge)
    ).scalar_one_or_none()
    if row is None:
        raise refused("Invalid or expired passkey challenge.")
    return row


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


def register(db: Session, settings: Settings, owner: Owner | None, credential: dict[str, Any]) -> Owner:
    row = consume(db, challenge_in(credential), "register")
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=row.challenge,
            expected_rp_id=settings.rp_id,
            expected_origin=settings.web_origin,
            require_user_verification=True,
        )
    except WebAuthnException as e:
        raise refused(f"Passkey not verified: {e}") from e
    if owner is None:
        owner = Owner(id=row.owner_id, display_name=row.display_name or "Owner", credit_cents=settings.credit_cents)
        db.add(owner)
        db.flush()
    elif owner.id != row.owner_id:
        raise refused("This passkey belongs to another account.")
    transports = credential["response"].get("transports") or []
    db.add(
        Passkey(
            credential_id=verified.credential_id,
            owner_id=owner.id,
            sign_count=verified.sign_count,
            public_key=verified.credential_public_key,
            transports=[str(t) for t in transports],
        )
    )
    return owner
