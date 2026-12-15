from fastapi.testclient import TestClient

from tests.authenticator import SoftPasskey


def test_sign_up_sets_a_strict_session_cookie(client: TestClient) -> None:
    options = client.post("/v1/auth/register/options", json={"display_name": "Conor"}).json()["public_key"]
    assert options["authenticatorSelection"]["residentKey"] == "required"
    assert options["authenticatorSelection"]["userVerification"] == "required"
    r = client.post("/v1/auth/register/verify", json={"credential": SoftPasskey().create(options)})
    assert r.status_code == 201
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-session=")
    assert all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"))
    me = client.get("/v1/me").json()
    assert me["display_name"] == "Conor" and len(me["passkeys"]) == 1


def test_unknown_fields_and_bad_names_are_refused_by_the_schema(client: TestClient) -> None:
    r = client.post("/v1/auth/register/options", json={"display_name": "", "admin": True})
    assert r.status_code == 422 and r.json()["code"] == "INVALID_INPUT" and len(r.json()["errors"]) == 2
