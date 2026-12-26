"use strict";
// 高光：自动识别、自选击杀、连续播放、导出视频。
const AUTOMATIC = new Set(["ak47", "m4a1", "m4a1_silencer", "galilar", "famas", "aug", "sg556", "mp9", "mac10",
  "mp7", "mp5sd", "ump45", "p90", "bizon", "negev", "m249", "cz75a"]);
const MULTI = { 3: "三杀", 4: "四杀", 5: "ACE" };

// 每个时刻前后各留一点，挨得近的合成一段
function segmentsAround(v, round, moments) {
  const rate = v.tickrate, segments = [];
  for (const t of moments) {
    const from = Math.max(round.live, t - 3 * rate), to = Math.min(v.end, t + 1.6 * rate), last = segments.at(-1);
    if (last && from - last[1] < 2.5 * rate) last[1] = Math.max(last[1], to); else segments.push([from, to]);
  }
  return { segments, seconds: segments.reduce((s, [a, b]) => s + (b - a) / rate, 0) };
}

// ---------- 识别 ----------
function findHighlights(v) {
  const rate = v.tickrate, SPRAY_GAP = 20, sideAt = (p, t) => player(p, t).side, found = [];
  // 每个玩家的连续扫射：相邻两发间隔不超过 SPRAY_GAP tick
  const sprays = v.players.map(() => []);
  for (const [t, p] of v.shots) {
    if (p < 0) continue;
    const last = sprays[p].at(-1);
    if (last && t - last.at(-1) <= SPRAY_GAP) last.push(t); else sprays[p].push([t]);
  }
  v.rounds.forEach((round, index) => {
    const end = round.end ?? v.end, sides = v.players.map((_, p) => sideAt(p, round.live));
    const deaths = v.kills.filter(k => k.t >= round.live && k.t <= end && k.v >= 0);
    const kills = deaths.filter(k => k.a >= 0 && k.a !== k.v && sides[k.a] !== sides[k.v]);

    // 残局：某一方只剩一人、对面至少两人，并且最后赢了
    const alive = new Set(v.players.keys().filter(p => sides[p] && player(p, round.live).alive));
    const clutch = {};
    for (const d of deaths) {
      alive.delete(d.v);
      for (const side of [2, 3]) {
        const own = [...alive].filter(p => sides[p] === side), enemies = alive.size - own.length;
        if (own.length === 1 && enemies >= 2 && round.winner === side && !clutch[own[0]]) clutch[own[0]] = { t: d.t, versus: enemies };
      }
    }

    v.players.forEach((_, p) => {
      const mine = kills.filter(k => k.a === p), tags = [], chosen = new Set();
      let score = 0;
      const take = (list, tag, points) => { list.forEach(k => chosen.add(k)); tags.push(tag); score += points; };
      if (mine.length >= 3) take(mine, MULTI[Math.min(5, mine.length)], { 3: 40, 4: 70, 5: 110 }[Math.min(5, mine.length)]);

      let transfers = 0;
      for (const spray of sprays[p]) {
        if (spray.length < 4) continue;
        const hits = mine.filter(k => AUTOMATIC.has(k.w) && k.t >= spray[0] - 2 && k.t <= spray.at(-1) + 2);
        // 同一发子弹穿死两个不算转移，两次击杀之间必须又开过枪
        const targets = hits.filter((k, i) => !i || spray.filter(t => t > hits[i - 1].t && t <= k.t + 2).length >= 1);
        if (targets.length >= 2) { transfers = Math.max(transfers, targets.length); hits.forEach(k => chosen.add(k)); }
      }
      if (transfers) { tags.push(transfers > 2 ? `扫射转移 ×${transfers}` : "扫射转移"); score += 28 * (transfers - 1); }

      if (clutch[p]) {
        const later = mine.filter(k => k.t >= clutch[p].t);
        take(later, `1v${clutch[p].versus} 残局`, 14 * clutch[p].versus + 8 * later.length);
      }
      if (mine.length < 3 && !transfers) {
        for (let i = 1; i < mine.length; i++) {
          if (mine[i].t - mine[i - 1].t <= 4 * rate) take([mine[i - 1], mine[i]], "快速双杀", 14);
        }
      }
      for (const [tag, points, test] of [["盲狙", 22, k => k.noscope], ["穿烟", 12, k => k.smoke],
        ["致盲击杀", 14, k => k.blind], ["穿墙", 10, k => k.wall]]) {
        const list = mine.filter(test);
        if (list.length) take(list, tag, points * list.length);
      }
      if (!tags.length) return;
      const shown = [...chosen].sort((a, b) => a.t - b.t);
      score += 3 * shown.filter(k => k.hs).length;
      // 没有击杀的残局（比如拆包获胜）取回合结尾
      const moments = shown.length ? shown.map(k => k.t) : [];
      if (clutch[p]) moments.push(end);
      found.push({ p, round: index, n: round.n, side: sides[p], tags, score, kills: shown, ...segmentsAround(v, round, moments) });
    });
  });
  return found.sort((a, b) => b.score - a.score);
}

