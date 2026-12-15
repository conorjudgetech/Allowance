from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
SQL = Path(__file__).parents[1] / "sql"


def upgrade() -> None:
    op.execute((SQL / "0001_up.sql").read_text())


def downgrade() -> None:
    op.execute((SQL / "0001_down.sql").read_text())
