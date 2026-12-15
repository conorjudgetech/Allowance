from fastapi.testclient import TestClient


def test_unknown_fields_and_bad_names_are_refused_by_the_schema(client: TestClient) -> None:
    r = client.post("/v1/auth/register/options", json={"display_name": "", "admin": True})
    assert r.status_code == 422 and r.json()["code"] == "INVALID_INPUT" and len(r.json()["errors"]) == 2
