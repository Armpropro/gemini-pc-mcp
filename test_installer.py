import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = [
    "launcher.ps1",
    "run_service.ps1",
    "register_autostart.ps1",
    "setup_named_tunnel.ps1",
    "setup_permanent_domain.bat",
    "install.ps1",
    "install.bat",
]


class TestInstallerPackage(unittest.TestCase):
    def test_no_hardcoded_user_paths(self):
        import build_package
        for name in build_package.INCLUDE_FILES:
            p = ROOT / name
            self.assertTrue(p.exists(), f"Missing script: {name}")
            txt = p.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("C:\\Users\\arm", txt, f"Hardcoded path found in {name}")
            self.assertNotIn("fastball-produce-prism", txt, f"Personal domain leaked in {name}")
            self.assertNotIn("vXTbUXg5Zgezl_76MSgpKBrToCyO4hzA", txt, f"Secret leaked in {name}")

    def test_powershell_bom_and_syntax_valid(self):
        for name in SCRIPTS:
            if name.endswith(".ps1"):
                p = ROOT / name
                self.assertTrue(p.exists(), f"Missing {name}")
                raw = p.read_bytes()
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), f"Missing UTF-8 BOM in {name} (required by PS 5.1)")
                cmd = [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('{p}', [ref]$null, [ref]$e); if($e.Count -gt 0){{$e | ForEach-Object {{Write-Error $_.Message}}; exit 1}}",
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"PS syntax error in {name}: {res.stderr}")

    def test_package_zip_clean_and_complete(self):
        zip_path = ROOT / "dist" / "Gemini-PC-Workspace-Pro-Installer.zip"
        self.assertTrue(zip_path.exists(), "Installer ZIP not built yet")
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            for req in [
                "install.bat",
                "install.ps1",
                "start.bat",
                "launcher.ps1",
                "run_service.ps1",
                "register_autostart.ps1",
                "setup_named_tunnel.ps1",
                "setup_permanent_domain.bat",
                "server.py",
                "dashboard.html",
                "requirements.txt",
                "README.md",
            ]:
                self.assertIn(req, names, f"Missing {req} in ZIP")
            for forbidden in [
                ".mcp_secret",
                ".ngrok_domain",
                ".tunnel_token",
                ".tunnel_hostname",
                "current_tunnel_url.txt",
            ]:
                self.assertNotIn(forbidden, names, f"Leaked secret/state {forbidden} in ZIP!")
            for n in names:
                self.assertFalse(n.endswith(".log"), f"Log file leaked in ZIP: {n}")

    def test_dashboard_and_local_terminal_api(self):
        from starlette.testclient import TestClient
        import server

        client = TestClient(server.make_app(), client=("127.0.0.1", 50000))
        # Localhost gets Web UI
        r = client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Gemini PC Workspace Pro", r.text)
        self.assertIn("/api/term", r.text)

        # Public/forwarded request must NOT see Web UI or terminal API
        r_pub = client.get("/", headers={"x-forwarded-for": "1.2.3.4"})
        self.assertEqual(r_pub.status_code, 404)
        r_pub_term = client.post("/api/term", json={"command": "echo hi"}, headers={"x-forwarded-for": "1.2.3.4"})
        self.assertEqual(r_pub_term.status_code, 404)

        # Localhost status & terminal work
        st = client.get("/api/status")
        self.assertEqual(st.status_code, 200)
        self.assertIn("mcp_url", st.json())

        tr = client.post("/api/term", json={"command": "echo TERM_OK", "working_dir": "."})
        self.assertEqual(tr.status_code, 200)
        self.assertIn("TERM_OK", tr.json().get("output", ""))

        sr = client.post("/api/service", json={"action": "ping"})
        self.assertEqual(sr.status_code, 200)
        self.assertTrue(sr.json().get("ok"))
        self.assertEqual(
            client.post("/api/service", json={"action": "ping"}, headers={"x-forwarded-for": "1.2.3.4"}).status_code,
            404,
        )

    def test_single_file_bat_installer_valid(self):
        bat_path = ROOT / "dist" / "Gemini-PC-Workspace-Pro-Setup.bat"
        self.assertTrue(bat_path.exists(), "Single-file setup .bat not built yet")
        txt = bat_path.read_text(encoding="utf-8", errors="ignore")
        self.assertIn("PAYLOAD_ZIP_B64", txt)
        self.assertIn("install.ps1", txt)
        self.assertIn("launcher.ps1", txt)


if __name__ == "__main__":
    unittest.main()
