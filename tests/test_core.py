import gzip
import io
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import wave
import zipfile
from pathlib import Path
from unittest import mock
import sys

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import core
import faceit
import recorder
import replay
import videos

DEMO = core.DEMO_MAGIC + bytes(4) + bytes(range(256)) * 20000


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.src = Path(temp.name, "dl")
        self.lib = Path(temp.name, "lib")
        self.src.mkdir()
        self.state = Path(temp.name, "state", "s.json")

    def put(self, name, data):
        path = self.src / name
        path.write_bytes(data)
        return path

    def test_formats(self):
        z = zstandard.compress(DEMO)
        cases = {"a.dem": DEMO, "b.dem.gz": gzip.compress(DEMO), "c.dem.zst": z}
        for name, data in cases.items():
            self.assertEqual(core.import_demo(self.put(name, data), self.lib).read_bytes(), DEMO)

    def test_multi_frame_zstd(self):
        data = zstandard.compress(DEMO[:1000]) + zstandard.compress(DEMO[1000:])
        self.assertEqual(core.import_demo(self.put("a.dem.zst", data), self.lib).read_bytes(), DEMO)

    def test_bad_files_leave_nothing(self):
        cases = {"a.dem.zst": zstandard.compress(DEMO)[:-20], "b.dem.gz": gzip.compress(DEMO)[:-20],
                 "c.dem.zst": b"garbage" * 50, "d.dem": b"not a demo"}
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(core.DemoError):
                core.import_demo(self.put(name, data), self.lib)
        self.assertEqual(list(self.lib.iterdir()), [])

    def test_name_is_console_safe(self):
        path = core.import_demo(self.put("x; quit (1).dem", DEMO), self.lib)
        self.assertEqual(core.play_command(path), "playdemo demo_watch/x_quit_1")

    def zipped(self, name, files):
        with zipfile.ZipFile(self.src / name, "w", zipfile.ZIP_DEFLATED) as z:
            for inner, data in files.items():
                z.writestr(inner, data)
        return self.src / name

    def test_format_comes_from_content(self):
        """平台给的 .dem 可能其实是 zip 或 zst。"""
        self.zipped("123_0.dem", {"x/123_0.dem": DEMO})
        self.put("b.dem", zstandard.compress(DEMO))
        w = core.Watcher([self.src], self.lib, self.state)
        w.scan()
        self.assertEqual([(p.name, p.read_bytes() == DEMO, e) for _, p, e in w.scan()],
                         [("123_0.dem", True, None), ("b.dem", True, None)])

    def test_zip_archives(self):
        self.zipped("bo3.zip", {"m1.dem": DEMO, "m2.dem": DEMO, "readme.txt": b"x"})
        self.zipped("homework.zip", {"a.txt": b"x"})
        self.put("broken.zip", b"PK\3\4 nope")
        w = core.Watcher([self.src], self.lib, self.state)
        w.scan()
        self.assertEqual([p.name for _, p, _ in w.scan()], ["m1.dem", "m2.dem"])
        self.assertEqual(w.scan(), [])

    def test_truncated_demo(self):
        head = core.DEMO_MAGIC + (90000).to_bytes(4, "little")
        with self.assertRaisesRegex(core.DemoError, "不完整"):
            core.import_demo(self.put("a.dem", head + bytes(5000)), self.lib)
        core.import_demo(self.put("b.dem", head + bytes(90000)), self.lib)
        self.assertEqual([p.name for p in self.lib.iterdir()], ["b.dem"])

    def test_linked_folder(self):
        """官匹目录用硬链接，删掉导入的不影响原文件。"""
        source = self.put("match730_1_2.dem", DEMO)
        self.put("match730_1_2.dem.info", b"x")
        self.put("cut.dem", core.DEMO_MAGIC + (90000).to_bytes(4, "little") + bytes(500))
        w = core.Watcher([self.src], self.lib, self.state, self.src)
        w.scan()
        [(_, bad, error), (_, path, _)] = w.scan()
        self.assertEqual((bad, "不完整" in error), (None, True))
        self.assertTrue(path.samefile(source))
        path.unlink()
        self.assertEqual(source.read_bytes(), DEMO)

    def test_waits_while_another_program_writes(self):
        w = core.Watcher([self.src, self.src / "missing"], self.lib, self.state)
        with open(self.src / "a.dem", "wb") as f:
            f.write(DEMO)
            f.flush()
            self.assertEqual(w.scan() + w.scan() + w.scan(), [])
        self.assertEqual([p.name for _, p, _ in w.scan() + w.scan()], ["a.dem"])

    def test_watcher(self):
        w = core.Watcher([self.src], self.lib, self.state)
        self.put("a.dem", DEMO[:5000])
        self.assertEqual(w.scan(), [])
        self.put("a.dem", DEMO)               # 还在增长
        self.assertEqual(w.scan(), [])
        firefox = self.put("a.dem.part", b"")
        self.assertEqual(w.scan(), [])
        firefox.unlink()
        [(name, path, error)] = w.scan()
        self.assertEqual((name, error), ("a.dem", None))
        path.unlink()                          # 用户删掉后，重启也不再导入
        w = core.Watcher([self.src], self.lib, self.state)
        self.assertEqual(w.scan() + w.scan(), [])


