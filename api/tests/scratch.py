import hashlib
import json
import os
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text
from webauthn.helpers import bytes_to_base64url

from app.schemas import Choice, Terms
from app.service import canonical

ORIGIN = "https://app.localhost"


class Scratch:
    def __init__(self, c: Connection, cap: int = 10_000, **rules: Any) -> None:
        self.c = c
        self.owner = self.one(
            "INSERT INTO owners (display_name, monthly_cap_cents, credit_cents) VALUES ('Scratch', :cap, 13000)"
            " RETURNING id",
            cap=cap,
        )
        self.passkey = os.urandom(16)
        self.run(
            "INSERT INTO passkeys (credential_id, owner_id, public_key) VALUES (:k, :o, 'key')",
            k=self.passkey,
            o=self.owner,
        )
        self.agent = self.add_agent(**rules)
        self.names = 0

    def run(self, sql: str, **params: Any) -> Any:
        return self.c.execute(text(sql), params)

    def one(self, sql: str, **params: Any) -> Any:
        return self.run(sql, **params).scalar_one()

    def add_agent(
        self, monthly: int = 5000, per: int = 2000, ask: int = 1000, kinds: str = "{server,database}", name: str = ""
    ) -> UUID:
        return UUID(
            str(
                self.one(
                    "INSERT INTO agents (owner_id, name, monthly_limit_cents, per_resource_limit_cents,"
                    " ask_above_cents, kinds) VALUES (:o, :n, :m, :p, :a, CAST(:k AS text[])) RETURNING id",
                    o=self.owner,
                    n=name or f"Agent {os.urandom(3).hex()}",
                    m=monthly,
                    p=per,
                    a=ask,
                    k=kinds,
                )
            )
        )

    def name(self) -> str:
        self.names += 1
        return f"agt-scratch-{os.urandom(4).hex()}-{self.names}"

    def request(
        self,
        cents: int = 450,
        kind: str = "database",
        size: str = "Basic",
        outcome: str = "ALLOW",
        status: str = "APPROVED",
        agent: UUID | None = None,
        name: str | None = None,
        **columns: str,
    ) -> UUID:
        values = {
            "owner_id": ":o",
            "agent_id": ":a",
            "idempotency_key": ":key",
            "kind": ":kind",
            "size": ":size",
            "region": "'northeurope'",
            "name": ":name",
            "monthly_cents": ":cents",
            "currency": "'EUR'",
            "outcome": ":outcome",
            "status": ":status",
            "created_at": "now()",
            "expires_at": "NULL" if status == "DENIED" else "now() + interval '10 minutes'",
            **columns,
        }
        sql = f"INSERT INTO requests ({', '.join(values)}) VALUES ({', '.join(values.values())}) RETURNING id"
        params = {"key": os.urandom(8).hex(), "kind": kind, "size": size, "name": name or self.name(), "cents": cents}
        return UUID(str(self.one(sql, o=self.owner, a=agent or self.agent, outcome=outcome, status=status, **params)))

    def pending(self, cents: int = 1380, size: str = "S0", **more: Any) -> UUID:
        return self.request(cents, size=size, outcome="ASK", status="PENDING", **more)

    def terms(self, rid: UUID, choices: list[tuple[str, int]] | None = None) -> bytes:
        r = self.run("SELECT * FROM requests WHERE id = :r", r=rid).one()
        asked = [(r.size, r.monthly_cents)] + ([("Basic", 450)] if r.size == "S0" else [])
        return canonical(
            Terms(
                request=r.id,
                agent=r.agent_id,
                kind=r.kind,
                region=r.region,
                name=r.name,
                size=r.size,
                monthly_cents=r.monthly_cents,
                choices=[Choice(size=s, monthly_cents=c) for s, c in (choices or asked)],
            )
        )

    def approval(
        self,
        rid: UUID,
        size: str | None = None,
        cents: int | None = None,
        *,
        credential: bytes | None = None,
        terms: bytes | None = None,
        signed: bytes | None = None,
        signed_challenge: bytes | None = None,
    ) -> None:
        r = self.run("SELECT size, monthly_cents FROM requests WHERE id = :r", r=rid).one()
        terms = terms or self.terms(rid)
        nonce = os.urandom(16)
        challenge = hashlib.sha256((signed or terms) + nonce).digest()
        client = {
            "type": "webauthn.get",
            "challenge": bytes_to_base64url(signed_challenge or challenge),
            "origin": ORIGIN,
        }
        self.run(
            "INSERT INTO approvals (request_id, owner_id, credential_id, size, monthly_cents, terms, nonce, challenge,"
            " authenticator_data, client_data_json, signature) VALUES (:r, :o, :k, :s, :c, :t, :n, :ch, 'data', :cd,"
            " 'signature')",
            r=rid,
            o=self.owner,
            k=self.passkey if credential is None else credential,
            s=size or r.size,
            c=r.monthly_cents if cents is None else cents,
            t=terms,
            n=nonce,
            ch=challenge,
            cd=json.dumps(client).encode(),
        )

    def approve(self, rid: UUID, size: str | None = None, cents: int | None = None) -> None:
        self.approval(rid, size, cents)
        self.run(
            "UPDATE requests SET status = 'APPROVED', approved_by_passkey = :k, decided_at = now(),"
            " expires_at = now() + interval '10 minutes' WHERE id = :r",
            k=self.passkey,
            r=rid,
        )

    def resource(self, rid: UUID, size: str | None = None, cents: int | None = None, **columns: str) -> UUID:
        r = self.run(
            "SELECT r.*, a.size AS approved_size, a.monthly_cents AS approved_cents FROM requests r"
            " LEFT JOIN approvals a ON a.request_id = r.id WHERE r.id = :r",
            r=rid,
        ).one()
        values = {
            "request_id": ":r",
            "owner_id": ":o",
            "agent_id": ":a",
            "name": ":name",
            "kind": ":kind",
            "size": ":size",
            "region": "'northeurope'",
            "azure_id": "'/subscriptions/x/resourceGroups/rg/providers/Microsoft.Sql/servers/s/databases/d'",
            "monthly_cents": ":cents",
            "hourly_micro": "6163",
            "status": "'CREATING'",
            "lease_until": "now() + interval '7 days'",
            **columns,
        }
        sql = f"INSERT INTO resources ({', '.join(values)}) VALUES ({', '.join(values.values())}) RETURNING id"
        return UUID(
            str(
                self.one(
                    sql,
                    r=rid,
                    o=r.owner_id,
                    a=r.agent_id,
                    name=r.name,
                    kind=r.kind,
                    size=size or r.approved_size or r.size,
                    cents=cents or r.approved_cents or r.monthly_cents,
                )
            )
        )

    def start(self, resource: UUID) -> None:
        self.run(
            "UPDATE resources SET status = 'RUNNING', running_at = now(), lease_until = now() + interval '7 days'"
            " WHERE id = :r",
            r=resource,
        )

    def running(self, cents: int = 450, kind: str = "database", size: str = "Basic", agent: UUID | None = None) -> UUID:
        if cents <= 1000:
            rid = self.request(cents, kind, size, agent=agent)
        else:
            rid = self.pending(cents, size, kind=kind, agent=agent)
            self.approve(rid)
        resource = self.resource(rid)
        self.start(resource)
        return resource

    def release(self, resource: UUID) -> None:
        self.run("UPDATE resources SET status = 'RELEASED', released_at = now() WHERE id = :r", r=resource)

    def status(self, rid: UUID) -> str:
        return str(self.one("SELECT status FROM requests WHERE id = :r", r=rid))

    def held(self, agent: UUID | None = None) -> int:
        return int(self.one("SELECT held_cents(:o, :a)", o=self.owner, a=agent))

    def freeze(self) -> None:
        self.run("UPDATE owners SET frozen_at = now() WHERE id = :o", o=self.owner)

    def pause(self) -> None:
        self.run("UPDATE agents SET paused_at = now(), paused_reason = 'stuck' WHERE id = :a", a=self.agent)
