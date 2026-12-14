from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_token
from app.models.user import PasswordResetToken, User


def _register(
    client: TestClient,
    *,
    full_name: str = "Aarav Sharma",
    email: str = "aarav@example.com",
    password: str = "NotesPass123",
    confirm_password: str | None = None,
):
    return client.post(
        "/api/auth/register",
        json={
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": confirm_password if confirm_password is not None else password,
        },
    )


def _login(client: TestClient, *, email: str, password: str):
    return client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )


def test_register_hashes_password_with_argon2_and_normalizes_email(
    client: TestClient, db_session: Session
) -> None:
    res = _register(client, email="  Aarav.User@Example.COM  ")
    assert res.status_code == 201
    data = res.json()
    assert data["user"]["email"] == "aarav.user@example.com"
    assert "password" not in data["user"]
    assert "password_hash" not in data["user"]

    db_user = db_session.scalar(
        select(User).where(User.email == "aarav.user@example.com")
    )
    assert db_user is not None
    assert db_user.password_hash != "NotesPass123"
    assert db_user.password_hash.startswith("$argon2id$")


def test_register_validation_and_duplicate_email(client: TestClient) -> None:
    mismatch = _register(client, password="NotesPass123", confirm_password="OtherPass123")
    assert mismatch.status_code == 422

    weak = _register(client, password="passwordonly")
    assert weak.status_code == 422

    first = _register(client, email="dup@example.com")
    assert first.status_code == 201

    duplicate = _register(client, email="DUP@example.com")
    assert duplicate.status_code == 409


def test_login_invalid_credentials_and_protected_routes(client: TestClient) -> None:
    _register(client, email="student@example.com", password="Password123")

    bad_pw = _login(client, email="student@example.com", password="WrongPassword1")
    assert bad_pw.status_code == 401

    unknown = _login(client, email="missing@example.com", password="Password123")
    assert unknown.status_code == 401

    # Unauthenticated access blocked
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/users/me").status_code == 401

    # Tampered JWT blocked
    assert (
        client.get(
            "/api/auth/me",
            headers={"Authorization": "Bearer invalid.jwt.token"},
        ).status_code
        == 401
    )

    ok = _login(client, email="student@example.com", password="Password123")
    assert ok.status_code == 200
    token = ok.json()["access_token"]

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "student@example.com"


def test_expired_jwt_is_rejected(client: TestClient, db_session: Session) -> None:
    _register(client, email="exp@example.com", password="Password123")
    user = db_session.scalar(select(User).where(User.email == "exp@example.com"))
    assert user is not None

    expired_token = create_access_token(
        user_id=user.id,
        email=user.email,
        token_version=user.token_version,
        expires_minutes=-5,
    )
    res = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert res.status_code == 401


def test_logout_invalidates_active_jwt(client: TestClient) -> None:
    _register(client, email="logout@example.com", password="Password123")
    token = _login(client, email="logout@example.com", password="Password123").json()[
        "access_token"
    ]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/auth/me", headers=headers).status_code == 200
    logout_res = client.post("/api/auth/logout", headers=headers)
    assert logout_res.status_code == 200

    # Reusing the logged-out JWT must fail
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_forgot_and_reset_password_flow(
    client: TestClient, db_session: Session
) -> None:
    _register(client, email="reset@example.com", password="OldPassword1")
    old_token = _login(client, email="reset@example.com", password="OldPassword1").json()[
        "access_token"
    ]

    # Nonexistent email still returns 200 without creating any token
    unknown_res = client.post(
        "/api/auth/forgot-password", json={"email": "nobody@example.com"}
    )
    assert unknown_res.status_code == 200
    assert unknown_res.json()["dev_reset_link"] is None

    forgot_res = client.post(
        "/api/auth/forgot-password", json={"email": "reset@example.com"}
    )
    assert forgot_res.status_code == 200
    dev_link = forgot_res.json()["dev_reset_link"]
    assert dev_link is not None
    raw_token = dev_link.split("token=")[-1]

    # Raw token is NOT stored directly in DB; only its SHA-256 hash is stored
    token_row = db_session.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_token(raw_token)
        )
    )
    assert token_row is not None
    assert token_row.token_hash != raw_token
    assert token_row.used_at is None

    # Consume token
    reset_res = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "new_password": "NewPassword2",
            "confirm_password": "NewPassword2",
        },
    )
    assert reset_res.status_code == 200

    # Single-use: second attempt fails
    reuse_res = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "new_password": "AnotherPass3",
            "confirm_password": "AnotherPass3",
        },
    )
    assert reuse_res.status_code == 400

    # Old JWT invalidated after reset
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code
        == 401
    )

    # Old password fails, new password succeeds
    assert _login(client, email="reset@example.com", password="OldPassword1").status_code == 401
    assert _login(client, email="reset@example.com", password="NewPassword2").status_code == 200


def test_expired_reset_token_rejected(
    client: TestClient, db_session: Session
) -> None:
    _register(client, email="expreset@example.com", password="Password123")
    forgot_res = client.post(
        "/api/auth/forgot-password", json={"email": "expreset@example.com"}
    )
    raw_token = forgot_res.json()["dev_reset_link"].split("token=")[-1]

    token_row = db_session.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_token(raw_token)
        )
    )
    assert token_row is not None
    token_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    res = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "new_password": "NewPassword2",
            "confirm_password": "NewPassword2",
        },
    )
    assert res.status_code == 400


def test_settings_profile_and_change_password(client: TestClient) -> None:
    _register(client, full_name="Meera Patel", email="meera@example.com", password="Password123")
    token = _login(client, email="meera@example.com", password="Password123").json()[
        "access_token"
    ]
    headers = {"Authorization": f"Bearer {token}"}

    # Update profile & current semester
    patch_res = client.patch(
        "/api/users/me",
        headers=headers,
        json={"full_name": "Meera K. Patel", "current_semester": "Semester 5 — Fall 2026"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["full_name"] == "Meera K. Patel"
    assert patch_res.json()["current_semester"] == "Semester 5 — Fall 2026"

    # Reject extra untrusted fields
    extra_res = client.patch(
        "/api/users/me",
        headers=headers,
        json={"id": "00000000-0000-0000-0000-000000000001"},
    )
    assert extra_res.status_code == 422

    # Wrong current password rejected
    wrong_cp = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={
            "current_password": "WrongPassword1",
            "new_password": "UpdatedPass2",
            "confirm_password": "UpdatedPass2",
        },
    )
    assert wrong_cp.status_code == 400

    # Correct password change returns new token & invalidates old token
    ok_cp = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={
            "current_password": "Password123",
            "new_password": "UpdatedPass2",
            "confirm_password": "UpdatedPass2",
        },
    )
    assert ok_cp.status_code == 200
    new_token = ok_cp.json()["access_token"]
    assert new_token != token

    assert client.get("/api/users/me", headers=headers).status_code == 401
    assert (
        client.get(
            "/api/users/me", headers={"Authorization": f"Bearer {new_token}"}
        ).status_code
        == 200
    )
