import os
from dataclasses import dataclass, field, fields

REQUIRED = ("database_url", "web_origin", "rp_id")
FOR_AZURE = ("azure_subscription_id", "sql_server_name")


def sqlalchemy_url(url: str) -> str:
    scheme, _, rest = url.partition("://")
    return f"postgresql+psycopg://{rest}" if scheme in ("postgres", "postgresql") else url


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default="postgresql+psycopg://allowance_app@localhost/allowance", repr=False)
    web_origin: str = "http://localhost:5173"
    rp_id: str = "localhost"
    public_api_url: str = "http://localhost:8000"
    vapid_private_key: str = field(default="", repr=False)
    provisioner: str = "fake"
    azure_subscription_id: str = ""
    azure_client_id: str = ""
    agent_resource_group: str = "rg-allowance-agents"
    agent_region: str = "northeurope"
    sql_server_name: str = ""
    credit_cents: int = 13_000
    db_pool_size: int = 3
    db_max_overflow: int = 2
    git_commit: str = "dev"
    development: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        values: dict[str, str | bool | int] = {}
        for f in fields(cls):
            raw = os.environ.get(f.name.upper(), "").strip()
            if raw and raw != "unset":
                values[f.name] = raw.lower() in ("1", "true", "yes") if f.type is bool else raw
                if f.type is int:
                    values[f.name] = int(raw)
        if missing := [name.upper() for name in REQUIRED if name not in values and not values.get("development")]:
            raise SystemExit(f"Not set: {', '.join(missing)}. Set them, or DEVELOPMENT=true: refusing to start.")
        settings = cls(**values)  # type: ignore[arg-type]
        if settings.provisioner not in ("fake", "azure"):
            raise SystemExit(f"PROVISIONER must be fake or azure, not {settings.provisioner}: refusing to start.")
        if settings.provisioner == "azure" and (missing := [n.upper() for n in FOR_AZURE if not getattr(settings, n)]):
            raise SystemExit(f"PROVISIONER=azure needs {', '.join(missing)}: refusing to start.")
        return settings

    @property
    def sqlalchemy_url(self) -> str:
        return sqlalchemy_url(self.database_url)
