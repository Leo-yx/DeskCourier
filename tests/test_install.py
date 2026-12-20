"""Disposable user roots and the local Codex CLI. No desktop calls or real MCP changes."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT.parent.parent / "work" if ROOT.parent.name == "outputs" else None


@unittest.skipUnless(os.name == "nt" and shutil.which("codex.exe"), "Windows Codex CLI required")
class InstallTests(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory(prefix="dc-test-", dir=WORK if WORK and WORK.is_dir() else None)
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve()
        self.package = self.root / "源码 & A"
        self.home = self.root / "Codex home"
        self.local = self.root / "测试 Data"
        self.temp = self.root / "tmp"
        self.app = self.local / "DeskCourier"
        self.config = self.home / "config.toml"
        self.skill = self.home / "skills/deskcourier/SKILL.md"
        for p in (self.package / "scripts", self.package / "native", self.home, self.local, self.temp):
            p.mkdir(parents=True)
        self.env = dict(os.environ, CODEX_HOME=str(self.home), LOCALAPPDATA=str(self.local),
                        TEMP=str(self.temp), TMP=str(self.temp))
        for key in ("scripts/setup.py", "scripts/setup.cmd", "Install.cmd", "Uninstall.cmd",
                    "skills/deskcourier/SKILL.md", "server.py"):
            dest = self.package / key
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / key, dest)
        (self.package / "core.py").write_bytes(b"# v1")
        (self.package / "native/DeskCourier.exe").write_bytes(b"MZ-inert")
        (self.package / "do-not-copy.txt").write_bytes(b"no")

    def invoke(self, action="install", *opts, success=True, wrapper=False):
        if wrapper:
            command = [os.environ["ComSpec"], "/d", "/c", action + ".cmd", *opts]
        else:
            command = [sys.executable, "-I", "-S", "-B", "scripts/setup.py", action, *opts]
        p = subprocess.run(command, env=self.env, cwd=self.package, input=b"\n",
                           capture_output=True, timeout=60)
        self.assertEqual(p.returncode == 0, success, (p.stdout, p.stderr))

    def test_check_and_clean_install(self):
        self.invoke("Install", "--check", wrapper=True)
        self.assertFalse(self.app.exists() or self.config.exists() or self.skill.exists())
        self.invoke("Install", wrapper=True)
        self.assertTrue(self.skill.is_file())
        self.assertFalse((self.app / "do-not-copy.txt").exists())
        self.assertEqual({p.relative_to(self.app).as_posix() for p in self.app.rglob("*") if p.is_file()},
                         {"native/DeskCourier.exe", "server.py", "core.py", "install.json"})
        listing = subprocess.check_output(["codex.exe", "mcp", "list", "--json"],
                                          env=self.env, cwd=self.root, timeout=30)
        row, = json.loads(listing)
        self.assertEqual(row["name"], "deskcourier")
        self.assertEqual(row["transport"]["args"], ["-I", "-S", "-B", str(self.app / "server.py")])
        self.invoke("Uninstall", "--check", wrapper=True)
        self.assertTrue(self.config.exists() and self.skill.exists())
        self.invoke("Uninstall", wrapper=True)
        self.assertFalse(self.app.exists() or self.config.exists() or self.skill.exists())

    def test_unique_desktop_cli_when_path_is_missing(self):
        find_cli = runpy.run_path(str(self.package / "scripts/setup.py"))["codex_path"]
        with patch.dict(os.environ, LOCALAPPDATA=str(self.local), PATH=""):
            root = self.local / "OpenAI/Codex/bin"
            exe = root / "one/codex.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"not executed")
            self.assertEqual(find_cli(), exe)
            (root / "two").mkdir()
            (root / "two/codex.exe").write_bytes(b"not executed")
            with self.assertRaises(ValueError):
                find_cli()

    def test_commit_rolls_back_on_concurrent_edit(self):
        commit = runpy.run_path(str(self.package / "scripts/setup.py"))["commit"]
        first, second = self.local / "first", self.local / "second"
        third = self.app / "native/DeskCourier.exe"
        first.write_bytes(b"original")
        second.write_bytes(b"user edit")
        with self.assertRaises(ValueError):
            commit([(first, b"original", b"new"), (third, None, b"new"), (second, b"prior", b"new")])
        self.assertFalse(self.app.exists())
        self.assertEqual(first.read_bytes(), b"original")
        self.assertEqual(second.read_bytes(), b"user edit")

    def test_upgrade_and_preserve_files(self):
        before = '# 原文\r\n[mcp_servers.other]\r\ncommand = "other"'.encode()
        self.config.write_bytes(before)
        self.invoke()
        additional = self.app / "keep.txt"
        additional.write_bytes(b"1")
        (self.package / "core.py").write_bytes(b"# v2")
        self.invoke()
        self.assertEqual((self.app / "core.py").read_bytes(), b"# v2")
        self.assertEqual(self.config.read_bytes().count(b"[mcp_servers.deskcourier]"), 1)
        self.invoke("uninstall")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(additional.read_bytes(), b"1")

    def test_collision_and_missing_record(self):
        before = b'[mcp_servers."deskcourier"]\ncommand = "existing"\n'
        self.config.write_bytes(before)
        self.invoke(success=False)
        self.invoke("uninstall", success=False)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse(self.app.exists() or self.skill.exists())
        self.config.unlink()
        self.skill.parent.mkdir(parents=True)
        self.skill.write_bytes(b"existing")
        self.invoke(success=False)
        self.assertEqual(self.skill.read_bytes(), b"existing")
        self.assertFalse(self.app.exists() or self.config.exists())

    def test_modified_file_and_block(self):
        self.invoke()
        original, saved = self.config.read_bytes(), self.skill.read_bytes()
        self.skill.write_bytes(saved + b"changed")
        self.invoke("uninstall", success=False)
        self.invoke(success=False)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.skill.read_bytes(), saved + b"changed")
        self.skill.write_bytes(saved)
        self.config.write_bytes(original.replace(b"420", b"425"))
        self.invoke("uninstall", success=False)
        self.assertTrue(self.skill.exists())
        for tail in (b"# note\nenabled = false\n", b"[mcp_servers.deskcourier.env]\nX='x'\n"):
            self.config.write_bytes(original + tail)
            self.invoke("uninstall", success=False)
            self.assertEqual(self.config.read_bytes(), original + tail)
        later = b"\n[another]\nvalue = 1\n"
        self.config.write_bytes(original + later)
        self.invoke("uninstall")
        self.assertEqual(self.config.read_bytes(), later)

    def test_failed_build_does_not_change_install(self):
        self.invoke()
        before = self.config.read_bytes()
        (self.package / "core.py").write_bytes(b"# v2")
        (self.package / "native/DeskCourier.exe").unlink()
        (self.package / "native/build.ps1").write_bytes(b"param([string]$OutputPath)\nexit 1\n")
        self.invoke(success=False)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual((self.app / "core.py").read_bytes(), b"# v1")


if __name__ == "__main__":
    unittest.main()
