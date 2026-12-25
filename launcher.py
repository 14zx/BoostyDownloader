"""Stable launcher. Hold an instance lock throughout update, dependency install and server."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import os
import socket
import subprocess
import sys
import webbrowser

from app import updater

ROOT = Path(__file__).resolve().parent


@contextmanager
def instance_lock(root):
    path = root / "data" / ".launcher.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            f.seek(0)
            if os.name == "nt":
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def port_busy():
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", 8765)) == 0


def main():
    try:
        if port_busy():
            print("Приложение уже запущено; обновление отложено.")
            webbrowser.open("http://127.0.0.1:8765")
            return 0
        with instance_lock(ROOT):
            if port_busy():
                print("Приложение уже запущено; обновление отложено.")
                webbrowser.open("http://127.0.0.1:8765")
                return 0
            print("Проверяю обновления...", flush=True)
            result = updater.startup_update(ROOT)
            if result.get("message"):
                print(result["message"], flush=True)
            print("Проверяю зависимости...", flush=True)
            req = ROOT / "requirements.txt"
            digest = hashlib.sha256(req.read_bytes()).hexdigest()
            marker = ROOT / ".venv" / ".requirements-sha256"
            if not marker.exists() or marker.read_text(encoding="utf-8") != digest:
                subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(req)], check=True)
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text(digest, encoding="utf-8")
            print("Запускаю Boosty Downloader...", flush=True)
            return subprocess.call([sys.executable, str(ROOT / "app" / "server.py")], cwd=ROOT)
    except (OSError, updater.UpdateError, subprocess.CalledProcessError) as e:
        print("Не удалось запустить приложение:", str(e))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
