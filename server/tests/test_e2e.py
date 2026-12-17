"""Teste de ponta a ponta: servidor real + agente real, comunicando por HTTPS/WSS.

Executar:  cd server && python -m pytest -v tests
(Em Linux sem monitor, os testes de tela usam Xvfb se estiver instalado.)
"""
import asyncio
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
RUNNER = Path(__file__).resolve().parent / "agent_runner.py"
PIN = "4826"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(pred, timeout=20, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("tempo esgotado")


@pytest.fixture(scope="module")
def env():
    tmp = Path(tempfile.mkdtemp(prefix="danhub-test-"))
    port = free_port()
    xvfb = None
    display = os.environ.get("DISPLAY")
    if not display and shutil.which("Xvfb"):
        display = ":97"
        xvfb = subprocess.Popen(["Xvfb", display, "-screen", "0", "1280x720x24"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
    log = open(tmp / "server.log", "w")
    server = subprocess.Popen([sys.executable, "-m", "danhub", "--port", str(port)], cwd=SERVER_DIR,
                              env={**os.environ, "DANHUB_DATA": str(tmp / "data"), "DANHUB_SCAN_INTERVAL": "3600"},
                              stdout=log, stderr=subprocess.STDOUT)
    base = f"https://127.0.0.1:{port}"
    client = httpx.Client(base_url=base, verify=False, timeout=20, trust_env=False)
    wait_for(lambda: _ok(client))
    text = (tmp / "server.log").read_text()
    code = re.search(r"instalação do Dan Hub:\s*\n\s*(\S+)", text).group(1)
    fp = re.search(r"SHA-256\):\s*(\S+)", text).group(1)
    agent_home = tmp / "agent"
    agent_home.mkdir()
    shared = tmp / "agent-shared"
    (agent_home / "agent.toml").write_text(
        f'shared_folder = "{shared.as_posix()}"\nallow_screen = true\nallow_power = false\n'
        'metrics_interval = 2\n[commands]\neco = { cmd = ["echo", "ola-dan-hub"], description = "Teste" }\n')
    yield {"tmp": tmp, "base": base, "client": client, "code": code, "fp": fp, "port": port,
           "agent_home": agent_home, "shared": shared, "display": display, "procs": []}
    for p in [server]:
        p.terminate()
    if xvfb:
        xvfb.terminate()
    log.close()


def _ok(client):
    try:
        return client.get("/api/health").status_code == 200
    except httpx.HTTPError:
        return False


def agent_env(env, **extra):
    e = {**os.environ, "DANHUB_AGENT_HOME": str(env["agent_home"]), **extra}
    if env["display"]:
        e["DISPLAY"] = env["display"]
    return e


# ------------------------------------------------------------------ autenticação
def test_setup_requires_code(env):
    c = env["client"]
    assert c.get("/api/auth/status").json()["needs_setup"] is True
    r = c.post("/api/auth/setup", json={"setup_code": "ERRADO", "username": "dan", "password": "senhaforte123"})
    assert r.status_code == 403
    r = c.post("/api/auth/setup", json={"setup_code": env["code"], "username": "dan", "password": "curta"})
    assert r.status_code == 400
    r = c.post("/api/auth/setup", json={"setup_code": env["code"], "username": "dan",
                                        "password": "senhaforte123", "pin": PIN})
    assert r.status_code == 200
    env["token"] = r.json()["token"]
    env["h"] = {"authorization": f"Bearer {env['token']}"}
    assert c.post("/api/auth/setup", json={"setup_code": env["code"], "username": "outro", "password": "senhaforte123"}).status_code == 409


def test_login_and_pin(env):
    c = env["client"]
    assert c.post("/api/auth/login", json={"username": "dan", "password": "errada"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "dan", "pin": PIN}).status_code == 200
    me = c.get("/api/auth/me", headers=env["h"]).json()
    assert me["role"] == "admin" and me["has_pin"]
    assert c.get("/api/devices").status_code == 401


def test_viewer_cannot_modify(env):
    c = env["client"]
    r = c.post("/api/users", headers=env["h"], json={"username": "visita", "password": "senhavisita1", "role": "viewer"})
    assert r.status_code == 428  # exige confirmação por PIN
    r = c.post("/api/users", headers=env["h"], json={"username": "visita", "password": "senhavisita1",
                                                     "role": "viewer", "confirm": PIN})
    assert r.status_code == 200
    tok = c.post("/api/auth/login", json={"username": "visita", "password": "senhavisita1"}).json()["token"]
    vh = {"authorization": f"Bearer {tok}"}
    assert c.get("/api/devices", headers=vh).status_code == 200
    assert c.put("/api/share/upload?name=x.txt", headers=vh, content=b"x").status_code == 403
    assert c.post("/api/scan", headers=vh).status_code == 403


# ------------------------------------------------------------------ pareamento
def test_pairing_rejects_wrong_fingerprint(env):
    p = subprocess.run([sys.executable, str(RUNNER), "pair", env["base"], "--fingerprint", "AA:BB"],
                       env=agent_env(env), capture_output=True, text=True, timeout=30)
    assert p.returncode == 1 and "NÃO confere" in p.stdout


def test_pairing_flow(env):
    c = env["client"]
    proc = subprocess.Popen([sys.executable, str(RUNNER), "pair", env["base"], "--fingerprint", env["fp"]],
                            env=agent_env(env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    pairing = wait_for(lambda: (c.get("/api/agents", headers=env["h"]).json()["pairings"] or [None])[0])
    out = ""
    while "Código de pareamento" not in out:
        out += proc.stdout.readline()
    code = re.search(r"Código de pareamento:\s+(\d{3}) (\d{3})", out)
    code = code.group(1) + code.group(2)
    r = c.post(f"/api/pairings/{pairing['id']}/approve", headers=env["h"], json={"code": "000000"})
    assert r.status_code == 400
    r = c.post(f"/api/pairings/{pairing['id']}/approve", headers=env["h"], json={"code": code})
    assert r.status_code == 200
    proc.wait(20)
    assert proc.returncode == 0
    state = json.loads((env["agent_home"] / "state.json").read_text())
    assert state["fingerprint"] == env["fp"] and state["token"]


def test_agent_with_bad_token_is_refused(env):
    from websockets.sync.client import connect
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    state = json.loads((env["agent_home"] / "state.json").read_text())
    with connect(env["base"].replace("https", "wss") + "/api/agent/ws", ssl=ctx) as ws:
        ws.send(json.dumps({"type": "hello", "mode": "auth", "agent_id": state["agent_id"], "token": "falso"}))
        assert json.loads(ws.recv())["type"] == "auth.failed"


# ------------------------------------------------------------------ agente rodando
@pytest.fixture(scope="module")
def running_agent(env):
    proc = subprocess.Popen([sys.executable, str(RUNNER), "run"], env=agent_env(env, DANHUB_TEST_CONSENT="allow"),
                            stdout=open(env["tmp"] / "agent.log", "w"), stderr=subprocess.STDOUT)
    c = env["client"]

    def find():
        for d in c.get("/api/devices", headers=env["h"]).json():
            if d["agent"] and d["agent"]["connected"] and d.get("metrics"):
                return d
    dev = wait_for(find, 30)
    env["device"] = dev
    yield dev
    proc.terminate()


def test_agent_device_and_capabilities(env, running_agent):
    d = running_agent
    assert d["integration"] == "integrated"
    caps = d["capabilities"]
    assert caps["monitoring"]["status"] == "available"
    assert caps["files"]["status"] == "available"
    assert caps["commands"]["status"] == "available"
    # allow_power = false: o agente não desliga; resta, no máximo, ligar via Wake-on-LAN pela rede
    assert caps["power"]["via"] != "Agente Dan Hub"
    assert caps["remote_input"]["status"] == "pending"
    assert d["metrics"]["mem_total"] > 0


def test_processes_and_commands(env, running_agent):
    c, h, did = env["client"], env["h"], running_agent["id"]
    procs = c.get(f"/api/devices/{did}/processes", headers=h).json()
    assert procs["total"] > 0
    assert c.post(f"/api/devices/{did}/command", headers=h, json={"name": "eco"}).status_code == 428
    assert c.post(f"/api/devices/{did}/command", headers=h, json={"name": "eco", "confirm": "0000"}).status_code == 403
    r = c.post(f"/api/devices/{did}/command", headers=h, json={"name": "eco", "confirm": PIN})
    assert r.status_code == 200 and "ola-dan-hub" in r.json()["stdout"]
    r = c.post(f"/api/devices/{did}/command", headers=h, json={"name": "rm -rf /", "confirm": PIN})
    assert r.status_code == 409
    r = c.post(f"/api/devices/{did}/power", headers=h, json={"action": "shutdown", "confirm": PIN})
    assert r.status_code == 409 and "bloqueado" in r.json()["detail"]


def test_file_roundtrip(env, running_agent):
    c, h, did = env["client"], env["h"], running_agent["id"]
    payload = os.urandom(3 * 1024 * 1024 + 17)
    r = c.put("/api/share/upload", params={"name": "vídeo teste.bin"}, headers=h, content=payload)
    assert r.status_code == 200
    path = r.json()["path"]
    r = c.post("/api/share/send", headers=h, json={"paths": [path], "device_id": did})
    assert r.status_code == 200
    received = env["shared"] / "Recebidos" / "vídeo teste.bin"
    wait_for(lambda: received.exists() and received.stat().st_size == len(payload))
    assert hashlib.sha256(received.read_bytes()).digest() == hashlib.sha256(payload).digest()

    (env["shared"] / "do-pc.txt").write_text("conteúdo do computador")
    listing = c.get(f"/api/share/device/{did}/list", headers=h).json()
    assert any(i["name"] == "do-pc.txt" for i in listing["items"])
    c.post(f"/api/share/device/{did}/fetch", headers=h, json={"paths": ["do-pc.txt", "../../segredo"]})

    def fetched():
        ts = c.get("/api/share/transfers", headers=h).json()
        pulls = [t for t in ts if t["direction"] == "pull"]
        return pulls if len(pulls) == 2 and all(t["status"] != "running" for t in pulls) else None
    pulls = {t["filename"]: t for t in wait_for(fetched)}
    assert pulls["do-pc.txt"]["status"] == "done"
    assert pulls["segredo"]["status"] == "failed"
    url = c.post("/api/share/download-token", headers=h, json={"paths": [pulls["do-pc.txt"]["target"][5:]]}).json()["url"]
    assert c.get(url).text == "conteúdo do computador"
    assert c.get(url).status_code == 404  # link de uso único


def test_automation_forwards_uploads(env, running_agent):
    c, h, did = env["client"], env["h"], running_agent["id"]
    c.post("/api/share/folder", headers=h, json={"path": "", "name": "ParaPC"})
    r = c.post("/api/automations", headers=h, json={
        "name": "Encaminhar ParaPC", "trigger": {"type": "file.uploaded", "folder": "ParaPC"},
        "actions": [{"type": "share.send", "device_id": did}, {"type": "log", "message": "Enviado {file}"}]})
    assert r.status_code == 200
    c.put("/api/share/upload", params={"name": "auto.txt", "path": "ParaPC"}, headers=h, content=b"automatico")
    target = env["shared"] / "Recebidos" / "auto.txt"
    wait_for(lambda: target.exists())
    assert target.read_bytes() == b"automatico"
    events = c.get("/api/events", headers=h, params={"category": "automation"}).json()
    assert any("Enviado auto.txt" in e["message"] for e in events)
    # ação sensível em automação exige PIN
    r = c.post("/api/automations", headers=h, json={"name": "x", "trigger": {"type": "manual"},
                                                    "actions": [{"type": "command", "device_id": did, "name": "eco"}]})
    assert r.status_code == 428


@pytest.mark.skipif(not (os.environ.get("DISPLAY") or shutil.which("Xvfb")), reason="sem servidor gráfico")
def test_screen_stream(env, running_agent):
    c, h, did = env["client"], env["h"], running_agent["id"]
    assert c.post("/api/screen/sessions", headers=h, json={"device_id": did}).status_code == 428
    s = c.post("/api/screen/sessions", headers=h, json={"device_id": did, "confirm": PIN, "fps": 5}).json()

    async def view():
        import websockets
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        url = env["base"].replace("https", "wss") + f"/api/screen/ws/{s['id']}"
        async with websockets.connect(url, ssl=ctx) as ws:
            await ws.send(json.dumps({"token": env["token"]}))
            frames = 0
            while frames < 3:
                msg = await asyncio.wait_for(ws.recv(), 15)
                if isinstance(msg, bytes):
                    assert msg[:2] == b"\xff\xd8"  # JPEG
                    frames += 1
            await ws.send(json.dumps({"type": "stop"}))
            return frames

    assert asyncio.run(view()) == 3
    wait_for(lambda: all(x["status"] == "ended" for x in c.get("/api/screen/sessions", headers=h).json()))


def test_manual_device_and_audit(env):
    c, h = env["client"], env["h"]
    r = c.post("/api/devices", headers=h, json={"ip": "192.168.77.20", "name": "TV da Sala", "device_type": "tv"})
    assert r.status_code == 200
    d = r.json()
    assert d["manual"] and d["type"] == "tv" and d["integration"] in ("discovered", "integrable")
    assert c.patch(f"/api/devices/{d['id']}", headers=h, json={"custom_name": "TV Sala"}).json()["name"] == "TV Sala"
    audit = c.get("/api/events", headers=h, params={"category": "audit"}).json()
    kinds = {e["kind"] for e in audit}
    assert {"auth.setup", "auth.failed", "agent.paired", "device.command", "device.manual"} <= kinds


# ------------------------------------------------------------------ v0.2: personalização, apps, Android
def test_ui_prefs_live(env):
    c, h = env["client"], env["h"]
    assert c.get("/api/ui/public").json()["house_name"] == "Minha casa"
    r = c.put("/api/ui", headers=h, json={"house_name": "Casa do Dan", "accent": "#34d399", "menu_hidden": ["screen", "dashboard"]})
    assert r.status_code == 200 and r.json()["menu_hidden"] == ["screen"]
    assert c.put("/api/ui", headers=h, json={"accent": "verde"}).status_code == 400
    pub = c.get("/api/ui/public").json()
    assert pub["house_name"] == "Casa do Dan" and pub["accent"] == "#34d399"


def test_setup_code_only_local_and_app_info(env):
    c = env["client"]
    assert c.get("/api/auth/setup-code").json()["code"] is None  # já configurado
    info = c.get("/api/app/info").json()
    assert info["android"] is None and info["hub_version"]
    assert c.get("/app/DanHub.apk").status_code == 404


def _ws(env):
    from websockets.sync.client import connect
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return connect(env["base"].replace("https", "wss") + "/api/agent/ws", ssl=ctx, max_size=None)


def test_android_agent_protocol(env):
    """Simula o app Android: pareamento local (loopback), tipo TV Box, envio do aparelho ao Hub e 'enviar e abrir'."""
    import uuid
    c, h = env["client"], env["h"]
    key = (env["tmp"] / "data" / "local-pair.key").read_text().strip()
    agent_id = str(uuid.uuid4())
    with _ws(env) as ws:  # chave errada é recusada
        ws.send(json.dumps({"type": "hello", "mode": "local", "agent_id": agent_id, "local_key": "x"}))
        assert json.loads(ws.recv())["type"] == "pair.rejected"
    with _ws(env) as ws:
        ws.send(json.dumps({"type": "hello", "mode": "local", "agent_id": agent_id, "local_key": key, "hostname": "TV Box Sala"}))
        token = json.loads(ws.recv())["token"]

    feats = {"volume": True, "media": True, "open_media": True, "no_commands": True, "screen": False,
             "screen_reason": "Próxima fase"}
    hello = {"type": "hello", "mode": "auth", "agent_id": agent_id, "token": token, "hostname": "TV Box Sala",
             "version": "0.2.0", "platform": {"system": "Android", "release": "11", "kind": "tvbox", "model": "X96 Max"},
             "macs": [], "ips": ["192.168.0.77"],
             "policy": {"shared_folder": "Downloads/DanHub", "allow_screen": False, "allow_power": False,
                        "allow_file_receive": True, "allow_file_send": True, "features": feats}, "commands": []}
    with _ws(env) as ws:
        ws.send(json.dumps(hello))
        ok = json.loads(ws.recv())
        assert ok["type"] == "auth.ok"
        dev = c.get(f"/api/devices/{ok['device_id']}", headers=h).json()
        assert dev["type"] == "tvbox" and dev["model"] == "X96 Max"
        assert dev["capabilities"]["cast"]["status"] == "available"
        assert "commands" not in dev["capabilities"]

        # aparelho → Hub ("Compartilhar" no celular)
        data = os.urandom(300_000)
        ws.send(json.dumps({"type": "file.offer", "ref": "r1", "name": "foto do celular.jpg", "size": len(data)}))
        acc = json.loads(ws.recv())
        while acc.get("type") != "file.accepted":
            acc = json.loads(ws.recv())
        fid = acc["id"]
        ws.send(json.dumps({"type": "file.begin", "id": fid, "name": "foto do celular.jpg", "size": len(data)}))
        ws.send(bytes([1]) + uuid.UUID(fid).bytes + data)
        ws.send(json.dumps({"type": "file.end", "id": fid, "sha256": hashlib.sha256(data).hexdigest()}))
        target = env["tmp"] / "data" / "share" / "Recebidos" / "TV Box Sala" / "foto do celular.jpg"
        wait_for(lambda: target.exists())
        assert target.read_bytes() == data

        # Hub → aparelho com "abrir"
        c.put("/api/share/upload", params={"name": "filme.mp4"}, headers=h, content=b"video")
        r = c.post("/api/share/send", headers=h, json={"paths": ["filme.mp4"], "device_id": ok["device_id"], "open": True})
        assert r.status_code == 200
        begin = json.loads(ws.recv())
        while begin.get("type") != "file.begin":
            begin = json.loads(ws.recv())
        assert begin["open"] is True and begin["name"] == "filme.mp4"
