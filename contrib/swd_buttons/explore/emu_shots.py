"""Emulator captures (NAME.png, NAME.ram, NAME.sram from emu_probe.sh) beside the drawn screen. On Windows:

    python emu_shots.py fix IN.png OUT.png          undo the emulator's red/blue swap
    python emu_shots.py compare DIR OUT.png NAME..  drawn screen above, emulator below

The firmware sets the panel to BGR (command 0x36, value 0x08). AS10-emulator up to d369fd5 ignores
that and writes red as blue. Don't use `fix` on screenshots of an emulator that does it right.
"""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import icons  # noqa: E402


def read_png(path):
    """(width, height, rows of RGBA bytes) of the emulator's unfiltered PNG."""
    with open(path, "rb") as f:
        d = f.read()
    i, z = 8, b""
    while i < len(d):
        n, = struct.unpack(">I", d[i:i + 4])
        tag, data = d[i + 4:i + 8], d[i + 8:i + 8 + n]
        i += 12 + n
        if tag == b"IHDR":
            w, h, _, kind = struct.unpack(">IIBB", data[:10])
        elif tag == b"IDAT":
            z += data
    raw, b = zlib.decompress(z), {2: 3, 6: 4}[kind]
    rows = []
    for y in range(h):
        line = raw[y * (w * b + 1):(y + 1) * (w * b + 1)]
        if line[0]:
            raise ValueError("filtered PNG")
        rows.append(b"".join(line[1 + x * b:4 + x * b] + b"\xff" for x in range(w)))
    return w, h, rows


def fixed(path):
    w, h, rows = read_png(path)
    out = []
    for r in rows:
        r = bytearray(r)
        r[0::4], r[2::4] = r[2::4], r[0::4]
        out.append(bytes(r))
    return icons.png(w, h, out)


def memory(base):
    """words() as screen.py wants it, from the dumps."""
    parts = {}
    for start, ext in ((0x68000000, ".ram"), (0x20000000, ".sram")):
        if os.path.exists(base + ext):
            with open(base + ext, "rb") as f:
                parts[start] = f.read()

    def words(addr, n=1):
        for start, d in parts.items():
            if start <= addr <= start + len(d) - 4 * n:
                return list(struct.unpack_from(f"<{n}I", d, addr - start))
        return [0] * n
    return words


def compare(folder, out, names):
    import subprocess
    import tkinter as tk
    from mock import Mock
    from screen import Screen
    root = tk.Tk()
    root.geometry("+0+0")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    keep = []
    for i, n in enumerate(names):
        mock = Mock(root)
        mock.draw(Screen().snapshot(memory(os.path.join(folder, n))))
        mock.canvas.grid(row=i // 5 * 2, column=i % 5)
        keep.append(mock)           # its icons vanish with it
        keep.append(tk.PhotoImage(data=fixed(os.path.join(folder, n + ".png"))))
        tk.Label(root, image=keep[-1], bd=1).grid(row=i // 5 * 2 + 1, column=i % 5)
    root.update()
    w, h, path = root.winfo_width(), root.winfo_height(), os.path.abspath(out)

    def shoot():
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Add-Type -A System.Drawing;$b=New-Object Drawing.Bitmap {w},{h};"
                        f"$g=[Drawing.Graphics]::FromImage($b);$g.CopyFromScreen(0,0,0,0,$b.Size);$b.Save('{path}')"])
        root.destroy()
    root.after(500, shoot)
    root.mainloop()


if __name__ == "__main__":
    if sys.argv[1:2] == ["fix"] and len(sys.argv) == 4:
        data = fixed(sys.argv[2])
        with open(sys.argv[3], "wb") as f:
            f.write(data)
    elif sys.argv[1:2] == ["compare"] and len(sys.argv) > 4:
        compare(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        sys.exit(__doc__)
