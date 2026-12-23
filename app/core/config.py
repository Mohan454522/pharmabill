"""Application configuration and network utilities."""

from __future__ import annotations

import socket
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment or .env file."""

    model_config = SettingsConfigDict(
        env_prefix="PHARMABILL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_version: str = "0.1.0-beta.28"
    host: str = "0.0.0.0"
    port: int = 8090
    data_dir: Path = Path("data")
    db_path: Path = Path("data/pharmabill.db")
    upload_max_mb: int = 25
    ocr_timeout_sec: int = 60
    default_locale: str = "en"
    shop_utc_offset_minutes: int = 330  # IST (UTC+05:30)
    locales_dir: Path = Path("locales")
    rules_dir: Path = Path("app/ocr/rules")
    # Optional second backup place (USB drive or a Google Drive / OneDrive folder), e.g.
    # PHARMABILL_BACKUP_COPY_DIR=G:\My Drive\PharmaBill-backup in .env
    backup_copy_dir: str = ""

    @property
    def bills_dir(self) -> Path:
        return self.data_dir / "bills"

    @property
    def previews_dir(self) -> Path:
        return self.data_dir / "previews"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def sqlite_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.bills_dir.mkdir(parents=True, exist_ok=True)
        self.previews_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()


def get_lan_ip() -> str:
    """Best-effort LAN IPv4 address for the shop PC (no external traffic sent)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        sock.close()

    try:
        hostname_ip = socket.gethostbyname(socket.gethostname())
        if hostname_ip and not hostname_ip.startswith("127."):
            return hostname_ip
    except OSError:
        pass

    return "127.0.0.1"
