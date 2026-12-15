import allowance_rules
from fastapi.testclient import TestClient

from tests.conftest import COMMIT


def test_healthy(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_version_names_the_commit_the_image_and_the_rules_library(client: TestClient) -> None:
    assert client.get("/version").json() == {
        "api": "1.0.0",
        "allowance_rules": allowance_rules.__version__,
        "commit": COMMIT,
        "image": f"sha-{COMMIT[:7]}",
    }
