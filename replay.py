"""把 demo 转成播放器用的数据：一个 JSON（事件）和一个二进制文件（逐帧状态）。

二进制布局，全部是小端 int16：
  高频 [帧][玩家][x, y, z, 朝向×10, 血量, 护甲, 标志, 武器序号, 俯仰×10, 下蹲×100, 弹匣]，每 STEP tick 一帧
  低频 [秒][玩家][金钱, 击杀, 死亡, 助攻, 伤害, 装备价值, 物品序号]，每 SLOW tick 一帧
标志：低 2 位是阵营（2=T，3=CT），4=存活，8=头盔，16=拆弹器，32=开镜
"""
import bisect
import json
import re
import subprocess
import sys
from pathlib import Path

VERSION = 3            # 数据格式变化时加一，旧缓存自动失效
TICKRATE = 64
STEP, SLOW = 2, 64
MAX_TICK = TICKRATE * 60 * 180
FAST_PROPS = ["X", "Y", "Z", "yaw", "health", "armor_value", "team_num", "is_alive",
              "has_helmet", "has_defuser", "is_scoped", "active_weapon_name",
              "pitch", "duck_amount", "active_weapon_ammo"]
SLOW_PROPS = ["balance", "kills_total", "deaths_total", "assists_total", "damage_total",
              "current_equip_value", "inventory", "team_num", "team_clan_name"]
GRENADES = {"CSmokeGrenadeProjectile": "smoke", "CFlashbangProjectile": "flash",
            "CHEGrenadeProjectile": "he", "CMolotovProjectile": "fire", "CDecoyProjectile": "decoy"}
EVENTS = ["player_death", "round_start", "round_freeze_end", "round_end", "weapon_fire", "player_blind",
          "smokegrenade_detonate", "smokegrenade_expired", "inferno_startburn", "inferno_expire",
          "hegrenade_detonate", "flashbang_detonate", "bomb_planted", "bomb_defused",
          "bomb_exploded", "bomb_dropped", "bomb_pickup", "bomb_begindefuse"]

# 新版 demo 用文字，旧版用数字；统一成数字。不认识的一律当 0。
WINNERS = {"T": 2, "CT": 3, "2": 2, "3": 3}
REASONS = {"bomb_exploded": 1, "bomb_defused": 7, "t_killed": 8, "ct_killed": 9,
           "time_ran_out": 12, "target_saved": 12}


def code(value, table):
    if isinstance(value, str):
        return table.get(value, int(value) if value.isdigit() else 0)
    try:
        return int(value)
    except (TypeError, ValueError):      # 空值
        return 0


def platform(server, clans=(), name=""):
    """从服务器名认出比赛平台，认不出就留空。5E 的服务器名没有特征，看队名和文件名（g161-2023…）。"""
    if "5E-Player" in clans or re.match(r"g\d+-\d{17}", name):
        return "5E"
    names = {"完美世界": "完美", "faceit": "FACEIT", "valve": "官匹"}
    return next((label for word, label in names.items() if word in server.lower()), "")


def build_rounds(freeze_ends, round_ends):
    """freeze_ends: [(tick, 已打回合数)]，round_ends: [(tick, 胜方, 原因)]。"""
    rounds = []
    for tick, played in sorted(freeze_ends):
        # 刀局或重开后回合数会归零，后面的正式回合覆盖前面的。
        while rounds and rounds[-1]["n"] >= played + 1:
            rounds.pop()
        rounds.append({"n": played + 1, "live": tick, "end": None, "winner": 0, "reason": 0})
    starts = [r["live"] for r in rounds]
    for tick, winner, reason in sorted(round_ends):
        i = bisect.bisect_right(starts, tick) - 1
        if i >= 0 and rounds[i]["end"] is None:
            rounds[i].update(end=tick, winner=winner, reason=reason)
    return rounds


def pair_effects(starts, ends, default, resets):
    """给烟雾、火焰的开始事件配上结束时间。实体编号会复用，所以取之后最近的一个。"""
    by_entity = {}
    for e in ends:
        by_entity.setdefault(e["entityid"], []).append(e["tick"])
    result = []
    for s in starts:
        end = min((t for t in by_entity.get(s["entityid"], []) if t >= s["tick"]), default=s["tick"] + default)
        end = min(end, s["tick"] + default * 2)
        i = bisect.bisect_right(resets, s["tick"])
        if i < len(resets):
            end = min(end, resets[i])
        result.append((s, end))
    return result


