import pytest
from faker import Faker

from app.models import User
from app.security import (
    JWT_AUDIENCE_APP,
    JWT_AUDIENCE_INTERNAL,
    generate_jwt_token,
    hash_password,
)

fake = Faker()


async def _create_user(
    session_factory,
    *,
    password: str = "testpassword123",
    is_admin: bool = False,
    is_active: bool = True,
) -> User:
    async with session_factory() as db:
        user = User(
            first_name=fake.first_name(),
            last_name=fake.last_name(),
            email=fake.email().lower(),
            password=hash_password(password),
            is_admin=is_admin,
            is_active=is_active,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


@pytest.mark.asyncio
async def test_internal_health_healthy(async_client):
    response = await async_client.get("/internal/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


@pytest.mark.asyncio
async def test_internal_auth_admin_success(async_client, session_factory):
    password = "adminpassword123"
    admin = await _create_user(session_factory, password=password, is_admin=True)

    response = await async_client.post(
        "/internal/auth", json={"email": admin.email, "password": password}
    )
    assert response.status_code == 200
    assert "access_token" in response.json()
    assert "internal_access_token" in response.cookies


@pytest.mark.asyncio
async def test_internal_auth_non_admin_rejected(async_client, session_factory):
    password = "userpassword123"
    user = await _create_user(session_factory, password=password, is_admin=False)

    response = await async_client.post(
        "/internal/auth", json={"email": user.email, "password": password}
    )
    assert response.status_code == 401
    assert response.json()["detail"][0]["type"] == "invalid_credentials"


@pytest.mark.asyncio
async def test_audience_isolation_between_app_and_internal(
    async_client, session_factory
):
    admin = await _create_user(session_factory, is_admin=True)

    app_token = generate_jwt_token(
        {"sub": str(admin.id), "ver": admin.token_version}, audience=JWT_AUDIENCE_APP
    )
    internal_token = generate_jwt_token(
        {"sub": str(admin.id), "ver": admin.token_version},
        audience=JWT_AUDIENCE_INTERNAL,
    )

    # App token must be rejected on /internal even for an admin
    res_app_on_internal = await async_client.get(
        "/internal/users/self", headers={"Access-Token": f"Bearer {app_token}"}
    )
    assert res_app_on_internal.status_code == 401

    # Internal token must be rejected on /app
    res_internal_on_app = await async_client.get(
        "/app/users/self", headers={"Access-Token": f"Bearer {internal_token}"}
    )
    assert res_internal_on_app.status_code == 401


@pytest.mark.asyncio
async def test_internal_non_admin_with_internal_token_gets_403(
    async_client, session_factory
):
    user = await _create_user(session_factory, is_admin=False)
    token = generate_jwt_token(
        {"sub": str(user.id), "ver": user.token_version},
        audience=JWT_AUDIENCE_INTERNAL,
    )

    response = await async_client.get(
        "/internal/users/self", headers={"Access-Token": f"Bearer {token}"}
    )
    assert response.status_code == 403
    assert response.json()["detail"][0]["type"] == "admin_required"


@pytest.mark.asyncio
async def test_internal_users_crud_and_self_guards(async_client, session_factory):
    admin = await _create_user(session_factory, is_admin=True)
    token = generate_jwt_token(
        {"sub": str(admin.id), "ver": admin.token_version},
        audience=JWT_AUDIENCE_INTERNAL,
    )
    headers = {"Access-Token": f"Bearer {token}"}

    # Create user
    new_email = fake.email().lower()
    create_res = await async_client.post(
        "/internal/users",
        headers=headers,
        json={
            "first_name": "Jane",
            "last_name": "Doe",
            "email": new_email,
            "password": "password123",
            "is_admin": False,
            "is_active": True,
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["email"] == new_email

    # Duplicate email returns 409 Conflict
    dup_res = await async_client.post(
        "/internal/users",
        headers=headers,
        json={
            "first_name": "Jane",
            "last_name": "Dup",
            "email": new_email.upper(),
            "password": "password123",
        },
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["detail"][0]["loc"] == ["body", "email"]

    # List users returns both admin and created user
    list_res = await async_client.get(
        "/internal/users?limit=20&offset=0", headers=headers
    )
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 2

    # Patch user
    patch_res = await async_client.patch(
        f"/internal/users/{created['id']}",
        headers=headers,
        json={"last_name": "Smith"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["last_name"] == "Smith"

    # Admin cannot demote, deactivate, or delete themselves
    demote_res = await async_client.patch(
        f"/internal/users/{admin.id}", headers=headers, json={"is_admin": False}
    )
    assert demote_res.status_code == 400

    deactivate_res = await async_client.patch(
        f"/internal/users/{admin.id}", headers=headers, json={"is_active": False}
    )
    assert deactivate_res.status_code == 400

    self_delete_res = await async_client.delete(
        f"/internal/users/{admin.id}", headers=headers
    )
    assert self_delete_res.status_code == 400

    # Delete other user succeeds
    delete_res = await async_client.delete(
        f"/internal/users/{created['id']}", headers=headers
    )
    assert delete_res.status_code == 204


@pytest.mark.asyncio
async def test_change_password_revokes_existing_tokens(async_client, session_factory):
    admin = await _create_user(session_factory, is_admin=True)
    target = await _create_user(session_factory, is_admin=False)

    admin_headers = {
        "Access-Token": f"Bearer {generate_jwt_token({'sub': str(admin.id), 'ver': admin.token_version}, audience=JWT_AUDIENCE_INTERNAL)}"
    }
    target_headers = {
        "Access-Token": f"Bearer {generate_jwt_token({'sub': str(target.id), 'ver': target.token_version}, audience=JWT_AUDIENCE_APP)}"
    }

    # Target token works before password change
    before = await async_client.get("/app/users/self", headers=target_headers)
    assert before.status_code == 200

    # Admin changes target's password
    change_res = await async_client.post(
        f"/internal/users/{target.id}/change-password",
        headers=admin_headers,
        json={"password": "newpassword123"},
    )
    assert change_res.status_code == 204

    # Previous token is now revoked because token_version bumped
    after = await async_client.get("/app/users/self", headers=target_headers)
    assert after.status_code == 401
