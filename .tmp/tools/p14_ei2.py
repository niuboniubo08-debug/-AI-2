# -*- coding: utf-8 -*-
"""正确读取 OLE2 mini-stream，导出 EncryptionInfo XML"""
import struct

p = r"数据\计划表参考2.xlsx"
data = open(p, "rb").read()
SS = 512
num_fat = struct.unpack_from("<I", data, 44)[0]
dir_start = struct.unpack_from("<I", data, 48)[0]
mini_cutoff = struct.unpack_from("<I", data, 56)[0]
minifat_start = struct.unpack_from("<I", data, 60)[0]
num_minifat = struct.unpack_from("<I", data, 64)[0]
difat = list(struct.unpack_from("<109I", data, 76))
fat = []
for fs in difat[:num_fat]:
    fat.extend(struct.unpack_from("<128I", data, (fs + 1) * SS))

def chain(start, table):
    out, s = [], start
    while s < 0xFFFFFFF0:
        out.append(s); s = table[s]
    return out

def secbytes(s): return data[(s + 1) * SS:(s + 2) * SS]

minifat = []
for s in chain(minifat_start, fat):
    minifat.extend(struct.unpack_from("<128I", secbytes(s)))
print("mini_cutoff", mini_cutoff, "minifat entries", len(minifat), "num_minifat", num_minifat)

entries = []
dirdata = b"".join(secbytes(s) for s in chain(dir_start, fat))
for i in range(len(dirdata) // 128):
    e = dirdata[i * 128:(i + 1) * 128]
    nlen = struct.unpack_from("<H", e, 64)[0]
    if not nlen: continue
    entries.append({
        "name": e[:nlen - 2].decode("utf-16-le", "replace"),
        "type": e[66],
        "start": struct.unpack_from("<I", e, 116)[0],
        "size": struct.unpack_from("<Q", e, 120)[0],
    })
root = [x for x in entries if x["type"] == 5][0]
ministream = b"".join(secbytes(s) for s in chain(root["start"], fat))[:root["size"]]
print("root mini stream bytes", len(ministream))

def read(name):
    x = [y for y in entries if y["name"] == name][0]
    if x["size"] < mini_cutoff:
        b = b"".join(ministream[i * 64:(i + 1) * 64] for i in chain(x["start"], minifat))
    else:
        b = b"".join(secbytes(s) for s in chain(x["start"], fat))
    return b[:x["size"]]

ei = read("EncryptionInfo")
print("EncryptionInfo", len(ei), ei[:8].hex())
xml = ei[8:].decode("utf-8", "replace")
print(xml)