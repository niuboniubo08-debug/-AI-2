# -*- coding: utf-8 -*-
"""提取 EncryptedPackage/EncryptionInfo 并在 .tmp 留档，打印 EncryptionInfo XML"""
import struct, re, sys, os

p = r"数据\计划表参考2.xlsx"
data = open(p, "rb").read()
SS = 512
num_fat = struct.unpack_from("<I", data, 44)[0]
dir_start = struct.unpack_from("<I", data, 48)[0]
difat = list(struct.unpack_from("<109I", data, 76))
# 简化：本例 num_fat=51, DIFAT 前 51 项即 FAT 扇区
fat = []
for fs in difat[:num_fat]:
    fat.extend(struct.unpack_from("<128I", data, (fs + 1) * SS))

def chain(start):
    out, s = [], start
    while s < 0xFFFFFFF0:
        out.append(s); s = fat[s]
    return out

def read_stream(start, size):
    b = b"".join(data[(s + 1) * SS:(s + 1) * SS + SS] for s in chain(start))
    return b[:size]

dirs = []
dirdata = b"".join(data[(s + 1) * SS:(s + 1) * SS + SS] for s in chain(dir_start))
for i in range(len(dirdata) // 128):
    e = dirdata[i * 128:(i + 1) * 128]
    nlen = struct.unpack_from("<H", e, 64)[0]
    if not nlen: continue
    name = e[:nlen - 2].decode("utf-16-le", "replace")
    start = struct.unpack_from("<I", e, 116)[0]
    size = struct.unpack_from("<Q", e, 120)[0]
    dirs.append((name, start, size))

for name, start, size in dirs:
    if name in ("EncryptionInfo", "EncryptionInfo\x00"):
        blob = read_stream(start, size)
        open(r".tmp\tools\encinfo.bin", "wb").write(blob)
        print("EncryptionInfo len", len(blob), "ver", struct.unpack_from("<HH", blob, 0))
        txt = blob.decode("utf-8", "ignore")
        print(txt[:2000])
    if name.startswith("EncryptedPackage"):
        head = read_stream(start, 64)
        print("EncryptedPackage size field:", struct.unpack_from("<Q", head, 0)[0], "first bytes:", head[8:24].hex())