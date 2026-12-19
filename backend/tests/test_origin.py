import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.headers import ApiHeaders
from app.core.origin import SameOriginGuard


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.add_middleware(SameOriginGuard, allowed_hosts={"localhost", "::1"})

    @app.get("/thing")
    def read() -> str:
        return "ok"

    @app.post("/thing")
    def change() -> str:
        return "changed"

    return TestClient(app, base_url="http://localhost:8000")


def test_unknown_host_is_refused_even_for_reads(client: TestClient) -> None:
    assert client.get("/thing", headers={"Host": "evil.example:8000"}).status_code == 400
    assert client.get("/thing", headers={"Host": "[::1]:8000"}).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "http://evil.example"},
        {"Origin": "http://localhost:5173"},
        {"Origin": "null"},
    ],
)
def test_state_changing_requests_from_another_origin_are_refused(
    client: TestClient, headers: dict[str, str]
) -> None:
    assert client.post("/thing", headers=headers).status_code == 403
    assert client.get("/thing", headers=headers).status_code == 200  # reads are not state-changing


@pytest.mark.parametrize(
    "headers",
    [{}, {"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost:8000"}, {"Sec-Fetch-Site": "none"}],
)
def test_same_origin_and_non_browser_requests_are_allowed(
    client: TestClient, headers: dict[str, str]
) -> None:
    assert client.post("/thing", headers=headers).status_code == 200


def test_trusted_hosts_include_the_oauth_redirect_host_and_extras() -> None:
    settings = Settings(
        encryption_key=SecretStr("k"),
        database_url="x",
        google_redirect_uri="https://arthascope.lan/api/gmail/callback",
        allowed_hosts=" nas.local, ",
    )
    assert settings.trusted_hosts == {"localhost", "127.0.0.1", "::1", "arthascope.lan", "nas.local"}


def test_database_url_is_built_from_parts_with_an_escaped_password() -> None:
    settings = Settings(
        encryption_key=SecretStr("k"),
        database_url="",
        db_host="db",
        db_user="app",
        db_password=SecretStr("p@ss/w:rd%"),
    )
    url = make_url(settings.database_url)
    assert (url.host, url.username, url.password, url.database) == ("db", "app", "p@ss/w:rd%", "arthascope")


def test_api_responses_are_not_cacheable_and_carry_security_headers() -> None:
    app = FastAPI()
    app.add_middleware(SameOriginGuard, allowed_hosts={"localhost"})
    app.add_middleware(ApiHeaders)

    @app.get("/api/thing")
    def api() -> str:
        return "ok"

    @app.get("/other")
    def other() -> str:
        return "ok"

    client = TestClient(app, base_url="http://localhost:8000")
    expected = {
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
        "referrer-policy": "no-referrer",
    }
    assert expected.items() <= client.get("/api/thing").headers.items()
    # Refusals by the guard carry them too.
    refused = client.get("/api/thing", headers={"Host": "evil.example"})
    assert refused.status_code == 400
    assert expected.items() <= refused.headers.items()
    assert "cache-control" not in client.get("/other").headers


def test_api_docs_are_off_unless_enabled() -> None:
    from app.main import create_app

    off = create_app(Settings(encryption_key=SecretStr("k"), database_url="x"))
    on = create_app(Settings(encryption_key=SecretStr("k"), database_url="x", enable_docs=True))
    assert (off.docs_url, off.redoc_url, off.openapi_url) == (None, None, None)
    assert (on.docs_url, on.redoc_url, on.openapi_url) == ("/docs", "/redoc", "/openapi.json")


def test_log_level_is_case_insensitive_and_checked() -> None:
    assert Settings(encryption_key=SecretStr("k"), database_url="x", log_level="debug").log_level == "DEBUG"
    with pytest.raises(ValueError, match="log_level"):
        Settings(encryption_key=SecretStr("k"), database_url="x", log_level="verbose")
