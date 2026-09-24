from fastapi.testclient import TestClient
from level3_sandbox.main import app

client = TestClient(app)

def test_login_success():
    response = client.post(
        "/token",
        data={"username": "admin", "password": "secret"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"

def test_login_failure():
    response = client.post(
        "/token",
        data={"username": "admin", "password": "wrongpassword"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect username or password"

def test_read_users_me_success():
    # Login to get token
    response = client.post(
        "/token",
        data={"username": "admin", "password": "secret"},
    )
    token = response.json()["access_token"]

    # Access protected endpoint
    response = client.get(
        "/users/me/",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json() == {"username": "admin"}

def test_read_users_me_unauthorized():
    response = client.get("/users/me/")
    assert response.status_code == 401
    assert response.json()["detail"] == "Not authenticated"
