"""从本机 CS2 地图包里取碰撞几何，给 3D 视角定位墙体和掩体用。不读取贴图和模型。

输出二进制：uint32 [顶点数, 三角形索引数, 线段索引数, 0]，然后是 float32 顶点、uint32 三角形、uint32 线段。
"""
import struct
import threading

import numpy as np

import kv3
from vpk import Vpk, resource_block

VERSION = 1
MAX_LINES = 500_000
INVISIBLE = {"sky", "blocklight", "blocksound", "blocklos"}


def visible(attribute):
    tags = [t.lower() for t in attribute["m_InteractAsStrings"]]
    return not any("clip" in t or t in INVISIBLE for t in tags)


def hull_triangles(hull):
    """凸包用半边结构存储：每条边是 [下一条, 对边, 起点, 所在面]，各一个字节。"""
    edges = hull["m_Edges"]
    triangles = []
    for first in hull["m_Faces"]:
        loop, edge = [], first
        while True:
            loop.append(edges[edge * 4 + 2])
            edge = edges[edge * 4]
            if edge == first or len(loop) > 255:
                break
        triangles += [(loop[0], loop[i], loop[i + 1]) for i in range(1, len(loop) - 1)]
    return triangles


def collect(physics):
    keep = [visible(a) for a in physics["m_collisionAttributes"]]
    vertices, triangles, base = [], [], 0
    for part in physics["m_parts"]:
        shape = part["m_rnShape"]
        for item in shape["m_meshes"]:
            if keep[item["m_nCollisionAttributeIndex"]]:
                mesh = item["m_Mesh"]
                vertices.append(np.frombuffer(mesh["m_Vertices"], "<f4").reshape(-1, 3))
                triangles.append(np.frombuffer(mesh["m_Triangles"], "<i4").reshape(-1, 3).astype(np.int64) + base)
                base += len(vertices[-1])
        for item in shape["m_hulls"]:
            if keep[item["m_nCollisionAttributeIndex"]]:
                hull = item["m_Hull"]
                vertices.append(np.frombuffer(hull["m_VertexPositions"], "<f4").reshape(-1, 3))
                triangles.append(np.array(hull_triangles(hull), np.int64).reshape(-1, 3) + base)
                base += len(vertices[-1])
    if not vertices:
        raise ValueError("地图里没有碰撞几何")
    return np.concatenate(vertices), np.concatenate(triangles)


def weld(vertices, triangles):
    """合并重合的顶点，去掉退化三角形。"""
    grid = np.round(vertices * 8).astype(np.int64) + (1 << 20)
    keys = grid[:, 0] << 42 | grid[:, 1] << 21 | grid[:, 2]
    _, first, inverse = np.unique(keys, return_index=True, return_inverse=True)
    triangles = inverse.reshape(-1)[triangles]
    a, b, c = triangles.T
    return vertices[first], triangles[(a != b) & (b != c) & (a != c)]


def crease_lines(vertices, triangles, angle=32):
    """只留下转折明显的边，画出来能看清墙角和箱子轮廓。"""
    p = vertices[triangles].astype(np.float64)
    normals = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-9)
    edges = np.sort(np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]), axis=1)
    owner = np.tile(np.arange(len(triangles)), 3)
    keys = edges[:, 0] * len(vertices) + edges[:, 1]
    order = np.argsort(keys, kind="stable")
    keys, owner = keys[order], owner[order]
    starts = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1]])
    counts = np.diff(np.r_[starts, len(keys)])
    sharp = counts == 1
    many = np.flatnonzero(counts > 1)
    dots = np.abs((normals[owner[starts[many]]] * normals[owner[starts[many] + 1]]).sum(axis=1))
    sharp[many] = dots < np.cos(np.radians(angle))
    lines = edges[order[starts[sharp]]]
    if len(lines) > MAX_LINES:
        length = np.linalg.norm(vertices[lines[:, 0]] - vertices[lines[:, 1]], axis=1)
        lines = lines[np.argsort(length)[-MAX_LINES:]]
    return lines


def build(map_file):
    vpk = Vpk(map_file, lambda folder, name, ext: name == "world_physics" and ext in ("vmdl_c", "vphys_c"))
    if not vpk.entries:
        raise ValueError("地图包里没有碰撞几何")
    data = vpk.read(next(iter(vpk.entries)))
    start, size = resource_block(data, b"PHYS")
    vertices, triangles = weld(*collect(kv3.parse(data[start:start + size])))
    lines = crease_lines(vertices, triangles)
    return (struct.pack("<4I", len(vertices), triangles.size, lines.size, 0) + vertices.astype("<f4").tobytes()
            + triangles.astype("<u4").tobytes() + lines.astype("<u4").tobytes())


class Geometry:
    def __init__(self, csgo, cache):
        self.maps, self.cache, self.lock = csgo / "maps", cache, threading.Lock()

    def has(self, name):
        return (self.maps / f"{name}.vpk").is_file()

    def get(self, name):
        source = self.maps / f"{name}.vpk"
        path = self.cache / f"{name}_{source.stat().st_mtime_ns}.v{VERSION}.bin"
        with self.lock:
            if not path.exists():
                self.cache.mkdir(parents=True, exist_ok=True)
                temp = path.with_suffix(".tmp")
                temp.write_bytes(build(source))
                temp.replace(path)
        return path.read_bytes()
