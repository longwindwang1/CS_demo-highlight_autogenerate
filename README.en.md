# Demo Watch

[简体中文](README.md) | **English**

A CS2 demo player and highlight clipper for Windows. Downloaded demos are imported automatically and open in seconds, **without launching CS2**. It also finds your multi-kills, aces, clutches and spray transfers and exports them as video, optionally with **real CS2 footage**.

> The app's interface is currently in Chinese only. This page gives the Chinese button labels where you need them.

![Top-down view with the highlight list](docs/images/highlights.png)

![First-person view](docs/images/first-person.png)

<sub>Screenshots come from a real match. Player names have been replaced.</sub>

## Features

- **Automatic import**: watches your download folders, then unpacks and parses each new demo once it has finished downloading. Supports `.dem`, `.dem.zst`, `.dem.gz` and `.zip`.
- **Fast**: in testing, a 150–290 MB demo took about 4–6 seconds to parse. After that it reopens in under a second.
- **Four views**: top-down radar, first person, third person and free camera.
- **Full match information**: health, armor, weapons, ammo, economy, grenade paths, smoke and fire areas, bomb timer, kill feed and scoreboard.
- **Review tools**: 0.25×–8× speed, frame stepping, jumping by round or kill, skipping downtime, and drawing on the map.
- **Highlight clips**: detected and ranked automatically. Export one or combine several, with optional slow motion on the last kill.
- **Custom compilations**: pick any kills from the match, by any player, and combine them into one video.
- **Watch your exports**: exported videos are listed on the home page and play inside the app with one click.
- **Open in CS2**: one click starts the game and plays the demo there.

## Supported platforms

| Platform | Automatic import | What you do | Tested with |
|---|---|---|---|
| FACEIT | ✅ Browser download folder | Click Watch Demo on the match page | Real demos |
| CS2 matchmaking | ✅ `game\csgo\replays` | Download the match from Watch in CS2 | Real demos |
| Perfect World Arena (完美世界竞技平台) | ✅ `%APPDATA%\Wmpvp\demo` | Click 下载 Demo in the client's match details | Simulated files only, not yet a real demo |
| 5E | ✅ A folder you choose | Click 设置 5E 文件夹 once to choose the folder, then click 下载DEMO on the match scoreboard in 5E | One public demo from 2023, not yet with the 5E client |

The app never signs in to your platform accounts, and it does not download demos from Perfect World or 5E servers for you. Demos expire on every platform, so download the ones you want to keep early.

## Installation

**Requirements**

