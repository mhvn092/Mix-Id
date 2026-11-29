from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

import keyring
from keyring.errors import KeyringError
from pydantic import BaseModel, Field

from mix_id_engine.models import QualityProfile

KEYRING_SERVICE = "mix-id-engine"


def default_project_root() -> Path:
    """Resolve the repository root (/mnt/ssd/Mixes/mix-id by default)."""
    env_root = os.environ.get("MIX_ID_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    # services/engine/src/mix_id_engine/config.py -> repo root is 4 levels up
    candidate = Path(__file__).resolve().parents[4]
    if (candidate / "PLAN.md").exists() or (candidate / "config.example.toml").exists():
        return candidate
    return Path.cwd().resolve()


class GoogleConfig(BaseModel):
    spreadsheet_id: str = ""
    drive_snippets_folder_id: str = ""
    upload_drive_snippets: bool = True
    client_secrets_file: str = "./data/client_secret.json"
    youtube_api_key: str = ""


class YouTubeConfig(BaseModel):
    use_data_api: bool = True
    cookies_from_browser: str = ""
    cookies_file: str = ""


class SoulseekConfig(BaseModel):
    quality_profile: QualityProfile = QualityProfile.PREFER_320_256
    transcode_flac_to_mp3_320: bool = False
    length_tolerance_sec: int = 15
    sldl_binary: str = "sldl"
    username: str = ""
    password: str = ""
    listen_port: int = 0


class AIWorkerConfig(BaseModel):
    enabled: bool = False
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:14b"
    searxng_url: str = "http://localhost:8080"
    poll_interval_sec: int = 60


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8765
    enable_mdns: bool = True


class ApisConfig(BaseModel):
    acoustid_api_key: str = ""
    setlist_fm_api_key: str = ""
    one_thousand_one_tl_cookie: str = ""
    acrcloud_host: str = ""
    acrcloud_access_key: str = ""
    acrcloud_access_secret: str = ""


class AppConfig(BaseModel):
    project_root: Path = Field(default_factory=default_project_root)
    device_name: str = "linux-desk"
    watch_roots: list[str] = Field(default_factory=lambda: ["/mnt/ssd/Mixes"])
    favs_subdir: str = "Favs"
    download_dir: str = "/mnt/ssd/Mixes/Downloaded_Tracks"
    data_dir: str = "./data"
    google: GoogleConfig = Field(default_factory=GoogleConfig)
    youtube: YouTubeConfig = Field(default_factory=YouTubeConfig)
    soulseek: SoulseekConfig = Field(default_factory=SoulseekConfig)
    ai_worker: AIWorkerConfig = Field(default_factory=AIWorkerConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    apis: ApisConfig = Field(default_factory=ApisConfig)

    @property
    def resolved_data_dir(self) -> Path:
        p = Path(self.data_dir)
        if not p.is_absolute():
            p = self.project_root / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        return self.resolved_data_dir / "mix_id.db"

    @property
    def snippets_dir(self) -> Path:
        p = self.resolved_data_dir / "snippets"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def resolved_client_secrets_file(self) -> Path:
        p = Path(self.google.client_secrets_file)
        return p if p.is_absolute() else (self.project_root / p)

    @property
    def token_path(self) -> Path:
        return self.resolved_data_dir / "google_token.json"


def get_secret(name: str, fallback: str = "") -> str:
    """Read a secret from OS keyring first, falling back to secrets.toml value."""
    try:
        val = keyring.get_password(KEYRING_SERVICE, name)
        if val:
            return val
    except KeyringError:
        pass
    return fallback


def set_secret(name: str, value: str) -> bool:
    """Persist a secret in the OS keyring if available."""
    try:
        keyring.set_password(KEYRING_SERVICE, name, value)
        return True
    except KeyringError:
        return False


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load config.toml and secrets.toml from project root (plus OS keyring secrets)."""
    root = default_project_root()
    cfg_file = config_path or (root / "config.toml")
    sec_file = cfg_file.parent / "secrets.toml"

    raw: dict[str, Any] = {"project_root": root}
    if cfg_file.exists():
        with cfg_file.open("rb") as f:
            raw = _deep_merge(raw, tomllib.load(f))
    if sec_file.exists():
        with sec_file.open("rb") as f:
            raw = _deep_merge(raw, tomllib.load(f))

    cfg = AppConfig.model_validate(raw)

    # Hydrate secrets from keyring if unset in secrets.toml
    cfg.google.youtube_api_key = get_secret("youtube_api_key", cfg.google.youtube_api_key)
    cfg.soulseek.username = get_secret("soulseek_username", cfg.soulseek.username)
    cfg.soulseek.password = get_secret("soulseek_password", cfg.soulseek.password)
    cfg.apis.acoustid_api_key = get_secret("acoustid_api_key", cfg.apis.acoustid_api_key)
    cfg.apis.setlist_fm_api_key = get_secret("setlist_fm_api_key", cfg.apis.setlist_fm_api_key)
    return cfg
