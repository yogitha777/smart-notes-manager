import io
import uuid

from fastapi.testclient import TestClient
from PIL import Image
import pymupdf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Share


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
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _create_subject(client: TestClient, headers: dict[str, str], name: str) -> str:
    res = client.post("/api/subjects", headers=headers, json={"name": name})
    assert res.status_code == 201
    return res.json()["id"]


def _make_png_bytes(color: str = "blue") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_pdf_bytes(text: str = "Lecture") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _upload_file(
    client: TestClient,
    headers: dict[str, str],
    subject_id: str,
    filename: str,
    content: bytes,
    mime: str,
) -> str:
    res = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", (filename, content, mime))],
    )
    assert res.status_code == 201
    return res.json()["results"][0]["file"]["id"]


def test_user_search_privacy_and_validation(client: TestClient) -> None:
    headers_a = _register_and_login(client, name="Alice", email="alice.search@example.com")
    _register_and_login(client, name="Bob", email="bob.recipient@example.com")

    # Requires authentication
    assert client.get("/api/users/search?email=bob.recipient@example.com").status_code == 401

    # Partial, too-short, and invalid queries are rejected
    assert client.get("/api/users/search?email=bo", headers=headers_a).status_code == 422
    assert client.get("/api/users/search?email=bob", headers=headers_a).status_code == 422
    assert client.get("/api/users/search?email=example.com", headers=headers_a).status_code == 422
    assert client.get("/api/users/search?email=%%%", headers=headers_a).status_code == 422

    # Valid-syntax wildcard email still performs exact matching only (returns empty list)
    wildcard_res = client.get("/api/users/search?email=%@example.com", headers=headers_a)
    assert wildcard_res.status_code == 200
    assert wildcard_res.json() == []

    # Exact email match (case-insensitive) finds the single user without leaking sensitive fields
    res = client.get(
        "/api/users/search?email=BOB.Recipient@Example.COM", headers=headers_a
    )
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 1
    assert items[0]["email"] == "bob.recipient@example.com"
    assert items[0]["full_name"] == "Bob"
    assert set(items[0].keys()) == {"id", "full_name", "email"}

    # Searching own exact email returns empty list (self excluded)
    self_res = client.get(
        "/api/users/search?email=alice.search@example.com", headers=headers_a
    )
    assert self_res.status_code == 200
    assert self_res.json() == []

    # Nonexistent valid email returns empty list
    none_res = client.get(
        "/api/users/search?email=nobody_xyz@example.com", headers=headers_a
    )
    assert none_res.status_code == 200
    assert none_res.json() == []


def test_share_validation_self_nonexistent_and_duplicate_prevention(
    client: TestClient,
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="alice.val@example.com")
    _register_and_login(client, name="Bob", email="bob.val@example.com")
    subject_id = _create_subject(client, headers_a, "AI")

    # Nonexistent recipient
    missing_user = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "ghost@example.com",
            "resource_type": "subject",
            "resource_id": subject_id,
        },
    )
    assert missing_user.status_code == 404

    # Self-sharing blocked
    self_share = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "alice.val@example.com",
            "resource_type": "subject",
            "resource_id": subject_id,
        },
    )
    assert self_share.status_code == 400

    # First share succeeds
    ok = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "BOB.val@example.com",
            "resource_type": "subject",
            "resource_id": subject_id,
        },
    )
    assert ok.status_code == 201

    # Duplicate active share prevented
    dup = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "bob.val@example.com",
            "resource_type": "subject",
            "resource_id": subject_id,
        },
    )
    assert dup.status_code == 409


