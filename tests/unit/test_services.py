import pytest

from taoyan.tools.services import PRINTERS, USUAL, recognise

MYSQL = b"\x4a\x00\x00\x00\x0a8.4.3\x00\x08\x00\x00\x00abcdefgh\x00"


@pytest.mark.parametrize("said, service, text", [
    (b"SSH-2.0-OpenSSH_10.2\r\n", "SSH", "OpenSSH_10.2"), (b"SSH-2.0-OpenSSH_8.9p1 Ubuntu-3\r\n\x00\x00junk", "SSH", "OpenSSH_8.9p1 Ubuntu-3"),
    (b"SSH-1.99-Cisco-1.25\n", "SSH", "Cisco-1.25"), (b"RFB 003.889\n", "screen sharing", None),
    (MYSQL, "MySQL", "8.4.3"), (b"\x5b\x00\x00\x00\x0a5.5.5-10.6.12-MariaDB\x00x", "MySQL", "5.5.5-10.6.12-MariaDB"),
    (b"F\x00\x00\x00\xffj\x04Host '10.9.8.4' is not allowed to connect to this MySQL server", "MySQL", None),
    (b"220 mail.lab ESMTP Postfix\r\n", "mail", "mail.lab ESMTP Postfix"), (b"220 (vsFTPd 3.0.3)\r\n", "FTP", "(vsFTPd 3.0.3)"),
    (b"220-Welcome\r\n220 ready\r\n", None, "220-Welcome"), (b"+OK Dovecot ready.\r\n", "mail (POP3)", "Dovecot ready."),
    (b"* OK [CAPABILITY IMAP4rev1] Dovecot ready.\r\n", "mail (IMAP)", "[CAPABILITY IMAP4rev1] Dovecot ready."),
    (b"hello there\nmore\n", None, "hello there"), (b"\r\n\r\nlogin: ", None, "login:"), (b"", None, None),
    (b"\x01\x00\x00\x00", None, None), (b"\xff\xfd\x18\xff\xfd\x20", None, None), (b"\x00\x01\x02ab\x90\x91\x92\x93", None, None),
    (b"SSH-", None, "SSH-"), (b"\x00\x00\x00\x00\x0a", None, None)])
def test_recognise(said, service, text):
    assert recognise(said) == (service, text)


def test_the_usual_ports():
    assert 140 <= len(USUAL) <= 160 and all(1 <= port <= 65535 and name for port, name in USUAL.items())
    assert {21, 22, 80, 443, 445, 3000, 3306, 5000, 5173, 5432, 5900, 6379, 8000, 8080, 27017, 62078} < set(USUAL)
    assert {515, 631, 9100, 9101, 9107} < PRINTERS and all(USUAL[port] == "printer" for port in PRINTERS)
    assert {port for port, name in USUAL.items() if name == "printer"} == PRINTERS
    assert USUAL[8000] == USUAL[80] == "web" and USUAL[5000] == "AirPlay"
