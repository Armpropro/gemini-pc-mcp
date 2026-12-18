import base64
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
import urllib.parse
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
                "connectors.py",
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

        with TestClient(server.make_app(), client=("127.0.0.1", 50000)) as client:
            r = client.get("/")
            self.assertEqual(r.status_code, 200)
            self.assertIn("Gemini PC Workspace Pro", r.text)
            self.assertIn("/api/term", r.text)
            self.assertIn("/api/clients", r.text)

            # Public/forwarded request must NOT see Web UI, terminal API, or clients API
            pub_hdrs = {"x-forwarded-for": "1.2.3.4", "x-forwarded-host": "demo.ngrok-free.dev"}
            self.assertEqual(client.get("/", headers=pub_hdrs).status_code, 404)
            self.assertEqual(client.post("/api/term", json={"command": "echo hi"}, headers=pub_hdrs).status_code, 404)
            self.assertEqual(client.get("/api/clients", headers=pub_hdrs).status_code, 404)

            # Localhost status, clients & terminal work
            st = client.get("/api/status")
            self.assertEqual(st.status_code, 200)
            self.assertIn("mcp_url", st.json())
            self.assertIn("sse_url", st.json())
            self.assertIn("openapi_url", st.json())

            cl = client.get("/api/clients")
            self.assertEqual(cl.status_code, 200)
            self.assertGreaterEqual(len(cl.json().get("local_clients", [])), 10)
            self.assertGreaterEqual(len(cl.json().get("cloud_guides", [])), 5)

            tr = client.post("/api/term", json={"command": "echo TERM_OK", "working_dir": "."})
            self.assertEqual(tr.status_code, 200)
            self.assertIn("TERM_OK", tr.json().get("output", ""))

            sr = client.post("/api/service", json={"action": "ping"})
            self.assertEqual(sr.status_code, 200)
            self.assertTrue(sr.json().get("ok"))
            self.assertEqual(client.post("/api/service", json={"action": "ping"}, headers=pub_hdrs).status_code, 404)

    def test_universal_mcp_cors_oauth_openapi_and_search_fetch(self):
        from starlette.testclient import TestClient
        import server

        sec = server.MCP_SECRET
        with TestClient(server.make_app(), client=("127.0.0.1", 50000)) as client:
            # 1. CORS OPTIONS preflight
            opt = client.options(f"/{sec}/mcp", headers={"Origin": "https://claude.ai"})
            self.assertEqual(opt.status_code, 204)
            self.assertEqual(opt.headers.get("access-control-allow-origin"), "https://claude.ai")

            # 2. Unauthenticated /mcp triggers 401 + OAuth protected-resource challenge
            unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            self.assertEqual(unauth.status_code, 401)
            self.assertIn("oauth-protected-resource", unauth.headers.get("www-authenticate", ""))

            # 3. OAuth 2.1 + PKCE Discovery & Full Handshake
            pr = client.get("/.well-known/oauth-protected-resource")
            self.assertEqual(pr.status_code, 200)
            as_meta = client.get("/.well-known/oauth-authorization-server")
            self.assertEqual(as_meta.status_code, 200)
            reg = client.post("/oauth/register", json={"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]})
            self.assertEqual(reg.status_code, 201)

            verifier = "test-pkce-verifier-0123456789abcdef0123456789"
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")

            bad_auth = client.post("/oauth/authorize", data={
                "secret": "wrong_secret",
                "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
                "code_challenge": challenge,
                "state": "xyz",
            })
            self.assertEqual(bad_auth.status_code, 403)

            good_auth = client.post("/oauth/authorize", data={
                "secret": sec,
                "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
                "code_challenge": challenge,
                "state": "xyz",
            }, follow_redirects=False)
            self.assertEqual(good_auth.status_code, 302)
            loc = good_auth.headers["location"]
            code = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query)["code"][0]

            tok_resp = client.post("/oauth/token", data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
                "code_verifier": verifier,
            })
            self.assertEqual(tok_resp.status_code, 200)
            access_token = tok_resp.json()["access_token"]

            # 4. Call /mcp using minted OAuth Bearer token
            init_payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "claude-ai", "version": "1.0"}},
            }
            mcp_hdrs = {
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json, text/event-stream",
            }
            r_mcp = client.post("/mcp", json=init_payload, headers=mcp_hdrs)
            self.assertEqual(r_mcp.status_code, 200)
            self.assertIn("protocolVersion", r_mcp.text)

            # 5. OpenAPI 3.1 + REST Tool Gateway
            oa = client.get(f"/{sec}/openapi.json")
            self.assertEqual(oa.status_code, 200)
            spec = oa.json()
            self.assertIn(f"/{sec}/api/tools/search", spec["paths"])
            self.assertIn(f"/{sec}/api/tools/fetch", spec["paths"])

            r_sys = client.post(f"/{sec}/api/tools/get_system_info", json={})
            self.assertEqual(r_sys.status_code, 200)
            self.assertTrue(r_sys.json()["ok"])
            self.assertIn("os", r_sys.json()["result"])

            # 6. ChatGPT search & fetch tools + secret guard
            r_search = client.post(f"/{sec}/api/tools/search", json={"query": "server.py"})
            self.assertEqual(r_search.status_code, 200)
            s_data = json.loads(r_search.json()["result"])
            self.assertTrue(any(item["title"] == "server.py" for item in s_data["results"]))

            r_fetch_secret = client.post(f"/{sec}/api/tools/fetch", json={"id": str(ROOT / ".mcp_secret")})
            self.assertEqual(r_fetch_secret.status_code, 400)

    def test_connectors_isolated_roundtrip(self):
        import connectors

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fake_app = td_path / "app"
            fake_home = td_path / "home"
            fake_appdata = td_path / "appdata"
            fake_app.mkdir()
            (fake_app / ".mcp_secret").write_text("dummy_secret_value_123456", encoding="ascii")
            (fake_app / ".ngrok_domain").write_text("example.ngrok-free.dev", encoding="utf-8")

            # Seed existing configs to ensure non-destructive merge + backup
            (fake_home / ".config" / "opencode").mkdir(parents=True)
            (fake_home / ".config" / "opencode" / "opencode.json").write_text('{"model": "opencode/beam-free"}', encoding="utf-8")
            (fake_home / ".codex").mkdir(parents=True)
            (fake_home / ".codex" / "config.toml").write_text('model = "gpt-5"\n', encoding="utf-8")
            (fake_home / ".hermes").mkdir(parents=True)
            (fake_home / ".hermes" / "config.yaml").write_text("mcp_servers:\n  time:\n    command: uvx\n", encoding="utf-8")
            (fake_home / ".agents").mkdir(parents=True)
            (fake_home / ".claude").mkdir(parents=True)
            (fake_appdata / "Claude").mkdir(parents=True)

            res = connectors.connect_all_detected(fake_app, home_dir=fake_home, appdata_dir=fake_appdata)
            connected_ids = {r["id"] for r in res}
            self.assertIn("opencode", connected_ids)
            self.assertIn("codex", connected_ids)
            self.assertIn("hermes", connected_ids)
            self.assertIn("freebuff", connected_ids)
            self.assertIn("claude_desktop", connected_ids)

            oc = json.loads((fake_home / ".config" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
            self.assertEqual(oc["model"], "opencode/beam-free")
            self.assertIn("pc-workspace", oc["mcp"])
            self.assertTrue((fake_home / ".config" / "opencode" / "opencode.json.bak").exists())

            toml_txt = (fake_home / ".codex" / "config.toml").read_text(encoding="utf-8")
            self.assertIn("[mcp_servers.pc_workspace]", toml_txt)

            # Disconnect test
            connectors.disconnect_client("codex", fake_app, home_dir=fake_home, appdata_dir=fake_appdata)
            toml_after = (fake_home / ".codex" / "config.toml").read_text(encoding="utf-8")
            self.assertNotIn("[mcp_servers.pc_workspace]", toml_after)

    def test_single_file_bat_installer_valid(self):
        bat_path = ROOT / "dist" / "Gemini-PC-Workspace-Pro-Setup.bat"
        self.assertTrue(bat_path.exists(), "Single-file setup .bat not built yet")
        txt = bat_path.read_text(encoding="utf-8", errors="ignore")
        self.assertIn("PAYLOAD_ZIP_B64", txt)
        self.assertIn("install.ps1", txt)
        self.assertIn("launcher.ps1", txt)


if __name__ == "__main__":
    unittest.main()
