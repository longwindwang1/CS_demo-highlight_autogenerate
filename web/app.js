"use strict";
const $ = id => document.getElementById(id);
const COLOR = { 2: "#e0a53c", 3: "#5aa2e6" };
const SIDE = { 2: "t", 3: "ct" };
const F = 11;                         // 每个玩家每帧的字段数
const MAP = 1024, GAP = 24;           // 雷达图边长；上下层并排时的间隔
const UTIL = { "Smoke Grenade": "smoke", "Flashbang": "flash", "High Explosive Grenade": "he",
  "Molotov": "fire", "Incendiary Grenade": "fire", "Decoy Grenade": "decoy" };
const REASON = { 1: "炸弹爆炸", 7: "拆弹成功", 8: "歼灭", 9: "歼灭", 12: "时间耗尽" };

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;   // 名字来自 demo，一律按纯文本处理
  return e;
}
let toastTimer;
function toast(text, ms = 4500) {
  $("toast").textContent = text;
  $("toast").classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("show"), ms);
}
async function api(path, body) {
  const r = await fetch("api/" + path, body && { method: "POST", body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json()).error);
  return r;
}
const json = async (path, body) => (await api(path, body)).json();
const safely = fn => async (...args) => { try { await fn(...args); } catch (e) { toast(e.message); } };
const mapName = m => (m || "").replace(/^(de|cs|ar)_/, "").replace(/^./, c => c.toUpperCase());
const day = seconds => new Date(seconds * 1000).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });

// ---------- 首页 ----------
let myId = "";                        // 当前登录的 Steam 账号
let demos = [], videos = [], homeList = "demos", lastVideos = "", matches = null, waiting = null, waitingNew = null, notice = null, lastList = "";

async function poll() {
  try {
    const s = await json("state");
    demos = s.demos;
    $("cs2").hidden = !s.cs2;
    myId = s.me;
    $("openPwa").hidden = !s.pwa;
    $("folder").textContent = `自动导入：${s.folder}${s.pwa ? "、完美平台" : ""}${s.cs2 ? "、CS2 官匹" : ""}${s.fivee ? "、5E" : ""}`;
    $("pickFivee").textContent = s.fivee ? "5E 文件夹" : "设置 5E 文件夹";
    $("pickFivee").title = s.fivee ? `正在监视 ${s.fivee}，点击更换` : "选择 5E 保存 demo 的文件夹，之后自动导入";
    if (notice === null) {
      $("nickname").value = s.nickname;
      if (s.hasKey && s.nickname) loadMatches(); else $("settings").hidden = false;
    } else if (s.notice !== notice) toast(s.status);
    notice = s.notice;
    const key = JSON.stringify(demos);
    if (key !== lastList) { lastList = key; drawDemos(); drawMatches(); }
    videos = s.videos;
    const videoKey = JSON.stringify(videos);
    if (videoKey !== lastVideos) { lastVideos = videoKey; drawVideos(); }
    const arrived = waiting && findDemo(waiting);
    if (arrived && !arrived.pending) { waiting = null; if (!V) openDemo(arrived.id); }
    const fresh = waitingNew && demos.find(d => !waitingNew.has(d.id) && !d.pending && !d.error && d.source !== "官匹");
    if (fresh) { waitingNew = null; if (!V) openDemo(fresh.id); }
  } catch { /* 程序正在退出 */ }
  setTimeout(poll, 1500);
}
const findDemo = matchId => demos.find(d => d.id.startsWith(matchId));

