from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GeneratedPDF, Subject, UploadedFile, User


def _register_and_login(
    client: TestClient, *, name: str, email: str, password: str = "Password123"
) -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert reg.status_code == 201
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_subjects_and_dashboard_require_authentication(client: TestClient) -> None:
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/subjects").status_code == 401
    assert client.post("/api/subjects", json={"name": "AI"}).status_code == 401


def test_subject_crud_and_case_insensitive_duplicate_check(
    client: TestClient,
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="alice@example.com")
    headers_b = _register_and_login(client, name="Bob", email="bob@example.com")

    # Reject blank name and untrusted user_id field
    assert (
        client.post("/api/subjects", headers=headers_a, json={"name": "   "}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/subjects",
            headers=headers_a,
            json={"name": "DBMS", "user_id": str(uuid.uuid4())},
        ).status_code
        == 422
    )

    # Create subject
    created = client.post(
        "/api/subjects",
        headers=headers_a,
        json={
            "name": "  Artificial Intelligence  ",
            "code": "CS-501",
            "description": "Search, logic, and ML fundamentals",
        },
    )
    assert created.status_code == 201
    subj = created.json()
    assert subj["name"] == "Artificial Intelligence"
    assert subj["code"] == "CS-501"
    assert subj["description"] == "Search, logic, and ML fundamentals"
    assert subj["file_count"] == 0
    assert subj["pdf_count"] == 0

    # Duplicate check is case-insensitive for the same user
    dup = client.post(
        "/api/subjects",
        headers=headers_a,
        json={"name": "artificial intelligence"},
    )
    assert dup.status_code == 409

    # Different user CAN create a subject with the same name
    bob_subj = client.post(
        "/api/subjects",
        headers=headers_b,
        json={"name": "Artificial Intelligence"},
    )
    assert bob_subj.status_code == 201

    # Create second subject for Alice & test rename collision
    second = client.post(
        "/api/subjects",
        headers=headers_a,
        json={"name": "dbms"},
    )
    assert second.status_code == 201
    second_id = second.json()["id"]

    # Cannot rename 'dbms' to 'ARTIFICIAL INTELLIGENCE'
    rename_conflict = client.patch(
        f"/api/subjects/{second_id}",
        headers=headers_a,
        json={"name": "ARTIFICIAL INTELLIGENCE"},
    )
    assert rename_conflict.status_code == 409

    # Can update casing/description on the same subject
    updated = client.patch(
        f"/api/subjects/{second_id}",
        headers=headers_a,
        json={"name": "DBMS", "description": "Relational algebra and indexing"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "DBMS"
    assert updated.json()["description"] == "Relational algebra and indexing"

    # Detail endpoint
    detail = client.get(f"/api/subjects/{second_id}", headers=headers_a)
    assert detail.status_code == 200
    assert detail.json()["files"] == []
    assert detail.json()["generated_pdf"] is None

    # Delete subject
    deleted = client.delete(f"/api/subjects/{second_id}", headers=headers_a)
    assert deleted.status_code == 200
    assert client.get(f"/api/subjects/{second_id}", headers=headers_a).status_code == 404


def test_cross_user_subject_isolation(client: TestClient) -> None:
    headers_a = _register_and_login(client, name="Alice", email="a_iso@example.com")
    headers_b = _register_and_login(client, name="Bob", email="b_iso@example.com")

    subj_a = client.post(
        "/api/subjects", headers=headers_a, json={"name": "Operating Systems"}
    ).json()
    subj_a_id = subj_a["id"]

    # Bob cannot see Alice's subject in list or dashboard
    assert client.get("/api/subjects", headers=headers_b).json() == []
    bob_dash = client.get("/api/dashboard", headers=headers_b).json()
    assert bob_dash["total_subjects"] == 0

    # Bob cannot read, update, or delete Alice's subject
    assert client.get(f"/api/subjects/{subj_a_id}", headers=headers_b).status_code == 403
    assert (
        client.patch(
            f"/api/subjects/{subj_a_id}", headers=headers_b, json={"name": "Hacked"}
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/subjects/{subj_a_id}", headers=headers_b).status_code == 403
    )


def test_subject_sorting_search_and_live_dashboard_counts(
    client: TestClient, db_session: Session
) -> None:
    headers = _register_and_login(client, name="Meera", email="meera_dash@example.com")
    client.patch(
        "/api/users/me",
        headers=headers,
        json={"current_semester": "Semester 6"},
    )

    s_math = client.post(
        "/api/subjects", headers=headers, json={"name": "Mathematics"}
    ).json()
    s_ai = client.post(
        "/api/subjects", headers=headers, json={"name": "Algorithms"}
    ).json()

    # Make Algorithms older and Mathematics newer to test sorting deterministically
    now = datetime.now(timezone.utc)
    db_math = db_session.get(Subject, uuid.UUID(s_math["id"]))
    db_ai = db_session.get(Subject, uuid.UUID(s_ai["id"]))
    user = db_session.scalar(select(User).where(User.email == "meera_dash@example.com"))
    assert db_math is not None and db_ai is not None and user is not None

    db_ai.updated_at = now - timedelta(days=2)
    db_math.updated_at = now - timedelta(hours=1)

    # Seed real UploadedFile and GeneratedPDF rows to verify aggregate counts
    file_row = UploadedFile(
        user_id=user.id,
        subject_id=db_math.id,
        original_filename="unit1.png",
        storage_path=f"{user.id}/{db_math.id}/unit1.png",
        file_type="png",
        mime_type="image/png",
        file_size_bytes=2048,
        sha256_hash="1" * 64,
    )
    ready_pdf = GeneratedPDF(
        user_id=user.id,
        subject_id=db_math.id,
        filename="Mathematics_Notes.pdf",
        storage_path=f"{user.id}/{db_math.id}/Mathematics_Notes.pdf",
        page_count=4,
        file_size_bytes=12000,
        source_file_count=1,
        status="ready",
        last_generated_at=now,
    )
    pending_pdf = GeneratedPDF(
        user_id=user.id,
        subject_id=db_ai.id,
        filename="Algorithms_Notes.pdf",
        storage_path=f"{user.id}/{db_ai.id}/Algorithms_Notes.pdf",
        page_count=0,
        file_size_bytes=0,
        source_file_count=0,
        status="pending",
    )
    db_session.add_all([file_row, ready_pdf, pending_pdf])
    db_session.commit()

    # Alphabetical sort
    alpha = client.get("/api/subjects?sort=alphabetical", headers=headers).json()
    assert [s["name"] for s in alpha] == ["Algorithms", "Mathematics"]

    # Recent sort
    recent = client.get("/api/subjects?sort=recent", headers=headers).json()
    assert [s["name"] for s in recent] == ["Mathematics", "Algorithms"]
    assert recent[0]["file_count"] == 1
    assert recent[0]["pdf_count"] == 1
    assert recent[1]["pdf_count"] == 0

    # Search filter
    filtered = client.get("/api/subjects?search=algo", headers=headers).json()
    assert [s["name"] for s in filtered] == ["Algorithms"]

    # Dashboard summary counts & recent items
    dash = client.get("/api/dashboard", headers=headers).json()
    assert dash["user_full_name"] == "Meera"
    assert dash["current_semester"] == "Semester 6"
    assert dash["total_subjects"] == 2
    assert dash["total_uploaded_files"] == 1
    assert dash["total_generated_pdfs"] == 1
    assert [s["name"] for s in dash["recent_subjects"]] == ["Mathematics", "Algorithms"]
    assert len(dash["recent_files"]) == 1
    assert dash["recent_files"][0]["original_filename"] == "unit1.png"
    assert dash["recent_files"][0]["subject_name"] == "Mathematics"
