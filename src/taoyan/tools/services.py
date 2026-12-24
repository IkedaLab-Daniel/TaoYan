"""What usually runs on a port, and what a service says about itself in its first words."""
from __future__ import annotations

import re

_WEB = """80 81 443 1313 3000 3001 3002 3003 3030 3333 4000 4040 4200 4321 4443 4567 5001 5173 5174 5500 5601 6006 7001
7777 8000 8001 8002 8008 8010 8025 8069 8080 8081 8082 8083 8088 8090 8096 8100 8123 8181 8200 8384 8443 8500 8501 8888
8889 9000 9001 9080 9090 9091 9443 9999 10000 15672 18080 32400"""
_OTHERS = {
    "FTP": (21, 990, 2121), "SSH": (22, 2022, 2222), "Telnet": (23,), "mail": (25, 465, 587, 1025), "DNS": (53,),
    "mail (POP3)": (110, 995), "mail (IMAP)": (143, 993), "Kerberos": (88,), "RPC": (111,), "Windows RPC": (135,),
    "file sharing": (139, 445, 548, 2049), "directory (LDAP)": (389, 636), "remote shell": (512, 513, 514),
    "printer": (515, 631, 6101, *range(9100, 9110)), "video stream": (554, 8554), "rsync": (873,), "VMware": (902,),
    "proxy": (1080, 3128), "SQL Server": (1433,), "Oracle": (1521,), "VPN": (1723,),
    "MQTT": (1883, 8883), "ZooKeeper": (2181,), "Docker": (2375, 2376), "etcd": (2379,), "Apple Remote Desktop": (3283,),
    "MySQL": (3306, 3307), "remote desktop": (3389,), "music sharing": (3689,), "AirPlay": (5000, 7000, 7100),
    "telephone (SIP)": (5060,), "chat (XMPP)": (5222,), "PostgreSQL": (5432, 5433),
    "Android debugging": (5555,), "RabbitMQ": (5672,), "screen sharing": (5800, 5900, 5901, 5902), "CouchDB": (5984,),
    "Windows management": (5985, 5986), "X11": (6000,), "Redis": (6379,), "Kubernetes": (6443,), "IRC": (6667,),
    "Neo4j": (7474,), "Chromecast": (8009,), "Cassandra": (9042,), "Kafka": (9092,), "Elasticsearch": (9200,),
    "Node debugger": (9229,), "memcached": (11211,), "Ollama": (11434,), "Minecraft": (25565,), "MongoDB": (27017, 27018),
    "iPhone sync": (62078,),
}
USUAL: dict[int, str] = {int(p): "web" for p in _WEB.split()} | {
    port: name for name, ports in _OTHERS.items() for port in ports}
# Nothing is ever sent there: a printer may print it.
PRINTERS = frozenset(port for port, name in USUAL.items() if name == "printer")

_SSH = re.compile(rb"SSH-\d+\.\d+-([^\r\n]+)")
_PRINTABLE = re.compile(rb"[\x20-\x7e]{3,}")


def recognise(said: bytes) -> tuple[str | None, str | None]:
    """The service and its own words, as far as its first words tell them. The words are not cleaned."""
    if m := _SSH.match(said):
        return "SSH", _text(m[1])
    if said.startswith(b"RFB "):
        return "screen sharing", None
    if said[4:5] == b"\xff" and (b"MySQL" in said or b"MariaDB" in said):
        return "MySQL", None
    if said[4:5] == b"\x0a" and (version := said[5:].split(b"\0")[0]) and re.fullmatch(rb"[\x21-\x7e]+", version):
        return "MySQL", _text(version)
    if said.startswith(b"+OK "):
        return "mail (POP3)", _line(said[4:])
    if said.startswith(b"* OK "):
        return "mail (IMAP)", _line(said[5:])
    if said.startswith((b"220 ", b"220-")):
        first = _line(said) or ""
        kind = "mail" if "smtp" in first.lower() else "FTP" if "ftp" in first.lower() else None
        return kind, first[4:] if kind else first
    return None, _line(said)


def _line(said: bytes) -> str | None:
    """The first line with something to read. None for binary data."""
    line = next((x.strip() for x in said.splitlines() if x.strip()), b"")
    return _text(line) if _PRINTABLE.fullmatch(line) else None


def _text(said: bytes) -> str:
    return said.decode("ascii", "replace").strip()
