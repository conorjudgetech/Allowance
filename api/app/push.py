import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from webauthn.helpers import bytes_to_base64url

from .config import Settings
from .models import PushSubscriptionRow

log = logging.getLogger("allowance")


# See also: https://github.com/web-push-libs/pywebpush
class Push:
    def __init__(self, settings: Settings, sessions: sessionmaker[Session], http: Any = None) -> None:
        self.settings, self.sessions = settings, sessions
        self.http = http

    def public_key(self) -> str | None:
        if not self.settings.vapid_private_key:
            return None
        key = Vapid.from_string(self.settings.vapid_private_key).public_key
        return bytes_to_base64url(key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))

    def send(self, owner_id: UUID, message: dict[str, str], *, urgent: bool = False, ttl: int = 3600) -> None:
        if not self.settings.vapid_private_key:
            return
        url = self.settings.public_api_url
        subject = url if url.startswith("https://") else "mailto:push@allowance.invalid"
        topic = {"Topic": UUID(message["request_id"]).hex} if "request_id" in message else {}
        with self.sessions() as db:
            for sub in db.scalars(select(PushSubscriptionRow).where(PushSubscriptionRow.owner_id == owner_id)):
                try:
                    webpush(
                        {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                        data=json.dumps(message),
                        vapid_private_key=self.settings.vapid_private_key,
                        vapid_claims={"sub": subject},
                        ttl=ttl,
                        headers={"Urgency": "high" if urgent else "normal", **topic},
                        requests_session=self.http,
                        timeout=5,
                    )
                    sub.last_ok_at = datetime.now(UTC)
                except WebPushException as e:
                    if e.response is not None and e.response.status_code in (404, 410):
                        db.delete(sub)
                    else:
                        log.warning("push failed: %s", e)
            db.commit()
