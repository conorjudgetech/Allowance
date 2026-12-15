from fastapi.testclient import TestClient

from tests.authenticator import ORIGIN, SoftPasskey
from tests.conftest import sign_up, step_up


def sign_in(client: TestClient, key: SoftPasskey, **attack: str) -> int:
    options = client.post("/v1/auth/login/options").json()["public_key"]
    return client.post("/v1/auth/login/verify", json={"credential": key.get(options, **attack)}).status_code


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


def test_sign_in_with_the_same_passkey_is_the_same_owner(client: TestClient) -> None:
    key = sign_up(client)
    me = client.get("/v1/me").json()
    client.cookies.clear()
    assert client.get("/v1/me").status_code == 401
    assert sign_in(client, key) == 200
    assert client.get("/v1/me").json()["id"] == me["id"]


def test_a_replayed_assertion_is_refused(client: TestClient) -> None:
    key = sign_up(client)
    options = client.post("/v1/auth/login/options").json()["public_key"]
    assertion = key.get(options)
    assert client.post("/v1/auth/login/verify", json={"credential": assertion}).status_code == 200
    replay = client.post("/v1/auth/login/verify", json={"credential": assertion})
    assert replay.status_code == 401 and replay.json()["code"] == "PASSKEY_REFUSED"


def test_a_challenge_the_server_never_issued_is_refused(client: TestClient) -> None:
    key = sign_up(client)
    assert sign_in(client, key, challenge="bm90LWEtcmVhbC1jaGFsbGVuZ2U") == 401


def test_another_websites_origin_is_refused(client: TestClient) -> None:
    key = sign_up(client)
    assert sign_in(client, key, origin="https://evil.example") == 401


def test_an_unknown_passkey_is_refused(client: TestClient) -> None:
    sign_up(client)
    assert sign_in(client, SoftPasskey()) == 401


def test_a_second_passkey_can_be_added_while_signed_in_with_the_first(client: TestClient) -> None:
    first = sign_up(client)
    options = client.post("/v1/auth/register/options", json={"display_name": "ignored"}).json()["public_key"]
    second = SoftPasskey()
    credential = second.create(options)
    r = client.post("/v1/auth/register/verify", json={"credential": credential})
    assert r.status_code == 403 and r.json()["code"] == "STEP_UP_REQUIRED"
    assert len(client.get("/v1/me").json()["passkeys"]) == 1
    body = {"credential": credential, "assertion": step_up(client, first)}
    assert client.post("/v1/auth/register/verify", json=body).status_code == 201
    assert len(client.get("/v1/me").json()["passkeys"]) == 2
    client.cookies.clear()
    assert sign_in(client, second) == 200


def test_step_up_options_name_only_this_owners_passkeys(client: TestClient) -> None:
    key = sign_up(client)
    options = client.post("/v1/auth/step-up/options").json()["public_key"]
    assert [c["id"] for c in options["allowCredentials"]] == [key.get(options)["id"]]
    assert step_up(client, key)["type"] == "public-key"


def test_sign_out_and_no_deleting_the_account_with_a_cookie(client: TestClient) -> None:
    key = sign_up(client)
    assert client.delete("/v1/me").status_code == 405
    assert client.post("/v1/auth/logout").status_code == 204
    assert client.get("/v1/me").status_code == 401
    assert sign_in(client, key) == 200


def test_unknown_fields_and_bad_names_are_refused_by_the_schema(client: TestClient) -> None:
    r = client.post("/v1/auth/register/options", json={"display_name": "", "admin": True})
    assert r.status_code == 422 and r.json()["code"] == "INVALID_INPUT" and len(r.json()["errors"]) == 2


def test_with_your_session_only_the_web_app_changes_anything(client: TestClient) -> None:
    sign_up(client)
    sibling = {"Origin": "https://blog.app.localhost"}
    for method, path, body in (
        ("PUT", "/v1/owner/freeze", {"frozen": True}),
        ("POST", "/v1/devices", {"name": "Pi"}),
        ("POST", "/v1/auth/step-up/options", None),
        ("POST", "/v1/auth/logout", None),
    ):
        r = client.request(method, path, json=body, headers=sibling)
        assert (r.status_code, r.json()["code"]) == (403, "ORIGIN"), path
    assert client.get("/v1/owner", headers=sibling).json()["frozen"] is False
    assert client.put("/v1/owner/freeze", json={"frozen": True}, headers={"Origin": ORIGIN}).status_code == 200
    docs = {"Origin": "http://localhost:8000"}
    assert client.post("/v1/devices", json={"name": "Pi"}, headers=docs).status_code == 201
    assert client.post("/v1/auth/logout").status_code == 204
