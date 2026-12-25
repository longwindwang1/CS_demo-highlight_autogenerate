"""用 CS2 自己播放 demo 并录下来：远程控制台负责跳转和切视角，ffmpeg 抓窗口，WASAPI 录声音。

整场只录一遍，记下每个片段的起止时刻，最后一次性剪好拼接，这样声音和画面用同一个时钟。
"""
import re
import socket
import subprocess
import threading
import time
import wave
from pathlib import Path

import core

RATE = 64
LEAD = 1.0            # 每段提前这么久开始播放，等画面稳定
SLOW, SLOW_BEFORE, SLOW_TICKS = 0.4, 14, 36
BOOT_TIMEOUT = 120
# 录制时的设置；会保存进用户配置的，录完要还原
SETTINGS = {"spec_show_xray": "0", "snd_mute_losefocus": "0", "demo_ui_mode": "0",
            "cl_spec_show_bindings": "0", "cl_demo_predict": "1", "cl_hud_telemetry_frametime_show": "0",
            "cl_hud_telemetry_ping_show": "0", "cl_hud_telemetry_net_misdelivery_show": "0"}


class RecordError(Exception):
    """可以直接显示给用户的错误。"""


class Cancelled(Exception):
    pass


def safe_name(name):
    """玩家名来自 demo，会拼进控制台命令，不能让它带出引号。"""
    if not name or re.search(r'["\x00-\x1f\x7f]', name):
        raise RecordError(f"玩家名 {name!r} 含特殊字符，无法在 CS2 里切到该视角")
    return name


def timeline(clip):
    """一个片段播放时要做的事：[(从开始播放算起的秒数, 命令)]，以及画面的起止秒数。"""
    first, last, slow = clip["from"], clip["to"], clip.get("slow")
    begin = max(0, first - int(LEAD * RATE))
    lead, length = (first - begin) / RATE, (last - first) / RATE
    actions = []
    if slow is not None and first < slow - SLOW_BEFORE and slow - SLOW_BEFORE + SLOW_TICKS < last:
        at = (slow - SLOW_BEFORE - begin) / RATE
        actions = [(at, f"demo_timescale {SLOW}"), (at + SLOW_TICKS / RATE / SLOW, "demo_timescale 1")]
        length += SLOW_TICKS / RATE * (1 / SLOW - 1)
    return begin, actions, lead, lead + length


class Console:
    """CS2 的远程控制台（-netconport），只连本机。"""

    def __init__(self, port):
        self.socket = socket.create_connection(("127.0.0.1", port), 1)
        self.socket.settimeout(0.1)
        self.log = ""

    def send(self, command):
        self.socket.sendall((command + "\n").encode())

    def pump(self, seconds):
        end, got = time.perf_counter() + seconds, b""
        while time.perf_counter() < end:
            try:
                data = self.socket.recv(65536)
            except TimeoutError:
                continue
            if not data:
                raise RecordError("CS2 中途关闭了")
            got += data
        text = got.decode("utf-8", "replace")
        self.log += text
        return text

    def wait(self, pattern, timeout, check):
        end, seen = time.perf_counter() + timeout, ""
        while time.perf_counter() < end:
            check()
            seen += self.pump(0.2)
            if re.search(pattern, seen):
                return True
        return False


class Loopback:
    """录系统播放的声音。没有声音时 WASAPI 不给数据，所以按时刻摆放，空档补静音。"""

    def __init__(self):
        import pyaudiowpatch
        self.module = pyaudiowpatch
        self.audio = pyaudiowpatch.PyAudio()
        self.chunks = []
        self.stream = None

    def start(self):
        device = self.audio.get_default_wasapi_loopback()
        self.channels, self.rate = device["maxInputChannels"], int(device["defaultSampleRate"])

        def callback(data, frames, _, __):
            self.chunks.append((time.perf_counter() - frames / self.rate, data))
            return None, self.module.paContinue

        self.stream = self.audio.open(format=self.module.paInt16, channels=self.channels, rate=self.rate, input=True,
                                      input_device_index=device["index"], frames_per_buffer=960, stream_callback=callback)

    def stop(self, path, origin, end):
        if self.stream:
            self.stream.stop_stream()
            self.stream.close()
        self.audio.terminate()
        if not self.stream:
            return False
        return write_wav(path, self.chunks, origin, end, self.channels, self.rate)


def write_wav(path, chunks, origin, end, channels, rate):
    width = 2 * channels
    sound = bytearray(max(0, int((end - origin) * rate)) * width)
    cursor = None
    for at, data in chunks:
        position = int((at - origin) * rate) * width
        # 回调时刻有抖动，差距小于 60 毫秒就当作连续，避免出现杂音
        if cursor is not None and abs(position - cursor) < int(0.06 * rate) * width:
            position = cursor
        if position < 0:
            data, position = data[-position:], 0
        data = data[:max(0, len(sound) - position)]
        sound[position:position + len(data)] = data
        cursor = position + len(data)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(bytes(sound))
    return True


