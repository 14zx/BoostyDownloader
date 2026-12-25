"""Small HTTPS-only updater for the official 14zx/BoostyDownloader repository.

Only application code is replaced. Downloads, SQLite, settings, credentials,
the launcher and virtual environment are never included in an update.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import time
from urllib import request, parse

BASE = "https://raw.githubusercontent.com/14zx/BoostyDownloader/main/"
MANIFEST = "update-manifest.json"
MAX_FILE = 5 * 1024 * 1024
MAX_MANIFEST = 64 * 1024
REQUIRED = {
    "VERSION", "requirements.txt", "app/updater.py", "app/server.py",
    "app/boosty_client.py", "app/library_db.py", "app/download_manager.py",
    "app/sync_manager.py", "app/folder_picker.py", "app/static/app.js",
    "app/static/style.css", "app/templates/index.html",
}
PATH_PATTERN = re.compile(r"(?:app/[a-z_][a-z0-9_]*\.py|app/static/[a-z_][a-z0-9_]*\.(?:js|css)|app/templates/[a-z_][a-z0-9_]*\.html)\Z")
VERSION_PATTERN = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\Z")


class UpdateError(Exception):
    pass


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def version_tuple(value):
    if not isinstance(value, str) or not VERSION_PATTERN.fullmatch(value):
        raise UpdateError("Некорректный номер версии.")
    return tuple(map(int, value.split(".")))


def installed_version(root):
    return (root / "VERSION").read_text(encoding="utf-8").strip()


def valid_path(name):
    if not isinstance(name, str):
        return False
    if name in {"VERSION", "requirements.txt"}:
        return True
    if not PATH_PATTERN.fullmatch(name):
        return False
    stem = Path(name).stem.lower()
    return stem not in {"con", "prn", "aux", "nul"} and not re.fullmatch(r"(?:com|lpt)[1-9]", stem)


def safe_target(root, name):
    if name != MANIFEST and not valid_path(name):
        raise UpdateError("Недопустимый путь обновления.")
    root = root.resolve()
    path = root / name
    # Normalize Windows short paths; resolve the parent even when the file is new.
    # Reject symlinks/junctions, including parent folders.
    resolved = path.resolve() if path.exists() else path.parent.resolve() / path.name
    if resolved != path or any(
        p.is_symlink() for p in (path, *path.parents) if p != root and p.is_relative_to(root)
    ):
        raise UpdateError("Недопустимое расположение файла обновления.")
    if path.exists() and not path.is_file():
        raise UpdateError("Файл обновления занят каталогом.")
    return path


def read_remote(name, limit):
    if name != MANIFEST and not valid_path(name):
        raise UpdateError("Недопустимый путь.")
    url = BASE + parse.quote(name, safe="/")
    opener = request.build_opener(NoRedirect())
    req = request.Request(url, headers={"User-Agent": "BoostyDownloader-Updater/1", "Cache-Control": "no-cache"})
    with opener.open(req, timeout=8) as response:
        if response.geturl() != url:
            raise UpdateError("Неожиданный адрес обновления.")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("Файл обновления слишком большой.")
    return data


def manifest_info(raw):
    try:
        data = json.loads(raw)
        version = data["version"]
        version_tuple(version)
        files = data["files"]
        if data.get("schema") != 1 or not isinstance(files, dict) or not REQUIRED <= set(files) or len(files) > 40:
            raise ValueError()
        for path, digest in files.items():
            if not valid_path(path) or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise UpdateError("Некорректный манифест обновления.") from exc
    return data


def load_json(path, default):
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        return result if isinstance(result, dict) else default
    except (OSError, ValueError):
        return default


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".updating")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def write_json(path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))


def settings(root):
    value = load_json(root / "data" / "update_settings.json", {})
    return {"enabled": value.get("enabled") is not False, "pending": value.get("pending") is True}


def set_settings(root, enabled=None, pending=None):
    value = settings(root)
    if enabled is not None:
        value["enabled"] = bool(enabled)
    if pending is not None:
        value["pending"] = bool(pending)
    write_json(root / "data" / "update_settings.json", value)
    return value


def status(root):
    saved = load_json(root / "data" / "update_status.json", {})
    return {**saved, **settings(root), "current": installed_version(root)}


def record(root, state, message, latest=None):
    value = {"status": state, "message": message, "checked_at": int(time.time())}
    if latest:
        value["latest"] = latest
    write_json(root / "data" / "update_status.json", value)
    return status(root)


def check_update(root, fetch=read_remote):
    """Check only; can be called while the application and queue are running."""
    try:
        manifest = manifest_info(fetch(MANIFEST, MAX_MANIFEST))
        latest = manifest["version"]
        if version_tuple(latest) > version_tuple(installed_version(root)):
            return record(root, "available", "Доступно обновление. Установка только при следующем запуске.", latest)
        return record(root, "current", "Установлена актуальная версия.", latest)
    except (OSError, ValueError, UpdateError):
        return record(root, "error", "Не удалось проверить обновления. Попробуйте позже.")


def transaction_dir(root):
    return root / "data" / ".update-transaction"


def recover(root):
    """Restore the previous complete version after an interruption."""
    root = root.resolve()
    tx = transaction_dir(root)
    if not tx.exists():
        return
    journal = tx / "journal.json"
    if journal.exists():
        data = json.loads(journal.read_text(encoding="utf-8"))
        for name, existed in data["files"].items():
            target = safe_target(root, name)
            if existed:
                atomic_bytes(target, (tx / "backup" / name).read_bytes())
            elif target.exists():
                target.unlink()
    shutil.rmtree(tx)


def apply_update(root, raw, manifest, fetch):
    root = root.resolve()
    tx = transaction_dir(root)
    tx.mkdir(parents=True)
    try:
        payload = {}
        for name, digest in manifest["files"].items():
            data = fetch(name, MAX_FILE)
            if hashlib.sha256(data).hexdigest() != digest:
                raise UpdateError("Контрольная сумма не совпала. Обновление отложено.")
            payload[name] = data
        if payload["VERSION"].decode("utf-8").strip() != manifest["version"]:
            raise UpdateError("Версия пакета не совпала.")
        payload[MANIFEST] = raw
        existed = {}
        for name in payload:
            target = safe_target(root, name)
            existed[name] = target.exists()
            if existed[name]:
                backup = tx / "backup" / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(target, backup)
        # Nothing in the application changes before all bytes and backups are ready.
        write_json(tx / "journal.json", {"files": existed})
        for name in sorted(payload, key=lambda x: (x == "VERSION", x)):
            atomic_bytes(safe_target(root, name), payload[name])
        # Commit transaction by removing journal first; subsequent cleanup is harmless.
        (tx / "journal.json").unlink()
    except BaseException:
        recover(root)
        raise
    try:
        shutil.rmtree(tx)
    except OSError:
        pass  # The journal is gone; next launch can clean up the staging directory.


def startup_update(root, fetch=read_remote):
    """Called before Flask or download workers start; a network failure is nonfatal."""
    root = root.resolve()
    recover(root)  # Fail closed if a prior interrupted transaction cannot be repaired.
    opts = settings(root)
    if not (opts["enabled"] or opts["pending"]):
        return status(root)
    try:
        raw = fetch(MANIFEST, MAX_MANIFEST)
        manifest = manifest_info(raw)
        latest = manifest["version"]
        if version_tuple(latest) <= version_tuple(installed_version(root)):
            set_settings(root, pending=False)
            return record(root, "current", "Установлена актуальная версия.", latest)
        print(f"Устанавливаю обновление {latest}...", flush=True)
        apply_update(root, raw, manifest, fetch)
        set_settings(root, pending=False)
        return record(root, "installed", "Обновление успешно установлено.", latest)
    except (OSError, ValueError, UpdateError) as exc:
        if (transaction_dir(root) / "journal.json").exists():
            raise UpdateError("Не удалось восстановить предыдущую версию.") from exc
        reason = str(exc) if isinstance(exc, UpdateError) else type(exc).__name__
        return record(root, "error", "Обновление недоступно; запускается установленная версия. " + reason)
