from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path
from typing import Any

import keyring
from keyring.errors import KeyringError
from pydantic import BaseModel, Field

from mix_id_engine.models import QualityProfile

KEYRING_SERVICE = "mix-id-engine"


def default_project_root() -> Path:
    """Resolve the writable Mix-ID root (env override, frozen bundle, or repo checkout)."""
    env_root = os.environ.get("MIX_ID_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    if getattr(sys, "frozen", False):
        # PyInstaller sidecar: prefer a config.toml next to the executable, or CWD.
        exe_dir = Path(sys.executable).resolve().parent
        for candidate in (exe_dir, exe_dir.parent, Path.cwd()):
            if (candidate / "config.toml").exists():
                return candidate
        return exe_dir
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


class SchedulerConfig(BaseModel):
    """Background maintenance so the ID watchlist and AI queue advance without a manual click."""

    enabled: bool = True
    startup_delay_sec: int = 60
    watchlist_interval_sec: int = 6 * 60 * 60
    check_ai_queue: bool = True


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
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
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

    # The desktop launcher sets these so the sidecar always matches the URL the UI uses.
    env_port = os.environ.get("MIX_ID_PORT")
    if env_port:
        try:
            cfg.server.port = int(env_port)
        except ValueError:
            pass
    return cfg


def _toml_str(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _toml_bool(val: bool) -> str:
    return "true" if val else "false"


def save_config(cfg: AppConfig, config_path: Path | None = None) -> Path:
    """Persist non-secret config to config.toml and secrets to OS keyring (or 0600 secrets.toml)."""
    cfg_file = config_path or (cfg.project_root / "config.toml")
    sec_file = cfg_file.parent / "secrets.toml"

    roots_toml = ", ".join(_toml_str(r) for r in cfg.watch_roots)
    lines = [
        f"device_name = {_toml_str(cfg.device_name)}",
        f"watch_roots = [{roots_toml}]",
        f"favs_subdir = {_toml_str(cfg.favs_subdir)}",
        f"download_dir = {_toml_str(cfg.download_dir)}",
        f"data_dir = {_toml_str(cfg.data_dir)}",
        "",
        "[google]",
        f"spreadsheet_id = {_toml_str(cfg.google.spreadsheet_id)}",
        f"drive_snippets_folder_id = {_toml_str(cfg.google.drive_snippets_folder_id)}",
        f"upload_drive_snippets = {_toml_bool(cfg.google.upload_drive_snippets)}",
        f"client_secrets_file = {_toml_str(cfg.google.client_secrets_file)}",
        "",
        "[youtube]",
        f"use_data_api = {_toml_bool(cfg.youtube.use_data_api)}",
        f"cookies_from_browser = {_toml_str(cfg.youtube.cookies_from_browser)}",
        f"cookies_file = {_toml_str(cfg.youtube.cookies_file)}",
        "",
        "[soulseek]",
        f"quality_profile = {_toml_str(cfg.soulseek.quality_profile.value)}",
        f"transcode_flac_to_mp3_320 = {_toml_bool(cfg.soulseek.transcode_flac_to_mp3_320)}",
        f"length_tolerance_sec = {cfg.soulseek.length_tolerance_sec}",
        f"sldl_binary = {_toml_str(cfg.soulseek.sldl_binary)}",
        f"listen_port = {cfg.soulseek.listen_port}",
        "",
        "[ai_worker]",
        f"enabled = {_toml_bool(cfg.ai_worker.enabled)}",
        f"ollama_url = {_toml_str(cfg.ai_worker.ollama_url)}",
        f"ollama_model = {_toml_str(cfg.ai_worker.ollama_model)}",
        f"searxng_url = {_toml_str(cfg.ai_worker.searxng_url)}",
        f"poll_interval_sec = {cfg.ai_worker.poll_interval_sec}",
        "",
        "[server]",
        f"host = {_toml_str(cfg.server.host)}",
        f"port = {cfg.server.port}",
        f"enable_mdns = {_toml_bool(cfg.server.enable_mdns)}",
        "",
        "[scheduler]",
        f"enabled = {_toml_bool(cfg.scheduler.enabled)}",
        f"startup_delay_sec = {cfg.scheduler.startup_delay_sec}",
        f"watchlist_interval_sec = {cfg.scheduler.watchlist_interval_sec}",
        f"check_ai_queue = {_toml_bool(cfg.scheduler.check_ai_queue)}",
        "",
    ]
    cfg_file.write_text("\n".join(lines), encoding="utf-8")

    # Persist secrets into OS keyring first, and also mirror to 0600 secrets.toml if keyring fails
    secret_pairs = {
        "youtube_api_key": cfg.google.youtube_api_key,
        "soulseek_username": cfg.soulseek.username,
        "soulseek_password": cfg.soulseek.password,
        "acoustid_api_key": cfg.apis.acoustid_api_key,
        "setlist_fm_api_key": cfg.apis.setlist_fm_api_key,
    }
    keyring_ok = True
    for k, v in secret_pairs.items():
        if v and not set_secret(k, v):
            keyring_ok = False

    if not keyring_ok or sec_file.exists():
        sec_lines = [
            "[google]",
            f"youtube_api_key = {_toml_str(cfg.google.youtube_api_key)}",
            "",
            "[soulseek]",
            f"username = {_toml_str(cfg.soulseek.username)}",
            f"password = {_toml_str(cfg.soulseek.password)}",
            f"listen_port = {cfg.soulseek.listen_port}",
            "",
            "[apis]",
            f"acoustid_api_key = {_toml_str(cfg.apis.acoustid_api_key)}",
            f"setlist_fm_api_key = {_toml_str(cfg.apis.setlist_fm_api_key)}",
            f"one_thousand_one_tl_cookie = {_toml_str(cfg.apis.one_thousand_one_tl_cookie)}",
            "",
        ]
        sec_file.write_text("\n".join(sec_lines), encoding="utf-8")
        sec_file.chmod(0o600)
    return cfg_file
