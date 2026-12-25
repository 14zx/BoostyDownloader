"""Regenerate the update manifest each time VERSION is bumped and code changes."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app"))
from updater import valid_path, manifest_info, installed_version

files={}
for path in sorted([ROOT/"VERSION",ROOT/"requirements.txt",*(ROOT/"app").rglob("*")]):
    name=path.relative_to(ROOT).as_posix()
    if path.is_file() and valid_path(name):
        files[name]=hashlib.sha256(path.read_bytes()).hexdigest()
raw=(json.dumps({"schema":1,"version":installed_version(ROOT),"files":dict(sorted(files.items()))},indent=2,ensure_ascii=False)+"\n").encode("utf-8")
manifest_info(raw)
parser=argparse.ArgumentParser()
parser.add_argument("--check",action="store_true")
args=parser.parse_args()
target=ROOT/"update-manifest.json"
if args.check:
    if not target.is_file() or target.read_bytes()!=raw:
        raise SystemExit("Update manifest is stale; bump VERSION and run tools/generate_update_manifest.py")
    print("Update manifest verified.")
else:
    target.write_bytes(raw)
    print("Wrote",target.name)
