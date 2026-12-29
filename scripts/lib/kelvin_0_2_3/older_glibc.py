"""Let Kelvin 0.2.3 start on a system with glibc 2.34 (Rocky Linux 9's).

    python3 older_glibc.py PROGRAM

It asks for glibc 2.35 for two functions only, hypot and hypotf. Older systems
have both under the version name GLIBC_2.2.5. This points the program's one entry
for GLIBC_2.35 at that name. It stops, and changes nothing, if the program isn't
the one it knows.
"""
import struct
import sys

OLD, NEW, ONLY = b"GLIBC_2.35", b"GLIBC_2.2.5", {b"hypot", b"hypotf"}


def elf_hash(name):
    h = 0
    for c in name:
        h = (h << 4) + c
        g = h & 0xF0000000
        h = (h ^ (g >> 24)) & ~g & 0xFFFFFFFF
    return h


def patch(b):
    """Change the bytearray B in place; False when nothing asks for OLD."""
    if b[:6] != b"\x7fELF\x02\x01":
        raise ValueError("not a 64-bit Linux program")
    shoff, = struct.unpack_from("<Q", b, 0x28)
    size, count = struct.unpack_from("<HH", b, 0x3A)
    # type -> (file offset, size); 11 dynsym, 0x6ffffffe verneed, 0x6fffffff versym
    sec, link = {}, {}
    for i in range(count):
        _, kind, _, _, off, length, to = struct.unpack_from("<IIQQQQI", b, shoff + i * size)
        sec.setdefault(kind, (off, length))
        link.setdefault(kind, to)
    strings, = struct.unpack_from("<Q", b, shoff + link[0x6FFFFFFE] * size + 24)

    def name(at):
        return bytes(b[strings + at:b.index(0, strings + at)])

    old, new, at = [], None, sec[0x6FFFFFFE][0]
    while True:
        _, n, file, first, step = struct.unpack_from("<HHIII", b, at)
        aux = at + first
        for _ in range(n):
            _, _, index, text, after = struct.unpack_from("<IHHII", b, aux)
            if name(text) == OLD:
                old.append((aux, index, name(file)))
            elif name(text) == NEW and name(file) == b"libm.so.6":
                new = text
            aux += after
        if not step:
            break
        at += step
    if not old:
        return False
    if len(old) != 1 or old[0][2] != b"libm.so.6" or new is None:
        raise ValueError("it asks for glibc 2.35 in a way this doesn't know")
    where, index, _ = old[0]
    syms, length = sec[11]
    users = {name(struct.unpack_from("<I", b, syms + 24 * i)[0]) for i in range(length // 24)
             if struct.unpack_from("<H", b, sec[0x6FFFFFFF][0] + 2 * i)[0] & 0x7FFF == index}
    if users != ONLY:
        raise ValueError(f"it needs glibc 2.35 for {sorted(users)}, not hypot and hypotf alone")
    struct.pack_into("<I", b, where, elf_hash(NEW))
    struct.pack_into("<I", b, where + 8, new)
    return True


if __name__ == "__main__":
    with open(sys.argv[1], "r+b") as f:
        data = bytearray(f.read())
        try:
            changed = patch(data)
        except ValueError as e:
            sys.exit(f"older_glibc.py: {sys.argv[1]}: {e}")
        if changed:
            f.seek(0)
            f.write(data)