def build(path):
    import numpy as np
    import pandas as pd
    from demoparser2 import DemoParser

    parser = DemoParser(str(path))
    header = parser.parse_header()

    # ---- 逐帧状态 ----
    fast = parser.parse_ticks(FAST_PROPS, ticks=list(range(0, MAX_TICK, STEP)))
    fast["steamid"] = fast["steamid"].astype("uint64")
    playing = fast[fast["team_num"].isin([2, 3])]
    ids = [int(i) for i in playing["steamid"].unique()]
    slot = {steamid: i for i, steamid in enumerate(ids)}
    names = playing.drop_duplicates("steamid", keep="last").set_index("steamid")["name"].to_dict()
    count = int(fast["tick"].max()) // STEP + 1 if len(fast) else 0
    if not ids or not count:
        raise ValueError("demo 里没有玩家数据")

    def number(df, column, scale=1):
        values = pd.to_numeric(df[column], errors="coerce").fillna(0).to_numpy(float) * scale
        return np.clip(np.round(values), -32768, 32767).astype("<i2")

    def flag(df, column):
        return (df[column] == True).to_numpy(int)  # noqa: E712  列里可能有 NaN

    weapon_ids, weapons = pd.factorize(playing["active_weapon_name"].fillna("").astype(str))
    flags = (number(playing, "team_num") + 4 * flag(playing, "is_alive") + 8 * flag(playing, "has_helmet")
             + 16 * flag(playing, "has_defuser") + 32 * flag(playing, "is_scoped"))
    frames = np.zeros((count, len(ids), 11), "<i2")
    frames[playing["tick"].to_numpy() // STEP, playing["steamid"].map(slot).to_numpy()] = np.column_stack([
        number(playing, "X"), number(playing, "Y"), number(playing, "Z"), number(playing, "yaw", 10),
        number(playing, "health"), number(playing, "armor_value"), flags, weapon_ids,
        number(playing, "pitch", 10), number(playing, "duck_amount", 100),
        number(playing.fillna({"active_weapon_ammo": -1}), "active_weapon_ammo")]).astype("<i2")

    slow = parser.parse_ticks(SLOW_PROPS, ticks=list(range(0, count * STEP, SLOW)))
    slow["steamid"] = slow["steamid"].astype("uint64")
    slow = slow[slow["steamid"].isin(ids)]
    inventories, inventory_ids = {}, []
    for items in slow["inventory"]:
        key = tuple(items) if isinstance(items, (list, tuple, np.ndarray)) else ()
        inventory_ids.append(inventories.setdefault(key, len(inventories)))
    status = np.zeros(((count * STEP - 1) // SLOW + 1, len(ids), 7), "<i2")
    status[slow["tick"].to_numpy() // SLOW, slow["steamid"].map(slot).to_numpy()] = np.column_stack(
        [number(slow, c) for c in SLOW_PROPS[:6]] + [np.array(inventory_ids)]).astype("<i2")

    # ---- 事件 ----
    parsed = dict(parser.parse_events(EVENTS, other=["total_rounds_played", "is_warmup_period"]))

    def rows(name):
        df = parsed.get(name)
        if df is None or not len(df):
            return []
        return df[df["is_warmup_period"] != True].sort_values("tick").to_dict("records")  # noqa: E712

    def who(value):
        try:
            return slot.get(int(value), -1)
        except (TypeError, ValueError):
            return -1

    def place(e):
        return [round(float(e[a])) for a in "xyz"]

    rounds = build_rounds(
        [(int(r["tick"]), int(r["total_rounds_played"])) for r in rows("round_freeze_end")],
        [(int(r["tick"]), code(r["winner"], WINNERS), code(r["reason"], REASONS))
         for r in rows("round_end")])
    resets = [int(r["tick"]) for r in rows("round_start")]
    add_scores(rounds, resets, lambda tick: frames[min(tick // STEP, count - 1), :, 6] & 3)

    clans = [{}, {}]
    if rounds and "team_clan_name" in slow:
        first = slow[slow["tick"] >= rounds[0]["live"]]
        for index, side in enumerate((2, 3)):
            found = first[first["team_num"] == side]["team_clan_name"].dropna()
            clans[index] = str(found.iloc[0]) if len(found) else ""

    smokes = pair_effects(rows("smokegrenade_detonate"), rows("smokegrenade_expired"), 22 * TICKRATE, resets)
    fires = pair_effects(rows("inferno_startburn"), rows("inferno_expire"), 7 * TICKRATE, resets)
    bombs = [(int(e["tick"]), kind, who(e["user_steamid"])) for name, kind in (
        ("bomb_planted", "plant"), ("bomb_defused", "defuse"), ("bomb_exploded", "explode"),
        ("bomb_dropped", "drop"), ("bomb_pickup", "pickup"), ("bomb_begindefuse", "defusing"),
    ) for e in rows(name)]
    not_guns = ("knife", "bayonet", "grenade", "flashbang", "molotov", "decoy", "c4", "taser")
    meta = {
        "map": header.get("map_name", ""), "source": platform(header.get("server_name", ""), clans, Path(path).stem), "step": STEP, "slow": SLOW, "tickrate": TICKRATE,
        "frames": count, "seconds": len(status),
        "players": [{"id": str(i), "name": str(names[i])} for i in ids],
        "weapons": [str(w) for w in weapons], "inventories": [list(k) for k in inventories],
        "teams": [c or "" for c in clans] if clans[0] != clans[1] else ["", ""], "rounds": rounds,
        "kills": [{
            "t": int(k["tick"]), "a": who(k["attacker_steamid"]), "v": who(k["user_steamid"]),
            "s": who(k["assister_steamid"]), "w": str(k["weapon"]), "hs": bool(k["headshot"]),
            "wall": code(k["penetrated"], {}) > 0, "smoke": bool(k["thrusmoke"]),
            "blind": bool(k["attackerblind"]), "noscope": bool(k["noscope"]),
        } for k in rows("player_death")],
        "shots": [[int(s["tick"]), who(s["user_steamid"])] for s in rows("weapon_fire")
                  if not any(n in str(s["weapon"]) for n in not_guns)],
        "blinds": [[int(b["tick"]), who(b["user_steamid"]), round(float(b["blind_duration"]), 2)]
                   for b in rows("player_blind")],
        "effects": sorted(
            [["smoke", int(s["tick"]), int(e), *place(s)] for s, e in smokes]
            + [["fire", int(s["tick"]), int(e), *place(s)] for s, e in fires]
            + [["he", int(e["tick"]), int(e["tick"]) + 32, *place(e)] for e in rows("hegrenade_detonate")]
            + [["flash", int(e["tick"]), int(e["tick"]) + 24, *place(e)] for e in rows("flashbang_detonate")],
            key=lambda e: e[1]),
        "bomb": sorted(bombs), "grenades": grenade_paths(parser.parse_grenades(), who),
    }
    return meta, frames.tobytes() + status.tobytes()


def add_scores(rounds, resets, sides_at):
    """补上每回合的开始时间和赛后比分。队伍 0 是第一回合的 T 方，换边后仍是同一队。"""
    team = None
    score = [0, 0]
    for r in rounds:
        i = bisect.bisect_right(resets, r["live"]) - 1
        r["start"] = resets[i] if i >= 0 else r["live"]
        sides = [int(s) for s in sides_at(r["live"])]
        if team is None:
            team = [i for i, s in enumerate(sides) if s == 2]
        on_t = sum(sides[i] == 2 for i in team)
        on_ct = sum(sides[i] == 3 for i in team)
        r["side0"] = 2 if on_t >= on_ct else 3
        r["before"] = list(score)
        if r["winner"] in (2, 3):
            score[0 if r["winner"] == r["side0"] else 1] += 1
        r["after"] = list(score)


def grenade_paths(df, who):
    import numpy as np
    df = df[df["grenade_type"].isin(list(GRENADES))].dropna(subset=["x", "y", "z"])
    result = []
    for (_, kind), group in df.sort_values("tick").groupby(["grenade_entity_id", "grenade_type"]):
        ticks = group["tick"].to_numpy()
        points = group[["x", "y", "z"]].to_numpy(float)
        cuts = np.flatnonzero(np.diff(ticks) > TICKRATE // 2) + 1   # 编号复用时是另一颗
        for t, p, thrower in zip(np.split(ticks, cuts), np.split(points, cuts),
                                 np.split(group["steamid"].to_numpy(), cuts)):
            moving = np.flatnonzero(np.abs(np.diff(p, axis=0)).sum(axis=1) > 0.5)
            if not len(moving):
                continue
            last = moving[-1] + 2                                   # 去掉落地后静止的部分
            keep = sorted({*range(0, last, STEP), last - 1})
            result.append({"k": GRENADES[kind], "p": who(thrower[0]), "t": [int(x) for x in t[keep]],
                           "xyz": [int(v) for v in np.round(p[keep]).ravel()]})
    return sorted(result, key=lambda g: g["t"][0])


def cached(path, cache):
    """返回 (JSON 路径, 二进制路径)。解析放在子进程，坏文件不会拖垮主程序。"""
    info = path.stat()
    base = cache / f"{path.stem}.{info.st_size}_{info.st_mtime_ns}.v{VERSION}"
    meta, data = Path(f"{base}.json"), Path(f"{base}.bin")
    if not (meta.exists() and data.exists()):
        cache.mkdir(parents=True, exist_ok=True)
        forget(path.stem, cache)      # 清掉旧版本的缓存
        run = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(path), str(meta), str(data)],
                             capture_output=True, timeout=300, creationflags=subprocess.CREATE_NO_WINDOW)
        if run.returncode or not meta.exists():
            detail = run.stderr.decode("utf-8", "replace").strip().splitlines()
            raise ValueError(f"解析失败：{detail[-1] if detail else '未知错误'}")
    return meta, data


def forget(stem, cache):
    for file in cache.glob("*"):
        if file.name.split(".")[0] == stem:
            file.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8")
    result, binary = build(sys.argv[1])
    for target, content in ((sys.argv[3], binary),
                            (sys.argv[2], json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode())):
        temp = Path(target + ".tmp")
        temp.write_bytes(content)
        temp.replace(target)