class ExposeTests(unittest.TestCase):
    def test_expose_and_replace(self):
        with tempfile.TemporaryDirectory() as temp:
            demo, csgo = Path(temp, "a.dem"), Path(temp, "csgo")
            csgo.mkdir()
            for content in (b"one", b"three"):
                demo.unlink(missing_ok=True)
                demo.write_bytes(content)
                core.expose(demo, csgo)
                core.expose(demo, csgo)
                self.assertEqual((csgo / "demo_watch" / "a.dem").read_bytes(), content)


class ReplayTests(unittest.TestCase):
    def test_knife_round_is_replaced(self):
        rounds = replay.build_rounds([(100, 0), (300, 0), (400, 1)], [(200, 2, 9), (380, 3, 8)])
        self.assertEqual([(r["n"], r["live"], r["end"], r["winner"]) for r in rounds],
                         [(1, 300, 380, 3), (2, 400, None, 0)])

    def test_platform(self):
        names = {"完美世界竞技平台 天梯 #1": "完美", "FACEIT.com register to play": "FACEIT",
                 "Valve Counter-Strike 2 us_west Server": "官匹", "MatchZy": ""}
        self.assertEqual({k: replay.platform(k) for k in names}, names)
        self.assertEqual(replay.platform("Counter-Strike 2", ["5E-Player", "5E-Player"]), "5E")
        self.assertEqual(replay.platform("Counter-Strike 2", ["", ""], "g161-20231231135244670959707"), "5E")
        self.assertEqual(replay.platform("Counter-Strike 2", ["", ""], "g2-vs-navi"), "")

    def test_round_end_formats(self):
        nan = float("nan")
        self.assertEqual([replay.code(v, replay.WINNERS) for v in ("CT", "T", "3", 2, 2.0, nan, None, "?")],
                         [3, 2, 3, 2, 2, 0, 0, 0])
        self.assertEqual([replay.code(v, replay.REASONS) for v in ("t_killed", "bomb_exploded", 9, "new", nan)],
                         [8, 1, 9, 0, 0])

    def test_score_follows_team_after_side_swap(self):
        rounds = replay.build_rounds([(100, 0), (300, 1)], [(200, 2, 9), (380, 3, 8)])
        replay.add_scores(rounds, [90, 290], lambda t: [2, 3] if t < 250 else [3, 2])
        self.assertEqual([r["after"] for r in rounds], [[1, 0], [2, 0]])

    def test_effect_with_reused_entity(self):
        starts = [{"entityid": 1, "tick": 10}, {"entityid": 1, "tick": 500}, {"entityid": 2, "tick": 600}]
        ends = [{"entityid": 1, "tick": 100}, {"entityid": 1, "tick": 580}]
        self.assertEqual([e for _, e in replay.pair_effects(starts, ends, 200, [650])], [100, 580, 650])


