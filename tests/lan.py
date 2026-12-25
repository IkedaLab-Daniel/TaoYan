"""A made-up network. Its addresses never leave this computer: `connector` answers for each of them itself, or leads
to a small server here."""
import socket
import threading

import dns.message
import dns.rrset

from fakes import FakeNetwork, link


class Service:
    """A TCP server on this computer that says `first` to whoever connects, and keeps what it was sent."""

    def __init__(self, first=b"", endless=False):
        self.first, self.endless, self.got = first, endless, []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(client,), daemon=True).start()

    def _talk(self, client):
        with client:
            try:
                client.sendall(self.first)
                while self.endless:
                    client.sendall(b"blah " * 1000)
                client.settimeout(5)
                self.got.append(client.recv(1000))
            except OSError:
                pass

    def close(self):
        self.server.close()


class NameServer:
    """Answers one kind of question over UDP, as a device does for its own `.local` name."""

    def __init__(self, name=None, raw=None):
        self.name, self.raw = name, raw
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                data, sender = self.socket.recvfrom(4096)
            except OSError:
                return
            if self.raw is not None:
                self.socket.sendto(self.raw, sender)
            elif self.name is not None:
                question = dns.message.from_wire(data)
                answer = dns.message.make_response(question)
                answer.answer.append(dns.rrset.from_text(question.question[0].name, 10, "IN", "PTR", self.name + "."))
                self.socket.sendto(answer.to_wire(), sender)

    def close(self):
        self.socket.close()


class Device:
    """`ports` maps a port to a Service, to a port of this computer, or to None for one that is open and mute."""

    def __init__(self, ports=(), name=None, firewall=False, accepts_all=None):
        self.ports, self.firewall, self.accepts_all = dict(ports), firewall, accepts_all
        self.name = None if name is None else NameServer(name)


class Lan:
    def __init__(self, *links):
        self.network = FakeNetwork(*(links or (link(),)))
        self.devices, self.contacts, self.before = {}, [], lambda address, port: None
        self._mute = Service()
        self._closing = [self._mute]

    def add(self, address, hardware=None, **kw):
        device = self.devices[address] = Device(**kw)
        if hardware:
            self.network.table[address] = hardware
        self._closing += [s for s in (device.name, device.accepts_all, *device.ports.values()) if hasattr(s, "close")]
        return device

    def connector(self, address, port):
        address = str(address)
        self.before(address, port)
        self.contacts.append((address, port))
        device = self.devices.get(address)
        if port == 5353 and (device is None or 5353 not in device.ports):
            if device is None or device.name is None:
                raise TimeoutError
            return "127.0.0.1", device.name.port
        if device is None:
            raise TimeoutError
        if port in device.ports or device.accepts_all:
            to = device.ports.get(port, device.accepts_all) or self._mute
            return "127.0.0.1", getattr(to, "port", to)
        raise TimeoutError if device.firewall else ConnectionRefusedError

    def close(self):
        for s in self._closing:
            s.close()
