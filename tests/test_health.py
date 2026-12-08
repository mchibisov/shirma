from shirma import create_app


def test_health():
    response = create_app().test_client().get("/health")

    assert response.status_code == 200
    assert response.json == {"status": "ok"}
