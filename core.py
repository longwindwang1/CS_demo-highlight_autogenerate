"""不涉及界面的逻辑：找 CS2、导入压缩包、启动游戏。"""
import _winapi
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import winreg
import zipfile
import zlib
from pathlib import Path, PurePosixPath

import zstandard

DEMO_MAGIC = b"PBDEMS2\0"
SUFFIXES = (".dem.zst", ".dem.gz", ".dem")
SUBDIR = "demo_watch"
CHUNK = 1 << 20
NO_WINDOW = subprocess.CREATE_NO_WINDOW


class DemoError(Exception):
    """可以直接显示给用户的错误。"""


# ---------- 路径 ----------

def steam_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        raise DemoError("没有找到 Steam，请确认已安装并登录过。") from None


def csgo_dir(steam):
    libraries = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        text = vdf.read_text("utf-8", errors="replace")
        libraries += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
    for library in libraries:
        path = library / "steamapps/common/Counter-Strike Global Offensive/game/csgo"
        if path.is_dir():
            return path
    raise DemoError("没有找到 CS2 安装目录。")


def current_steamid(steam):
    """当前（或最近）登录的 Steam 账号，用来认出“我”。只读本机信息。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as key:
            if account := winreg.QueryValueEx(key, "ActiveUser")[0]:
                return str(76561197960265728 + account)
    except OSError:
        pass
    try:      # Steam 没开：取最近登录的账号
        return last_login((steam / "config" / "loginusers.vdf").read_text("utf-8", errors="replace"))
    except OSError:
        return ""


def last_login(text):
    best = (False, -1, "")
    for steamid, body in re.findall(r'"(\d{17})"\s*\{([^}]*)\}', text):
        values = {k.lower(): v for k, v in re.findall(r'"(\w+)"\s+"([^"]*)"', body)}
        stamp = values.get("timestamp", "0")
        best = max(best, (values.get("mostrecent") == "1", int(stamp) if stamp.isdigit() else 0, steamid))
    return best[2]


def shell_folder(name, fallback):
    sub = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as key:
            value = winreg.QueryValueEx(key, name)[0]
            return Path(os.path.expandvars(value))
    except OSError:
        return Path.home() / fallback


def downloads_dir():
    return shell_folder("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads")


def pwa_demo_dir():
    """完美世界竞技平台客户端存 demo 的固定位置。"""
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Wmpvp" / "demo"


def pwa_client():
    """完美世界竞技平台客户端的路径，没装返回 None。"""
    sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for root, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY), (winreg.HKEY_CURRENT_USER, 0)):
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | view) as apps:
                for i in range(winreg.QueryInfoKey(apps)[0]):
                    try:
                        with winreg.OpenKey(apps, winreg.EnumKey(apps, i)) as key:
                            if winreg.QueryValueEx(key, "DisplayName")[0].startswith("完美世界竞技平台"):
                                exe = Path(winreg.QueryValueEx(key, "DisplayIcon")[0].rpartition(",")[0].strip('"'))
                                if exe.suffix.lower() == ".exe" and exe.is_file():
                                    return exe
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def pick_folder(title, start):
    """弹出系统的选文件夹窗口，取消时返回 None。窗口库必须在主线程用，所以放进单独的进程。"""
    code = ("import sys, tkinter as tk, tkinter.filedialog as d; r = tk.Tk(); r.withdraw(); r.attributes('-topmost', 1); "
            "p = d.askdirectory(parent=r, title=sys.argv[1], initialdir=sys.argv[2], mustexist=True); "
            "sys.stdout.buffer.write((p or '').encode('utf-8'))")
    run = subprocess.run([sys.executable, "-c", code, title, str(start)], capture_output=True, creationflags=NO_WINDOW)
    if run.returncode:
        raise DemoError("打不开选择文件夹的窗口。")
    chosen = run.stdout.decode("utf-8")
    return Path(chosen) if chosen else None


def videos_dir():
    return shell_folder("My Video", "Videos") / "Demo Watch"


# ---------- 导入 ----------

def demo_suffix(name):
    return next((s for s in SUFFIXES if name.lower().endswith(s)), None)


def _zstd_chunks(src):
    # 逐帧解压并检查结尾：普通的 stream_reader 遇到没下完的文件不会报错。
    decoder = zstandard.ZstdDecompressor().decompressobj()
    while data := src.read(CHUNK):
        while data:
            if decoder.eof:
                decoder = zstandard.ZstdDecompressor().decompressobj()
            yield decoder.decompress(data)
            data = decoder.unused_data if decoder.eof else b""
    if not decoder.eof:
        raise DemoError("压缩包不完整，请重新下载。")


def _plain_chunks(src):
    while data := src.read(CHUNK):
        yield data


def _chunks(source, member):
    """按内容而不是后缀判断格式：平台给的 .dem 有时其实是压缩包。"""
    if member:
        with zipfile.ZipFile(source) as archive, archive.open(member) as src:
            yield from _plain_chunks(src)
        return
    with open(source, "rb") as src:
        magic = src.read(4)
        src.seek(0)
        if magic == b"\x28\xb5\x2f\xfd":
            yield from _zstd_chunks(src)
        elif magic[:2] == b"\x1f\x8b":
            with gzip.open(src) as inner:
                yield from _plain_chunks(inner)
        else:
            yield from _plain_chunks(src)


def zip_members(source):
    """zip 里的 demo 列表；不是 zip 就返回 [None]，表示文件本身。"""
    with open(source, "rb") as f:
        if f.read(4) != b"PK\x03\x04":
            return [None]
    with zipfile.ZipFile(source) as archive:
        return [n for n in archive.namelist() if n.lower().endswith(".dem")]


def _check(path):
    with open(path, "rb") as f:
        head = f.read(12)
    if head[:8] != DEMO_MAGIC:
        raise DemoError("这不是有效的 CS2 demo。")
    # 文件头记着结尾摘要的位置，超出文件大小就是没下完。0 表示服务器没正常收尾，仍可能能放。
    if int.from_bytes(head[8:12], "little") >= path.stat().st_size:
        raise DemoError("demo 不完整，请重新下载。")


def import_demo(source, library, member=None, link=False):
    """解压或复制到 library，返回新文件路径。失败时不留下半成品。

    link：同盘时用硬链接，不多占空间；删掉其中一个不影响另一个。
    """
    name = PurePosixPath(member).name if member else source.name
    # 名字要放进控制台命令，所以只保留安全字符。
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", name[: -len(demo_suffix(name))]).strip("_") or "demo"
    target, n = library / f"{stem}.dem", 2
    while target.exists():
        target, n = library / f"{stem}_{n}.dem", n + 1

    library.mkdir(parents=True, exist_ok=True)
    if link and not member:
        _check(source)
        try:
            os.link(source, target)
            return target
        except OSError:          # 不同盘或不支持，改用复制
            pass
    part = target.with_suffix(".part")
    try:
        with open(part, "wb") as dst:
            for chunk in _chunks(source, member):
                dst.write(chunk)
        _check(part)
        os.replace(part, target)
    except (zstandard.ZstdError, EOFError, gzip.BadGzipFile, zipfile.BadZipFile, zlib.error,
            NotImplementedError, RuntimeError) as e:      # 后两个：zip 用了不支持的压缩或加了密码
        raise DemoError("压缩包损坏或不完整，请重新下载。") from e
    finally:
        part.unlink(missing_ok=True)
    return target


def in_use(path):
    """别的程序还开着这个文件（多半是还在下载）。"""
    try:
        _winapi.CloseHandle(_winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0))
        return False
    except OSError as e:
        return e.winerror == 32


class Watcher:
    """每次 scan() 检查一遍这些目录，导入新出现且已经写完的 demo。"""

    def __init__(self, folders, library, state_file, linked=None):
        """linked 是其中可以直接硬链接的目录：里面的 demo 写完后不会再改。"""
        self.linked = linked
        self.folders, self.library, self.state_file = folders, library, state_file
        self.sizes = {}
        self.failed = set()
        try:
            self.done = set(json.loads(state_file.read_text("utf-8")))
        except (OSError, ValueError):
            self.done = set()

    def scan(self, on_start=lambda name: None):
        """返回 [(文件名, 新路径或 None, 错误或 None)]。"""
        results, sizes = [], {}
        for path in self._files():
            is_zip = path.suffix.lower() == ".zip"
            if not (is_zip or demo_suffix(path.name)):
                continue
            try:
                info = path.stat()
            except OSError:          # 刚被改名或删掉
                continue
            key = f"{path.name}|{info.st_size}|{info.st_mtime_ns}"
            if key in self.done or key in self.failed:
                continue
            sizes[path] = key
            # 连续两次扫描没变化、没有 Firefox 的 .part、也没被占用，才算下载完。
            downloading = path.with_name(path.name + ".part").exists()
            if info.st_size == 0 or downloading or self.sizes.get(path) != key or in_use(path):
                continue
            try:
                members = zip_members(path)
            except (OSError, zipfile.BadZipFile):
                members = [] if is_zip else [None]
            if not members and is_zip:         # 和 demo 无关的压缩包，不打扰用户
                self.failed.add(key)
                continue
            on_start(path.name)
            try:
                if not members:
                    raise DemoError("压缩包里没有 demo。")
                link = path.parent == self.linked
                results += [(path.name, import_demo(path, self.library, m, link), None) for m in members]
                self.done.add(key)
                self._save()
            except (DemoError, OSError) as e:
                self.failed.add(key)
                results.append((path.name, None, str(e)))
        self.sizes = sizes
        return results

    def _files(self):
        for folder in self.folders:
            try:                     # 平台客户端的目录可能还不存在
                yield from sorted(p for p in folder.iterdir() if p.is_file())
            except OSError:
                continue

    def _save(self):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        temp = self.state_file.with_suffix(".tmp")
        temp.write_text(json.dumps(sorted(self.done), ensure_ascii=False), "utf-8")
        os.replace(temp, self.state_file)


# ---------- 播放 ----------

def play_command(path):
    return f"playdemo {SUBDIR}/{path.stem}"


def cs2_running():
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq cs2.exe", "/NH"],
        capture_output=True, creationflags=NO_WINDOW,
    ).stdout
    return b"cs2.exe" in out.lower()


def expose(path, csgo):
    """让 CS2 能找到这个 demo：同盘用硬链接，不占空间；否则复制。"""
    target = csgo / SUBDIR / path.name
    target.parent.mkdir(exist_ok=True)
    if target.exists():
        if target.stat().st_size == path.stat().st_size:
            return
        target.unlink()
    try:
        os.link(path, target)
    except OSError:
        shutil.copyfile(path, target)


def launch(path, steam, *extra):
    # 必须带 -insecure：否则 playdemo 会在主菜单加载前执行，随即被主菜单顶掉。
    # 代价是这次启动的游戏进不了 VAC 服务器，打比赛前要重开。
    subprocess.Popen([str(steam / "steam.exe"), "-applaunch", "730", "-console", "-insecure", "-novid", *extra,
                      "+playdemo", f"{SUBDIR}/{path.stem}"])

