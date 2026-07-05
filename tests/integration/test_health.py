from fastapi.testclient import TestClient

from gtm_research_agent.main import create_app


client = TestClient(create_app())


def test_health_returns_ok():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
