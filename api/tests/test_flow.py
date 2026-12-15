from fastapi.testclient import TestClient

from tests.authenticator import SoftPasskey
from tests.helpers import ask, claude


def test_text_the_database_cannot_hold_is_refused_as_input(client: TestClient, owner: SoftPasskey) -> None:
    r = ask(client, claude(client), "database", "Basic", reason="A NUL \x00 character")
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_INPUT")
