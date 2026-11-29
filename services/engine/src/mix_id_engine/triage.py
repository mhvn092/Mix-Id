from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from send2trash import send2trash

from mix_id_engine.config import AppConfig
from mix_id_engine.db import MixDatabase
from mix_id_engine.models import DeviceFile, SetVerdict, utc_now_iso


def move_amazing_set_to_favs(cfg: AppConfig, db: MixDatabase, set_id: str) -> Path | None:
    """Move an AMAZING set's physical file into <watch_root>/Favs/ and update local_rel_path."""
    mix = db.get_set(set_id)
    df = db.get_device_file(set_id)
    if not mix or not df:
        return None
    src = Path(df.local_uri)
    if not src.exists():
        return None

    # Find parent watch root
    root = next(
        (Path(r).expanduser().resolve() for r in cfg.watch_roots if src.is_relative_to(Path(r).expanduser().resolve())),
        src.parent,
    )
    favs_dir = root / cfg.favs_subdir
    favs_dir.mkdir(parents=True, exist_ok=True)
    dest = favs_dir / src.name
    if src.resolve() == dest.resolve():
        return dest

    shutil.move(str(src), str(dest))
    stat = dest.stat()
    new_rel = str(dest.relative_to(root))
    db.upsert_set(
        mix.model_copy(
            update={
                "verdict": SetVerdict.AMAZING,
                "local_rel_path": new_rel,
                "updated_at": utc_now_iso(),
            }
        )
    )
    db.upsert_device_file(
        DeviceFile(
            set_id=set_id,
            local_uri=str(dest),
            file_size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            fast_hash=df.fast_hash,
        )
    )
    return dest


def safe_trash_deleted_set(
    db: MixDatabase, set_id: str, *, force: bool = False
) -> tuple[bool, str]:
    """Verify all ** and *** tracks are harvested, then move physical .mp4 to OS Trash."""
    mix = db.get_set(set_id)
    df = db.get_device_file(set_id)
    if not mix or not df:
        return False, "Set or local file not found."
    src = Path(df.local_uri)
    if not src.exists():
        return False, f"File missing on disk: {src}"

    if not force:
        safe, blocking = db.check_safe_delete(set_id)
        if not safe:
            return (
                False,
                f"Blocked: {len(blocking)} **/*** mark(s) not yet downloaded/archived/skipped.",
            )

    # Prefer gio trash on Linux when available, fall back to send2trash
    gio = shutil.which("gio")
    if gio:
        res = subprocess.run([gio, "trash", str(src)], capture_output=True, text=True, check=False)
        if res.returncode != 0:
            send2trash(str(src))
    else:
        send2trash(str(src))

    db.upsert_set(mix.model_copy(update={"verdict": SetVerdict.DELETED, "updated_at": utc_now_iso()}))
    return True, f"Moved to OS Trash: {src.name}"