def test_subject_sharing_inheritance_read_only_and_revocation(
    client: TestClient,
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="alice.subj@example.com")
    headers_b = _register_and_login(client, name="Bob", email="bob.subj@example.com")
    headers_c = _register_and_login(client, name="Charlie", email="charlie.subj@example.com")

    # Alice creates two subjects; shares only one
    shared_subj = _create_subject(client, headers_a, "Artificial Intelligence")
    private_subj = _create_subject(client, headers_a, "Private Diary")

    shared_file_id = _upload_file(
        client, headers_a, shared_subj, "ai.png", _make_png_bytes(), "image/png"
    )
    private_file_id = _upload_file(
        client, headers_a, private_subj, "secret.png", _make_png_bytes("red"), "image/png"
    )

    gen_shared = client.post(f"/api/subjects/{shared_subj}/pdf/generate", headers=headers_a)
    assert gen_shared.status_code == 200
    shared_pdf_id = gen_shared.json()["id"]

    # Share shared_subj with Bob
    share_res = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "bob.subj@example.com",
            "resource_type": "subject",
            "resource_id": shared_subj,
        },
    )
    assert share_res.status_code == 201
    share_id = share_res.json()["id"]

    # Bob sees it in Shared With Me, NOT in his own subjects/dashboard/pdfs
    received = client.get("/api/shares/received", headers=headers_b).json()
    assert len(received) == 1
    assert received[0]["resource_type"] == "subject"
    assert received[0]["resource_name"] == "Artificial Intelligence"
    assert received[0]["owner_email"] == "alice.subj@example.com"
    assert client.get("/api/subjects", headers=headers_b).json() == []
    assert client.get("/api/pdfs", headers=headers_b).json() == []

    # Bob can view shared subject, list its files, and preview/download its file & PDF
    detail = client.get(f"/api/subjects/{shared_subj}", headers=headers_b)
    assert detail.status_code == 200
    assert detail.json()["is_owner"] is False
    assert detail.json()["owner_email"] == "alice.subj@example.com"
    assert client.get(f"/api/subjects/{shared_subj}/files", headers=headers_b).status_code == 200
    assert client.get(f"/api/files/{shared_file_id}/content", headers=headers_b).status_code == 200
    assert client.get(f"/api/pdfs/{shared_pdf_id}/content", headers=headers_b).status_code == 200

    # Bob CANNOT access Alice's unrelated private subject/file
    assert client.get(f"/api/subjects/{private_subj}", headers=headers_b).status_code == 403
    assert client.get(f"/api/files/{private_file_id}/content", headers=headers_b).status_code == 403

    # Bob CANNOT mutate, upload to, delete, regenerate PDF, reshare, or revoke
    assert (
        client.patch(
            f"/api/subjects/{shared_subj}", headers=headers_b, json={"name": "Stolen"}
        ).status_code
        == 403
    )
    assert client.delete(f"/api/subjects/{shared_subj}", headers=headers_b).status_code == 403
    assert (
        client.post(
            f"/api/subjects/{shared_subj}/files",
            headers=headers_b,
            files=[("files", ("x.png", _make_png_bytes(), "image/png"))],
        ).status_code
        == 403
    )
    assert client.delete(f"/api/files/{shared_file_id}", headers=headers_b).status_code == 403
    assert (
        client.post(f"/api/subjects/{shared_subj}/pdf/generate", headers=headers_b).status_code
        == 403
    )
    assert (
        client.post(
            "/api/shares",
            headers=headers_b,
            json={
                "recipient_email": "charlie.subj@example.com",
                "resource_type": "subject",
                "resource_id": shared_subj,
            },
        ).status_code
        == 403
    )
    assert client.delete(f"/api/shares/{share_id}", headers=headers_b).status_code == 403

    # Charlie has zero access
    assert client.get("/api/shares/received", headers=headers_c).json() == []
    assert client.get(f"/api/subjects/{shared_subj}", headers=headers_c).status_code == 403
    assert client.get(f"/api/files/{shared_file_id}/content", headers=headers_c).status_code == 403
    assert client.get(f"/api/pdfs/{shared_pdf_id}/content", headers=headers_c).status_code == 403

    # Alice retains full access & revokes Bob's share -> immediately blocks Bob
    assert len(client.get("/api/shares/sent", headers=headers_a).json()) == 1
    assert client.delete(f"/api/shares/{share_id}", headers=headers_a).status_code == 200
    assert client.get("/api/shares/received", headers=headers_b).json() == []
    assert client.get(f"/api/subjects/{shared_subj}", headers=headers_b).status_code == 403
    assert client.get(f"/api/files/{shared_file_id}/content", headers=headers_b).status_code == 403
    assert client.get(f"/api/pdfs/{shared_pdf_id}/content", headers=headers_b).status_code == 403

    # Alice still has full access
    assert client.get(f"/api/subjects/{shared_subj}", headers=headers_a).status_code == 200
    assert client.get(f"/api/pdfs/{shared_pdf_id}/content", headers=headers_a).status_code == 200


