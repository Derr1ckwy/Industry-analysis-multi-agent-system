from fastapi.testclient import TestClient


def test_health_check_reports_database_status(client: TestClient) -> None:
    response = client.get("/api/health", headers={"X-Request-ID": "health-test"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "health-test"
    assert response.json() == {
        "status": "ok",
        "version": "0.12.0",
        "environment": "test",
        "database": "ok",
        "schema_version": "0004_topic_metrics",
    }