class FaceitTests(unittest.TestCase):
    ITEM = {"match_id": "1-a", "finished_at": 5, "faceit_url": "https://www.faceit.com/{lang}/cs2/room/1-a",
            "results": {"winner": "faction2"}, "teams": {"faction1": {"players": [{"player_id": "x"}]},
                                                         "faction2": {"players": [{"player_id": "me"}]}}}

    def test_summary(self):
        m = faceit.summarize(self.ITEM, "me", {
            "demo_url": ["u"], "voting": {"map": {"pick": ["de_nuke"]}},
            "detailed_results": [{"factions": {"faction1": {"score": 9}, "faction2": {"score": 13}}}]})
        self.assertEqual((m["won"], m["score"], m["map"], m["hasDemo"]), (True, [13, 9], "de_nuke", True))
        self.assertEqual(m["url"], "https://www.faceit.com/en/cs2/room/1-a")

    def test_missing_details(self):
        m = faceit.summarize(self.ITEM, "me", None)
        self.assertEqual((m["score"], m["map"], m["hasDemo"]), (None, "", None))


class VideoTests(unittest.TestCase):
    def test_save(self):
        with tempfile.TemporaryDirectory() as temp:
            service = app.Service(Path(temp), Path(temp))
            service.videos = Path(temp, "videos")
            for expected in ("a_b.mp4", "a_b (2).mp4"):
                self.assertEqual(service.save_video("a/b", io.BytesIO(b"12345"), 5)["name"], expected)
            with self.assertRaises(app.UserError):
                service.save_video("..", io.BytesIO(b"12"), 5)          # 没传完
            self.assertEqual(sorted(p.name for p in service.videos.iterdir()), ["a_b (2).mp4", "a_b.mp4"])
            with self.assertRaises(app.UserError):
                service.reveal({"name": "../../x.mp4"})