def ffmpeg(*args, **options):
    import imageio_ffmpeg
    return subprocess.Popen([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                            stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW, **options)


def pick_encoder():
    """先试显卡编码，没有就用 CPU。返回 (录制参数, 成片参数)。"""
    test = ffmpeg("-f", "lavfi", "-i", "color=s=640x360:r=60:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-")
    test.communicate(timeout=20)
    if test.returncode == 0:
        return (["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "15", "-b:v", "0"],
                ["-c:v", "h264_nvenc", "-preset", "p6", "-cq", "21", "-b:v", "0", "-maxrate", "35M", "-bufsize", "70M"])
    return (["-c:v", "libx264", "-preset", "ultrafast", "-crf", "15"],
            ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "35M", "-bufsize", "70M"])


def cut_filter(cuts, sound):
    parts, joined = [], ""
    for i, (start, end) in enumerate(cuts):
        parts.append(f"[0:v]trim={start:.3f}:{end:.3f},setpts=PTS-STARTPTS,fps=60,format=yuv420p[v{i}]")
        joined += f"[v{i}]"
        if sound:
            fade = max(0, end - start - 0.08)
            parts.append(f"[1:a]atrim={start:.3f}:{end:.3f},asetpts=PTS-STARTPTS,"
                         f"afade=t=in:d=0.08,afade=t=out:st={fade:.3f}:d=0.08[a{i}]")
            joined += f"[a{i}]"
    parts.append(f"{joined}concat=n={len(cuts)}:v=1:a={int(sound)}[v]" + ("[a]" if sound else ""))
    return ";".join(parts)


class Recording:
    def __init__(self, demo, clips, target, work, csgo, steam):
        self.demo, self.clips, self.target, self.work = demo, clips, target, work
        self.csgo, self.steam = csgo, steam
        self.text, self.progress, self.error, self.done = "准备中…", 0.0, None, False
        self.cancel = threading.Event()
        self.console = self.capture = self.sound = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def status(self):
        return {"text": self.text, "progress": self.progress, "done": self.done, "error": self.error,
                "name": self.target.name, "path": str(self.target)}

    def _check(self):
        if self.cancel.is_set():
            raise Cancelled
        if self.capture and self.capture.poll() is not None:
            raise RecordError("录屏中断：" + self.capture.stderr.read().decode("utf-8", "replace")[-300:])

    def _run(self):
        started = False
        try:
            if core.cs2_running():
                raise RecordError("请先关闭 CS2，再开始录制")
            self.work.mkdir(parents=True, exist_ok=True)
            self.target.parent.mkdir(parents=True, exist_ok=True)
            record, final = pick_encoder()
            started = True
            self._boot()
            cuts, end = self._record(record)
            self._close_game()
            started = False
            self._finish(cuts, end, final)
            self.progress = 1.0
        except Cancelled:
            self.error = "已取消录制"
        except RecordError as e:
            self.error = str(e)
        except Exception as e:
            self.error = f"录制失败：{type(e).__name__}: {e}"
        finally:
            self._stop_capture()
            if started:
                self._close_game()
            for name in ("raw.mkv", "sound.wav"):
                (self.work / name).unlink(missing_ok=True)
            self.done = True

    def _boot(self):
        self.text = "正在启动 CS2…"
        core.expose(self.demo, self.csgo)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        core.launch(self.demo, self.steam, "-netconport", str(port))
        end = time.perf_counter() + BOOT_TIMEOUT
        while not self.console:
            self._check()
            if time.perf_counter() > end:
                raise RecordError("CS2 没有启动，请确认 Steam 已登录")
            try:
                self.console = Console(port)
            except OSError:
                time.sleep(0.5)
        self.text = "CS2 正在载入 demo…"
        if not self.console.wait(r"LOADINGSCREEN -> CSGO_GAME_UI_STATE_INGAME", BOOT_TIMEOUT, self._check):
            raise RecordError("CS2 没能载入 demo，可能是游戏更新后不再兼容")
        self.console.pump(2)
        self.console.send("demo_pause")
        self.saved = {}
        for name, value in SETTINGS.items():
            self.console.send(name)
            found = re.search(rf"\b{name} = (\S+)", self.console.pump(0.3))
            if found:
                self.saved[name] = found[1]
                self.console.send(f"{name} {value}")
        self.console.send("demoui")          # 隐藏底部的播放条

    def _seek(self, tick):
        self.console.send("demo_pause")
        self.console.send(f"demo_gototick {tick}")
        if not self.console.wait(r"Demo Skipping finished", 40, self._check):
            raise RecordError("CS2 跳转超时")
        self.console.send("demo_pause")
        self.console.pump(0.6)

    def _watch(self, name):
        """切到某个玩家，并从控制台输出确认真的切过去了。"""
        for _ in range(4):
            self._check()
            seen = re.findall(r"Added TrueView prediction for player slot \d+ \((.*)\)", self.console.log)
            if seen and seen[-1] == name:
                return
            self.console.send(f'spec_player "{name}"')
            self.console.pump(1)
        raise RecordError(f"没能在 CS2 里切到 {name} 的视角")

    def _record(self, encoder):
        console = self.console
        sound = Loopback()
        try:
            sound.start()
        except Exception:      # 没有播放设备时只录画面
            pass
        self.sound = sound
        # 画面时间戳换成“距 origin 的秒数”，和声音、剪辑点对齐
        self.origin, wall = time.perf_counter(), time.time()
        source = ("gfxcapture=window_exe='(?i)^cs2\\.exe$':capture_cursor=0:max_framerate=60:width=-2:height=-2,"
                  f"hwdownload,format=bgra,setpts=(RTCTIME-{int(wall * 1e6)})/(TB*1000000)")
        self.capture = ffmpeg("-copyts", "-f", "lavfi", "-i", source, "-fps_mode", "passthrough", "-pix_fmt", "yuv420p",
                              *encoder, "-g", "60", self.work / "raw.mkv", stdin=subprocess.PIPE)
        console.pump(1.5)
        self._check()
        cuts = []
        for i, clip in enumerate(self.clips):
            self.text = f"正在录制第 {i + 1} / {len(self.clips)} 段…"
            self.progress = 0.1 + 0.75 * i / len(self.clips)
            begin, actions, start, end = timeline(clip)
            self._seek(begin)
            console.send("demo_timescale 1")
            console.send("spec_autodirector 0")
            console.send("spec_mode 1")
            self._watch(clip["name"])
            console.pump(0.4)
            zero = time.perf_counter()
            console.send("demo_resume")
            for at, command in [*actions, (end + 0.15, "demo_pause")]:
                while (left := zero + at - time.perf_counter()) > 0:
                    self._check()
                    console.pump(min(left, 0.1) if left > 0.12 else left)
                console.send(command)
            cuts.append((zero - self.origin + start, zero - self.origin + end))
        self._check()
        end = time.perf_counter()
        self._stop_capture()
        self.has_sound = sound.stop(self.work / "sound.wav", self.origin, end)
        self.sound = None
        return cuts, end

    def _stop_capture(self):
        if self.capture and self.capture.poll() is None:
            try:
                self.capture.communicate(b"q", timeout=15)
            except (subprocess.TimeoutExpired, OSError):
                self.capture.kill()
        self.capture = None
        if self.sound and self.done is False and self.cancel.is_set():
            self.sound.stop(self.work / "sound.wav", 0, 0)
            self.sound = None

    def _close_game(self):
        """只会关掉我们自己启动的那个：开始前已确认没有别的 CS2 在运行。"""
        if self.console:
            try:
                for name, value in getattr(self, "saved", {}).items():
                    self.console.send(f"{name} {value}")
                self.console.pump(0.5)
                self.console.send("quit")
                self.console.pump(4)
            except (OSError, RecordError):
                pass
            self.console.socket.close()
        for _ in range(10):
            if not core.cs2_running():
                return
            time.sleep(0.5)
        subprocess.run(["taskkill", "/F", "/IM", "cs2.exe"], capture_output=True, creationflags=core.NO_WINDOW)

    def _finish(self, cuts, end, encoder):
        self.text, self.progress = "正在剪辑…", 0.88
        part = self.target.with_suffix(".part.mp4")
        inputs = ["-copyts", "-i", self.work / "raw.mkv"] + (["-i", self.work / "sound.wav"] if self.has_sound else [])
        maps = ["-map", "[v]"] + (["-map", "[a]", "-c:a", "aac", "-b:a", "192k"] if self.has_sound else [])
        job = ffmpeg(*inputs, "-filter_complex", cut_filter(cuts, self.has_sound), *maps, *encoder,
                     "-movflags", "+faststart", part)
        try:
            while job.poll() is None:
                if self.cancel.is_set():
                    raise Cancelled
                time.sleep(0.2)
            if job.returncode:
                raise RecordError("剪辑失败：" + job.stderr.read().decode("utf-8", "replace")[-300:])
            part.replace(self.target)
        finally:
            if job.poll() is None:
                job.kill()
                job.wait()
            part.unlink(missing_ok=True)
