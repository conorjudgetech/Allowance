import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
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


def request_options(db: Session, settings: Settings, challenge: bytes, owner_id: UUID | None) -> dict[str, Any]:
    allow = [PublicKeyCredentialDescriptor(id=k.credential_id) for k in owners_keys(db, owner_id)] if owner_id else []
    options = generate_authentication_options(
        rp_id=settings.rp_id, challenge=challenge, allow_credentials=allow, user_verification=REQUIRED
    )
    db.commit()
    return dict(json.loads(options_to_json(options)))


def verify_assertion(db: Session, settings: Settings, credential: dict[str, Any], challenge: bytes) -> Passkey:
    try:
        passkey = db.get(Passkey, unb64(credential["rawId"]))
    except (KeyError, TypeError, ValueError) as e:
        raise refused("Invalid passkey response.") from e
    if passkey is None:
        raise refused("Unknown passkey.")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=settings.rp_id,
            expected_origin=settings.web_origin,
            credential_public_key=passkey.public_key,
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException as e:
        raise refused(f"Passkey signature not verified: {e}") from e
    passkey.sign_count, passkey.last_used_at = verified.new_sign_count, datetime.now(UTC)
    return passkey


def sign_in(db: Session, settings: Settings, credential: dict[str, Any]) -> Owner:
    passkey = verify_assertion(db, settings, credential, consume(db, challenge_in(credential), "login").challenge)
    return db.get_one(Owner, passkey.owner_id)


def step_up(db: Session, settings: Settings, owner: Owner, assertion: dict[str, Any] | None, action: str) -> None:
    if assertion is None:
        raise Refusal(403, "STEP_UP_REQUIRED", f"{action} needs your passkey.")
    row = consume(db, challenge_in(assertion), "step_up")
    passkey = verify_assertion(db, settings, assertion, row.challenge)
    if row.owner_id != owner.id or passkey.owner_id != owner.id:
        raise refused("This passkey belongs to another account.", 403)
