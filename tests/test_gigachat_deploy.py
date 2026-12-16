"""Offline installer checks; never make host or network changes."""
import importlib.util
import io
import json
import subprocess
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"deploy/stage-gigachat-personal.sh"

def test_installer_shell_syntax():
    subprocess.run(["bash","-n",str(SCRIPT)],check=True)

def test_overlay_preserves_sidecar_and_mounts(tmp_path):
    names=("retail_fast.py","web_cloud.py","public_html.py","cloud_browser.py","mobile_cloud.py","agent.py","main.py")
    web=("index.html","app.js","style.css")
    old="services:\n  backend:\n    environment:\n      MARKETRADAR_OZON_MCP_URL: http://ozon-mcp-live:8765\n    volumes:\n"
    old+="".join("      - /old/"+n+":/app/server/"+n+":ro\n" for n in names)
    old+="      - /old/ozon_mcp.py:/app/server/ozon_mcp.py:ro\n"
    old+="".join("      - /old/"+n+":/app/web/"+n+":ro\n" for n in web)
    old+="  ozon-mcp-live:\n    image: ozon-customer-mcp:latest\n"
    override=tmp_path/"old.yml"
    override.write_text(old)
    block=SCRIPT.read_text().split('python3 - "$override" "$live" <<\'PY\'\n',1)[1].split("\nPY\n",1)[0]
    subprocess.run(["python3","-c",block,str(override),str(tmp_path)],check=True)
    candidate=(tmp_path/"candidate.override.yml").read_text()
    assert override.read_text()==old
    assert "  ozon-mcp-live:\n    image: ozon-customer-mcp:latest\n" in candidate
    assert "/old/ozon_mcp.py:/app/server/ozon_mcp.py:ro" in candidate
    assert candidate.count("MARKETRADAR_GIGACHAT_PERSONAL_TEST")==1
    assert candidate.count("/run/secrets/marketradar_gigachat:ro")==1
    for n in names+("semantic_identity.py","gigachat_identity.py","publication_identity.py"):
        assert str(tmp_path/n)+":/app/server/"+n+":ro" in candidate
    for n in web:
        assert str(tmp_path/n)+":/app/web/"+n+":ro" in candidate

def test_key_install_only_after_auth_and_no_rotation(tmp_path,monkeypatch,capsys):
    spec=importlib.util.spec_from_file_location("key_install",ROOT/"deploy/gigachat-key-install.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    target=tmp_path/"credentials"
    target.touch(mode=0o640)
    monkeypatch.setattr(mod,"TARGET",target)
    monkeypatch.setattr(mod.sys,"argv",["key-install"])
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,n):return json.dumps({"data":[{"id":"GigaChat-4-37B-A4B"}]}).encode()
    class Opener:
        def open(self,req,timeout):
            assert req.full_url==mod.URL
            assert req.get_header("Authorization").startswith("Bearer ")
            return Reply()
    monkeypatch.setattr(mod.urllib.request,"build_opener",lambda *a:Opener())
    def send(value):
        monkeypatch.setattr(mod.sys,"stdin",io.TextIOWrapper(io.BytesIO(value)))
        return mod.main()
    assert send(b"mock-secret") == 0
    assert target.read_bytes()==b"mock-secret"
    assert send(b"mock-secret")==0
    assert send(b"replacement")==77
    assert target.read_bytes()==b"mock-secret"
    assert send(b"bad\ninput")==65
    out=capsys.readouterr()
    assert "mock-secret" not in out.out+out.err
    assert "replacement" not in out.out+out.err
