"use strict";
// 3D 视角。造型和配色是自己的简化风格，只有位置、视角、时间来自 demo。
const View3D = (() => {
  const canvas = $("scene"), over = $("overlay"), o = over.getContext("2d");
  const gl = canvas.getContext("webgl2", { antialias: true, powerPreference: "high-performance" });
  const RAD = Math.PI / 180, FOV = 73.74 * RAD, SCOPE = 30.5 * RAD;   // 对应 4:3 下水平 90° 和 40°
  const BG = [.105, .125, .145], TEAM = { 2: [.88, .62, .2], 3: [.32, .6, .92] };
  const UTILITY = { smoke: [.75, .78, .8], flash: [1, .96, .72], he: [.5, .7, .37], fire: [.9, .44, .2], decoy: [.5, .42, .68] };
  const cam = { pos: [0, 0, 0], yaw: 0, pitch: 0, distance: 120, speed: 500 };
  const held = new Set();
  let world = null, loaded = "", programs, shapes, dynamic, probe;

  // ---- 数学 ----
  const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
  const forward = (yaw, pitch) => [Math.cos(pitch) * Math.cos(yaw), Math.cos(pitch) * Math.sin(yaw), -Math.sin(pitch)];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  function multiply(a, b) {
    const r = new Float32Array(16);
    for (let c = 0; c < 4; c++) for (let i = 0; i < 4; i++) {
      r[c * 4 + i] = a[i] * b[c * 4] + a[4 + i] * b[c * 4 + 1] + a[8 + i] * b[c * 4 + 2] + a[12 + i] * b[c * 4 + 3];
    }
    return r;
  }
  // 视图矩阵不含平移：所有坐标先减去眼睛位置再上传，远处也不会抖动。
  function viewProjection(f, r, u, fov, aspect) {
    const t = 1 / Math.tan(fov / 2), near = 3, far = 20000, z = (far + near) / (near - far), w = 2 * far * near / (near - far);
    return multiply([t / aspect, 0, 0, 0, 0, t, 0, 0, 0, 0, z, -1, 0, 0, w, 0],
      [r[0], u[0], -f[0], 0, r[1], u[1], -f[1], 0, r[2], u[2], -f[2], 0, 0, 0, 0, 1]);
  }
  // 局部坐标 x 朝前、z 朝上
  function model(at, scale, yaw = 0, pitch = 0) {
    const f = forward(yaw, pitch), r = [Math.sin(yaw), -Math.cos(yaw), 0], u = cross(r, f);
    return new Float32Array([f[0] * scale[0], f[1] * scale[0], f[2] * scale[0], 0, -r[0] * scale[1], -r[1] * scale[1], 0, 0,
      u[0] * scale[2], u[1] * scale[2], u[2] * scale[2], 0, at[0], at[1], at[2], 1]);
  }

  // ---- GPU 资源 ----
  function program(vs, fs) {
    const p = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, "#version 300 es\nprecision highp float;\n" + source);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    }
    gl.linkProgram(p);
    const uniforms = {};
    for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) {
      const { name } = gl.getActiveUniform(p, i);
      uniforms[name] = gl.getUniformLocation(p, name);
    }
    return { p, ...uniforms };
  }
  function buffer(target, data) {
    const b = gl.createBuffer();
    gl.bindBuffer(target, b);
    gl.bufferData(target, data, gl.STATIC_DRAW);
    return b;
  }
  function shape(points, normals) {
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    [points, normals].forEach((data, i) => {
      buffer(gl.ARRAY_BUFFER, new Float32Array(data));
      gl.enableVertexAttribArray(i);
      gl.vertexAttribPointer(i, 3, gl.FLOAT, false, 0, 0);
    });
    return { vao, count: points.length / 3 };
  }
  function surface(rows, columns, at) {          // 参数曲面：at(u, v) 返回 [点, 法线]
    const points = [], normals = [];
    for (let i = 0; i < rows; i++) for (let j = 0; j < columns; j++) {
      const q = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]].map(([a, b]) => at(a / rows, b / columns));
      for (const k of [0, 1, 2, 0, 2, 3]) { points.push(...q[k][0]); normals.push(...q[k][1]); }
    }
    return shape(points, normals);
  }
  function setup() {
    const flat = "uniform vec3 eye; uniform mat4 vp; layout(location=0) in vec3 p; out vec3 w; void main(){ w = p - eye; gl_Position = vp * vec4(w, 1.); }";
    const fog = `uniform vec3 bg; vec3 fog(vec3 c, float d){ return mix(c, bg, .75 * smoothstep(900., 6500., d)); }`;
    programs = {
      world: program(flat, `in vec3 w; out vec4 c; ${fog}
        void main(){
          vec3 n = normalize(cross(dFdx(w), dFdy(w)));
          if (dot(n, w) > 0.) n = -n;
          vec3 base = n.z > .6 ? vec3(.43, .46, .45) : n.z < -.6 ? vec3(.2, .22, .25) : vec3(.36, .4, .46);
          float light = .8 + .2 * dot(n, normalize(vec3(.5, .8, .6)));
          c = vec4(fog(base * light, length(w)), 1.);
        }`),
      // 把距离写进颜色，用来测镜头和墙的距离
      distance: program(flat, `in vec3 w; out vec4 c; void main(){ float d = min(length(w), 1023.); c = vec4(floor(d / 4.) / 255., fract(d / 4.), 0., 1.); }`),
      line: program(flat, `in vec3 w; uniform vec4 color; out vec4 c; ${fog} void main(){ c = vec4(fog(color.rgb, length(w)), color.a); }`),
      solid: program(`uniform mat4 vp, m; layout(location=0) in vec3 p; layout(location=1) in vec3 n; out vec3 w, k;
          void main(){ vec4 q = m * vec4(p, 1.); w = q.xyz; k = mat3(m) * n; gl_Position = vp * q; }`,
        `in vec3 w, k; uniform vec4 color; uniform float soft; out vec4 c;
          void main(){
            vec3 n = normalize(k); float facing = abs(dot(n, normalize(w)));
            c = vec4(color.rgb * (.72 + .28 * n.z), color.a * mix(1., smoothstep(0., .55, facing), soft));
          }`),
    };
    const corner = [];
    const boxNormals = [];
    for (const axis of [0, 1, 2]) for (const side of [-1, 1]) {
      const n = [0, 0, 0]; n[axis] = side;
      for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]]) {
        const q = [0, 0, 0]; q[axis] = side / 2; q[(axis + 1) % 3] = a / 2; q[(axis + 2) % 3] = b / 2;
        corner.push(...q); boxNormals.push(...n);
      }
    }
    shapes = {
      box: shape(corner, boxNormals),
      ball: surface(14, 22, (u, v) => {
        const a = u * Math.PI, b = v * 2 * Math.PI, n = [Math.sin(a) * Math.cos(b), Math.sin(a) * Math.sin(b), Math.cos(a)];
        return [n, n];
      }),
      // 上宽下窄的身体，高度 0 到 1
      body: surface(6, 18, (u, v) => {
        const b = v * 2 * Math.PI, r = u === 0 ? 0 : .55 + .45 * Math.sin(Math.min(1, u * 1.1) * 2), n = [Math.cos(b), Math.sin(b), 0];
        return [[n[0] * r, n[1] * r, u], n];
      }),
    };
    probe = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, probe);
    for (const [slot, format] of [[gl.COLOR_ATTACHMENT0, gl.RGBA8], [gl.DEPTH_ATTACHMENT, gl.DEPTH_COMPONENT24]]) {
      const r = gl.createRenderbuffer();
      gl.bindRenderbuffer(gl.RENDERBUFFER, r);
      gl.renderbufferStorage(gl.RENDERBUFFER, format, 1, 1);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, slot, gl.RENDERBUFFER, r);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    dynamic = { vao, buffer: gl.createBuffer() };
    gl.bindBuffer(gl.ARRAY_BUFFER, dynamic.buffer);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
  }

  async function load(map) {
    if (!gl) throw new Error("这台电脑的浏览器不支持 WebGL2，无法显示 3D");
    if (loaded === map) return;
    const data = await (await api(`geometry?map=${map}`)).arrayBuffer();
    if (!programs) setup();
    if (world) { gl.deleteVertexArray(world.vao); world.buffers.forEach(b => gl.deleteBuffer(b)); }
    const [nv, nt, nl] = new Uint32Array(data, 0, 4), vertices = 16, triangles = vertices + nv * 12, lines = triangles + nt * 4;
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const buffers = [buffer(gl.ARRAY_BUFFER, new Float32Array(data, vertices, nv * 3))];
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    // 三角形和线段放同一个索引缓冲
    buffers.push(buffer(gl.ELEMENT_ARRAY_BUFFER, new Uint32Array(data, triangles, nt + nl)));
    world = { vao, buffers, nt, nl };
    loaded = map;
  }

  // ---- 视角 ----
  // 跟随的人死亡 1.5 秒后临时看队友，下一回合自动切回来。
  function watched() {
    const base = V.follow >= 0 ? V.follow : V.order[0], me = player(base);
    if (me.alive) return { p: base, state: me, dead: false };
    const round = V.rounds[roundIndex()];
    const death = V.kills.findLast(k => k.v === base && k.t <= V.tick && k.t >= round.start);
    if (death && V.tick - death.t < 1.5 * V.tickrate) return { p: base, state: player(base, death.t - V.step), dead: true };
    const alive = V.order.map(p => player(p)).filter(s => s.alive);
    const next = alive.find(s => s.side === me.side) || alive[0];
    return next ? { p: next.p, state: next, dead: false } : { p: base, state: death ? player(base, death.t - V.step) : me, dead: true };
  }
  const eyeOf = s => [s.x, s.y, s.z + 64 - 18 * s.duck];

  function enter() {                               // 进入自由视角时，从当前画面开始飞
    const s = watched().state;
    if (!cam.pos[0] && !cam.pos[1]) Object.assign(cam, { pos: add(eyeOf(s), forward(s.yaw * RAD, .2), -150), yaw: s.yaw * RAD, pitch: .2 });
  }
  function move(dt) {
    if (V.mode !== "free" || !held.size) return false;
    const f = forward(cam.yaw, cam.pitch), r = [Math.sin(cam.yaw), -Math.cos(cam.yaw), 0];
    const k = dt * cam.speed * (held.has("shift") ? 2.5 : 1), axis = (a, b) => held.has(a) - held.has(b);
    cam.pos = add(add(cam.pos, f, axis("w", "s") * k), r, axis("d", "a") * k);
    return true;
  }
  function look(dx, dy) {
    cam.yaw -= dx * .0035;
    cam.pitch = Math.max(-1.55, Math.min(1.55, cam.pitch + dy * .0035));
  }
  function wheel(delta) {
    if (V.mode === "third") cam.distance = Math.max(50, Math.min(900, cam.distance * Math.exp(delta / 500)));
    else cam.speed = Math.max(100, Math.min(4000, cam.speed * Math.exp(-delta / 500)));
  }

  // ---- 绘制 ----
  let eye, vp;
  function solid(what, matrix, color, alpha = 1, soft = 0) {
    const s = programs.solid;
    gl.bindVertexArray(shapes[what].vao);
    gl.uniformMatrix4fv(s.m, false, matrix);
    gl.uniform4f(s.color, ...color, alpha);
    gl.uniform1f(s.soft, soft);
    gl.drawArrays(gl.TRIANGLES, 0, shapes[what].count);
  }
  function lines(points, color, alpha) {
    if (!points.length) return;
    const s = programs.line;
    gl.useProgram(s.p);
    gl.uniform4f(s.color, ...color, alpha);
    gl.bindVertexArray(dynamic.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, dynamic.buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(points), gl.DYNAMIC_DRAW);
    gl.drawArrays(gl.LINES, 0, points.length / 3);
  }
  const relative = p => add(p, eye, -1);
  function figure(s, alpha) {
    const color = TEAM[s.side], height = 64 - 18 * s.duck, at = relative([s.x, s.y, s.z]);
    const hand = add(at, [0, 0, height - 12]), aim = forward(s.yaw * RAD, s.pitch * RAD);
    solid("body", model(at, [11, 14, height - 9], s.yaw * RAD), color.map(c => c * .82), alpha);
    solid("ball", model(add(at, [0, 0, height]), [6.5, 6, 7.5], s.yaw * RAD, s.pitch * RAD), color, alpha);
    solid("box", model(add(hand, aim, 17), [26, 2.4, 3.6], s.yaw * RAD, s.pitch * RAD), [.13, .14, .16], alpha);
  }

  // 从 from 沿 direction 看过去，最近的墙有多远：只画一个像素再读回来。
  function clearance(from, direction) {
    const r = Math.hypot(direction[0], direction[1]) > .01 ? [direction[1], -direction[0], 0].map(v => v / Math.hypot(direction[0], direction[1])) : [1, 0, 0];
    const s = programs.distance, pixel = new Uint8Array(4);
    gl.bindFramebuffer(gl.FRAMEBUFFER, probe);
    gl.viewport(0, 0, 1, 1);
    gl.clearColor(1, 1, 1, 1);
    gl.enable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.depthMask(true);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.useProgram(s.p);
    gl.uniform3f(s.eye, ...from);
    gl.uniformMatrix4fv(s.vp, false, viewProjection(direction, r, cross(r, direction), .02, 1));
    gl.bindVertexArray(world.vao);
    gl.drawElements(gl.TRIANGLES, world.nt, gl.UNSIGNED_INT, 0);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return pixel[0] * 4 + pixel[1] / 255 * 4;
  }

  function render() {
    const { tick } = V, first = V.mode === "first", target = V.mode === "free" ? null : watched(), xray = $("xray").checked;
    const people = V.players.map((_, p) => player(p)).filter(s => s.alive && s.side);
    let yaw = cam.yaw, pitch = cam.pitch, fov = FOV;
    if (target) {
      eye = eyeOf(target.state);
      if (first) { yaw = target.state.yaw * RAD; pitch = target.state.pitch * RAD; if (target.state.scoped) fov = SCOPE; }
      else {
        const behind = forward(yaw, pitch).map(v => -v);
        eye = add(eye, behind, Math.max(4, Math.min(cam.distance, clearance(eye, behind) - 10)));
      }
      if (first) Object.assign(cam, { pos: [...eye], yaw, pitch });
      else cam.pos = [...eye];
    } else eye = cam.pos;
    const f = forward(yaw, pitch), r = [Math.sin(yaw), -Math.cos(yaw), 0], u = cross(r, f), aspect = canvas.width / canvas.height;
    vp = viewProjection(f, r, u, fov, aspect);

    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(...BG, 1);
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    for (const s of [programs.world, programs.line]) {
      gl.useProgram(s.p);
      gl.uniform3f(s.eye, ...eye); gl.uniformMatrix4fv(s.vp, false, vp); gl.uniform3f(s.bg, ...BG);
    }
    gl.useProgram(programs.solid.p);
    gl.uniformMatrix4fv(programs.solid.vp, false, vp);

    gl.bindVertexArray(world.vao);
    gl.useProgram(programs.world.p);
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(1, 1);
    gl.drawElements(gl.TRIANGLES, world.nt, gl.UNSIGNED_INT, 0);
    gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(programs.line.p);
    gl.uniform4f(programs.line.color, .1, .12, .14, .55);
    gl.drawElements(gl.LINES, world.nl, gl.UNSIGNED_INT, world.nt * 4);

    gl.useProgram(programs.solid.p);
    const others = people.filter(s => !(first && target.p === s.p));
    if (xray) {                                    // 先画被墙挡住的部分
      gl.depthFunc(gl.GREATER); gl.depthMask(false);
      others.forEach(s => figure(s, .22));
      gl.depthFunc(gl.LESS); gl.depthMask(true);
    }
    others.forEach(s => figure(s, 1));

    const round = V.rounds[roundIndex()], bomb = bombState(round), trails = [], shots = [];
    if (bomb && bomb.at && bomb.kind !== "pickup") {
      const at = relative([bomb.at.x, bomb.at.y, bomb.at.z + 4]), on = Math.floor((tick - bomb.tick) / 32) % 2 === 0;
      solid("box", model(at, [14, 9, 6]), [.25, .24, .2]);
      if (bomb.kind === "plant" && on) solid("ball", model(add(at, [0, 0, 6]), [3, 3, 3]), [1, .3, .25]);
    }
    for (const g of V.grenades) {
      if (g.t[0] > tick) break;
      if (tick > g.t[g.t.length - 1]) continue;
      const n = after(g.t, tick, t => t), at = i => g.xyz.slice(i * 3, i * 3 + 3);
      for (let i = Math.max(1, n - 16); i < n; i++) trails.push(...at(i - 1), ...at(i));
      const k = n < g.t.length ? (tick - g.t[n - 1]) / (g.t[n] - g.t[n - 1]) : 0, a = at(n - 1), b = n < g.t.length ? at(n) : a;
      solid("ball", model(relative(a.map((v, i) => v + (b[i] - v) * k)), [4, 4, 4]), UTILITY[g.k]);
    }
    let muzzle = false;
    for (let i = after(V.shots, tick - 5, s => s[0]); i < V.shots.length && V.shots[i][0] <= tick; i++) {
      const s = player(V.shots[i][1], V.shots[i][0]), aim = forward(s.yaw * RAD, s.pitch * RAD), from = eyeOf(s);
      const own = first && target.p === s.p;
      if (own) muzzle = true;
      const start = own ? add(add(add(from, f, 50), r, 11), u, -12) : add(from, aim, 30);
      shots.push(...start, ...add(from, aim, 2500));
    }

    // 半透明：由远到近
    gl.depthMask(false);
    let inSmoke = 0;
    const clouds = V.effects.filter(e => e[1] <= tick && e[2] >= tick).map(e => {
      const center = [e[3], e[4], e[5] + (e[0] === "smoke" ? 60 : 0)];
      return { e, center, d: Math.hypot(...relative(center)) };
    }).sort((a, b) => b.d - a.d);
    gl.useProgram(programs.solid.p);
    for (const { e: [kind, from, to], center, d } of clouds) {
      const age = (tick - from) / V.tickrate, left = (to - tick) / Math.max(1, to - from), at = relative(center);
      if (kind === "smoke") {
        const size = Math.min(1, age * 1.6 + .25), alpha = Math.min(1, (to - tick) / V.tickrate / 1.5), radius = 144 * size;
        solid("ball", model(at, [radius, radius, 95 * size]), [.68, .7, .72], .95 * alpha, 1);
        solid("ball", model(at, [radius * .7, radius * .7, 70 * size]), [.62, .64, .66], .8 * alpha, 1);
        if (Math.hypot(at[0] / radius, at[1] / radius, at[2] / (95 * size)) < 1) inSmoke = Math.max(inSmoke, alpha);
      } else if (kind === "fire") {
        for (let i = 0; i < 14; i++) {
          const a = i * 2.4, q = 32 * Math.sqrt(i) * Math.min(1, age + .3), h = 22 + 14 * Math.sin(tick / 5 + i * 1.7);
          solid("ball", model(add(at, [Math.cos(a) * q, Math.sin(a) * q, h / 3]), [20, 20, h]), i % 3 ? [.95, .42, .12] : [1, .72, .25], .55, 1);
        }
      } else {
        const radius = (kind === "he" ? 170 : 70) * (1.15 - left * .8);
        solid("ball", model(at, [radius, radius, radius]), kind === "he" ? [.95, .5, .22] : [1, 1, .92], left * .85, 1);
      }
    }
    lines(trails, [1, 1, 1], .6);
    lines(shots, [1, .9, .6], .55);
    gl.depthMask(true);

    if (first && !target.dead && !target.state.scoped) {           // 手里的武器：一个简单的示意方块
      gl.clear(gl.DEPTH_BUFFER_BIT);
      gl.useProgram(programs.solid.p);
      const hand = add(add(f.map(v => v * 36), r, 11), u, -12);
      const gun = /knife|刀|Dagger|Bayonet|Karambit/i.test(target.state.weapon) ? [11, .7, 1.8] : [22, 1.6, 2.6];
      solid("box", model(hand, gun, yaw, pitch), [.2, .22, .25]);
      solid("box", model(add(add(hand, u, -2.4), f, -5), [3.4, 1.3, 3.6], yaw, pitch), TEAM[target.state.side].map(c => c * .7));
      if (muzzle) solid("ball", model(add(hand, f, 13), [2.4, 1.8, 1.8], yaw, pitch), [1, .85, .45], .9);
    }
    overlay(target, others, first, xray, inSmoke);
  }

  function overlay(target, others, first, xray, inSmoke) {
    const d = V.export || devicePixelRatio, w = over.width, h = over.height;
    o.clearRect(0, 0, w, h);
    if (inSmoke) { o.fillStyle = `rgba(160,166,170,${.94 * inSmoke})`; o.fillRect(0, 0, w, h); }
    if (xray) {
      o.textAlign = "center";
      o.font = `600 ${12 * d}px "Segoe UI","Microsoft YaHei UI",sans-serif`;
      for (const s of others) {
        const q = relative([s.x, s.y, s.z + 80 - 18 * s.duck]);
        const c = [0, 1, 3].map(i => vp[i] * q[0] + vp[4 + i] * q[1] + vp[8 + i] * q[2] + vp[12 + i]);
        if (c[2] < 5) continue;
        const x = (c[0] / c[2] + 1) / 2 * w, y = (1 - c[1] / c[2]) / 2 * h;
        if ($("names").checked) {
          o.lineWidth = 3 * d; o.strokeStyle = "rgba(14,16,18,.8)"; o.fillStyle = COLOR[s.side];
          o.strokeText(V.players[s.p].name, x, y - 5 * d); o.fillText(V.players[s.p].name, x, y - 5 * d);
        }
        o.fillStyle = "rgba(14,16,18,.8)"; o.fillRect(x - 17 * d, y, 34 * d, 4 * d);
        o.fillStyle = COLOR[s.side]; o.fillRect(x - 16 * d, y + d, 32 * d * s.hp / 100, 2 * d);
      }
    }
    if (!first) return;
    const x = w / 2, y = h / 2, bar = (a, b, c, e) => o.fillRect(x + a * d, y + b * d, c * d, e * d);
    if (target.state.scoped && !target.dead) {
      o.fillStyle = "rgba(10,12,14,.96)";
      o.beginPath(); o.rect(0, 0, w, h); o.arc(x, y, h * .46, 0, 7, true); o.fill();
      o.fillRect(x - d / 2, 0, d, h); o.fillRect(0, y - d / 2, w, d);
    } else {
      o.fillStyle = "#8ff0b0";
      bar(-10, -1, 6, 2); bar(4, -1, 6, 2); bar(-1, -10, 2, 6); bar(-1, 4, 2, 6);
    }
    const blind = blindLeft(target.p);
    if (blind > 0) { o.fillStyle = `rgba(255,255,255,${Math.min(1, blind / 1.6)})`; o.fillRect(0, 0, w, h); }
    if (target.dead) { o.fillStyle = "rgba(60,16,14,.45)"; o.fillRect(0, 0, w, h); }
  }

  return { load, render, move, look, wheel, watched, enter, held, canvas, over };
})();
