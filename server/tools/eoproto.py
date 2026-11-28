"""A minimal 0.0.28 client for the server's own tests, derived from the server's code paths (Packets.cpp), not from a
capture of the original: derived, not yet trace-confirmed.

- A packet on the wire: its length (2 EO bytes), then the payload.
- Client to server: [action, family, sequence byte, data...], scrambled with EO_Encode_Interleave and the client
  multiple, then the top bit flipped (bytes < 128 get +128, bytes > 128 get -128; 0 and 128 do not survive).
- Server to client: [action, family, data...], scrambled the same way with the server multiple.
- The sequence: the init reply carries ping_history[0] + 13 as (seq1, seq2) = divmod(total, 7); the server counts
  one per packet (1..9, then 0) and accepts sequence byte - 1 - count in its last three ping values.

    s = Session.tcp("127.0.0.1", port)   or   Session.websocket("127.0.0.1", port, "/")
    s.init()
    s.send(OP_LOGIN, AC_REQUEST, b"name\\xffpass\\xff")
    action, family, data = s.recv()
"""

from __future__ import annotations

import base64
import os
import socket
import struct
import time

BREAK = 0xFF
EMPTY = 254

# Packets.h / Playercommand.h
OP_SECURITY = 1
AC_CONFIRM = 2
OP_ACCOUNT = 2
OP_LOGIN = 4
AC_REQUEST = 1
AC_RESULT = 3
AC_UPDATE = 5
AC_NEW = 6

LOGIN_WRONG_USER = 1
LOGIN_WRONG_PASSWORD = 2
LOGIN_OK = 3
ACCOUNT_EXISTS = 1
ACCOUNT_CREATED = 3
ACCOUNT_CHANGE_FAILED = 5
ACCOUNT_CHANGED = 6


def enc_number(value: int, width: int) -> bytes:
    """EO_EncodeNumber: base 253, each digit + 1, padded with 254."""
    out = []
    for _ in range(width):
        if value > 0 or not out:
            out.append(value % 253 + 1)
            value //= 253
        else:
            out.append(EMPTY)
    return bytes(out)


def dec_number(data: bytes) -> int:
    result = 0
    for i, b in enumerate(data[:4]):
        if b == EMPTY or b == 0:
            break
        result += (b - 1) * 253**i
    return result


def interleave(multiple: int, data: bytes) -> bytes:
    """EO_Encode_Interleave."""
    pending: list[int] = []
    woven: list[int] = []
    for b in data:
        if b % multiple == 0:
            pending.append(b)
        else:
            while pending:
                woven.append(pending.pop())
            woven.append(b)
    while pending:
        woven.append(pending.pop())
    out = []
    lo, hi = 0, len(woven) - 1
    while lo <= hi:
        out.append(woven[lo])
        lo += 1
        if lo <= hi:
            out.append(woven[hi])
            hi -= 1
    return bytes(out)


def deinterleave(multiple: int, data: bytes) -> bytes:
    """EO_Decode_Deinterleave."""
    woven = list(data[0::2]) + list(reversed(data[1::2]))
    pending: list[int] = []
    out: list[int] = []
    for b in woven:
        if b % multiple == 0:
            pending.append(b)
        else:
            while pending:
                out.append(pending.pop())
            out.append(b)
    while pending:
        out.append(pending.pop())
    return bytes(out)


def flip(data: bytes) -> bytes:
    return bytes((b + 128) % 256 if b != 128 else b for b in data)


def init_packet(challenge: int = 12345, hdid: bytes = b"1234567890",
                version: tuple[int, int, int] = (0, 0, 28)) -> bytes:
    payload = (bytes([255, 255]) + enc_number(challenge, 3) + b"".join(enc_number(v, 1) for v in version)
               + bytes([113, len(hdid) + 1]) + hdid)
    return enc_number(len(payload), 2) + payload


