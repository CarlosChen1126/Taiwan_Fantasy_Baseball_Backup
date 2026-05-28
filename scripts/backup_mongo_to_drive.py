import os
import json
import subprocess
from pathlib import Path
from datetime import datetime, timezone

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


BACKUP_DIR = Path("backups")


def run_command(cmd: list[str], label: str):
    print(f"[backup] Running {label}...")
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"[backup] {label} failed")
        print(result.stdout)
        print(result.stderr)
        raise RuntimeError(f"{label} failed")

    print(f"[backup] {label} completed")


def create_mongo_backups():
    mongo_uri = os.environ.get("MONGO_URI")
    db_name = os.environ.get("MONGO_DB_NAME")

    if not mongo_uri:
        raise RuntimeError("Missing MONGO_URI")

    if not db_name:
        raise RuntimeError("Missing MONGO_DB_NAME")

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    archive_path = BACKUP_DIR / f"mongo_backup_{timestamp}.archive.gz"
    leagues_json_path = BACKUP_DIR / f"leagues_{timestamp}.json"

    run_command(
        [
            "mongodump",
            f"--uri={mongo_uri}",
            "--gzip",
            f"--archive={archive_path}",
        ],
        "mongodump full archive",
    )

    run_command(
        [
            "mongoexport",
            f"--uri={mongo_uri}",
            f"--db={db_name}",
            "--collection=leagues",
            "--jsonArray",
            f"--out={leagues_json_path}",
        ],
        "mongoexport leagues JSON",
    )

    return [archive_path, leagues_json_path]


def get_drive_service():
    raw_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")

    if not raw_json:
        raise RuntimeError("Missing GOOGLE_SERVICE_ACCOUNT_JSON")

    service_account_info = json.loads(raw_json)

    credentials = service_account.Credentials.from_service_account_info(
        service_account_info,
        scopes=["https://www.googleapis.com/auth/drive.file"],
    )

    return build("drive", "v3", credentials=credentials)


def upload_to_drive(file_path: Path):
    folder_id = os.environ.get("GOOGLE_DRIVE_FOLDER_ID")

    if not folder_id:
        raise RuntimeError("Missing GOOGLE_DRIVE_FOLDER_ID")

    service = get_drive_service()

    metadata = {
        "name": file_path.name,
        "parents": [folder_id],
    }

    media = MediaFileUpload(
        str(file_path),
        resumable=True,
    )

    uploaded = (
        service.files()
        .create(
            body=metadata,
            media_body=media,
            fields="id,name",
            supportsAllDrives=True,
        )
        .execute()
    )

    print(f"[backup] Uploaded to Drive: {uploaded['name']} ({uploaded['id']})")
    return uploaded


def cleanup(files: list[Path]):
    for file_path in files:
        try:
            if file_path.exists():
                file_path.unlink()
                print(f"[backup] Deleted local file: {file_path}")
        except Exception as e:
            print(f"[backup] Failed to delete {file_path}: {e}")


def main():
    files = []

    try:
        files = create_mongo_backups()

        for file_path in files:
            upload_to_drive(file_path)

        print("[backup] Backup completed successfully")

    finally:
        cleanup(files)


if __name__ == "__main__":
    main()