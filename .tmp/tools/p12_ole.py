# -*- coding: utf-8 -*-
"""手写 OLE2 复合文档目录解析：列出所有流/存储（无 olefile）"""
import struct, sys

p = sys.argv[1]
data = open(p, "rb").read()
assert data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "not OLE2"
sect_shift = struct.unpack_from("<H", data, 30)[0]
mini_shift = struct.unpack_from("<H", data, 32)[0]
num_fat = struct.unpack_from("<I", data, 44)[0]
dir_start = struct.unpack_from("<I", data, 48)[0]
mini_cutoff = struct.unpack_from("<I", data, 56)[0]
mini_fat_start = struct.unpack_from("<I", data, 60)[0]
difat_start = struct.unpack_from("<I", data, 68)[0]
num_difat = struct.unpack_from("<I", data, 72)[0]
SS = 1 << sect_shift
print(f"file={p} size={len(data)} sector={SS} mini={1<<mini_shift} num_fat={num_fat} dir_start={dir_start}")

def sect_off(s): return (s + 1) * SS
# DIFAT
difat = list(struct.unpack_from("<109I", data, 76))
s = difat_start
while s not in (0xFFFFFFFE, 0xFFFFFFFF) and num_difat:
    off = sect_off(s)
    ent = struct.unpack_from("<%dI" % (SS // 4), data, off)
    difat.extend(ent[:-1]); s = ent[-1]
fat_sects = [x for x in difat if x < 0xFFFFFFF0][:num_fat]
print("FAT sectors:", len(fat_sects))
fat = []
for fs in fat_sects:
    fat.extend(struct.unpack_from("<%dI" % (SS // 4), data, sect_off(fs)))
print("FAT entries:", len(fat))

def chain(start):
    out = []; s = start; guard = 0
    while s < 0xFFFFFFF0 and guard < 200000:
        out.append(s); s = fat[s]; guard += 1
    return out

dirdata = b"".join(data[sect_off(s):sect_off(s) + SS] for s in chain(dir_start))
print("dir bytes:", len(dirdata))
n = len(dirdata) // 128
print("entries:", n)
for i in range(n):
    e = dirdata[i * 128:(i + 1) * 128]
    nlen = struct.unpack_from("<H", e, 64)[0]
    if nlen == 0: continue
    name = e[:max(0, nlen - 2)].decode("utf-16-le", "replace")
    typ = e[66]
    start = struct.unpack_from("<I", e, 116)[0]
    size = struct.unpack_from("<Q", e, 120)[0]
    typname = {0: "empty", 1: "storage", 2: "stream", 5: "root"}.get(typ, str(typ))
    print(f"  [{i}] {name!r} type={typname} start={start} size={size}")