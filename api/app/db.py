from sqlalchemy import Engine, create_engine

TIMEOUTS = "-c lock_timeout=5000 -c statement_timeout=30000"


def make_engine(url: str, pool_size: int = 3, max_overflow: int = 2) -> Engine:
    return create_engine(
        url, pool_pre_ping=True, pool_size=pool_size, max_overflow=max_overflow, connect_args={"options": TIMEOUTS}
    )
