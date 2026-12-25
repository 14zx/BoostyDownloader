import hashlib
import io
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name).resolve()
        for file in updater.REQUIRED:
            path=self.root/file
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b"old")
        (self.root/"VERSION").write_text("0.5.0\n")
        (self.root/"data").mkdir()
        (self.root/"data"/"library.sqlite3").write_bytes(b"personal library")
        (self.root/"downloads").mkdir()
        (self.root/"downloads"/"video.mp4").write_bytes(b"personal file")
        (self.root/"config.json").write_bytes(b"local config")
        self.files={name:b"new" for name in updater.REQUIRED}
        self.files["VERSION"]=b"0.6.0\n"

    def tearDown(self):
        self.temp.cleanup()

    def manifest(self,files=None):
        files=files if files is not None else self.files
        return json.dumps({"schema":1,"version":"0.6.0","files":{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}).encode()

    def fetch(self,name,limit):
        return self.manifest() if name==updater.MANIFEST else self.files[name]

    def assert_user_files(self):
        self.assertEqual((self.root/"data"/"library.sqlite3").read_bytes(),b"personal library")
        self.assertEqual((self.root/"downloads"/"video.mp4").read_bytes(),b"personal file")
        self.assertEqual((self.root/"config.json").read_bytes(),b"local config")

    def test_install_and_preserve_user_data(self):
        self.assertEqual(updater.check_update(self.root,self.fetch)["status"],"available")
        self.assertEqual(updater.installed_version(self.root),"0.5.0")
        r=updater.startup_update(self.root,self.fetch)
        self.assertEqual((r["status"],r["current"]),("installed","0.6.0"),r.get("message"))
        self.assertEqual((self.root/"app"/"server.py").read_bytes(),b"new")
        self.assert_user_files()
        self.assertFalse(updater.transaction_dir(self.root).exists())
        self.assertEqual(updater.startup_update(self.root,self.fetch)["status"],"current")

    def test_update_with_ascii_console(self):
        console=io.TextIOWrapper(io.BytesIO(),encoding="ascii")
        with redirect_stdout(console):
            r=updater.startup_update(self.root,self.fetch)
        self.assertEqual(r["current"],"0.6.0",r.get("message"))
        console.close()

    def test_disabled_manual_schedule(self):
        updater.set_settings(self.root,enabled=False)
        def no_fetch(*args):self.fail("automatic check when disabled")
        updater.startup_update(self.root,no_fetch)
        self.assertEqual(updater.installed_version(self.root),"0.5.0")
        updater.set_settings(self.root,pending=True)
        self.assertEqual(updater.startup_update(self.root,self.fetch)["current"],"0.6.0")
        self.assertFalse(updater.settings(self.root)["pending"])
        self.assertFalse(updater.settings(self.root)["enabled"])

    def test_offline_hash_mismatch_and_path_rejection(self):
        def offline(*args):raise OSError("offline")
        self.assertEqual(updater.startup_update(self.root,offline)["status"],"error")
        def bad(name,limit):return b"corrupt" if name=="app/server.py" else self.fetch(name,limit)
        self.assertEqual(updater.startup_update(self.root,bad)["status"],"error")
        for bad_name in ("../outside.py","data/library.sqlite3","downloads/video.mp4","app/../config.json","app/CON.py","launcher.py","start.bat"):
            raw=self.manifest({**self.files,bad_name:b"bad"})
            with self.assertRaises(updater.UpdateError):updater.manifest_info(raw)
        self.assertEqual(updater.installed_version(self.root),"0.5.0")
        self.assertEqual((self.root/"app"/"server.py").read_bytes(),b"old")
        self.assert_user_files()

    def test_rollback_on_write_error(self):
        real=updater.atomic_bytes
        failed=False
        def fail_once(path,data):
            nonlocal failed
            if path==self.root/"app"/"server.py" and not failed:
                failed=True
                raise OSError("simulated write error")
            real(path,data)
        with patch.object(updater,"atomic_bytes",side_effect=fail_once):
            result=updater.startup_update(self.root,self.fetch)
        self.assertEqual(result["status"],"error")
        self.assertEqual(updater.installed_version(self.root),"0.5.0")
        for file in updater.REQUIRED-{"VERSION"}:
            self.assertEqual((self.root/file).read_bytes(),b"old")
        self.assert_user_files()

    def test_interrupted_transaction_recovery(self):
        tx=updater.transaction_dir(self.root)
        backup=tx/"backup"/"app"/"server.py"
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b"old")
        (tx/"journal.json").write_text(json.dumps({"files":{"app/server.py":True,"app/new_module.py":False}}))
        (self.root/"app"/"server.py").write_bytes(b"partial")
        (self.root/"app"/"new_module.py").write_bytes(b"partial")
        updater.set_settings(self.root,enabled=False)
        updater.startup_update(self.root)
        self.assertEqual((self.root/"app"/"server.py").read_bytes(),b"old")
        self.assertFalse((self.root/"app"/"new_module.py").exists())
        self.assertFalse(tx.exists())

    def test_no_downgrade(self):
        (self.root/"VERSION").write_text("0.10.0\n")
        self.assertEqual(updater.startup_update(self.root,self.fetch)["current"],"0.10.0")


if __name__=="__main__":unittest.main()