- Windows 10 or 11 (tested on Windows 11 only)
- [Python 3.11 or newer](https://www.python.org/downloads/windows/), installed with **Add python.exe to PATH** checked
- Microsoft Edge (included with Windows)
- Optional: Steam and CS2. Demos play without them, but you won't get radar images, 3D views or real CS2 footage

**Steps**

```bat
git clone https://github.com/longwindwang1/CS_demo-highlight_autogenerate.git
cd CS_demo-highlight_autogenerate
DemoWatch.bat
```

You can also choose **Code → Download ZIP** on GitHub, extract it and double-click `DemoWatch.bat`. The first launch creates a virtual environment and installs the dependencies, so it needs an internet connection. Closing the window exits the app.

## Usage

### Watching a demo

1. Open the app, then download a demo as described in the table above. The buttons at the top right open FACEIT (打开 FACEIT) and, if its client is installed, Perfect World Arena (打开完美平台).
2. The demo appears under 已下载 (Downloaded). Click it to watch.

**5E needs a one-time setup.** You decide where 5E saves its demos, so click 设置 5E 文件夹 (Set 5E folder) at the top right and choose the folder you use in 5E. Only that folder is watched, not its subfolders. If 5E saves to your system Downloads folder, you can skip this.

The FACEIT match list on the right side of the home page is optional. Create a free server-side API key at [developers.faceit.com](https://developers.faceit.com), then enter it with your nickname under 设置 (Settings) to see your recent matches.

### Keyboard shortcuts

| Key | Action | Key | Action |
|---|---|---|---|
| `Space` | Play / pause | `V` | Switch view |
| `←` `→` | Back / forward 5 seconds | `1`–`9`, `0` | Follow player 1–10 |
| `,` `.` | Previous / next frame | `Esc` | Stop following |
| `Q` `E` | Previous / next round | `H` | Highlight list |
| `Z` `X` | Previous / next kill | `Tab` | Scoreboard |
| `F` | Reset view | `C` | Clear drawings |

- **Top-down** (俯视): scroll to zoom, left-drag to pan, right-drag to draw, click a player to follow.
- **Third person** (第三人称): drag to look around, scroll to change distance.
- **Free camera** (自由视角): move with `W` `A` `S` `D`, hold `Shift` to go faster, drag to look, scroll to change speed.

### Highlights and export

1. Open a demo and press `H`. The app recognizes you by the signed-in Steam account and lists only your highlights. If you weren't in the match, it lists every player's and lets you choose.
2. Click a highlight to preview it, or tick several to play them in a row.
3. Choose the footage type under 导出画面, then click 导出 (Export) or 导出合集 (Export compilation). Videos are saved to `Demo Watch` in your Videos folder.

| | Real CS2 footage (CS2 原版画面) | App rendering (本工具画面) |
|---|---|---|
| How | Starts CS2, plays, records and edits the clips, then closes the game | Rendered directly, no game needed |
| Quality | Your game resolution, 60 fps, with sound | 1920×1080, 60 fps, no sound |
| Measured time | About 95 s for a 33 s video | About 3 s for a 13 s clip |

**While recording real CS2 footage:**

- Close CS2 first if it is already running.
- Don't use the PC, minimize CS2 or play music. All system sound is recorded.
- The app temporarily changes a few CS2 display and sound settings and restores them when it finishes or you cancel. After a power cut or game crash, they may not be restored.

### Picking your own kills

![Picking kills](docs/images/pick-kills.png)

1. Press `H` and switch to 自选击杀 (Pick kills). Kills are listed by round. Only yours are shown at first; use the dropdown to choose another player or 所有玩家 (All players).
2. Click a kill to preview it. Tick the ones you want, or click a round heading to select the whole round. Your selection is kept when you switch players, so one video can include kills by several people.
3. Click 连续播放 (Play all) to check the result, then 导出合集 (Export compilation). Clips play in match order. Kills by the same player in the same round form a group, and slow motion applies to the last kill of each group.

Your selection lasts while the demo is open and is cleared when you return to the home page.

### Watching exported videos

Switch to 导出的视频 (Exported videos) at the top left of the home page and click a video to play it. You can seek, go full screen, and press `Esc` to close it. 打开位置 (Open location) shows the file in File Explorer. Right after an export, you can also click 观看成片 (Watch video) in the highlight panel.

The list shows the MP4 files in `Demo Watch` in your Videos folder. If you delete or rename a file there, the list updates.

### Detection rules

| Tag | Condition |
|---|---|
| 三杀 / 四杀 / ACE (3K / 4K / ace) | 3 / 4 / 5 enemies killed in one round |
| 扫射转移 (spray transfer) | At least 2 kills in one continuous spray (4 or more shots, no more than 20 ticks apart), with another shot fired between the kills |
| 1vX 残局 (clutch) | You are the last one alive against at least 2 enemies and win the round |
| 快速双杀 (quick double) | 2 kills within 4 seconds, tagged only when there is no multi-kill or spray transfer |
| 盲狙, 穿烟, 穿墙, 致盲击杀 (noscope, through smoke, wallbang, while blind) | Taken from the demo's own kill data |

Clips start 3 seconds before a kill and end 1.6 seconds after it. Clips that are close together are merged. The rules live in `findHighlights` in `web/highlights.js`, where you can change them.

## ⚠️ Restart CS2 before playing a match

Both "watch in CS2" (在 CS2 里看) and real CS2 footage start the game with `-insecure`, because the demo does not start playing on its own otherwise. **CS2 started this way cannot join VAC-secured servers.** Close it and launch the game normally before you play.

## Known limitations

- The interface is in Chinese only.
- The 3D views use simplified shapes and colors. They don't include CS2 textures, character models or weapon models.
- Some maps may have no 3D view (`cs_italy`, for example).
- After a major CS2 update, old demos may no longer play in the game. You can still watch them here and export them with the app's own rendering.
- Real CS2 footage keeps a small green TrueView label in the top right corner.
- Recording has only been tested on an NVIDIA GPU. Without an NVIDIA encoder the app falls back to CPU encoding, which is untested.
- Matches with overtime or disconnected players have not been specifically tested.

## FAQ

**My demo finished downloading but doesn't appear.** Check that it is in your default Downloads folder or one of the folders listed above. Unfinished files are imported once they are complete. If the app says a file is incomplete (不完整), download it again.

**I get "Setup failed".** Python is probably missing, or was installed without Add to PATH.

**There is no radar image or 3D view.** These come from your own copy of CS2, so make sure the game is installed through Steam.

**Does deleting a demo remove the original file?** No, only the app's copy. Matchmaking demos share disk space with the original, so the space is freed only when both are deleted.

## Privacy

- Demos are parsed, played and exported on your PC. Nothing is uploaded.
- The app only goes online to list recent matches, after you enter a FACEIT API key, and to install dependencies on first launch.
- The web server listens on `127.0.0.1` only, at a random address that changes on every launch.
- Demos, caches, your nickname and your API key are stored in the `data` folder, which `.gitignore` excludes. The key is stored as plain text, so don't share that folder.

## How it works

```mermaid
flowchart LR
  A[Platform download folders] -->|auto import| B[data/demos]
  B -->|demoparser2| C[Event JSON + per-frame data]
  D[Local CS2 files] -->|radar images, collision geometry| E
  C --> E[Web player<br>Canvas 2D + WebGL2]
  E --> F[Highlight detection]
  F -->|WebCodecs| G[App-rendered MP4]
  F -->|remote-controlled CS2 + ffmpeg| H[Real CS2 footage MP4]
```

| File | Purpose |
|---|---|
| `app.py` | Local server and window |
| `core.py` | Finds Steam and CS2, imports demos, launches the game |
| `replay.py` | Parses demos into player data |
| `recorder.py` | Controls CS2 playback and records it |
| `videos.py` | Exported video list and thumbnails |
| `faceit.py` | Recent FACEIT matches |
| `radar.py` `geometry.py` `vpk.py` `kv3.py` | Read radar images and collision geometry from your copy of CS2 |
| `web/` | Player interface, 3D rendering, highlight detection |
| `tests/` | Unit tests |

To run the tests, start `DemoWatch.bat` once first, then:

```bat
.venv\Scripts\python -m unittest discover -s tests
```

## Credits

- [demoparser2](https://github.com/LaihoE/demoparser) for demo parsing
- [FFmpeg](https://ffmpeg.org) and [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) for recording and editing
- [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) for system audio capture

This project is not affiliated with Valve, FACEIT, Perfect World or 5E. Counter-Strike is a trademark of Valve Corporation. The repository contains no game asset files. Radar images and geometry are read from your own CS2 installation.

## License

Released under the [MIT License](LICENSE).
