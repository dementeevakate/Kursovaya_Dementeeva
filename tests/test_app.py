import pytest
flask = pytest.importorskip("flask")
from app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-secret",
        "DATABASE": str(tmp_path / "test.db"),
    })
    with app.app_context():
        app.init_db()
    with app.test_client() as client:
        yield client


def csrf(client):
    with client.session_transaction() as session:
        return session["csrf_token"]


def test_new_game_page_and_create(client):
    response = client.get("/games/new")
    assert response.status_code == 200
    response = client.post("/games/new", data={
        "csrf_token": csrf(client), "name": "Тестовая игра", "scenario": "shortage",
        "money": "1000,00", "fixed": "0,00"
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Тестовая игра" in response.get_data(as_text=True)


def test_csrf_required(client):
    response = client.post("/games/new", data={"name": "без токена"})
    assert response.status_code == 400


def test_seed_is_idempotent(client):
    with client.application.app_context():
        client.application.seed_demo_data()
        client.application.seed_demo_data()
        from flask import current_app
        import sqlite3
        db = sqlite3.connect(current_app.config["DATABASE"])
        assert db.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 2
        db.close()