def test_individual_pdf_and_file_sharing_do_not_grant_subject_wide_access(
    client: TestClient,
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="alice.gran@example.com")
    headers_b = _register_and_login(client, name="Bob", email="bob.gran@example.com")
    headers_c = _register_and_login(client, name="Charlie", email="charlie.gran@example.com")

    subj_id = _create_subject(client, headers_a, "DBMS")
    file1_id = _upload_file(
        client, headers_a, subj_id, "er_diagram.png", _make_png_bytes(), "image/png"
    )
    file2_id = _upload_file(
        client, headers_a, subj_id, "private_notes.pdf", _make_pdf_bytes("Private"), "application/pdf"
    )
    pdf_id = client.post(f"/api/subjects/{subj_id}/pdf/generate", headers=headers_a).json()["id"]

    # Share ONLY the generated PDF with Bob
    pdf_share = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "bob.gran@example.com",
            "resource_type": "pdf",
            "resource_id": pdf_id,
        },
    )
    assert pdf_share.status_code == 201

    # Bob can download/preview the shared PDF, but CANNOT access the parent subject or individual files
    assert client.get(f"/api/pdfs/{pdf_id}/content", headers=headers_b).status_code == 200
    assert client.get(f"/api/subjects/{subj_id}", headers=headers_b).status_code == 403
    assert client.get(f"/api/subjects/{subj_id}/files", headers=headers_b).status_code == 403
    assert client.get(f"/api/files/{file1_id}/content", headers=headers_b).status_code == 403
    assert client.get(f"/api/files/{file2_id}/content", headers=headers_b).status_code == 403

    # Bob cannot reshare the PDF
    assert (
        client.post(
            "/api/shares",
            headers=headers_b,
            json={
                "recipient_email": "charlie.gran@example.com",
                "resource_type": "pdf",
                "resource_id": pdf_id,
            },
        ).status_code
        == 403
    )

    # Share ONLY file1 with Charlie
    file_share = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "charlie.gran@example.com",
            "resource_type": "file",
            "resource_id": file1_id,
        },
    )
    assert file_share.status_code == 201

    # Charlie can preview/download file1, but CANNOT access file2, the subject, or the consolidated PDF
    assert client.get(f"/api/files/{file1_id}/content", headers=headers_c).status_code == 200
    assert client.get(f"/api/files/{file2_id}/content", headers=headers_c).status_code == 403
    assert client.get(f"/api/subjects/{subj_id}", headers=headers_c).status_code == 403
    assert client.get(f"/api/subjects/{subj_id}/files", headers=headers_c).status_code == 403
    assert client.get(f"/api/pdfs/{pdf_id}/content", headers=headers_c).status_code == 403


def test_deleting_shared_resources_cleans_permissions_and_prevents_stale_access(
    client: TestClient,
    db_session: Session,
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="alice.del@example.com")
    headers_b = _register_and_login(client, name="Bob", email="bob.del@example.com")

    subj_id = _create_subject(client, headers_a, "Networks")
    file_id = _upload_file(
        client, headers_a, subj_id, "tcp.png", _make_png_bytes(), "image/png"
    )
    pdf_id = client.post(f"/api/subjects/{subj_id}/pdf/generate", headers=headers_a).json()["id"]

    # Share file, PDF, and subject with Bob
    for r_type, r_id in [("file", file_id), ("pdf", pdf_id), ("subject", subj_id)]:
        res = client.post(
            "/api/shares",
            headers=headers_a,
            json={
                "recipient_email": "bob.del@example.com",
                "resource_type": r_type,
                "resource_id": r_id,
            },
        )
        assert res.status_code == 201

    assert len(client.get("/api/shares/received", headers=headers_b).json()) == 3

    # Delete the shared file -> its share record cascades away; remaining 2 stay
    assert client.delete(f"/api/files/{file_id}", headers=headers_a).status_code == 200
    received_after_file = client.get("/api/shares/received", headers=headers_b).json()
    assert len(received_after_file) == 2
    assert client.get(f"/api/files/{file_id}/content", headers=headers_b).status_code == 404

    # Delete the subject -> PDF and subject share records cascade cleanly; no stale rows
    assert client.delete(f"/api/subjects/{subj_id}", headers=headers_a).status_code == 200
    assert client.get("/api/shares/received", headers=headers_b).json() == []
    assert client.get("/api/shares/sent", headers=headers_a).json() == []
    assert db_session.scalars(select(Share)).all() == []
    assert client.get(f"/api/pdfs/{pdf_id}/content", headers=headers_b).status_code == 404
    assert client.get(f"/api/subjects/{subj_id}", headers=headers_b).status_code == 404
