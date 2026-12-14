import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import get_owned_file, get_owned_pdf, get_owned_subject
from app.models import GeneratedPDF, Share, Subject, UploadedFile, User


def _create_user_via_api(client: TestClient, name: str, email: str, password: str) -> str:
    res = client.post(
        "/api/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert res.status_code == 201
    login_res = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert login_res.status_code == 200
    return login_res.json()["access_token"]


def test_all_schema_tables_created(db_session: Session) -> None:
    inspector = inspect(db_session.get_bind())
    tables = set(inspector.get_table_names())
    assert {
        "users",
        "password_reset_tokens",
        "subjects",
        "uploaded_files",
        "generated_pdfs",
        "shares",
    }.issubset(tables)


def test_cross_user_profile_isolation(client: TestClient) -> None:
    token_a = _create_user_via_api(client, "User A", "usera@example.com", "Password123")
    token_b = _create_user_via_api(client, "User B", "userb@example.com", "Password123")

    client.patch(
        "/api/users/me",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"current_semester": "Sem 1"},
    )
    client.patch(
        "/api/users/me",
        headers={"Authorization": f"Bearer {token_b}"},
        json={"current_semester": "Sem 8"},
    )

    me_a = client.get(
        "/api/users/me", headers={"Authorization": f"Bearer {token_a}"}
    ).json()
    me_b = client.get(
        "/api/users/me", headers={"Authorization": f"Bearer {token_b}"}
    ).json()

    assert me_a["email"] == "usera@example.com"
    assert me_a["current_semester"] == "Sem 1"
    assert me_b["email"] == "userb@example.com"
    assert me_b["current_semester"] == "Sem 8"


def test_ownership_guards_block_cross_user_access(
    client: TestClient, db_session: Session
) -> None:
    _create_user_via_api(client, "Owner", "owner@example.com", "Password123")
    _create_user_via_api(client, "Other", "other@example.com", "Password123")

    owner = db_session.scalar(select(User).where(User.email == "owner@example.com"))
    other = db_session.scalar(select(User).where(User.email == "other@example.com"))
    assert owner is not None and other is not None

    subject = Subject(user_id=owner.id, name="Artificial Intelligence")
    db_session.add(subject)
    db_session.flush()

    uploaded = UploadedFile(
        user_id=owner.id,
        subject_id=subject.id,
        original_filename="lecture1.png",
        storage_path=f"{owner.id}/{subject.id}/lecture1.png",
        file_type="png",
        mime_type="image/png",
        file_size_bytes=1024,
        sha256_hash="a" * 64,
    )
    pdf = GeneratedPDF(
        user_id=owner.id,
        subject_id=subject.id,
        filename="AI_Notes.pdf",
        storage_path=f"{owner.id}/{subject.id}/AI_Notes.pdf",
        page_count=1,
        file_size_bytes=2048,
        source_file_count=1,
        status="ready",
    )
    db_session.add_all([uploaded, pdf])
    db_session.commit()

    # Owner succeeds
    assert get_owned_subject(db_session, subject.id, owner).id == subject.id
    assert get_owned_file(db_session, uploaded.id, owner).id == uploaded.id
    assert get_owned_pdf(db_session, pdf.id, owner).id == pdf.id

    # Other user is blocked with 403 Forbidden
    with pytest.raises(HTTPException) as exc_subj:
        get_owned_subject(db_session, subject.id, other)
    assert exc_subj.value.status_code == 403

    with pytest.raises(HTTPException) as exc_file:
        get_owned_file(db_session, uploaded.id, other)
    assert exc_file.value.status_code == 403

    with pytest.raises(HTTPException) as exc_pdf:
        get_owned_pdf(db_session, pdf.id, other)
    assert exc_pdf.value.status_code == 403

    # Nonexistent ID returns 404
    with pytest.raises(HTTPException) as exc_missing:
        get_owned_subject(db_session, uuid.uuid4(), owner)
    assert exc_missing.value.status_code == 404


def test_share_constraints_and_cascading_delete(
    client: TestClient, db_session: Session
) -> None:
    _create_user_via_api(client, "Alice", "alice@example.com", "Password123")
    _create_user_via_api(client, "Bob", "bob@example.com", "Password123")

    alice = db_session.scalar(select(User).where(User.email == "alice@example.com"))
    bob = db_session.scalar(select(User).where(User.email == "bob@example.com"))
    assert alice is not None and bob is not None

    subject = Subject(user_id=alice.id, name="DBMS")
    db_session.add(subject)
    db_session.flush()

    # Cannot share with self
    self_share = Share(
        owner_id=alice.id,
        recipient_id=alice.id,
        resource_type="subject",
        subject_id=subject.id,
    )
    db_session.add(self_share)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Valid share succeeds, deleting subject cascades to share
    subject = Subject(user_id=alice.id, name="DBMS")
    db_session.add(subject)
    db_session.flush()
    valid_share = Share(
        owner_id=alice.id,
        recipient_id=bob.id,
        resource_type="subject",
        subject_id=subject.id,
    )
    db_session.add(valid_share)
    db_session.commit()
    share_id = valid_share.id

    db_session.delete(subject)
    db_session.commit()
    assert db_session.get(Share, share_id) is None
