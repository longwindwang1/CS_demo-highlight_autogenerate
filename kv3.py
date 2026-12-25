"""Source 2 二进制 KV3（版本 5）读取器，只实现读碰撞网格需要的部分。"""
import struct

import lz4.block
import zstandard

MAGIC = 0x4B563305
NONE, LZ4, ZSTD = 0, 1, 2
# 类型号 -> (数据区, struct 格式)
SCALARS = {2: (1, "?"), 3: (8, "q"), 4: (8, "Q"), 5: (8, "d"), 11: (4, "i"), 12: (4, "I"), 19: (4, "f"),
           20: (2, "h"), 21: (2, "H"), 22: (1, "b"), 23: (1, "B")}
CONSTANTS = {1: None, 13: True, 14: False, 15: 0, 16: 1, 17: 0.0, 18: 1.0, 26: 0, 27: 1}


class Lanes:
    """一块解压后的数据，按元素大小分成 1/2/4/8 字节四个区，各自顺序读取。"""

    def __init__(self, data, start, counts):
        self.data, self.pos = data, {}
        for size, count in zip((1, 2, 4, 8), counts):
            if count:
                start = (start + size - 1) // size * size
            self.pos[size] = start
            start += count * size
        self.end = start

    def read(self, kind, count=1):
        size, code = SCALARS[kind]
        values = struct.unpack_from(f"<{count}{code}", self.data, self.pos[size])
        self.pos[size] += size * count
        return values


def _unpack(method, data, size):
    if method == ZSTD:
        return zstandard.ZstdDecompressor().decompress(data, max_output_size=size)
    return lz4.block.decompress(data, uncompressed_size=size) if method == LZ4 else data


def parse(raw):
    magic = struct.unpack_from("<I", raw)[0]
    if magic != MAGIC:
        raise ValueError(f"不支持的 KV3 版本 {magic:#x}")
    (method, _, frame, b1, b4, b8, type_count, _, _, _, total_packed, blob_count, blob_bytes, b2, _,
     size1, packed1, size2, packed2, c1, c2, c4, c8, _, object_count, _, _) = struct.unpack_from(
        "<IHHiiiiHHiiiiii12i", raw, 20)
    if method not in (NONE, LZ4, ZSTD):
        raise ValueError(f"不支持的压缩方式 {method}")
    if method == NONE:
        packed1, packed2 = size1, size2
    pos = 120
    first = _unpack(method, raw[pos:pos + packed1], size1)
    pos += packed1
    second = _unpack(method, raw[pos:pos + packed2], size2)
    pos += packed2

    extra = Lanes(first, 0, (b1, b2, b4, b8))
    strings = []
    for _ in range(extra.read(11)[0]):
        end = first.index(b"\0", extra.pos[1])
        strings.append(first[extra.pos[1]:end].decode("utf-8", "replace"))
        extra.pos[1] = end + 1
    members = iter(struct.unpack_from(f"<{object_count}i", second))
    main = Lanes(second, object_count * 4, (c1, c2, c4, c8))
    types = iter(second[main.end:main.end + type_count])
    tail = main.end + type_count
    lengths = struct.unpack_from(f"<{blob_count}i", second, tail)

    if method == ZSTD:
        packed = total_packed - packed1 - packed2
        blob_data = _unpack(method, raw[pos:pos + packed], blob_bytes) if blob_bytes else b""
    elif method == LZ4:
        blob_data, table = bytearray(), tail + blob_count * 4 + 4
        for length in lengths:
            while length > 0:
                packed = struct.unpack_from("<H", second, table)[0]
                size = min(frame, length)
                blob_data += lz4.block.decompress(raw[pos:pos + packed], uncompressed_size=size,
                                                  dict=bytes(blob_data[-65536:]))
                pos, table, length = pos + packed, table + 2, length - size
    else:
        blob_data = raw[pos:pos + blob_bytes]

    def split():
        start = 0
        for length in lengths:
            yield bytes(blob_data[start:start + length])
            start += length
    blobs = split()

    def kind():
        value = next(types)
        if value & 0x80:
            next(types)
        if value & 0x40:
            next(types)
        return value & 0x3F

    def typed(count, lanes):
        element = kind()
        if element in SCALARS:
            return list(lanes.read(element, count))
        return [value(element, lanes) for _ in range(count)]

    def value(t, lanes):
        if t in CONSTANTS:
            return CONSTANTS[t]
        if t in SCALARS:
            return lanes.read(t)[0]
        if t == 6:
            index = lanes.read(11)[0]
            return strings[index] if index >= 0 else ""
        if t == 7:
            return next(blobs)
        if t == 8:
            return [value(kind(), lanes) for _ in range(lanes.read(11)[0])]
        if t == 9:
            result = {}
            for _ in range(next(members)):
                member = kind()
                name = strings[main.read(11)[0]]
                result[name] = value(member, lanes)
            return result
        if t == 10:
            return typed(lanes.read(11)[0], lanes)
        if t == 24:
            return typed(lanes.read(23)[0], lanes)
        if t == 25:
            return typed(main.read(23)[0], extra)
        raise ValueError(f"未知的 KV3 类型 {t}")

    return value(kind(), main)
