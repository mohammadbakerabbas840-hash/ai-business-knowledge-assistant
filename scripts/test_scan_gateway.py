"""Exercise the actual parser of the application-side ClamAV protocol."""
import asyncio
from datetime import datetime, timezone
import struct

import pytest

import scan_gateway as gate


@pytest.mark.parametrize("command", [
    b"zRELOAD\0", b"zSHUTDOWN\0", b"nRELOAD\n", b"zALLMATCHSCAN /\0",
    b"zIDSESSION\0", b"zSTATS\0", b"zPING extra\0", b"zVERSIONCOMMANDS\0",
])
def test_management_never_opens_upstream(command, monkeypatch):
    def unexpected():
        pytest.fail("Rejected command reached routing")

    monkeypatch.setattr(gate, "selected_slot", unexpected)

    async def run():
        reader = asyncio.StreamReader()
        reader.feed_data(command)
        await gate.relay(reader, None)

    asyncio.run(run())


def test_command_framing_and_pins(tmp_path, monkeypatch):
    stamp = 1798352728
    active = tmp_path / "active"
    active.write_bytes(f"blue 28223 {stamp}\n".encode())
    monkeypatch.setattr(gate, "ROUTE", active)
    monkeypatch.setattr(gate, "time", type("Clock", (), {"time": lambda: stamp + 12}))
    date = datetime.fromtimestamp(stamp, timezone.utc).strftime("%a %b %d %H:%M:%S %Y")
    version = f"ClamAV 1.4.7/28223/{date}\0".encode()
    sent = []

    class Sink(bytearray):
        def write(self, data):
            self.extend(data)

        async def drain(self):
            pass

        def close(self):
            pass

    async def connect(host, port, **kwargs):
        assert (host, port) == ("scan-blue", 3310)
        reader = asyncio.StreamReader()
        reader.feed_data(version if not sent else b"stream: OK\0")
        sent.append(Sink())
        return reader, sent[-1]

    async def relay(data):
        sent.clear()
        reader = asyncio.StreamReader()
        reader.feed_data(data)
        reader.feed_eof()
        result = Sink()
        await gate.relay(reader, result)
        return bytes(result)

    monkeypatch.setattr(asyncio, "open_connection", connect)
    frame = b"zINSTREAM\0" + struct.pack("!I", 4) + b"data" + bytes(4)
    assert asyncio.run(relay(frame + b"zRELOAD\0")) == b"stream: OK\0"
    assert sent == [b"zVERSION\0", frame]
    with pytest.raises(ValueError):
        asyncio.run(relay(b"zINSTREAM\0" + struct.pack("!I", 65537)))
    assert sent[-1] == b"zINSTREAM\0"
    with pytest.raises(asyncio.IncompleteReadError):
        asyncio.run(relay(frame[:-1]))
    assert sent[-1] == frame[:-4]
    for pin in (f"blue 28222 {stamp}", f"blue 28223 {stamp - 1}"):
        active.write_bytes(pin.encode())
        assert asyncio.run(relay(frame)) == b""
        assert sent == [b"zVERSION\0"]
    active.write_bytes(f"blue 28223 {stamp}\n".encode())
    monkeypatch.setattr(gate, "time", type("Clock", (), {"time": lambda: stamp + 86401}))
    assert asyncio.run(relay(frame)) == b""
    assert sent == [b"zVERSION\0"]


@pytest.mark.parametrize("value", [b"other 123 1798352728", b"green 0 1798352728", b"blue 1 1798352728\nextra"])
def test_bad_slot_rejected(tmp_path, monkeypatch, value):
    pin = tmp_path / "active"
    pin.write_bytes(value)
    monkeypatch.setattr(gate, "ROUTE", pin)
    with pytest.raises(ValueError):
        gate.selected_slot()