class Session:
    def __init__(self, sock: socket.socket, websocket: bool):
        self.sock = sock
        self.ws = websocket
        self.buffer = b""
        self.count = 0
        self.seq_start = 0
        self.server_multiple = 0
        self.client_multiple = 0
        self.player_id = 0
        self.texts: list[str] = []  # WebSocket text frames (docs/server/PROTOCOL-EXT.md), in order
        self.close_code: int | None = None  # the server's WebSocket close code, once it closed
        self.close_reason = ""

    @classmethod
    def tcp(cls, host: str, port: int, preface: bytes = b"") -> "Session":
        """`preface`: raw bytes sent first (a PROXY protocol header, as a load balancer would)."""
        s = socket.create_connection((host, port), timeout=10)
        if preface:
            s.sendall(preface)
        return cls(s, False)

    @classmethod
    def websocket(cls, host: str, port: int, path: str = "/", headers: dict[str, str] | None = None,
                  preface: bytes = b"") -> "Session":
        """`headers`: extra request headers (X-Forwarded-For, as a reverse proxy adds); `preface`: raw bytes first."""
        s = socket.create_connection((host, port), timeout=10)
        if preface:
            s.sendall(preface)
        key = base64.b64encode(os.urandom(16)).decode()
        extra = "".join(f"{name}: {value}\r\n" for name, value in (headers or {}).items())
        s.sendall(
            (
                f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n{extra}\r\n"
            ).encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = s.recv(1)
            if not chunk:
                raise ConnectionError("websocket handshake closed")
            head += chunk
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.split(b"\r\n")[0].decode(errors="replace"))
        return cls(s, True)

    # --- transport ---------------------------------------------------------------------------------------------
    def _write(self, data: bytes, opcode: int = 0x2) -> None:
        if not self.ws:
            self.sock.sendall(data)
            return
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _fill(self, timeout: float) -> bool:
        self.sock.settimeout(timeout)
        try:
            if not self.ws:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise ConnectionError("closed by the server")
                self.buffer += chunk
                return True
            head = self._exact(2)
            n = head[1] & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._exact(8))[0]
            payload = self._exact(n)
            if head[0] & 0x0F == 0x8:
                if len(payload) >= 2:
                    self.close_code = struct.unpack(">H", payload[:2])[0]
                    self.close_reason = payload[2:].decode(errors="replace")
                raise ConnectionError("closed by the server")
            if head[0] & 0x0F == 0x2:
                self.buffer += payload
            elif head[0] & 0x0F == 0x1:
                self.texts.append(payload.decode())
            return True
        except socket.timeout:
            return False

    def _exact(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("closed by the server")
            data += chunk
        return data

    def _packet(self, timeout: float) -> bytes:
        end = time.time() + timeout
        while True:
            if len(self.buffer) >= 2:
                n = dec_number(self.buffer[:2])
                if len(self.buffer) >= 2 + n:
                    packet, self.buffer = self.buffer[2 : 2 + n], self.buffer[2 + n :]
                    return packet
            left = end - time.time()
            if left <= 0 or not self._fill(left):
                raise TimeoutError("no packet from the server")

    # --- the extension channel (WebSocket text frames) -------------------------------------------------------
    def send_text(self, line: str) -> None:
        self._write(line.encode(), 0x1)

    def recv_text(self, timeout: float = 10) -> str:
        """The next text frame (binary frames that arrive meanwhile stay buffered for recv)."""
        end = time.time() + timeout
        while not self.texts:
            left = end - time.time()
            if left <= 0 or not self._fill(left):
                raise TimeoutError("no text frame from the server")
        return self.texts.pop(0)

    def wait_closed(self, timeout: float = 10) -> None:
        """Reads until the server closes (close_code is then set)."""
        end = time.time() + timeout
        try:
            while time.time() < end:
                self._fill(max(0.1, end - time.time()))
        except (ConnectionError, OSError):
            return
        raise TimeoutError("the server did not close")

    # --- protocol ----------------------------------------------------------------------------------------------
    def hello(self, hdid: bytes = b"1234567890", version: tuple[int, int, int] = (0, 0, 28)) -> bytes:
        """Sends the init packet; the server's raw init reply (no accept sent)."""
        self._write(init_packet(hdid=hdid, version=version))
        return self._packet(10)

    def init(self, hdid: bytes = b"1234567890", version: tuple[int, int, int] = (0, 0, 28)) -> bytes:
        return self.accept(self.hello(hdid, version))

    def accept(self, reply: bytes) -> bytes:
        """Takes the multiples and the sequence start from an init reply and sends the client's accept."""
        if reply[2] != 2:
            raise ConnectionError(f"init refused: code {reply[2]}")
        seq1, seq2 = reply[3], reply[4]
        self.seq_start = seq1 * 7 + seq2 - 13
        self.server_multiple, self.client_multiple = reply[5], reply[6]
        self.player_id = dec_number(reply[7:9])
        # The accept: both multiples and the player id back (Packets.cpp, OP_SECURITY / AC_CONFIRM).
        self.send(OP_SECURITY, AC_CONFIRM, enc_number(self.client_multiple, 2) + enc_number(self.server_multiple, 2)
                  + enc_number(self.player_id, 2))
        return reply

    def send(self, family: int, action: int, data: bytes) -> None:
        self.count = (self.count + 1) % 10
        plain = bytes([action, family]) + enc_number(self.seq_start + self.count, 1) + data
        payload = flip(interleave(self.client_multiple, plain))
        self._write(enc_number(len(payload), 2) + payload)

    def recv(self, timeout: float = 10) -> tuple[int, int, bytes]:
        plain = deinterleave(self.server_multiple, flip(self._packet(timeout)))
        return plain[0], plain[1], plain[2:]

    def expect(self, family: int, action: int, timeout: float = 10) -> bytes:
        """The data of the next packet of this family and action (others are skipped)."""
        end = time.time() + timeout
        while True:
            a, f, data = self.recv(max(0.1, end - time.time()))
            if (f, a) == (family, action):
                return data

    def close(self) -> None:
        self.sock.close()


def fields(*values: bytes) -> bytes:
    """Break-terminated strings, as PacketReader_GetBreakString reads them."""
    return b"".join(v + bytes([BREAK]) for v in values)
