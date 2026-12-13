"""사진 저장 계층 (Azure Blob Storage / 로컬 폴더).

AZURE_STORAGE_CONNECTION_STRING 이 있으면 Blob Storage 에 업로드하고,
없으면 로컬 개발용으로 data/uploads 폴더에 저장한다.
컨테이너는 비공개로 두고, 화면에 보여줄 때만 1시간짜리 읽기 전용 SAS URL 을 만든다.
"""
import os
import uuid
from datetime import datetime, timedelta, timezone

CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "ingredient-photos")
LOCAL_DIR = os.path.join("data", "uploads")


def _service():
    conn = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if not conn:
        return None
    from azure.storage.blob import BlobServiceClient
    return BlobServiceClient.from_connection_string(conn)


def is_cloud() -> bool:
    return bool(os.getenv("AZURE_STORAGE_CONNECTION_STRING"))


def upload_photo(file_bytes: bytes, filename: str, content_type: str | None = None) -> str:
    """사진을 저장하고 DB에 넣을 참조값(Blob URL 또는 local:파일명)을 돌려준다."""
    ext = os.path.splitext(filename)[1].lower() or ".jpg"
    blob_name = f"{datetime.now():%Y%m%d}/{uuid.uuid4().hex}{ext}"
    svc = _service()
    if svc is None:
        os.makedirs(LOCAL_DIR, exist_ok=True)
        local_name = blob_name.replace("/", "_")
        with open(os.path.join(LOCAL_DIR, local_name), "wb") as f:
            f.write(file_bytes)
        return f"local:{local_name}"

    from azure.storage.blob import ContentSettings
    container = svc.get_container_client(CONTAINER)
    if not container.exists():
        container.create_container()
    blob = container.get_blob_client(blob_name)
    blob.upload_blob(file_bytes, overwrite=True,
                     content_settings=ContentSettings(content_type=content_type or "image/jpeg"))
    return blob.url


def photo_for_display(ref: str | None):
    """st.image 에 넘길 수 있는 값(SAS URL 또는 로컬 경로)을 돌려준다."""
    if not ref:
        return None
    if ref.startswith("local:"):
        path = os.path.join(LOCAL_DIR, ref[len("local:"):])
        return path if os.path.exists(path) else None
    svc = _service()
    if svc is None:
        return None
    from azure.storage.blob import BlobSasPermissions, generate_blob_sas
    blob_name = ref.split(f"/{CONTAINER}/", 1)[-1]
    sas = generate_blob_sas(
        account_name=svc.account_name,
        container_name=CONTAINER,
        blob_name=blob_name,
        account_key=svc.credential.account_key,
        permission=BlobSasPermissions(read=True),
        expiry=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    return f"{ref}?{sas}"
