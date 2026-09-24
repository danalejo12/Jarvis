import os

SANDBOX_DIR = "level3_sandbox"

test_code = '''import pytest
from fastapi.testclient import TestClient
from app import app, fake_users_db

client = TestClient(app)

def setup_function():
    fake_users_db.clear()

def test_register_and_login():
    response = client.post(
        "/register",
        json={"username": "testuser", "email": "test@example.com", "password": "securepassword"}
    )
    assert response.status_code == 201
    data = response.json()
    assert data["username"] == "testuser"
    assert data["email"] == "test@example.com"

    # Login
    response = client.post(
        "/token",
        data={"username": "testuser", "password": "securepassword"}
    )
    assert response.status_code == 200
    token_data = response.json()
    assert "access_token" in token_data
    assert token_data["token_type"] == "bearer"

def test_protected_route_unauthorized():
    response = client.get("/users/me")
    assert response.status_code == 401

def test_protected_route_authorized():
    client.post(
        "/register",
        json={"username": "testuser2", "email": "test2@example.com", "password": "securepassword"}
    )
    login_res = client.post(
        "/token",
        data={"username": "testuser2", "password": "securepassword"}
    )
    token = login_res.json()["access_token"]

    response = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert response.json()["username"] == "testuser2"

def test_create_item_deliberate_bug():
    # Inyección de error controlado / prueba de fallo intencional
    # Vamos a probar un endpoint con un fallo deliberado que introduciremos luego o validaremos.
    client.post(
        "/register",
        json={"username": "itemuser", "email": "item@example.com", "password": "password123"}
    )
    token = client.post(
        "/token",
        data={"username": "itemuser", "password": "password123"}
    ).json()["access_token"]

    # Intentar crear item con precio negativo (debe fallar con 400 controlado)
    response = client.post(
        "/items/",
        json={"name": "Broken Item", "price": -10.0},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Price cannot be negative"
'''

with open(os.path.join(SANDBOX_DIR, "tests", "test_app.py"), "w", encoding="utf-8") as f:
    f.write(test_code)

print("Tests unitarios creados en level3_sandbox/tests/test_app.py")
