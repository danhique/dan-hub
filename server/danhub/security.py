"""Segurança: senhas, PIN, sessões, papéis, confirmação de ações sensíveis,
bloqueio por tentativas, restrição à rede local e certificado TLS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import secrets
import time
from collections import defaultdict
from pathlib import Path

from fastapi import Depends, HTTPException, Request, status

from .config import settings
from .db import get_db, new_id, now

ROLES = {"viewer": 0, "operator": 1, "admin": 2}
ROLE_LABELS = {"viewer": "Visualizador", "operator": "Operador", "admin": "Administrador"}


# ---------------------------------------------------------------- hashing
def hash_secret(secret: str) -> str:
    """scrypt (biblioteca padrão) com sal aleatório."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(secret.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_secret(secret: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, salt_b64, digest_b64 = stored.split("$")
        salt, digest = base64.b64decode(salt_b64), base64.b64decode(digest_b64)
    except ValueError:
        return False
    candidate = hashlib.scrypt(secret.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(candidate, digest)


def token_hash(token: str) -> str:
    """Tokens longos e aleatórios: SHA-256 basta (não são senhas humanas)."""
    return hashlib.sha256(token.encode()).hexdigest()


def validate_password(pw: str) -> None:
    if len(pw) < 8:
        raise HTTPException(400, "A senha precisa ter pelo menos 8 caracteres.")


def validate_pin(pin: str) -> None:
    if not (pin.isdigit() and 4 <= len(pin) <= 8):
        raise HTTPException(400, "O PIN precisa ter de 4 a 8 dígitos.")
    if len(set(pin)) == 1 or pin in "0123456789" or pin in "9876543210":
        raise HTTPException(400, "PIN muito previsível (sequência ou dígitos repetidos).")


# ---------------------------------------------------------------- bloqueio
class Throttle:
    """Bloqueio progressivo por IP após falhas de autenticação."""

    def __init__(self, max_failures: int = 5, window: int = 300, lockout: int = 300):
        self.max_failures, self.window, self.lockout = max_failures, window, lockout
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._locked_until: dict[str, float] = {}

    def check(self, key: str) -> None:
        until = self._locked_until.get(key, 0)
        if until > time.time():
            raise HTTPException(429, f"Muitas tentativas. Aguarde {int(until - time.time())} s.")

    def fail(self, key: str) -> None:
        t = time.time()
        attempts = [x for x in self._failures[key] if t - x < self.window] + [t]
        self._failures[key] = attempts
        if len(attempts) >= self.max_failures:
            self._locked_until[key] = t + self.lockout
            self._failures[key] = []

    def success(self, key: str) -> None:
        self._failures.pop(key, None)


login_throttle = Throttle()
pin_throttle = Throttle(max_failures=5, window=600, lockout=900)
confirm_throttle = Throttle(max_failures=5, window=300, lockout=600)
pairing_throttle = Throttle(max_failures=5, window=300, lockout=600)


# ---------------------------------------------------------------- rede local
def is_lan_address(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_private or addr.is_loopback or addr.is_link_local


def is_loopback(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_loopback


def local_pair_key() -> str:
    """Chave gravada na pasta de dados: só quem tem acesso ao disco deste computador a lê."""
    path = settings.data_dir / "local-pair.key"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text(encoding="utf-8").strip()


def client_ip(request: Request) -> str:
    # Não confiamos em X-Forwarded-For: o Dan Hub não deve ficar atrás de proxies públicos.
    return request.client.host if request.client else "?"


# ---------------------------------------------------------------- sessões
def create_session(user_id: str, ip: str, user_agent: str) -> str:
    token = secrets.token_urlsafe(32)
    t = now()
    get_db().execute(
        "INSERT INTO sessions(token_hash,user_id,created_at,expires_at,ip,user_agent) VALUES(?,?,?,?,?,?)",
        (token_hash(token), user_id, t, t + settings.session_hours * 3600, ip, user_agent[:200]),
    )
    return token


def user_from_token(token: str | None) -> dict | None:
    if not token:
        return None
    row = get_db().one(
        "SELECT u.id,u.username,u.role,u.pin_hash IS NOT NULL AS has_pin, s.expires_at "
        "FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",
        (token_hash(token),),
    )
    if not row or row["expires_at"] < now():
        return None
    row["has_pin"] = bool(row["has_pin"])
    return row


def _bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


async def current_user(request: Request) -> dict:
    user = user_from_token(_bearer(request))
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida ou expirada.")
    request.state.user = user
    return user


def require(role: str):
    async def dep(user: dict = Depends(current_user)) -> dict:
        if ROLES.get(user["role"], -1) < ROLES[role]:
            raise HTTPException(403, f"Esta ação exige o papel {ROLE_LABELS[role]}.")
        return user
    return dep


def verify_confirmation(user: dict, confirm: str | None, ip: str) -> None:
    """Ações sensíveis (desligar, comandos, tela, ADB, revogar) exigem PIN ou senha de novo."""
    if not confirm:
        raise HTTPException(428, "Confirme com seu PIN ou senha.")
    key = f"{user['id']}:{ip}"
    confirm_throttle.check(key)
    row = get_db().one("SELECT password_hash,pin_hash FROM users WHERE id=?", (user["id"],))
    if row and (verify_secret(confirm, row["pin_hash"]) or verify_secret(confirm, row["password_hash"])):
        confirm_throttle.success(key)
        return
    confirm_throttle.fail(key)
    raise HTTPException(403, "PIN ou senha incorretos.")


# ---------------------------------------------------------------- tokens de download
_download_tokens: dict[str, tuple[str, float, str]] = {}


def issue_download_token(path: str, user: str, ttl: int = 120) -> str:
    tok = secrets.token_urlsafe(24)
    _download_tokens[tok] = (path, time.time() + ttl, user)
    return tok


def consume_download_token(tok: str) -> tuple[str, str] | None:
    item = _download_tokens.pop(tok, None)
    if not item or item[1] < time.time():
        return None
    return item[0], item[2]


# ---------------------------------------------------------------- código de instalação
def setup_code() -> str | None:
    """Código exibido no console na primeira execução; impede que outra pessoa
    no Wi‑Fi crie a conta de administrador antes de você."""
    db = get_db()
    if db.one("SELECT 1 FROM users LIMIT 1"):
        return None
    code = db.kv_get("setup_code")
    if not code:
        code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
        db.kv_set("setup_code", code)
    return code


# ---------------------------------------------------------------- TLS
def ensure_certificate(data_dir: Path, hostnames: list[str], ips: list[str]) -> tuple[Path, Path, str]:
    """Gera (uma vez) um certificado autoassinado para HTTPS na LAN.
    Retorna (cert, chave, impressão digital SHA-256)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    import datetime

    cert_path, key_path = data_dir / "tls-cert.pem", data_dir / "tls-key.pem"
    if not cert_path.exists() or not key_path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Dan Hub"),
                          x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Dan Hub (local)")])
        alt = [x509.DNSName(h) for h in {*hostnames, "localhost"}]
        alt += [x509.IPAddress(ipaddress.ip_address(i)) for i in {*ips, "127.0.0.1"}]
        start = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
        cert = (
            x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(start + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )
        key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                               serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        try:
            key_path.chmod(0o600)
        except OSError:
            pass
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    from cryptography.hazmat.primitives import serialization as ser
    fp = hashlib.sha256(cert.public_bytes(ser.Encoding.DER)).hexdigest()
    return cert_path, key_path, fp


def format_fingerprint(fp: str) -> str:
    return ":".join(fp[i:i + 2] for i in range(0, len(fp), 2)).upper()


def new_user(username: str, password: str, role: str, pin: str | None = None) -> str:
    uid = new_id()
    get_db().execute(
        "INSERT INTO users(id,username,password_hash,pin_hash,role,created_at) VALUES(?,?,?,?,?,?)",
        (uid, username, hash_secret(password), hash_secret(pin) if pin else None, role, now()),
    )
    return uid
