from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint_responds() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        payload = response.json()
        assert "status" in payload
        assert "database" in payload


def test_protected_lead_transition_requires_auth() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/leads/00000000-0000-0000-0000-000000000001/transition",
            json={"expected_version": 1, "target_state": "SUPPRESSED"},
        )
        assert response.status_code in (401, 403)


def test_protected_seo_document_requires_auth() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/seo/document",
            json={
                "tenant_id": "00000000-0000-0000-0000-000000000001",
                "tenant_slug": "apex-automation",
                "locale_slug": "regional-hub",
                "service_slug": "workflow-automation",
            },
        )
        assert response.status_code in (401, 403)