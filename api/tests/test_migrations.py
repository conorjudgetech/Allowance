import os
import subprocess
import sys

from alembic import command

from tests.conftest import ROOT, alembic_config


def test_up_down_up_and_the_models_match(throwaway_database: dict[str, str]) -> None:
    cfg = alembic_config(throwaway_database["owner"])
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.check(cfg)


def test_a_failed_migration_never_prints_the_app_roles_password(throwaway_database: dict[str, str]) -> None:
    secret = "S3cret-Passw0rd"
    env = {**os.environ, "DATABASE_URL": throwaway_database["owner"], "APP_DB_PASSWORD": secret}
    run = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, capture_output=True, text=True
    )
    assert run.returncode != 0
    assert secret not in run.stdout + run.stderr
    assert "allowance_app" in run.stderr and "permission denied" in run.stderr
