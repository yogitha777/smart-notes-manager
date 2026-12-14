import io

from fastapi.testclient import TestClient
import pymupdf
from pypdf import PdfReader
import pytest

from app.core.config import Settings, get_settings
from app.main import app as fastapi_app
from app.services.storage_service import StorageError, get_storage_service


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


def _make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_regenerating_individually_shared_pdf_preserves_recipient_access_to_updated_pdf(
    client: TestClient,
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="regen.a@example.com")
    headers_b = _register_and_login(client, name="Bob", email="regen.b@example.com")

    subj_id = client.post(
        "/api/subjects", headers=headers_a, json={"name": "AI"}
    ).json()["id"]

    up1 = client.post(
        f"/api/subjects/{subj_id}/files",
        headers=headers_a,
        files=[("files", ("part1.pdf", _make_pdf_bytes("Version 1"), "application/pdf"))],
    )
    assert up1.status_code == 201
    file1_id = up1.json()["results"][0]["file"]["id"]

    gen1 = client.post(f"/api/subjects/{subj_id}/pdf/generate", headers=headers_a)
    assert gen1.status_code == 200
    pdf_id = gen1.json()["id"]

    # Share ONLY the generated PDF with Bob
    share = client.post(
        "/api/shares",
        headers=headers_a,
        json={
            "recipient_email": "regen.b@example.com",
            "resource_type": "pdf",
            "resource_id": pdf_id,
        },
    )
    assert share.status_code == 201

    # Alice uploads Part 2 and regenerates the consolidated PDF (preserving pdf_id)
    up2 = client.post(
        f"/api/subjects/{subj_id}/files",
        headers=headers_a,
        files=[("files", ("part2.pdf", _make_pdf_bytes("Version 2"), "application/pdf"))],
    )
    assert up2.status_code == 201
    gen2 = client.post(f"/api/subjects/{subj_id}/pdf/generate", headers=headers_a)
    assert gen2.status_code == 200
    assert gen2.json()["id"] == pdf_id
    assert gen2.json()["page_count"] == 2

    # Recipient continues to access the updated PDF (intentional single-living-PDF policy)
    bob_pdf = client.get(f"/api/pdfs/{pdf_id}/content", headers=headers_b)
    assert bob_pdf.status_code == 200
    reader = PdfReader(io.BytesIO(bob_pdf.content))
    assert len(reader.pages) == 2
    assert "Version 2" in (reader.pages[1].extract_text() or "")

    # Recipient STILL cannot access parent subject or source files
    assert client.get(f"/api/subjects/{subj_id}", headers=headers_b).status_code == 403
    assert client.get(f"/api/files/{file1_id}/content", headers=headers_b).status_code == 403


def test_production_without_supabase_storage_never_falls_back_to_local_and_returns_503(
    client: TestClient,
) -> None:
    prod_settings = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        DATABASE_URL="postgresql://user:pass@localhost:5432/postgres",
        JWT_SECRET_KEY="Z" * 48,
        SUPABASE_URL="",
        SUPABASE_SERVICE_ROLE_KEY="",
    )

    with pytest.raises(StorageError):
        get_storage_service(settings=prod_settings)

    headers = _register_and_login(client, name="Prod", email="prod.storage@example.com")
    subj_id = client.post(
        "/api/subjects", headers=headers, json={"name": "Cloud"}
    ).json()["id"]

    # Remove test storage override temporarily to verify FastAPI StorageError handler -> 503
    saved_storage_override = fastapi_app.dependency_overrides.pop(get_storage_service, None)
    fastapi_app.dependency_overrides[get_settings] = lambda: prod_settings
    try:
        res = client.post(
            f"/api/subjects/{subj_id}/files",
            headers=headers,
            files=[("files", ("doc.pdf", _make_pdf_bytes("Test"), "application/pdf"))],
        )
        assert res.status_code == 503
        assert "not configured" in res.json()["detail"].lower()
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)
        if saved_storage_override is not None:
            fastapi_app.dependency_overrides[get_storage_service] = saved_storage_override
