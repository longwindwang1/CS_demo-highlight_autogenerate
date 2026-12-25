"""从本机安装的 CS2 里读取雷达图和坐标参数，只在本地缓存。"""
import re
import struct
import threading

import lz4.block
from PIL import Image

from vpk import Vpk, resource_block

VTEX_BGRA8888 = 28
VTEX_COMPRESSED_MIPS = 4


def decode_vtex(data):
    file_size = struct.unpack_from("<I", data)[0]
    head, _ = resource_block(data, b"DATA")
    width, height = struct.unpack_from("<HH", data, head + 20)
    fmt, mips = data[head + 26], data[head + 27]
    _, extra, extra_count = struct.unpack_from("<III", data, head + 28)
    if fmt != VTEX_BGRA8888 or mips != 1:
        raise ValueError(f"不支持的贴图格式 {fmt}")
    raw = data[file_size:]
    size = width * height * 4
    for i in range(extra_count):
        entry = head + 32 + extra + i * 12
        if struct.unpack_from("<I", data, entry)[0] == VTEX_COMPRESSED_MIPS and len(raw) < size:
            raw = lz4.block.decompress(raw, uncompressed_size=size)
    return Image.frombytes("RGBA", (width, height), raw[:size], "raw", "BGRA")


def parse_overview(text):
    text = re.sub(r"//[^\n]*", "", text)
    values = dict(re.findall(r'"(\w+)"\s+"([^"]*)"', text))
    lower = re.search(r'"lower"\s*\{([^}]*)\}', text)
    top = re.search(r'"AltitudeMax"\s+"([^"]+)"', lower[1]) if lower else None
    result = {
        "x": float(values["pos_x"]), "y": float(values["pos_y"]), "scale": float(values["scale"]),
        "lowerBelow": float(top[1]) if top else None, "sites": {},
    }
    for site in "AB":
        if f"bomb{site}_x" in values:
            result["sites"][site] = [float(values[f"bomb{site}_x"]), float(values[f"bomb{site}_y"])]
    return result


class Radars:
    def __init__(self, csgo, cache):
        self.csgo, self.cache = csgo, cache
        self.vpk = None
        self.lock = threading.Lock()

    def _open(self):
        with self.lock:
            if self.vpk is None:
                self.vpk = Vpk(self.csgo / "pak01_dir.vpk", lambda folder, name, ext:
                               "overheadmaps" in folder or folder == "resource/overviews")
        return self.vpk

    def overview(self, name):
        """返回坐标参数；没有雷达图的地图（如创意工坊图）返回 None。"""
        vpk = self._open()
        key = f"resource/overviews/{name}.txt"
        if key not in vpk.entries or not self._texture(name):
            return None
        result = parse_overview(vpk.read(key).decode("utf-8", "replace"))
        if not self._texture(f"{name}_lower"):
            result["lowerBelow"] = None
        return result

    def _texture(self, name):
        for kind in ("psd", "tga"):
            key = f"panorama/images/overheadmaps/{name}_radar_{kind}.vtex_c"
            if key in self._open().entries:
                return key
        return None

    def png(self, name):
        key = self._texture(name)
        if not key:
            return None
        # 游戏更新后 VPK 时间变化，自动重新提取。
        stamp = (self.csgo / "pak01_dir.vpk").stat().st_mtime_ns
        path = self.cache / f"{name}_{stamp}.png"
        with self.lock:
            if not path.exists():
                self.cache.mkdir(parents=True, exist_ok=True)
                temp = path.with_suffix(".tmp")
                decode_vtex(self.vpk.read(key)).save(temp, "PNG", compress_level=3)
                temp.replace(path)
        return path.read_bytes()
