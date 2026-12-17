"""Testes de unidade: segurança, classificação e protocolo NetBIOS."""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from danhub.discovery.classify import classify  # noqa: E402
from danhub.discovery.netbios import _parse  # noqa: E402
from danhub.discovery.netinfo import is_randomized_mac, normalize_mac  # noqa: E402
from danhub.security import Throttle, hash_secret, is_lan_address, verify_secret  # noqa: E402


def test_hash_roundtrip():
    h = hash_secret("senha-forte-1")
    assert verify_secret("senha-forte-1", h)
    assert not verify_secret("errada", h)
    assert hash_secret("x") != hash_secret("x")  # sal aleatório


def test_lan_only():
    assert is_lan_address("192.168.0.10") and is_lan_address("10.1.2.3") and is_lan_address("127.0.0.1")
    assert is_lan_address("::ffff:192.168.1.5")
    assert not is_lan_address("8.8.8.8") and not is_lan_address("2001:4860::1")


def test_throttle_locks():
    t = Throttle(max_failures=3, window=60, lockout=60)
    for _ in range(3):
        t.fail("ip")
    try:
        t.check("ip")
        raise AssertionError("deveria bloquear")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 429


def test_mac_helpers():
    assert normalize_mac("AA-BB-CC-DD-EE-FF") == "aa:bb:cc:dd:ee:ff"
    assert normalize_mac("00:00:00:00:00:00") is None
    assert is_randomized_mac("da:a1:19:00:00:01") and not is_randomized_mac("3c:5a:b4:00:00:00")


def test_classify_signals():
    cast = {"mdns": {"services": {"_googlecast._tcp": {}, "_androidtvremote2._tcp": {}}, "hostnames": [], "txt": {}}}
    assert classify(cast)[0] == "tvbox"
    samsung = {"ssdp": {"device_type": "urn:schemas-upnp-org:device:MediaRenderer:1", "manufacturer": "Samsung Electronics"},
               "ports": [8001, 8002]}
    assert classify(samsung) == ("tv", "Tizen")
    win = {"netbios": {"name": "DESKTOP-ABC"}, "ports": [135, 139, 445]}
    assert classify(win) == ("computer", "Windows")
    assert classify({"is_gateway": True})[0] == "router"
    assert classify({"hostname": "Galaxy-S23"})[0] == "phone"
    assert classify({"mac": "da:a1:19:00:00:01"})[0] == "phone"
    assert classify({})[0] == "unknown"


def test_netbios_parse():
    header = b"\x00" * 12 + b"\x20" + b"A" * 32 + b"\x00" + struct.pack(">HHIH", 0x21, 1, 0, 100)
    entry = b"DESKTOP-DAN    " + b"\x00" + struct.pack(">H", 0x0400)
    group = b"WORKGROUP      " + b"\x00" + struct.pack(">H", 0x8400)
    data = header + bytes([2]) + entry + group + bytes.fromhex("3c5ab4112233")
    out = _parse(data)
    assert out == {"name": "DESKTOP-DAN", "workgroup": "WORKGROUP", "mac": "3c:5a:b4:11:22:33"}