// ---------- 自选 ----------
// 整场可选的击杀，按回合分组。回合结束后的补枪也算在这一回合里；自杀和摔死没有视角可看，不列。
function killsByRound(v) {
  return v.rounds.map((round, i) => {
    const next = v.rounds[i + 1]?.live ?? Infinity;
    return { round, kills: v.kills.filter(k => k.t >= round.live && k.t < next && k.a >= 0 && k.v >= 0 && k.a !== k.v) };
  }).filter(g => g.kills.length);
}
// 选中的击杀变成片段：同一回合、同一个人的放在一起
function clipsFromKills(v, chosen) {
  return killsByRound(v).flatMap(({ round, kills }) => {
    const mine = kills.filter(k => chosen.has(k));
    return [...new Set(mine.map(k => k.a))].map(p => {
      const own = mine.filter(k => k.a === p);
      return { p, n: round.n, side: player(p, round.live).side, tags: [own.length > 1 ? `${own.length} 杀` : killNotes(own[0])],
        kills: own, ...segmentsAround(v, round, own.map(k => k.t)) };
    });
  });
}

const Highlights = (() => {
  const SLOW = .4;
  const title = h => h.tags.join(" · ");
  // 自己在这场里就只看自己的；看别人的 demo 时才需要选玩家
  const shown = () => V.highlights.filter(h => $("hlPlayer").value === "" || h.p === +$("hlPlayer").value);
  // 自选时换玩家不会丢掉已经勾选的击杀，所以几个人的可以混在一起
  const picked = () => V.tab === "pick" ? clipsFromKills(V, V.chosen) : shown().filter(h => V.picked.has(h));
  const visibleKills = () => killsByRound(V).map(g => ({ ...g, kills: g.kills.filter(k => $("hlPlayer").value === "" || k.a === +$("hlPlayer").value) }))
    .filter(g => g.kills.length);

  // ---------- 列表 ----------
  function open() {                                  // 打开 demo 时调用
    const name = $("nickname").value.trim().toLowerCase();
    let own = V.players.findIndex(p => p.id === myId);
    if (own < 0 && name) own = V.players.findIndex(p => p.name.toLowerCase() === name);
    V.highlights = findHighlights(V).filter(h => own < 0 || h.p === own);
    V.picked = new Set(V.highlights.filter(h => h.score >= 40));
    V.chosen = new Set();                            // 自选的击杀
    $("hlWatch").hidden = true;
    V.own = own;
    V.reel = null;
    $("showHighlights").textContent = `高光 ${V.highlights.length}`;
    if (own >= 0 && !V.picked.size) V.picked = new Set(V.highlights.slice(0, 3));
    $("highlights").hidden = true;
    if ($("cs2").hidden) $("hlSource").value = "own";
    $("hlSource").disabled = $("cs2").hidden;
    setTab("auto");
  }
  function setTab(tab) {
    V.tab = tab;
    for (const b of $("hlTabs").children) b.classList.toggle("on", b.dataset.tab === tab);
    const pick = tab === "pick", all = pick ? killsByRound(V).flatMap(g => g.kills.map(k => k.a)) : V.highlights.map(h => h.p);
    const option = (value, text) => { const o = el("option", "", text); o.value = value; return o; };
    $("hlPlayer").replaceChildren(option("", "所有玩家"), ...V.players.map((_, i) => [i, all.filter(p => p === i).length])
      .filter(([, n]) => n).sort((a, b) => b[1] - a[1]).map(([i, n]) => option(i, `${V.players[i].name}（${n}${pick ? " 杀" : ""}）`)));
    if (pick && all.includes(V.own)) $("hlPlayer").value = V.own;
    $("hlFilter").hidden = !pick && V.own >= 0;
    $("hlOwner").textContent = !pick && V.own >= 0 ? V.players[V.own].name : "";
    $("hlList").scrollTop = 0;
    list();
  }
  function list() { V.tab === "pick" ? listKills() : listHighlights(); totals(); }
  function listKills() {
    const box = (checked, title, change) => {
      const check = el("input");
      Object.assign(check, { type: "checkbox", checked, title, onclick: e => e.stopPropagation(), onchange: () => change(check.checked) });
      return check;
    };
    const set = (kills, on) => { for (const k of kills) on ? V.chosen.add(k) : V.chosen.delete(k); };
    const groups = visibleKills();
    $("hlList").replaceChildren(...groups.flatMap(({ round, kills }) => {
      const head = el("div", "hl round"), checks = [];
      const whole = box(false, "选中这一回合", on => { set(kills, on); checks.forEach(c => { c.checked = on; }); mark(); totals(); });
      const mark = () => { const n = kills.filter(k => V.chosen.has(k)).length; whole.checked = n === kills.length; whole.indeterminate = n > 0 && n < kills.length; };
      head.append(whole, el("b", "", `第 ${round.n} 回合`), el("small", "", `${kills.length} 杀`));
      head.onclick = () => whole.click();
      const rows = kills.map(k => {
        const row = el("div", "hl kill"), text = el("div"), s = Math.floor((k.t - round.live) / V.tickrate);
        const check = box(V.chosen.has(k), "选入集锦", on => { set([k], on); mark(); totals(); });
        checks.push(check);
        const name = p => el("span", SIDE[player(p, k.t - V.step).side], V.players[p].name);
        text.append(name(k.a), " → ", name(k.v), el("br"), el("small", "", killNotes(k)));
        const at = el("time", "", `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);
        at.title = "回合开始后的时间";
        row.append(check, at, text);
        row.title = "点击预览";
        clickable(row, () => play(clipsFromKills(V, new Set([k]))));
        return row;
      });
      mark();
      return [head, ...rows];
    }));
    if (!groups.length) $("hlList").append(el("p", "empty", "这场没有可选的击杀。"));
  }
  function listHighlights() {
    const items = shown();
    $("hlList").replaceChildren(...items.map(h => {
      const row = el("div", "hl"), check = el("input"), text = el("div"), save = el("button", "", "导出");
      check.type = "checkbox";
      check.checked = V.picked.has(h);
      check.title = "选入合集";
      check.onclick = e => e.stopPropagation();
      check.onchange = () => { check.checked ? V.picked.add(h) : V.picked.delete(h); totals(); };
      text.append(el("b", "", title(h)), el("br"), el("span", SIDE[h.side], V.players[h.p].name),
        el("small", "", ` 第 ${h.n} 回合 · ${h.kills.length} 杀 · ${Math.round(h.seconds)} 秒`));
      save.onclick = e => { e.stopPropagation(); save.blur(); exporter()([h]); };
      row.append(check, text, save);
      clickable(row, () => play([h]));
      return row;
    }));
    if (!items.length) $("hlList").append(el("p", "empty", "没有识别到高光。可以到“自选击杀”里自己挑。"));
  }
  function totals() {
    const items = picked(), seconds = Math.round(items.reduce((s, h) => s + h.seconds, 0));
    const count = V.tab === "pick" ? `${V.chosen.size} 个击杀` : `${items.length} 个`;
    $("hlTotal").textContent = items.length ? `已选 ${count}，约 ${seconds} 秒` : V.tab === "pick" ? "勾选要放进集锦的击杀" : "没有选中";
    $("hlPlay").disabled = $("hlExport").disabled = !items.length;
  }

  // ---------- 播放 ----------
  // 合集按时间顺序播放
  const clips = items => [...items].sort((a, b) => a.segments[0][0] - b.segments[0][0])
    .flatMap(h => h.segments.map(([from, to], i) => ({ h, from, to, first: i === 0 })));
  async function prepare() { if (V.has3d && V.mode !== "first") await setMode("first"); }
  async function play(items) {
    await prepare();
    $("highlights").hidden = true;
    V.reel = { clips: clips(items), i: 0 };
    enter();
    setPlaying(true);
  }
  function enter() {
    const clip = V.reel.clips[V.reel.i];
    V.tick = clip.from;
    V.follow = clip.h.p;
    $("banner").replaceChildren(el("b", "", title(clip.h)), el("span", SIDE[clip.h.side], V.players[clip.h.p].name), el("small", "", `第 ${clip.h.n} 回合`));
    $("banner").hidden = false;
  }
  function step() {                                  // 每帧调用：片段播完就切下一个
    if (!V.reel || V.tick < V.reel.clips[V.reel.i].to) return;
    if (++V.reel.i < V.reel.clips.length) return enter();
    stop();
    V.playing = false;
    $("highlights").hidden = false;
    refresh();
  }
  function stop() { V.reel = null; $("banner").hidden = true; }
  // 最后一个击杀前后放慢
  function pace(h, tick) {
    const last = h.kills.at(-1);
    return $("hlSlow").checked && last && tick > last.t - 14 && tick < last.t + 22 ? SLOW : 1;
  }
  const speed = () => V.speed * (V.reel ? pace(V.reel.clips[V.reel.i].h, V.tick) : 1);

  // ---------- 导出 ----------
  const W = 1920, H = 1080, FPS = 60, SCALE = 1.5;
  let cancelled = false;

  function compose(c, clip, age) {
    const three = V.mode !== "top", x0 = 24 * SCALE;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = "#0e1012"; c.fillRect(0, 0, W, H);
    if (three) {
      c.drawImage(View3D.canvas, 0, 0, W, H);
      c.drawImage(View3D.over, 0, 0, W, H);
      c.fillStyle = "rgba(14,16,18,.85)"; c.fillRect(x0, x0, canvas.width, canvas.height);
      c.drawImage(canvas, x0, x0);
    } else c.drawImage(canvas, 0, 0, W, H);
    c.scale(SCALE, SCALE);
    const w = W / SCALE, h = H / SCALE, font = (size, bold) => `${bold ? 700 : 400} ${size}px "Segoe UI","Microsoft YaHei UI",sans-serif`;
    c.textBaseline = "middle";
    // 一行彩色文字，返回总宽度
    const text = (parts, x, y, draw = true) => {
      for (const [value, color, size, bold] of parts) {
        c.font = font(size, bold); c.fillStyle = color; c.textAlign = "left";
        if (draw) c.fillText(value, x, y);
        x += c.measureText(value).width;
      }
      return x;
    };
    const box = (parts, x, y, align) => {
      const width = text(parts, 0, 0, false), left = align === "right" ? x - width - 24 : align === "center" ? x - width / 2 - 12 : x;
      c.fillStyle = "rgba(20,23,26,.88)"; c.beginPath(); c.roundRect(left, y - 17, width + 24, 34, 6); c.fill();
      text(parts, left + 12, y);
    };
    const name = (p, t) => [p < 0 ? "世界" : V.players[p].name, p < 0 ? "#939ca3" : COLOR[player(p, t).side], 15, true];
    let y = 42;
    for (const k of V.kills.filter(k => k.t <= V.tick && k.t > V.tick - 6 * V.tickrate && k.t >= clip.from).slice(-6)) {
      box([...(k.a === k.v ? [] : [name(k.a, k.t - V.step)]), [`  ${killNotes(k)}  `, "#aab2b8", 13, false], name(k.v, k.t - V.step)], w - 24, y, "right");
      y += 40;
    }
    const s = player(clip.h.p);
    if (s.alive) box([[`${V.players[clip.h.p].name}   `, COLOR[s.side], 15, false], [`${s.hp} HP   `, "#fff", 19, true],
      [`${s.weapon}   `, "#e4e7e9", 15, false], [s.ammo >= 0 ? String(s.ammo) : "", "#fff", 19, true]], w / 2, h - 38, "center");
    const fade = Math.min(1, age * 4, Math.max(0, 3.2 - age) * 2);
    if (clip.first && fade > 0) {
      c.globalAlpha = fade;
      box([[title(clip.h), "#fff", 24, true], [`   第 ${clip.h.n} 回合`, "#aab2b8", 15, false]], w / 2, 64, "center");
      c.globalAlpha = 1;
    }
  }

  async function encoderConfig() {
    for (const codec of ["avc1.64002a", "avc1.4d002a", "avc1.42002a"]) {
      const config = { codec, width: W, height: H, bitrate: 18e6, framerate: FPS, avc: { format: "avc" } };
      if (globalThis.VideoEncoder && (await VideoEncoder.isConfigSupported(config)).supported) return config;
    }
    throw new Error("这台电脑的浏览器不支持 H.264 编码，无法导出");
  }

  function fileName(items) {
    const who = new Set(items.map(h => h.p)), label = items.length === 1 ? title(items[0])
      : V.tab === "pick" ? `自选集锦 ${items.reduce((s, h) => s + h.kills.length, 0)} 杀` : `高光合集 ${items.length} 个`;
    return `${mapName(V.map)} ${who.size === 1 ? V.players[items[0].p].name + " " : ""}${label}${items.length === 1 ? ` 第${items[0].n}回合` : ""}`;
  }

  // 用 CS2 原版画面：后台启动游戏、播放并录屏，这里只显示进度。
  let recording = false;
  const recordInGame = safely(async items => {
    if (V.export || recording || !items.length) return;
    stop();
    setPlaying(false);
    const list = clips(items).map(({ h, from, to }) => {
      const last = h.kills.at(-1);
      return { p: h.p, from: Math.floor(from), to: Math.floor(to), slow: $("hlSlow").checked && last && last.t > from && last.t < to ? last.t : null };
    });
    await json("record", { demo: V.id, clips: list, name: `${fileName(items)} CS2` });
    recording = true;
    V.export = devicePixelRatio;                       // 挡住快捷键和自动播放
    $("exportNote").hidden = false;
    $("exporting").hidden = false;
    try {
      for (;;) {
        const s = await json("record");
        $("exportText").textContent = s.text;
        $("progress").value = s.progress;
        if (s.done) {
          if (s.error) throw new Error(s.error);
          V.lastVideo = s.name;
          $("hlWatch").hidden = false;
          toast(`已保存：${s.path}`, 10000);
          return;
        }
        await new Promise(r => setTimeout(r, 500));
      }
    } finally {
      recording = false;
      V.export = null;
      $("exportNote").hidden = $("exporting").hidden = true;
    }
  });
  const exporter = () => $("hlSource").value === "cs2" ? recordInGame : exportVideo;

  const exportVideo = safely(async items => {
    if (V.export || !items.length) return;
    const config = await encoderConfig();
    stop();
    await prepare();
    const list = clips(items), saved = { tick: V.tick, follow: V.follow, zoom: V.cam.zoom }, samples = [];
    const total = list.reduce((s, c) => s + c.to - c.from, 0), out = new OffscreenCanvas(W, H), c = out.getContext("2d", { alpha: false });
    let failure = null, description = null, n = 0, done = 0;
    const encoder = new VideoEncoder({
      output(chunk, meta) {
        if (meta?.decoderConfig?.description) description = new Uint8Array(meta.decoderConfig.description);
        const data = new Uint8Array(chunk.byteLength);
        chunk.copyTo(data);
        samples.push({ data, key: chunk.type === "key" });
      },
      error(e) { failure = e; },
    });
    encoder.configure(config);
    V.playing = false;
    V.export = SCALE;
    cancelled = false;
    $("exporting").hidden = false;
    try {
      const three = V.mode !== "top";
      for (const target of [View3D.canvas, View3D.over]) { target.width = W; target.height = H; }
      canvas.width = three ? 230 * SCALE : W;
      canvas.height = three ? 230 * SCALE : H;
      if (!three) V.cam.zoom = 1.5;
      for (const clip of list) {
        V.follow = clip.h.p;
        for (let age = 0, tick = clip.from; tick < clip.to; age += 1 / FPS) {
          V.tick = tick;
          draw();
          compose(c, clip, age);
          const frame = new VideoFrame(out, { timestamp: Math.round(n * 1e6 / FPS), duration: Math.round(1e6 / FPS) });
          encoder.encode(frame, { keyFrame: n % (2 * FPS) === 0 });
          frame.close();
          n++;
          const advance = V.tickrate / FPS * pace(clip.h, tick);
          tick += advance;
          done += advance;
          while (encoder.encodeQueueSize > 6 && !failure) await new Promise(r => setTimeout(r));
          if (n % 15 === 0) {
            $("progress").value = done / total;
            $("exportText").textContent = `正在导出 ${Math.min(99, Math.round(done / total * 100))}%`;
            await new Promise(r => setTimeout(r));
          }
          if (failure) throw new Error(`编码失败：${failure.message}`);
          if (cancelled) { toast("已取消导出"); return; }
        }
      }
      await encoder.flush();
      if (failure) throw new Error(`编码失败：${failure.message}`);
      $("exportText").textContent = "正在保存…";
      const video = new Blob(mp4(samples, description, W, H, FPS), { type: "video/mp4" });
      const r = await fetch(`api/video?name=${encodeURIComponent(fileName(items))}`, { method: "POST", body: video });
      const reply = await r.json();
      if (!r.ok) throw new Error(reply.error);
      V.lastVideo = reply.name;
      $("hlWatch").hidden = false;
      toast(`已保存：${reply.path}`, 10000);
    } finally {
      if (encoder.state !== "closed") encoder.close();
      V.export = null;
      $("exporting").hidden = true;
      Object.assign(V, { tick: saved.tick, follow: saved.follow });
      V.cam.zoom = saved.zoom;
      resize();
      refresh();
    }
  });

  $("hlPlayer").onchange = list;
  $("hlPlay").onclick = () => play(picked());
  $("hlExport").onclick = () => exporter()(picked());
  for (const b of $("hlTabs").children) b.onclick = () => { b.blur(); setTab(b.dataset.tab); };
  $("hlAll").onclick = () => {
    if (V.tab === "pick") {
      const kills = visibleKills().flatMap(g => g.kills), all = kills.every(k => V.chosen.has(k));
      kills.forEach(k => all ? V.chosen.delete(k) : V.chosen.add(k));
      return list();
    }
    const items = shown(), all = items.every(h => V.picked.has(h)); items.forEach(h => all ? V.picked.delete(h) : V.picked.add(h));
    list();
  };
  $("hlClose").onclick = () => { $("highlights").hidden = true; };
  $("hlWatch").onclick = e => { e.currentTarget.blur(); watchVideo(V.lastVideo); };
  $("cancelExport").onclick = () => { cancelled = true; if (recording) json("cancel", {}).catch(() => {}); };
  $("showHighlights").onclick = e => { e.currentTarget.blur(); toggle(); };
  const toggle = () => { $("highlights").hidden = !$("highlights").hidden; };
  return { open, step, stop, speed, toggle };
})();

// ---------- MP4 封装 ----------
// 只有一条 H.264 视频轨、固定帧率、没有 B 帧。返回可直接放进 Blob 的数据块。
function mp4(samples, avcC, width, height, fps) {
  const bytes = (...parts) => {
    const list = parts.map(p => typeof p === "string" ? new TextEncoder().encode(p) : p), out = new Uint8Array(list.reduce((s, p) => s + p.length, 0));
    let at = 0;
    for (const p of list) { out.set(p, at); at += p.length; }
    return out;
  };
  const u32 = (...values) => { const b = new DataView(new ArrayBuffer(values.length * 4)); values.forEach((v, i) => b.setUint32(i * 4, v)); return new Uint8Array(b.buffer); };
  const u16 = (...values) => { const b = new DataView(new ArrayBuffer(values.length * 2)); values.forEach((v, i) => b.setUint16(i * 2, v)); return new Uint8Array(b.buffer); };
  const box = (type, ...parts) => { const body = bytes(...parts); return bytes(u32(body.length + 8), type, body); };
  const zeros = n => new Uint8Array(n), matrix = u32(0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000);
  const count = samples.length, delta = 1000, scale = fps * delta, duration = count * delta;
  const keys = samples.flatMap((s, i) => s.key ? [i + 1] : []);
  const ftyp = box("ftyp", "isom", u32(512), "isomiso2avc1mp41");
  const moov = offset => box("moov",
    box("mvhd", u32(0, 0, 0, scale, duration, 0x10000), u16(0x100), zeros(10), matrix, zeros(24), u32(2)),
    box("trak",
      box("tkhd", u32(3, 0, 0, 1, 0, duration), zeros(8), u16(0, 0, 0, 0), matrix, u32(width * 65536, height * 65536)),
      box("mdia",
        box("mdhd", u32(0, 0, 0, scale, duration), u16(0x55c4, 0)),
        box("hdlr", u32(0, 0), "vide", zeros(12), "video\0"),
        box("minf", box("vmhd", u32(1), zeros(8)), box("dinf", box("dref", u32(0, 1), box("url ", u32(1)))),
          box("stbl",
            box("stsd", u32(0, 1), box("avc1", zeros(6), u16(1), zeros(16), u16(width, height), u32(0x480000, 0x480000, 0), u16(1), zeros(32), u16(24, 0xffff), box("avcC", avcC))),
            box("stts", u32(0, 1, count, delta)),
            box("stss", u32(0, keys.length, ...keys)),
            box("stsc", u32(0, 1, 1, count, 1)),
            box("stsz", u32(0, 0, count), ...samples.map(s => u32(s.data.length))),
            box("stco", u32(0, 1, offset)))))));
  const size = samples.reduce((s, x) => s + x.data.length, 0);
  return [ftyp, moov(ftyp.length + moov(0).length + 8), u32(size + 8), "mdat", ...samples.map(s => s.data)];
}
