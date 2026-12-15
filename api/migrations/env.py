import os

from alembic import context
from sqlalchemy import Connection, create_engine
from sqlalchemy.exc import DBAPIError

from app.config import sqlalchemy_url
from app.models import Base


def ensure_app_role(connection: Connection) -> None:
    password = os.environ.get("APP_DB_PASSWORD", "").strip()
    if not password or password == "unset":
        return
    literal = "'" + password.replace("'", "''") + "'"
    exists = connection.exec_driver_sql("SELECT 1 FROM pg_roles WHERE rolname = 'allowance_app'").first()
    try:
        connection.exec_driver_sql(f"{'ALTER' if exists else 'CREATE'} ROLE allowance_app LOGIN PASSWORD {literal}")
    except DBAPIError as e:
        words = getattr(getattr(e.orig, "diag", None), "message_primary", None) or type(e.orig).__name__
        raise SystemExit(f"Could not create or update the role allowance_app: {words}") from None


def run() -> None:
    url = context.config.attributes.get("url") or os.environ["DATABASE_URL"]
    with create_engine(sqlalchemy_url(url)).connect() as connection:
        ensure_app_role(connection)
        context.configure(connection=connection, target_metadata=Base.metadata, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()


run()
