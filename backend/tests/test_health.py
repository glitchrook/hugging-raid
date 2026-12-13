"""GET /api/health: liveness, the version, and the documented schema."""

from fastapi.testclient import TestClient

import hugging_raid
from hugging_raid.main import app


def test_health_answers_ok_with_the_version() -> None:
    client = TestClient(app)

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok", "version": hugging_raid.__version__}


def test_head_answers_like_get_with_the_same_headers_and_no_body() -> None:
    # RFC 9110, section 9.3.2: HEAD is GET without the message body. The
    # application lends every GET route under /api/ to HEAD, so a liveness
    # probe gets the same status and headers, and no body.
    client = TestClient(app)

    head = client.head("/api/health")
    get = client.get("/api/health")

    assert head.status_code == get.status_code
    assert head.headers["content-type"] == get.headers["content-type"]
    assert head.headers["content-length"] == get.headers["content-length"]
    assert head.content == b""


def test_health_is_typed_in_the_openapi_schema() -> None:
    schema = app.openapi()
    operation = schema["paths"]["/api/health"]["get"]

    reference = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert reference == "#/components/schemas/HealthResponse"
    properties = schema["components"]["schemas"]["HealthResponse"]["properties"]
    assert set(properties) == {"status", "version"}


def test_the_module_level_app_serves_the_api() -> None:
    # The contract with the entrypoint: uvicorn serves hugging_raid.main:app.
    assert "/api/health" in app.openapi()["paths"]
    assert TestClient(app).get("/api/health").status_code == 200
