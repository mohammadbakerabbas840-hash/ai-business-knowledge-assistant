"""Loopback-only clamd protocol fixture for synthetic CI data. Never ship in a service image."""
from datetime import datetime, timezone
import socketserver
import struct

VERSION = datetime.now(timezone.utc).strftime("ClamAV fixture/1/%a %b %d %H:%M:%S %Y\0").encode()


class Fixture(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self):
        command = self.rfile.read(6)
        if command == b"zPING\0":
            self.wfile.write(b"PONG\0")
        elif command == b"zVERSI" and self.rfile.read(3) == b"ON\0":
            self.wfile.write(VERSION)
        elif command == b"zINSTR" and self.rfile.read(4) == b"EAM\0":
            data = bytearray()
            while True:
                size, = struct.unpack(">I", self.rfile.read(4))
                if not size:
                    break
                if len(data) + size > 10 * 1024 * 1024:
                    return
                block = self.rfile.read(size)
                if len(block) != size:
                    return
                data.extend(block)
            self.wfile.write(b"stream: Synthetic FOUND\0" if b"B2-FIXTURE-DETECTION" in data else b"stream: OK\0")


if __name__ == "__main__":
    with socketserver.ThreadingTCPServer(("127.0.0.1", 3310), Fixture) as server:
        server.serve_forever()