function clickable(node, fn) {
  node.tabIndex = 0;
  node.setAttribute("role", "button");
  node.onclick = fn;
  node.onkeydown = e => { if (e.key === "Enter" && e.target === node) fn(); };
}
function drawDemos() {
  const box = $("demos");
  box.replaceChildren();
  if (!demos.length) box.append(el("p", "empty", "还没有 demo。在 FACEIT 比赛页点 Watch Demo，或在完美平台的比赛详情里点“下载 Demo”，或在 CS2 的“观看”里下载官匹；5E 先点右上角“设置 5E 文件夹”。下载完成后会自动出现在这里。"));
  for (const d of demos) {
    const row = el("div", "row");
    row.append(el("b", "", d.pending ? "解析中…" : d.error ? "无法解析" : mapName(d.map)),
      el("span", "", d.score ? d.score.join(" : ") : ""),
      el("small", "", `${d.source ? d.source + " · " : ""}${day(d.time)} · ${Math.round(d.size / 1e6)} MB · ${d.id}`));
    if (d.error) row.title = d.error;
    const del = el("button", "", "删除");
    del.onclick = safely(async e => {
      e.stopPropagation();
      if (!confirm(`删除 ${d.id}？\n下载到的原文件会保留。`)) return;
      await json("delete", { demo: d.id });
      demos = demos.filter(x => x !== d);
      drawDemos();
    });
    row.append(del);
    clickable(row, () => openDemo(d.id));
    box.append(row);
  }
}
const minutes = s => `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;
function drawVideos() {
  for (const b of $("homeTabs").children) {
    b.classList.toggle("on", b.dataset.list === homeList);
    $(b.dataset.list).hidden = b.dataset.list !== homeList;
  }
  $("homeTabs").lastElementChild.textContent = `导出的视频${videos.length ? ` ${videos.length}` : ""}`;
  const box = $("videos");
  box.replaceChildren(...videos.map(v => {
    const row = el("div", "row video"), image = el("img"), text = el("div"), folder = el("button", "", "打开位置");
    image.loading = "lazy";
    image.alt = "";
    image.src = `api/thumbnail?name=${encodeURIComponent(v.name)}&t=${v.time}`;
    text.append(el("b", "", v.name.replace(/\.mp4$/, "")),
      el("small", "", `${v.seconds ? minutes(v.seconds) + " · " : ""}${day(v.time)} · ${Math.max(1, Math.round(v.size / 1e6))} MB`));
    folder.onclick = safely(async e => { e.stopPropagation(); await json("reveal", { name: v.name }); });
    row.append(image, text, folder);
    clickable(row, () => watchVideo(v.name));
    return row;
  }));
  if (!videos.length) box.append(el("p", "empty", "还没有导出过视频。打开一场 demo，按 H 选好高光或击杀，再点“导出”。"));
}
for (const b of $("homeTabs").children) b.onclick = () => { b.blur(); homeList = b.dataset.list; drawVideos(); };

// ---------- 看导出的视频 ----------
function watchVideo(name) {
  if (V) setPlaying(false);
  $("watchName").textContent = name.replace(/\.mp4$/, "");
  $("watchFolder").onclick = safely(() => json("reveal", { name }));
  $("watch").hidden = false;
  const player = $("player");
  player.src = `api/video?name=${encodeURIComponent(name)}`;
  player.focus();
  player.play().catch(() => {});
}
function closeVideo() {
  if (document.fullscreenElement) document.exitFullscreen();
  $("watch").hidden = true;
  $("player").removeAttribute("src");
  $("player").load();                 // 断开连接，否则文件会一直被占用
}
$("player").onerror = () => { if (!$("watch").hidden) { closeVideo(); toast("这个视频放不了，可能已经被移走或删除。"); } };
$("watchClose").onclick = closeVideo;
addEventListener("keydown", e => { if (e.key === "Escape" && !$("watch").hidden) closeVideo(); });

function drawMatches() {
  const box = $("matches");
  box.replaceChildren();
  if (!matches) return;
  if (!matches.length) box.append(el("p", "empty", "没有找到 CS2 比赛。"));
  for (const m of matches) {
    const local = findDemo(m.id), old = Date.now() / 1000 - m.finished > 30 * 86400;
    const row = el("div", "row");
    row.append(el("b", "", mapName(m.map) || "CS2"),
      el("span", m.won ? "win" : "loss", m.score ? m.score.join(" : ") : m.won ? "胜" : "负"),
      el("small", "", `${day(m.finished)} · ${m.competition}`),
      el("span", "", local ? "▶ 观看" : m.hasDemo === false ? "无 demo" : old ? "可能已过期" : "获取 demo"));
    clickable(row, safely(async () => {
      if (local) return openDemo(local.id);
      await json("open", { url: m.url });
      waiting = m.id;
      toast("比赛页已打开，点一下 Watch Demo。下载完会自动开始播放。", 9000);
    }));
    box.append(row);
  }
}
async function loadMatches() {
  $("matches").replaceChildren(el("p", "empty", "正在读取比赛…"));
  try { matches = await json("matches"); drawMatches(); }
  catch (e) { matches = null; $("matches").replaceChildren(el("p", "empty", e.message)); }
}
$("reload").onclick = loadMatches;
$("setup").onclick = () => { $("settings").hidden = !$("settings").hidden; };
$("pickFivee").onclick = safely(async e => {
  e.currentTarget.blur();
  const { folder } = await json("fivee", {});
  if (folder) toast(`已设置。以后 5E 的 demo 下载到 ${folder} 就会自动导入，里面已有的也会导入。`, 10000);
});
$("openPwa").onclick = safely(async () => {
  await json("pwa", {});
  waitingNew = new Set(demos.map(d => d.id));
  toast("正在打开完美平台。进入 数据 → 比赛记录，点开一场，再点右下角“下载 Demo”。下载完会自动开始播放。", 12000);
});
$("openFaceit").onclick = safely(() => json("open", {}));
$("settings").onsubmit = safely(async e => {
  e.preventDefault();
  await json("settings", { nickname: $("nickname").value, key: $("key").value });
  $("key").value = "";
  $("settings").hidden = true;
  loadMatches();
});

// ---------- 播放器 ----------
let V = null;                         // 当前打开的回放
const canvas = $("map"), ctx = canvas.getContext("2d");
const line = $("timeline"), lctx = line.getContext("2d");

const openDemo = safely(async id => {
  $("loading").textContent = "正在加载…";
  $("loading").hidden = false;
  try {
    const [meta, buffer] = await Promise.all([json(`meta?demo=${id}`), api(`frames?demo=${id}`).then(r => r.arrayBuffer())]);
    const N = meta.players.length, fastLen = meta.frames * N * F;
    const v = { id, ...meta, N, fast: new Int16Array(buffer, 0, fastLen), stat: new Int16Array(buffer, fastLen * 2),
      tick: 0, end: meta.frames * meta.step - 1, speed: 1, playing: true, follow: -1, cam: null, strokes: [], images: [], cards: [], mode: "top", order: [] };
    if (!v.rounds.length) v.rounds = [{ n: 1, start: 0, live: 0, end: null, winner: 0, side0: 2, before: [0, 0], after: [0, 0] }];
    if (v.radar) {
      const load = async name => createImageBitmap(await (await api(`radar?map=${name}`)).blob());
      v.images = await Promise.all([load(v.map), ...(v.radar.lowerBelow !== null ? [load(v.map + "_lower")] : [])]);
    } else v.radar = fallbackRadar(v);
    v.tick = v.rounds[0].live;
    V = v;
  } finally { $("loading").hidden = true; }
  $("library").hidden = true;
  $("viewer").hidden = false;
  buildRounds();
  setSpeed(1);
  hud();                              // 先算出玩家顺序
  Highlights.open();
  await setMode("top");
});
function closeDemo() {
  Highlights.stop();
  V = null;
  $("viewer").hidden = true;
  $("library").hidden = false;
}
// 没有雷达图的地图：按玩家活动范围定比例，画在空白底上。
function fallbackRadar(v) {
  let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
  for (let i = 0; i < v.fast.length; i += F * 7) {
    if (!(v.fast[i + 6] & 4)) continue;
    x0 = Math.min(x0, v.fast[i]); x1 = Math.max(x1, v.fast[i]);
    y0 = Math.min(y0, v.fast[i + 1]); y1 = Math.max(y1, v.fast[i + 1]);
  }
  if (x0 > x1) return { x: 0, y: 0, scale: 5, lowerBelow: null, sites: {} };
  const scale = Math.max(x1 - x0, y1 - y0) / (MAP * .9);
  return { x: (x0 + x1) / 2 - MAP * scale / 2, y: (y0 + y1) / 2 + MAP * scale / 2, scale, lowerBelow: null, sites: {} };
}

// ---- 数据读取 ----
function player(p, tick = V.tick) {
  const f = Math.min(V.frames - 1, Math.max(0, Math.floor(tick / V.step))), a = V.fast, i = (f * V.N + p) * F;
  let x = a[i], y = a[i + 1], z = a[i + 2], yaw = a[i + 3] / 10, pitch = a[i + 8] / 10, duck = a[i + 9] / 100;
  const j = i + V.N * F;
  if (j < a.length) {
    const k = Math.min(1, tick / V.step - f), dx = a[j] - x, dy = a[j + 1] - y;
    if (dx * dx + dy * dy < 150 * 150) { x += dx * k; y += dy * k; z += (a[j + 2] - z) * k; }   // 传送时不插值
    yaw += ((a[j + 3] / 10 - yaw + 540) % 360 - 180) * k;
    pitch += (a[j + 8] / 10 - pitch) * k;
    duck += (a[j + 9] / 100 - duck) * k;
  }
  const flags = a[i + 6];
  return { p, x, y, z, yaw, pitch, duck, ammo: a[i + 10], hp: a[i + 4], armor: a[i + 5], side: flags & 3, alive: !!(flags & 4),
    helmet: !!(flags & 8), kit: !!(flags & 16), scoped: !!(flags & 32), weapon: V.weapons[a[i + 7]] || "" };
}
function stats(p) {
  const s = Math.min(V.seconds - 1, Math.floor(V.tick / V.slow)), i = (s * V.N + p) * 7, a = V.stat;
  return { money: a[i], k: a[i + 1], d: a[i + 2], a: a[i + 3], dmg: a[i + 4], equip: a[i + 5], items: V.inventories[a[i + 6]] || [] };
}
function roundIndex(tick = V.tick) {
  let i = 0;
  while (i + 1 < V.rounds.length && V.rounds[i + 1].start <= tick) i++;
  return i;
}
function blindLeft(p) {
  let left = 0;
  for (let i = after(V.blinds, V.tick - 6 * V.tickrate, b => b[0]); i < V.blinds.length && V.blinds[i][0] <= V.tick; i++) {
    const [t, who, d] = V.blinds[i];
    if (who === p) left = Math.max(left, d - (V.tick - t) / V.tickrate);
  }
  return left;
}
// 第一个 key(item) > tick 的位置
function after(list, tick, key) {
  let lo = 0, hi = list.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (key(list[mid]) <= tick) lo = mid + 1; else hi = mid; }
  return lo;
}
function toMap(x, y, z) {
  const r = V.radar, lower = r.lowerBelow !== null && z < r.lowerBelow;
  return [(x - r.x) / r.scale + (lower ? MAP + GAP : 0), (r.y - y) / r.scale];
}
function bombState(round) {
  let state = null;
  for (let i = after(V.bomb, round.start - 1, b => b[0]); i < V.bomb.length && V.bomb[i][0] <= V.tick; i++) {
    const [tick, kind, p] = V.bomb[i];
    if (kind === "defusing") { if (state) state.defusing = { tick, p }; }
    else if (kind === "defuse" || kind === "explode") state = { ...state, kind, tick };
    else state = { kind, tick, p, at: p >= 0 ? player(p, tick) : null };
  }
  return state;
}
function siteOf(at) {
  const [x, y] = toMap(at.x, at.y, at.z).map(v => (v % (MAP + GAP)) / MAP);
  let best = "", distance = 1e9;
  for (const [name, [sx, sy]] of Object.entries(V.radar.sites)) {
    const d = (sx - x) ** 2 + (sy - y) ** 2;
    if (d < distance) { distance = d; best = name; }
  }
  return best;
}

// ---- 画面 ----
function resize() {
  for (const c of [canvas, line, View3D.canvas, View3D.over]) {
    c.width = Math.round(c.clientWidth * devicePixelRatio);
    c.height = Math.round(c.clientHeight * devicePixelRatio);
  }
}
function fitCamera() {
  const w = MAP * (V.radar.lowerBelow !== null ? 2 : 1) + (V.radar.lowerBelow !== null ? GAP : 0);
  V.cam = { x: w / 2, y: MAP / 2, zoom: Math.min(canvas.clientWidth / w, canvas.clientHeight / MAP) };
}
function fit() {
  if (V.mode !== "top") return setMode("top");
  fitCamera();
  setFollow(-1);
}
function draw() {
  if (V.mode !== "top") View3D.render();
  const { cam } = V, tick = V.tick, round = V.rounds[roundIndex()], dpr = V.export || devicePixelRatio;
  const people = V.players.map((_, p) => player(p));
  const top = V.mode === "top", focus = top ? V.follow : V.mode === "free" ? -1 : View3D.watched().p;
  if (focus >= 0) {
    const f = people[focus];
    if (f.alive) [cam.x, cam.y] = toMap(f.x, f.y, f.z);
  }
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.setTransform(cam.zoom * dpr, 0, 0, cam.zoom * dpr, canvas.width / 2 - cam.x * cam.zoom * dpr, canvas.height / 2 - cam.y * cam.zoom * dpr);
  V.images.forEach((image, i) => ctx.drawImage(image, i * (MAP + GAP), 0, MAP, MAP));
  const u = 1 / cam.zoom, unit = 1 / V.radar.scale, seconds = t => (tick - t) / V.tickrate;
  const circle = (x, y, r) => { ctx.beginPath(); ctx.arc(x, y, r, 0, 7); };

  // 道具效果
  for (const [kind, from, to, ex, ey, ez] of V.effects) {
    if (from > tick) break;
    if (tick > to) continue;
    const [x, y] = toMap(ex, ey, ez), left = (to - tick) / (to - from);
    if (kind === "smoke") {
      circle(x, y, 144 * unit * Math.min(1, seconds(from) * 2 + .3));
      ctx.fillStyle = `rgba(190,198,204,${.72 * Math.min(1, left * 10)})`; ctx.fill();
      ctx.strokeStyle = "#dfe4e7"; ctx.lineWidth = 2 * u;
      ctx.beginPath(); ctx.arc(x, y, 5 * u, -Math.PI / 2, -Math.PI / 2 + left * 2 * Math.PI); ctx.stroke();
    } else if (kind === "fire") {
      circle(x, y, 130 * unit * (.92 + .08 * Math.sin(tick / 5)) * Math.min(1, seconds(from) + .4));
      ctx.fillStyle = "rgba(226,95,40,.45)"; ctx.fill();
    } else {
      circle(x, y, (kind === "he" ? 200 : 90) * unit * (1.1 - left * .7));
      ctx.fillStyle = kind === "he" ? `rgba(240,120,60,${left * .6})` : `rgba(255,250,215,${left * .9})`; ctx.fill();
    }
  }
  // 飞行中的投掷物
  for (const g of V.grenades) {
    if (g.t[0] > tick) break;
    if (tick > g.t[g.t.length - 1] + 20) continue;
    const n = after(g.t, tick, t => t), points = [];
    for (let i = 0; i < n; i++) points.push(toMap(g.xyz[i * 3], g.xyz[i * 3 + 1], g.xyz[i * 3 + 2]));
    ctx.beginPath();
    points.forEach(([x, y], i) => i && Math.abs(x - points[i - 1][0]) < MAP / 2 ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.strokeStyle = "rgba(255,255,255,.55)"; ctx.lineWidth = 1.3 * u; ctx.stroke();
    circle(...points[n - 1], 3.6 * u);
    ctx.fillStyle = { smoke: "#b9c0c5", flash: "#fff4b8", he: "#7fae5f", fire: "#e2703a", decoy: "#7b6aa8" }[g.k]; ctx.fill();
  }
  // 本回合的死亡位置
  ctx.lineWidth = 2 * u;
  for (let i = after(V.kills, round.start - 1, k => k.t); i < V.kills.length && V.kills[i].t <= tick; i++) {
    const v = V.kills[i].v;
    if (v < 0) continue;
    const at = player(v, V.kills[i].t - V.step), [x, y] = toMap(at.x, at.y, at.z), s = 4.5 * u;
    ctx.strokeStyle = COLOR[at.side]; ctx.globalAlpha = .7;
    ctx.beginPath(); ctx.moveTo(x - s, y - s); ctx.lineTo(x + s, y + s); ctx.moveTo(x + s, y - s); ctx.lineTo(x - s, y + s); ctx.stroke();
    ctx.globalAlpha = 1;
  }
  // 开火
  for (let i = after(V.shots, tick - 7, s => s[0]); i < V.shots.length && V.shots[i][0] <= tick; i++) {
    const p = people[V.shots[i][1]];
    if (!p) continue;
    const [x, y] = toMap(p.x, p.y, p.z), a = p.yaw * Math.PI / 180;
    ctx.strokeStyle = "rgba(255,240,190,.8)"; ctx.lineWidth = 1.2 * u;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + Math.cos(a) * 700 * unit, y - Math.sin(a) * 700 * unit); ctx.stroke();
  }
  // 炸弹
  const bomb = bombState(round);
  if (bomb && bomb.at && bomb.kind !== "pickup") {
    const [x, y] = toMap(bomb.at.x, bomb.at.y, bomb.at.z), s = 5 * u;
    if (bomb.kind === "plant" && Math.floor(seconds(bomb.tick) * 2) % 2 === 0) {
      circle(x, y, 13 * u); ctx.fillStyle = "rgba(226,104,95,.45)"; ctx.fill();
    }
    ctx.fillStyle = bomb.kind === "defuse" ? "#6bbf7a" : "#e2685f";
    ctx.fillRect(x - s, y - s * .7, s * 2, s * 1.4);
  }
  // 玩家
  const r = (top ? 7.5 : 5) * u;
  ctx.textAlign = "center";
  for (const p of people) {
    if (!p.alive || !p.side) continue;
    const [x, y] = toMap(p.x, p.y, p.z), a = -p.yaw * Math.PI / 180;
    if (p.scoped) {
      ctx.strokeStyle = COLOR[p.side] + "88"; ctx.lineWidth = u;
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + Math.cos(a) * 1500 * unit, y + Math.sin(a) * 1500 * unit); ctx.stroke();
    }
    ctx.fillStyle = COLOR[p.side];
    ctx.beginPath(); ctx.moveTo(x + Math.cos(a) * r * 1.85, y + Math.sin(a) * r * 1.85);
    ctx.arc(x, y, r, a + .65, a - .65 + 2 * Math.PI); ctx.closePath(); ctx.fill();
    circle(x, y, r * .72); ctx.fillStyle = "#14171a"; ctx.fill();
    ctx.beginPath(); ctx.moveTo(x, y);                       // 血量扇形
    ctx.arc(x, y, r * .72, -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * p.hp / 100); ctx.closePath();
    ctx.fillStyle = COLOR[p.side]; ctx.fill();
    const blind = blindLeft(p.p);
    if (blind > 0) { circle(x, y, r); ctx.fillStyle = `rgba(255,255,255,${Math.min(.95, blind / 2 + .25)})`; ctx.fill(); }
    if (p.p === focus) { circle(x, y, r * 1.6); ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5 * u; ctx.stroke(); }
    if (bomb && bomb.kind === "pickup" && bomb.p === p.p) { ctx.fillStyle = "#e2685f"; ctx.fillRect(x + r * .7, y + r * .7, 6 * u, 5 * u); }
    if (top && $("names").checked) {
      ctx.font = `600 ${11.5 * u}px "Segoe UI","Microsoft YaHei UI",sans-serif`;
      ctx.lineWidth = 3 * u; ctx.strokeStyle = "rgba(14,16,18,.85)"; ctx.fillStyle = "#fff";
      const name = V.players[p.p].name;
      ctx.strokeText(name, x, y - r * 1.9); ctx.fillText(name, x, y - r * 1.9);
    }
  }
  // 手绘
  ctx.strokeStyle = "#7de08f"; ctx.lineWidth = 2.5 * u; ctx.lineJoin = "round";
  for (const stroke of V.strokes) {
    ctx.beginPath();
    stroke.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.stroke();
  }
}

// ---- 信息面板 ----
function hud() {
  const index = roundIndex(), round = V.rounds[index], tick = V.tick;
  const done = round.end !== null && tick >= round.end, score = done ? round.after : round.before;
  const sides = [round.side0, 5 - round.side0], bomb = bombState(round);
  const time = s => { s = Math.max(0, Math.ceil(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  let clock, hot = false;
  if (done) clock = REASON[round.reason] || "回合结束";
  else if (tick < round.live) clock = "准备 " + time((round.live - tick) / V.tickrate);
  else if (bomb && bomb.kind === "plant") {
    const s = Math.max(0, 40 - (tick - bomb.tick) / V.tickrate);
    clock = `${bomb.at ? siteOf(bomb.at) : ""} ${s.toFixed(1)}`; hot = true;
  } else clock = time(115 - (tick - round.live) / V.tickrate);
  $("clock").textContent = clock;
  $("clock").classList.toggle("bomb", hot);
  $("tick").textContent = `tick ${Math.floor(tick)}`;

  const groups = [[], []];
  V.players.forEach((_, p) => {
    const s = player(p, Math.max(tick, round.start + V.step)).side;
    if (s) groups[s === sides[0] ? 0 : 1].push(p);
  });
  V.order = groups.flat();
  groups.forEach((group, i) => {
    $("name" + i).textContent = V.teams[i] || (i ? "队伍 B" : "队伍 A");
    $("name" + i).className = $("score" + i).className = SIDE[sides[i]];
    $("score" + i).textContent = score[i];
    const box = $("team" + i), signature = group.join() + sides[i];
    if (box.dataset.key !== signature) {
      box.dataset.key = signature;
      box.replaceChildren(...group.map(p => makeCard(p, sides[i])));
    }
    group.forEach(updateCard);
  });
  [...$("rounds").children].forEach((b, i) => b.classList.toggle("on", i === index));

  const recent = [];
  for (let i = after(V.kills, tick, k => k.t) - 1; i >= 0 && recent.length < 6 && V.kills[i].t > tick - 7 * V.tickrate && V.kills[i].t >= round.start; i--) recent.unshift(V.kills[i]);
  const key = recent.map(k => k.t + "/" + k.v).join();
  if ($("feed").dataset.key !== key) { $("feed").dataset.key = key; $("feed").replaceChildren(...recent.map(killRow)); }
  if (!$("board").hidden) drawBoard(groups, sides);
  const person = V.mode === "first" || V.mode === "third" ? View3D.watched() : null;
  $("pov").hidden = !person;
  if (person) {
    const { state: s, p, dead } = person;
    $("pov").replaceChildren(el("span", SIDE[s.side], V.players[p].name), el("b", "", dead ? "阵亡" : `${s.hp} HP`),
      el("span", "", s.armor ? `护甲 ${s.armor}` : "无护甲"), el("span", "", s.weapon), el("b", "", s.ammo >= 0 && !dead ? s.ammo : ""));
  }
}
const nameTag = (p, tick) => el("span", p < 0 ? "" : SIDE[player(p, tick).side], p < 0 ? "世界" : V.players[p].name);
function killRow(k) {
  const row = el("div"), at = k.t - V.step;
  if (k.a !== k.v) row.append(nameTag(k.a, at));
  if (k.s >= 0) row.append(" + ", nameTag(k.s, at));
  row.append(el("em", "", killNotes(k)), nameTag(k.v, at));
  return row;
}
function killNotes(k) {
  return [k.w, k.hs && "爆头", k.wall && "穿墙", k.smoke && "穿烟", k.blind && "致盲中", k.noscope && "盲狙"].filter(Boolean).join(" · ");
}
function makeCard(p, side) {
  const card = el("div", "card"), part = {};
  const add = (parent, name, cls) => { part[name] = el("span", cls); parent.append(part[name]); };
  const who = el("div", "who " + SIDE[side]), bar = el("div", "bar " + SIDE[side]), gun = el("div"), sub = el("div", "sub");
  add(who, "name"); add(who, "hp", "hp");
  part.fill = el("i"); bar.append(part.fill);
  add(gun, "gun"); add(gun, "util", "util");
  add(sub, "kda"); add(sub, "money");
  part.name.textContent = V.players[p].name;
  card.append(who, bar, gun, sub);
  card.onclick = () => setFollow(V.follow === p ? -1 : p);
  V.cards[p] = { card, part, util: null };
  return card;
}
function updateCard(p) {
  const { card, part } = V.cards[p], now = player(p), s = stats(p);
  card.classList.toggle("dead", !now.alive);
  card.classList.toggle("follow", V.follow === p);
  part.hp.textContent = now.alive ? now.hp : "阵亡";
  part.fill.style.width = (now.alive ? now.hp : 0) + "%";
  part.gun.textContent = now.alive ? now.weapon.replace(/^knife.*/i, "刀") : "";
  part.kda.textContent = `${s.k} / ${s.d} / ${s.a}`;
  part.money.textContent = `${now.armor ? (now.helmet ? "头盔+甲 " : "护甲 ") : ""}${now.kit ? "钳子 " : ""}$${s.money}`;
  const items = now.alive ? s.items.map(i => UTIL[i]).filter(Boolean) : [], key = items.join();
  if (V.cards[p].util !== key) { V.cards[p].util = key; part.util.replaceChildren(...items.map(i => el("i", i))); }
}
function drawBoard(groups, sides) {
  const played = Math.max(1, V.rounds[roundIndex()].n);
  $("board").replaceChildren(...groups.map((group, i) => {
    const table = el("table"), head = el("tr");
    head.append(...[V.teams[i] || (i ? "队伍 B" : "队伍 A"), "击杀", "死亡", "助攻", "爆头率", "ADR", "装备"].map(t => el("th", "", t)));
    table.append(head);
    for (const p of [...group].sort((a, b) => stats(b).k - stats(a).k)) {
      const s = stats(p), row = el("tr"), kills = V.kills.filter(k => k.a === p && k.v !== p && k.t <= V.tick && k.t >= V.rounds[0].live);
      const heads = kills.length ? Math.round(100 * kills.filter(k => k.hs).length / kills.length) + "%" : "–";
      row.append(el("td", SIDE[sides[i]], V.players[p].name), ...[s.k, s.d, s.a, heads, Math.round(s.dmg / played), "$" + s.equip].map(t => el("td", "", t)));
      table.append(row);
    }
    return table;
  }));
}
function buildRounds() {
  $("team0").dataset.key = $("team1").dataset.key = $("feed").dataset.key = "";
  $("rounds").replaceChildren(...V.rounds.map((r, i) => {
    const b = el("button", SIDE[r.winner] || "", r.n);
    b.title = `第 ${r.n} 回合 ${r.after.join(" : ")} ${REASON[r.reason] || ""}`;
    b.onclick = () => seek(V.rounds[i].live);
    return b;
  }));
}
// 时间轴只显示当前回合，拖动更精确；换回合用上面的按钮。
function span() {
  const i = roundIndex(), next = V.rounds[i + 1];
  return [V.rounds[i].start, next ? next.start : V.end];
}
function drawLine() {
  const [from, to] = V.drag || span(), w = line.width, h = line.height, d = devicePixelRatio;
  const x = t => (t - from) / (to - from) * w, round = V.rounds[roundIndex()];
  lctx.clearRect(0, 0, w, h);
  lctx.fillStyle = "#1c2024"; lctx.fillRect(0, 0, w, h);
  lctx.fillStyle = "#2d3338"; lctx.fillRect(x(round.live), 0, x(round.end ?? to) - x(round.live), h);
  lctx.fillStyle = "#4a535a"; lctx.fillRect(0, h - 4 * d, x(V.tick), 4 * d);
  for (const k of V.kills) if (k.t >= from && k.t < to && k.v >= 0) {
    lctx.fillStyle = COLOR[player(k.v, k.t - V.step).side]; lctx.fillRect(x(k.t) - d, 5 * d, 3 * d, h - 14 * d);
  }
  for (const [t, kind] of V.bomb) if (t >= from && t < to && ["plant", "defuse", "explode"].includes(kind)) {
    lctx.fillStyle = kind === "defuse" ? "#6bbf7a" : "#e2685f"; lctx.beginPath(); lctx.arc(x(t), h / 2 - 2 * d, 5 * d, 0, 7); lctx.fill();
  }
  lctx.fillStyle = "#fff"; lctx.fillRect(x(V.tick) - d, 0, 2 * d, h);
}

// ---- 控制 ----
function refresh() { if (V) { draw(); hud(); drawLine(); $("toggle").textContent = V.playing ? "⏸" : "▶"; } }
function seek(tick) { Highlights.stop(); V.tick = Math.min(V.end, Math.max(0, tick)); refresh(); }
function setPlaying(on) { V.playing = on; refresh(); }
function setSpeed(s) {
  V.speed = s;
  [...$("speeds").children].forEach(b => b.classList.toggle("on", +b.dataset.speed === s));
}
function setFollow(p) {
  V.follow = p;
  if (p >= 0 && V.mode === "top") V.cam.zoom = Math.max(V.cam.zoom, 1.6);
  refresh();
}
function jumpRound(step) {
  const i = roundIndex(), back = step < 0 && V.tick > V.rounds[i].live + 2 * V.tickrate;
  seek(V.rounds[Math.min(V.rounds.length - 1, Math.max(0, back ? i : i + step))].live);
}
// 跟随某人时，只在和他有关的击杀之间跳。停在击杀前 2 秒。
function jumpKill(step) {
  const lead = 2 * V.tickrate, list = V.kills.filter(k => V.follow < 0 || k.a === V.follow || k.v === V.follow);
  const target = step > 0 ? list.find(k => k.t - lead > V.tick + 1) : list.findLast(k => k.t - lead < V.tick - V.tickrate);
  if (target) seek(target.t - lead); else toast("没有更多击杀了");
}
const MODES = { top: "俯视", first: "第一人称", third: "第三人称", free: "自由视角" };
const setMode = safely(async mode => {
  if (mode !== "top") {
    if (!V.has3d) throw new Error("没有这张地图的 3D 几何，需要本机装有 CS2 和这张地图");
    $("loading").textContent = "正在载入地图…";
    $("loading").hidden = false;
    try { await View3D.load(V.map); } finally { $("loading").hidden = true; }
    if (mode === "free") View3D.enter();
  }
  const three = mode !== "top";
  V.mode = mode;
  $("stage").classList.toggle("three", three);
  for (const id of ["scene", "overlay", "xrayLabel"]) $(id).hidden = !three;
  $("hint").textContent = { top: "滚轮缩放 · 拖动平移 · 右键画线 · 点玩家跟随", first: "数字键或点玩家卡片切换视角",
    third: "拖动转视角 · 滚轮调距离", free: "WASD 移动 · 拖动转视角 · Shift 加速 · 滚轮调速度" }[mode];
  $("hint").hidden = mode === "first";
  [...$("modes").children].forEach(b => b.classList.toggle("on", b.dataset.mode === mode));
  resize();
  if (three) V.cam.zoom = .42; else fitCamera();
  refresh();
});
for (const [mode, label] of Object.entries(MODES)) {
  const b = el("button", "", label);
  b.dataset.mode = mode;
  b.onclick = () => { b.blur(); setMode(mode); };
  $("modes").append(b);
}
const nextMode = () => { const all = Object.keys(MODES); setMode(all[(all.indexOf(V.mode) + 1) % all.length]); };
for (const s of [.25, .5, 1, 2, 4, 8]) {
  const b = el("button", "", s + "×");
  b.dataset.speed = s;
  b.onclick = () => setSpeed(s);
  $("speeds").append(b);
}
const toggleBoard = () => { $("board").hidden = !$("board").hidden; refresh(); };
const clearStrokes = () => { V.strokes = []; refresh(); };
const by = s => () => seek(V.tick + s * V.tickrate);
const actions = { back: closeDemo, toggle: () => setPlaying(!V.playing), back5: by(-5), fwd5: by(5),
  prevRound: () => jumpRound(-1), nextRound: () => jumpRound(1), prevKill: () => jumpKill(-1), nextKill: () => jumpKill(1),
  showBoard: toggleBoard, clear: clearStrokes, fit };
for (const [id, fn] of Object.entries(actions)) $(id).onclick = e => { e.currentTarget.blur(); fn(); };
$("names").onchange = $("xray").onchange = refresh;
$("cs2").onclick = safely(async () => {
  setPlaying(false);
  const jump = `demo_gototick ${Math.floor(V.tick)}`, r = await json("play", { demo: V.id });
  await navigator.clipboard.writeText(r.running ? r.command : jump);
  toast(r.running ? `CS2 已在运行。已复制 ${r.command}，粘贴到控制台播放，再输入 ${jump}`
    : `正在启动 CS2，demo 会自动播放。已复制 ${jump}，粘贴到控制台可跳到当前位置。看完请重开 CS2 再打比赛（这次启动进不了 VAC 服务器）。`, 15000);
});
const keys = { " ": actions.toggle, ArrowLeft: by(-5), ArrowRight: by(5), q: actions.prevRound, e: actions.nextRound,
  v: nextMode, h: () => Highlights.toggle(), z: actions.prevKill, x: actions.nextKill, Tab: toggleBoard, c: clearStrokes, f: fit, Escape: () => setFollow(-1),
  ",": () => { V.playing = false; seek(V.tick - V.step); }, ".": () => { V.playing = false; seek(V.tick + V.step); } };
addEventListener("keydown", e => {
  if (!V || V.export || !$("watch").hidden || /^(INPUT|SELECT)$/.test(e.target.tagName) && e.target.type !== "checkbox" || e.ctrlKey || e.altKey || e.metaKey) return;
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (/^\d$/.test(key)) { const p = V.order[(+key + 9) % 10]; if (p !== undefined) setFollow(p); }
  else if (V.mode === "free" && "wasd".includes(key) || key === "Shift") View3D.held.add(key.toLowerCase());
  else if (keys[key]) keys[key](); else return;
  e.preventDefault();
});
addEventListener("keyup", e => View3D.held.delete(e.key.toLowerCase()));
addEventListener("blur", () => View3D.held.clear());

const atMap = e => {
  const box = canvas.getBoundingClientRect(), c = V.cam;
  return [(e.clientX - box.left - box.width / 2) / c.zoom + c.x, (e.clientY - box.top - box.height / 2) / c.zoom + c.y];
};
let press = null;
canvas.oncontextmenu = e => e.preventDefault();
canvas.onpointerdown = e => {
  canvas.setPointerCapture(e.pointerId);
  press = { button: e.button, x: e.clientX, y: e.clientY, cam: { ...V.cam }, moved: false };
  if (e.button === 2) V.strokes.push([atMap(e)]);
};
canvas.onpointermove = e => {
  if (!press) return;
  const dx = e.clientX - press.x, dy = e.clientY - press.y;
  if (Math.abs(dx) + Math.abs(dy) > 4) press.moved = true;
  if (press.button === 2) V.strokes.at(-1).push(atMap(e));
  else if (press.moved) { V.follow = -1; V.cam.x = press.cam.x - dx / V.cam.zoom; V.cam.y = press.cam.y - dy / V.cam.zoom; }
  refresh();
};
canvas.onpointerup = e => {
  if (press && press.button === 0 && !press.moved) {
    const [x, y] = atMap(e);
    const near = V.players.map((_, p) => player(p)).filter(p => p.alive && p.side).map(p => {
      const [px, py] = toMap(p.x, p.y, p.z);
      return [Math.hypot(px - x, py - y) * V.cam.zoom, p.p];
    }).sort((a, b) => a[0] - b[0])[0];
    if (near && near[0] < 18) setFollow(near[1]);
  }
  press = null;
};
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  const [x, y] = atMap(e), c = V.cam, zoom = Math.min(12, Math.max(.2, c.zoom * Math.exp(-e.deltaY / 500)));
  c.x = x - (x - c.x) * c.zoom / zoom; c.y = y - (y - c.y) * c.zoom / zoom; c.zoom = zoom;
  refresh();
}, { passive: false });
const scrub = e => {
  const box = line.getBoundingClientRect(), [from, to] = V.drag;
  seek(Math.min(to - 1, Math.max(from, from + (e.clientX - box.left) / box.width * (to - from))));
};
line.onpointerdown = e => { line.setPointerCapture(e.pointerId); V.drag = span(); scrub(e); };
line.onpointermove = e => { if (V.drag) scrub(e); };
line.onpointerup = line.onpointercancel = () => { V.drag = null; };
new ResizeObserver(() => { if (V && !V.export) { resize(); refresh(); } }).observe($("stage"));

function bindScene() {
  const scene = View3D.canvas;
  let from = null;
  scene.onpointerdown = e => { scene.setPointerCapture(e.pointerId); from = [e.clientX, e.clientY]; };
  scene.onpointermove = e => {
    if (!from || V.mode === "first") return;
    View3D.look(e.clientX - from[0], e.clientY - from[1]);
    from = [e.clientX, e.clientY];
    refresh();
  };
  scene.onpointerup = scene.onpointercancel = () => { from = null; };
  scene.addEventListener("wheel", e => { e.preventDefault(); View3D.wheel(e.deltaY); refresh(); }, { passive: false });
}

let before = 0, lastHud = 0;
function loop(now) {
  const dt = Math.min(.1, (now - before) / 1000);
  before = now;
  const moved = V && !V.export && View3D.move(dt);
  if (V && V.playing && !V.drag && !V.export) {
    V.tick += dt * V.tickrate * Highlights.speed();
    Highlights.step();
    const i = roundIndex(), r = V.rounds[i], next = V.rounds[i + 1];
    if ($("skip").checked && !V.reel && next && r.end !== null && V.tick > r.end + 3 * V.tickrate) V.tick = next.live - V.tickrate;
    if (V.tick >= V.end) { V.tick = V.end; V.playing = false; refresh(); }
    draw();
    if (now - lastHud > 100) { lastHud = now; hud(); drawLine(); }
  } else if (moved) draw();
  requestAnimationFrame(loop);
}
function start() {                    // view3d.js 载入后调用
  bindScene();
  requestAnimationFrame(loop);
  poll();
}
