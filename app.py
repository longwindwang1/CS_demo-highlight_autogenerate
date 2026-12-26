"""Demo Watch：本地服务加一个 Edge 应用窗口。关掉窗口即退出。"""
import ctypes
import json
import msvcrt
import os
import re
import secrets
import subprocess
import sys
import threading
import webbrowser
import winreg
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import core
import faceit
import geometry
import radar
import recorder
import replay
import videos

HERE = Path(__file__).resolve().parent
STATIC = {"": ("index.html", "text/html"), "app.js": ("app.js", "text/javascript"),
          "highlights.js": ("highlights.js", "text/javascript"),
          "view3d.js": ("view3d.js", "text/javascript"), "style.css": ("style.css", "text/css")}
SCAN_SECONDS = 2
MAX_VIDEO = 4 * 1000 ** 3
MAX_CLIPS = 200


class UserError(Exception):
    pass


class Service:
    """全部业务状态。HTTP 层只负责转发。"""

    def __init__(self, downloads, data, csgo=None, steam=None, pwa=None):
        """pwa 是完美客户端存 demo 的目录。csgo 和 steam 可以为空：没装 CS2 也能播放，只是没有雷达底图。"""
        self.downloads, self.data, self.csgo, self.steam = downloads, data, csgo, steam
        self.library = data / "demos"
        self.videos = core.videos_dir()
        self.library.mkdir(exist_ok=True)
        self.cache = data / "cache"
        self.radars = radar.Radars(csgo, data / "radar") if csgo else None
        self.geometries = geometry.Geometry(csgo, data / "geometry") if csgo else None
        replays = csgo / "replays" if csgo else None      # CS2 里下载的官匹 demo
        self.folders = [f for f in (downloads, pwa, replays) if f]
        self.watcher = core.Watcher(self.folders, self.library, data / "imported.json", replays)
        self.config_file = data / "config.json"
        try:
            self.config = json.loads(self.config_file.read_text("utf-8"))
        except (OSError, ValueError):
            self.config = {}
        self._watch_fivee()
        self.picking = threading.Lock()
        self.status, self.notice = "", 0      # notice 每次变化时，界面弹一次提示
        self.summaries, self.parsing = {}, {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.stop = threading.Event()
        self.recording = None
        self.lengths = {}
        self.pwa_client = core.pwa_client() if pwa else None

    def start(self):
        for path in self.library.glob("*.dem"):
            self.pool.submit(self._prepare, path)
        threading.Thread(target=self._watch, daemon=True).start()
        self.pool.submit(videos.prune, self.videos, self.data / "thumbs")

    def _watch_fivee(self):
        """5E 的 demo 存在哪由用户在 5E 里自己定，所以要告诉我们一次。"""
        extra = self.config.get("fivee")
        self.watcher.folders = self.folders + ([Path(extra)] if extra and Path(extra) not in self.folders else [])

    def say(self, text):
        self.status, self.notice = text, self.notice + 1

    def _watch(self):
        while not self.stop.is_set():
            try:
                for name, path, error in self.watcher.scan(lambda n: self.say(f"正在导入 {n}…")):
                    if path:
                        self.say(f"已导入 {path.stem}")
                        self.pool.submit(self._prepare, path)
                    else:
                        self.say(f"{name} 导入失败：{error}")
            except OSError as e:
                self.status = f"读取下载目录失败：{e}"
            self.stop.wait(SCAN_SECONDS)

    def _prepare(self, path):
        """提前解析好，打开时就不用等。"""
        try:
            self.replay_files(path)
            name = self.summaries[path.stem].get("map", "")
            if self.geometries and self.geometries.has(name):
                self.geometries.get(name)
        except Exception:       # 真正打开时会再试一次并显示原因
            pass

    def replay_files(self, path):
        with self.lock:
            lock = self.parsing.setdefault(path.stem, threading.Lock())
        with lock:
            try:
                files = replay.cached(path, self.cache)
                if "error" in self.summaries.get(path.stem, {"error": 1}):
                    meta = json.loads(files[0].read_text("utf-8"))
                    last = meta["rounds"][-1]["after"] if meta["rounds"] else [0, 0]
                    self.summaries[path.stem] = {"map": meta["map"], "score": last, "source": meta["source"]}
                return files
            except (ValueError, subprocess.TimeoutExpired) as e:
                self.summaries[path.stem] = {"error": str(e)}
                raise UserError(str(e)) from None

    def demo(self, stem):
        path = self.library / f"{stem}.dem"
        if not re.fullmatch(r"[A-Za-z0-9_-]+", stem or "") or not path.is_file():
            raise UserError("这个 demo 已经不存在了")
        return path

    # ---- 接口 ----

    def state(self, _):
        demos = []
        for path in self.library.glob("*.dem"):
            try:
                info = path.stat()
            except OSError:
                continue
            demos.append({"id": path.stem, "size": info.st_size, "time": info.st_mtime,
                          **self.summaries.get(path.stem, {"pending": True})})
        demos.sort(key=lambda d: d["time"], reverse=True)
        return {"demos": demos, "videos": videos.listing(self.videos, self.lengths), "status": self.status, "notice": self.notice, "folder": str(self.downloads),
                "fivee": self.config.get("fivee", ""), "cs2": bool(self.csgo), "pwa": bool(self.pwa_client), "me": core.current_steamid(self.steam) if self.steam else "",
                "nickname": self.config.get("nickname", ""), "hasKey": bool(self.config.get("key"))}

    def meta(self, query):
        meta = json.loads(self.replay_files(self.demo(query.get("demo")))[0].read_text("utf-8"))
        try:
            meta["radar"] = self.radars and self.radars.overview(meta["map"])
        except (OSError, ValueError, KeyError):
            meta["radar"] = None
        meta["has3d"] = bool(self.geometries and self.geometries.has(meta["map"]))
        return meta

    def frames(self, query):
        return self.replay_files(self.demo(query.get("demo")))[1].read_bytes(), "application/octet-stream"

    def radar(self, query):
        try:
            image = self.radars and self.radars.png(query.get("map", ""))
        except (OSError, ValueError) as e:
            raise UserError(f"雷达图读取失败：{e}") from None
        if not image:
            raise UserError("没有这张地图的雷达图")
        return image, "image/png"

    def geometry(self, query):
        name = query.get("map", "")
        if not re.fullmatch(r"\w+", name) or not self.geometries or not self.geometries.has(name):
            raise UserError("没有这张地图的 3D 几何")
        try:
            return self.geometries.get(name), "application/octet-stream"
        except (OSError, ValueError, KeyError) as e:
            raise UserError(f"地图几何读取失败：{e}") from None

    def matches(self, _):
        if not self.config.get("key") or not self.config.get("nickname"):
            raise UserError("请先填写 FACEIT 昵称和 API key")
        try:
            return faceit.recent_matches(self.config["key"], self.config["nickname"])
        except faceit.FaceitError as e:
            raise UserError(str(e)) from None

    def settings(self, body):
        self.config["nickname"] = str(body.get("nickname", "")).strip()
        if key := str(body.get("key", "")).strip():
            if not re.fullmatch(r"[\x21-\x7e]+", key):
                raise UserError("API key 格式不对")
            self.config["key"] = key
        self._save_config()
        return {}

    def _save_config(self):
        self.config_file.write_text(json.dumps(self.config, ensure_ascii=False), "utf-8")

    def choose_fivee(self, _):
        """弹窗选 5E 的下载文件夹；取消则保持不变。"""
        if not self.picking.acquire(blocking=False):
            raise UserError("选择文件夹的窗口已经打开了")
        try:
            current = self.config.get("fivee")
            folder = core.pick_folder("选择 5E 保存 demo 的文件夹", current if current and Path(current).is_dir() else self.downloads)
        except (core.DemoError, OSError) as e:
            raise UserError(str(e)) from None
        finally:
            self.picking.release()
        if folder:
            self.config["fivee"] = str(folder)
            self._save_config()
            self._watch_fivee()
        return {"folder": str(folder) if folder else ""}

    def open_pwa(self, _):
        if not self.pwa_client:
            raise UserError("没有找到完美世界竞技平台客户端")
        try:
            os.startfile(self.pwa_client)
        except OSError as e:
            raise UserError(f"打开完美平台失败：{e}") from None
        return {}

    def open(self, body):
        url = str(body.get("url") or "https://www.faceit.com")
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname != "www.faceit.com":
            raise UserError("只能打开 FACEIT 的链接")
        webbrowser.open(url)
        return {}

    def play(self, body):
        path = self.demo(body.get("demo"))
        if not self.csgo:
            raise UserError("没有找到 CS2")
        try:
            core.expose(path, self.csgo)
        except OSError as e:
            raise UserError(f"无法放进 CS2 目录：{e}") from None
        running = core.cs2_running()
        if not running:
            try:
                core.launch(path, self.steam)
            except OSError as e:
                raise UserError(f"启动 Steam 失败：{e}") from None
        return {"running": running, "command": core.play_command(path)}

    def video_path(self, name):
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .")[:120] or "highlight"
        target, n = self.videos / f"{name}.mp4", 2
        while target.exists():
            target, n = self.videos / f"{name} ({n}).mp4", n + 1
        return target

    def record(self, body):
        """让 CS2 播放并录下这些片段：clips = [{p, from, to, slow}]。"""
        if self.recording and not self.recording.done:
            raise UserError("已经在录制了")
        if not self.csgo:
            raise UserError("没有找到 CS2")
        path = self.demo(body.get("demo"))
        meta = json.loads(self.replay_files(path)[0].read_text("utf-8"))
        limit, clips = meta["frames"] * meta["step"], []
        if len(body.get("clips") or []) > MAX_CLIPS:
            raise UserError(f"一次最多录 {MAX_CLIPS} 段，请少选一些")
        try:
            for c in body["clips"]:
                first, last, slow = int(c["from"]), int(c["to"]), c.get("slow")
                if not 0 <= first < last <= limit or last - first > 180 * recorder.RATE or int(c["p"]) < 0:
                    raise ValueError
                clips.append({"name": recorder.safe_name(meta["players"][int(c["p"])]["name"]), "from": first, "to": last,
                              "slow": None if slow is None else int(slow)})
        except recorder.RecordError as e:
            raise UserError(str(e)) from None
        except (KeyError, IndexError, TypeError, ValueError):
            raise UserError("片段数据不对") from None
        if not clips:
            raise UserError("没有选中片段")
        self.recording = recorder.Recording(path, clips, self.video_path(body.get("name")), self.data / "recording",
                                            self.csgo, self.steam)
        self.recording.thread.start()
        return {}

    def record_status(self, _):
        return self.recording.status() if self.recording else {"done": True, "error": "没有在录制"}

    def record_cancel(self, _):
        if self.recording:
            self.recording.cancel.set()
        return {}

    def save_video(self, name, stream, length):
        """把导出的视频写进“视频”文件夹，同名时自动加编号。"""
        if not 0 < length <= MAX_VIDEO:
            raise UserError("视频大小不对")
        try:
            self.videos.mkdir(parents=True, exist_ok=True)
            target = self.video_path(name)
            part = target.with_suffix(".part")
            try:
                with open(part, "wb") as f:
                    while length and (chunk := stream.read(min(length, 1 << 20))):
                        f.write(chunk)
                        length -= len(chunk)
                if length:
                    raise UserError("视频没有传完")
                part.replace(target)
            finally:
                part.unlink(missing_ok=True)
        except OSError as e:
            raise UserError(f"保存视频失败：{e}") from None
        return {"name": target.name, "path": str(target)}

    def video(self, name):
        path = self.videos / Path(str(name or "")).name
        if path.suffix != ".mp4" or not path.is_file():
            raise UserError("找不到这个视频，可能已经被移走或删除")
        return path

    def watch_video(self, query):
        return self.video(query.get("name"))

    def thumbnail(self, query):
        try:
            return videos.thumbnail(self.video(query.get("name")), self.data / "thumbs"), "image/jpeg"
        except (OSError, ValueError) as e:
            raise UserError(f"读取缩略图失败：{e}") from None

    def reveal(self, body):
        path = self.video(body.get("name"))
        subprocess.Popen(f'explorer /select,"{path}"')
        return {}

    def delete(self, body):
        path = self.demo(body.get("demo"))
        try:
            if self.csgo:
                (self.csgo / core.SUBDIR / path.name).unlink(missing_ok=True)
            path.unlink()
        except OSError:
            raise UserError("删除失败，文件可能正在使用") from None
        self.summaries.pop(path.stem, None)
        replay.forget(path.stem, self.cache)
        return {}


def make_server(service):
    """只监听本机，并要求随机路径，避免其他网页调用这些接口。"""
    token = secrets.token_urlsafe(18)
    reads = {"state": service.state, "meta": service.meta, "frames": service.frames,
             "radar": service.radar, "geometry": service.geometry,
             "matches": service.matches, "record": service.record_status,
             "video": service.watch_video, "thumbnail": service.thumbnail}
    writes = {"settings": service.settings, "open": service.open, "pwa": service.open_pwa, "fivee": service.choose_fivee, "play": service.play,
              "reveal": service.reveal, "record": service.record, "cancel": service.record_cancel,
              "delete": service.delete}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def reply(self, status, body, kind="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8" if "text" in kind else kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def send_video(self, path):
            """支持按范围读取，播放器才能拖动进度。"""
            with open(path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                try:
                    part = videos.byte_range(self.headers.get("Range"), size)
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                start, end = part or (0, size - 1)
                self.close_connection = True       # 播放器常常中途断开重连
                self.send_response(206 if part else 200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - start + 1))
                if part:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                f.seek(start)
                left = end - start + 1
                while left and (chunk := f.read(min(left, 1 << 18))):
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def handle_request(self, routes, argument):
            url = urlsplit(self.path)
            prefix = f"/{token}/"
            host = f"127.0.0.1:{self.server.server_address[1]}"
            if self.headers.get("Host") != host or not url.path.startswith(prefix):
                return self.reply(404, {"error": "not found"})
            name = url.path[len(prefix):]
            if self.command == "GET" and name in STATIC:
                file, kind = STATIC[name]
                return self.reply(200, (HERE / "web" / file).read_bytes(), kind)
            handler = routes.get(name.removeprefix("api/")) if name.startswith("api/") else None
            if not handler:
                return self.reply(404, {"error": "not found"})
            try:
                result = handler(argument(url))
                if isinstance(result, Path):
                    return self.send_video(result)
                self.reply(200, *(result if isinstance(result, tuple) else (result,)))
            except UserError as e:
                self.reply(400, {"error": str(e)})
            except ConnectionError:
                pass
            except Exception as e:
                self.reply(500, {"error": f"内部错误：{type(e).__name__}: {e}"})

        def do_GET(self):
            self.handle_request(reads, lambda url: {k: v[0] for k, v in parse_qs(url.query).items()})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            if urlsplit(self.path).path == f"/{token}/api/video":
                self.close_connection = True       # 出错时可能还有没读完的数据
                name = parse_qs(urlsplit(self.path).query).get("name", [""])[0]
                return self.handle_request({"video": lambda _: service.save_video(name, self.rfile, length)},
                                           lambda url: None)
            raw = self.rfile.read(min(length, 100_000))
            self.handle_request(writes, lambda url: json.loads(raw or b"{}"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    return server, f"http://127.0.0.1:{server.server_address[1]}/{token}/"


def edge_path():
    sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            return winreg.QueryValue(root, sub)
        except OSError:
            continue
    raise core.DemoError("没有找到 Microsoft Edge。")


def alert(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Demo Watch", 0x40)


def main():
    service = None
    data = HERE / "data"
    data.mkdir(exist_ok=True)
    lock = open(data / "lock", "w")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return alert("工具已经在运行了。")
    try:
        try:
            steam = core.steam_dir()
            csgo = core.csgo_dir(steam)
        except core.DemoError:
            steam = csgo = None
        service = Service(core.downloads_dir(), data, csgo, steam, core.pwa_demo_dir())
        server, url = make_server(service)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        service.start()
        # 独立的用户目录让 Edge 单开一个进程，进程结束就代表窗口关了。
        subprocess.run([edge_path(), f"--app={url}", f"--user-data-dir={data / 'window'}", "--no-first-run",
                        "--disable-background-mode", "--disable-extensions", "--window-size=1440,900"])
    except (core.DemoError, OSError) as e:
        alert(str(e))
    if service and service.recording and not service.recording.done:
        service.recording.cancel.set()      # 关窗时也要还原设置并关掉 CS2
        service.recording.thread.join(30)
    os._exit(0)      # 不等后台解析线程


if __name__ == "__main__":
    sys.exit(main())
