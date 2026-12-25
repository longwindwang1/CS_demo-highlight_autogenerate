"""只读的 VPK 归档和 Source 2 资源块。"""
import struct


class Vpk:
    def __init__(self, path, keep):
        """keep(目录, 名字, 扩展名) 决定索引哪些文件。"""
        self.path = path
        with open(path, "rb") as f:
            magic, version, size = struct.unpack("<III", f.read(12))
            if magic != 0x55AA1234:
                raise ValueError("不是 VPK 文件")
            header = 12
            if version == 2:
                f.read(16)
                header = 28
            tree = f.read(size)
        self.data_start = header + size
        self.entries = {}
        pos = 0

        def string():
            nonlocal pos
            end = tree.index(b"\0", pos)
            value = tree[pos:end].decode("utf-8", "replace")
            pos = end + 1
            return value

        while ext := string():
            while folder := string():
                while name := string():
                    _, preload, archive, offset, length, _ = struct.unpack_from("<IHHIIH", tree, pos)
                    pos += 18
                    if keep(folder, name, ext):
                        self.entries[f"{folder}/{name}.{ext}"] = (archive, offset, length, tree[pos:pos + preload])
                    pos += preload

    def read(self, name):
        archive, offset, length, preload = self.entries[name]
        path = self.path
        if archive == 0x7FFF:
            offset += self.data_start
        else:
            path = path.with_name(path.name.replace("_dir.vpk", f"_{archive:03}.vpk"))
        with open(path, "rb") as f:
            f.seek(offset)
            return preload + f.read(length)


def resource_block(data, kind):
    """返回资源文件里某个块的 (起点, 长度)。"""
    blocks, count = struct.unpack_from("<II", data, 8)
    for i in range(count):
        entry = 8 + blocks + i * 12
        if data[entry:entry + 4] == kind:
            offset, size = struct.unpack_from("<II", data, entry + 4)
            return entry + 4 + offset, size
    raise ValueError(f"缺少 {kind.decode()} 块")
