"""Stand-in for OpenOCD + device: answers gui.py's Tcl commands from the Renode emulator. Run in WSL:
    python3 emu_openocd.py EMULATOR_DIR IMAGE.bin MONITOR_PORT TCL_PORT
"""
import re
import socket
import sys
import time

tcl = int(sys.argv.pop())
sys.argv.append("server")
from emu_settings import EmuDev, panel  # noqa: E402

dev = EmuDev()
dev.wait(10.5)
dev.push()
dev.wait(1)
srv = socket.create_server(("0.0.0.0", tcl))
print("ready", flush=True)
conn, _ = srv.accept()
buf, last = b"", time.time()
try:
    while True:
        while b"\x1a" not in buf:
            d = conn.recv(4096)
            if not d:
                sys.exit()
            buf += d
        text, _, buf = buf.partition(b"\x1a")
        text, out = text.decode(), "ok"
        if time.time() - last > 0.1:            # let the device live about as long as the caller waited
            dev.wait(min(time.time() - last, 0.4))
            last = time.time()
        if text == "shutdown":
            break
        elif m := re.match(r"read_memory (\w+) 32 (\d+)$", text):
            a = int(m[1], 0)
            out = " ".join(map(hex, dev.words(a, int(m[2]))))
        elif m := re.match(r"knob (\w+) (\d+)$", text):
            dev.knob(m[1], int(m[2]))
        elif text.startswith("push"):
            dev.push()
        elif text.startswith("home"):
            dev.home()
        elif text.startswith("combo {home push}"):
            dev.clinical()
        elif text == "state":
            n = int(panel._level["A"])
            out = f"home=1 power=1 push=1 A={n} B={n}"
        elif text.startswith("list "):
            out = "0"
        print(text[:60], flush=True) if not text.startswith(("read", "state", "list")) else None
        conn.sendall(out.encode() + b"\x1a")
finally:
    dev.proc.kill()