class ExportedVideoTests(unittest.TestCase):
    def test_byte_range(self):
        cases = {None: None, "bytes=0-": (0, 99), "bytes=10-19": (10, 19), "bytes=90-500": (90, 99), "bytes=-5": (95, 99),
                 "bytes=-": None, "items=1-2": None, "bytes=0-1,5-6": None}
        for header, expected in cases.items():
            self.assertEqual(videos.byte_range(header, 100), expected, header)
        for header in ("bytes=100-", "bytes=9-3"):
            with self.subTest(header), self.assertRaises(ValueError):
                videos.byte_range(header, 100)

    def test_list_and_serve(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            service = app.Service(root, root)
            service.videos = root / "videos"
            self.assertEqual(service.state({})["videos"], [])
            service.videos.mkdir()
            head = b"\0\0\0\x6cmvhd" + bytes(12) + (600).to_bytes(4, "big") + (7500).to_bytes(4, "big")
            (service.videos / "三杀 · 1.mp4").write_bytes(head + bytes(5000))
            (service.videos / "x.part.mp4").write_bytes(b"x")
            (root / "secret.mp4").write_bytes(b"x")
            [video] = service.state({})["videos"]
            self.assertEqual((video["name"], video["seconds"]), ("三杀 · 1.mp4", 12.5))
            for name in ("../secret.mp4", str(root / "secret.mp4"), "missing.mp4", "", None):
                with self.subTest(name), self.assertRaises(app.UserError):
                    service.watch_video({"name": name})
            server, url = app.make_server(service)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            address = url + "api/video?name=" + urllib.parse.quote(video["name"])
            with urllib.request.urlopen(address) as r:
                self.assertEqual((r.status, r.read()), (200, head + bytes(5000)))
            with urllib.request.urlopen(urllib.request.Request(address, headers={"Range": "bytes=4-7"})) as r:
                self.assertEqual((r.status, r.read(), r.headers["Content-Range"]),
                                 (206, b"mvhd", f"bytes 4-7/{len(head) + 5000}"))
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(urllib.request.Request(address, headers={"Range": "bytes=999999-"}))
            self.assertEqual(caught.exception.code, 416)
            caught.exception.close()


class AccountTests(unittest.TestCase):
    def test_last_login(self):
        one, two = "7" * 17, "8" * 17
        self.assertEqual(core.last_login(f'"{one}" {{ "PersonaName" "a" }}'), one)
        self.assertEqual(core.last_login(f'"{one}" {{ "Timestamp" "9" }} "{two}" {{ "Timestamp" "5" }}'), one)
        self.assertEqual(core.last_login(f'"{one}" {{ "Timestamp" "9" }} "{two}" {{ "MostRecent" "1" }}'), two)
        self.assertEqual(core.last_login(""), "")


class RecorderTests(unittest.TestCase):
    def test_timeline(self):
        begin, actions, start, end = recorder.timeline({"from": 640, "to": 1280, "slow": None})
        self.assertEqual((begin, actions, start, end), (576, [], 1.0, 11.0))
        _, actions, start, end = recorder.timeline({"from": 640, "to": 1280, "slow": 974})
        self.assertAlmostEqual(actions[0][0], 6.0)
        self.assertAlmostEqual(actions[1][0] - actions[0][0], 36 / 64 / .4)
        self.assertAlmostEqual(end - start, 10 + 36 / 64 * 1.5)

    def test_name_cannot_inject_commands(self):
        self.assertEqual(recorder.safe_name("a; b 中文"), "a; b 中文")
        for bad in ('x" ; quit', "a\nquit", ""):
            with self.assertRaises(recorder.RecordError):
                recorder.safe_name(bad)

    def test_wav_fills_silence_and_aligns(self):
        with tempfile.TemporaryDirectory() as temp:
            one = b"\x01\x00" * 100
            recorder.write_wav(Path(temp, "a.wav"), [(9.95, one), (10.5, one), (10.61, one)], 10, 11, 1, 1000)
            with wave.open(str(Path(temp, "a.wav"))) as f:
                data = f.readframes(2000)
            loud = [i for i in range(1000) if data[i * 2]]
            self.assertEqual((len(data), loud), (2000, [*range(0, 50), *range(500, 700)]))


class FiveETests(unittest.TestCase):
    def test_choose_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root, chosen = Path(temp), Path(temp, "5E 下载")
            chosen.mkdir()
            service = app.Service(root, root)
            with mock.patch.object(core, "pick_folder", return_value=None):
                self.assertEqual(service.choose_fivee({}), {"folder": ""})
            self.assertEqual((service.watcher.folders, service.config), ([root], {}))
            with mock.patch.object(core, "pick_folder", return_value=chosen):
                service.choose_fivee({})
            self.assertEqual(service.watcher.folders, [root, chosen])
            self.assertEqual(app.Service(root, root).watcher.folders, [root, chosen])      # 重启后还在
            service.settings({"nickname": "x"})
            self.assertEqual(service.state({})["fivee"], str(chosen))
            with mock.patch.object(core, "pick_folder", return_value=root):               # 就是下载目录，不重复扫
                service.choose_fivee({})
            self.assertEqual(service.watcher.folders, [root])


class ServerTests(unittest.TestCase):
    def test_rejects_other_hosts_and_paths(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        service = app.Service(root, root)
        server, url = app.make_server(service)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def status(target, data=None, **headers):
            try:
                return urllib.request.urlopen(urllib.request.Request(target, data, headers)).status
            except urllib.error.HTTPError as e:
                with e:
                    return e.code
        self.assertEqual(status(url + "api/state"), 200)
        self.assertEqual(status(url + "api/state", Host="evil.example"), 404)
        self.assertEqual(status(url.rsplit("/", 2)[0] + "/api/state"), 404)
        self.assertEqual(status(url + "api/delete", b'{"demo":"../x"}'), 400)
        self.assertEqual(status(url + "api/open", b'{"url":"https://evil.example"}'), 400)


if __name__ == "__main__":
    unittest.main()
