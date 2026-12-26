"""导出的视频：列表、时长、缩略图。"""
import hashlib
import re
import subprocess
import threading

import recorder

_lock = threading.Lock()      # 一次只抽一张缩略图，不和播放器抢 CPU


def seconds(path):
    """从 MP4 头里读时长。本工具导出的文件都把头放在最前面，读不到就返回 0。"""
    with open(path, "rb") as f:
        head = f.read(4096)
    at = head.find(b"mvhd")
    if at < 0 or len(head) < at + 32:
        return 0
    wide = head[at + 4] == 1                    # 第 1 版的时间是 64 位
    scale = at + (24 if wide else 16)
    rate = int.from_bytes(head[scale:scale + 4], "big")
    length = int.from_bytes(head[scale + 4:scale + (12 if wide else 8)], "big")
    return round(length / rate, 1) if rate else 0


def listing(folder, cache):
    """cache 记住每个文件的时长，文件没变就不用再读。"""
    found = []
    for path in folder.glob("*.mp4") if folder.is_dir() else []:
        if path.name.endswith(".part.mp4"):     # 还在剪辑
            continue
        try:
            info = path.stat()
            key = (path.name, info.st_size, info.st_mtime_ns)
            if key not in cache:
                cache[key] = seconds(path)
        except OSError:
            continue
        found.append({"name": path.name, "size": info.st_size, "time": info.st_mtime, "seconds": cache[key]})
    return sorted(found, key=lambda v: v["time"], reverse=True)


def thumbnail_file(path, folder):
    info = path.stat()
    key = f"{path.name}|{info.st_size}|{info.st_mtime_ns}"
    return folder / (hashlib.sha1(key.encode()).hexdigest() + ".jpg")


def thumbnail(path, folder):
    """返回 JPEG 数据。片段从击杀前 3 秒开始，所以取第 3 秒，正好是第一个击杀。"""
    target = thumbnail_file(path, folder)
    with _lock:
        if not target.exists():
            folder.mkdir(parents=True, exist_ok=True)
            part = target.with_suffix(".part")
            job = recorder.ffmpeg("-ss", min(3, seconds(path) / 2), "-i", path, "-frames:v", "1",
                                  "-vf", "scale=320:-2", "-f", "mjpeg", part, stdin=subprocess.DEVNULL)
            try:
                job.communicate(timeout=20)
                if job.returncode or not part.exists() or not part.stat().st_size:
                    raise ValueError("这个视频没有画面")
                part.replace(target)
            except subprocess.TimeoutExpired:
                job.kill()
                job.communicate()
                raise ValueError("读取画面超时") from None
            finally:
                part.unlink(missing_ok=True)
    return target.read_bytes()


def prune(videos, folder):
    """清掉已删除视频的缩略图。"""
    if folder.is_dir():
        keep = {thumbnail_file(v, folder).name for v in videos.glob("*.mp4")} if videos.is_dir() else set()
        for file in folder.glob("*.jpg"):
            if file.name not in keep:
                file.unlink(missing_ok=True)


def byte_range(header, size):
    """解析 Range 请求头，返回 (起点, 终点)，两端都包含。没有或看不懂就返回 None，超出文件则抛出 ValueError。"""
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header or "")
    if not match or match[0] == "bytes=-":
        return None
    first, last = match.groups()
    if first:
        start, end = int(first), min(int(last) if last else size - 1, size - 1)
    else:
        start, end = max(0, size - int(last)), size - 1
    if start >= size or end < start:
        raise ValueError
    return start, end
