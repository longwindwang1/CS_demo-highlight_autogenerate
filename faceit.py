"""FACEIT 公开 Data API：查最近的比赛。需要用户自己的 API key。"""
import json
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

API = "https://open.faceit.com/data/v4"


class FaceitError(Exception):
    """可以直接显示给用户的错误。"""


def get(key, path, **query):
    url = f"{API}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "demo-watch"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        reasons = {401: "API key 无效", 403: "API key 无效或没有权限", 404: "没有找到，请检查昵称大小写",
                   429: "请求太频繁，请稍后再试"}
        raise FaceitError(reasons.get(e.code, f"FACEIT 返回错误 {e.code}")) from None
    except (OSError, ValueError) as e:
        raise FaceitError(f"连接 FACEIT 失败：{e}") from None


def summarize(item, player_id, details):
    """合并比赛记录和详情。details 可能是 None（查询失败）。"""
    details = details or {}
    teams = item.get("teams") or {}
    mine = next((k for k, t in teams.items()
                 if any(p.get("player_id") == player_id for p in t.get("players") or [])), "faction1")
    other = "faction2" if mine == "faction1" else "faction1"
    # 详情里的 detailed_results 是真实回合比分，results 只有胜负局数。
    detailed = (details.get("detailed_results") or [{}])[0].get("factions") or {}
    score = [(detailed.get(f) or {}).get("score") for f in (mine, other)]
    voting = details.get("voting")
    picks = ((voting if isinstance(voting, dict) else {}).get("map") or {}).get("pick") or []
    url = item.get("faceit_url") or details.get("faceit_url") or ""
    return {
        "id": item["match_id"], "url": url.replace("{lang}", "en"), "finished": item.get("finished_at") or 0,
        "map": picks[0] if picks else "", "score": score if None not in score else None,
        "won": (item.get("results") or {}).get("winner") == mine,
        "competition": item.get("competition_name") or "",
        "hasDemo": bool(details["demo_url"]) if "demo_url" in details else None,
    }


def recent_matches(key, nickname, limit=20):
    player = get(key, "/players", nickname=nickname)["player_id"]
    items = get(key, f"/players/{player}/history", game="cs2", limit=limit).get("items") or []

    def details(item):
        try:
            return get(key, f"/matches/{item['match_id']}")
        except FaceitError:
            return None

    with ThreadPoolExecutor(max_workers=5) as pool:
        return [summarize(i, player, d) for i, d in zip(items, pool.map(details, items))]
