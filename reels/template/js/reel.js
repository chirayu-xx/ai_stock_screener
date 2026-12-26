/* The reel's scenes. The bead, the hallmark and the end are the launch film's (film.js); the camera path and drawing tools are kit.js. */
// The middle nine seconds: a filing's two scenes, or the day's issues in equal turns.
const TURN = R.kind === 'ipo' ? 9 / R.ipos.length : 5, TURNS = R.kind === 'ipo' ? R.ipos.map((_, i) => 4 + i * TURN) : [4, 9];
const CUT = { hook: 0, ...Object.fromEntries(TURNS.map((t, i) => [['one', 'two', 'three', 'four'][i], t])), end: 13 };
/** The bead drops from above the frame onto p at `at`, squashes and settles. */
const drop = (t, at, p, r, h = 9) => {
  const k = seg(t, at - 0.45, at, E.in2), a = Math.max(0, t - at);
  return { p: [p[0], p[1] + h * (1 - k) + 0.5 * hop(clamp(a / 0.4)) * (a > 0 && a < 0.4), p[2]], squash: a > 0 ? 0.3 * Math.exp(-14 * a) : 0, r };
};
const M4 = new THREE.Matrix4(), V3 = new THREE.Vector3(), Q4 = new THREE.Quaternion(), S3 = new THREE.Vector3(), EU = new THREE.Euler();

/**
 * A stream of filings in the air. They keep out of the words, which sit above `top`. Few, with bold lines:
 * Instagram shows a reel at 720p and some 0.5 Mbit/s, and fine moving detail turned the whole frame to mush.
 */
function storm(n, top) {
  const rnd = OM.random(23), sheet = canvasTexture(362, 512, (g) => {
    g.fillStyle = '#fbfcfb'; g.fillRect(0, 0, 362, 512);
    g.fillStyle = '#2b2f2d'; g.fillRect(40, 48, 170, 30);
    g.fillStyle = '#c3c9c5'; for (let y = 130; y < 450; y += 62) g.fillRect(40, y, 282 - ((y * 37) % 5) * 26, 24);
  });
  const geo = new THREE.PlaneGeometry(1.55, 2.19, 10, 2), a = geo.attributes.position;
  for (let i = 0; i < a.count; i += 1) a.setZ(i, 0.16 * Math.sin((a.getX(i) / 1.55) * Math.PI + 0.5));
  geo.computeVertexNormals();
  const mesh = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ map: sheet, roughness: 0.85, side: THREE.DoubleSide, envMapIntensity: 0.75 }), n);
  mesh.frustumCulled = false; mesh.castShadow = mesh.receiveShadow = true;
  const P = [...Array(n)].map(() => ({ x: (rnd() - 0.5) * 16, y: rnd() * 18, z: -9 + rnd() * 7, v: 1.6 + rnd() * 2.2, r: [rnd() * 6.3, rnd() * 6.3, rnd() * 6.3], w: [(rnd() - 0.5) * 2.4, (rnd() - 0.5) * 2.4, (rnd() - 0.5) * 1.4] }));
  return { mesh, update(t) {
    P.forEach((q, i) => {
      const y = top - ((q.y + q.v * t) % 18), s = clamp((top - y) / 1.6); // born small under the words, so none pops in
      mesh.setMatrixAt(i, M4.compose(V3.set(q.x + 0.4 * Math.sin(t + i), y, q.z), Q4.setFromEuler(EU.set(q.r[0] + q.w[0] * t, q.r[1] + q.w[1] * t, q.r[2] + q.w[2] * t)), S3.setScalar(Math.max(s, 0.0001))));
    });
    mesh.instanceMatrix.needsUpdate = true;
  } };
}

/** The real page: a slab with the filing's own first page on it, and a marker over the quoted words. */
const PW = 5.3;
function makePage() {
  const g = new THREE.Group(), [pw, ph] = R.page.size, PH = (PW * ph) / pw, u = PW / pw;
  const body = new THREE.Mesh(roundedSlab(PW, PH, 0.05, 0.06), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.7, emissive: '#ffffff', emissiveIntensity: 0.3 }));
  body.castShadow = true;
  const mat = new THREE.MeshBasicMaterial({ color: '#ffffff' });
  OM3.ready(new THREE.TextureLoader().loadAsync('assets/page.png').then((tex) => { tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 16; mat.map = tex; mat.needsUpdate = true; }));
  const face = new THREE.Mesh(new THREE.PlaneGeometry(PW - 0.06, PH - 0.06), mat); face.position.z = 0.036;
  g.add(body, face);
  const marks = R.page.marks.map(([x, y, w, h]) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ color: R.tone ? '#fecaca' : '#86efac', transparent: true, blending: THREE.MultiplyBlending, premultipliedAlpha: true, depthWrite: false }));
    const at = { x: -PW / 2 + x * u, y: PH / 2 - (y + h / 2) * u, w: w * u, h: h * u * 1.25 };
    m.position.z = 0.045; NO_DEPTH.push(m); g.add(m);
    return { at, show(k) { m.visible = k > 0; m.scale.set(Math.max(at.w * k, 0.001), at.h, 1); m.position.x = at.x + (at.w * k) / 2; m.position.y = at.y; } };
  });
  return { group: g, marks, PH };
}

/* ---------------- filing · 0–4 · the page comes out of the storm ---------------- */
function shotFilingHook(stage, bead, page) {
  const group = new THREE.Group(), air = storm(44, 1.6); group.add(air.mesh);
  const cam = path([{ t: 0, p: [1.6, -0.4, 24], l: [0, 0, 0], fov: 30, roll: -3 }, { t: 2, p: [0.3, 0, 22.4], l: [0, 0, 0], fov: 30, roll: -0.6 }, { t: 4, p: [-0.4, 0, 21.4], l: [0, 0, 0], fov: 30, roll: 0.8 }]);
  return { group, page: true, update(t) {
    stage.look({ bg: R.tone ? DARK : GREEN, fog: [22, 40], env: 1, keyI: 1.9, rimI: 0.9, rimC: R.tone ? '#ffffff' : '#d9ffe6', dir: [-5, 9, 9], span: 9, aperture: 0.0011, maxblur: 0.008 });
    stage.pose(cam(t)); air.update(t);
    const hit = Math.max(0, t - 0.5), shake = Math.exp(-6 * hit) * Math.sin(hit * 22) * (t > 0.5), go = seg(t, 3.35, 4, E.in3);
    page.group.position.set(0.35 * Math.sin(t * 0.9) * (1 - go), -2.55 + 0.1 * Math.sin(t * 1.3) + 1.6 * go, -0.25 * shake + 14 * go);
    page.group.rotation.set(lerp(-0.42, -0.1, go) - 0.1 * shake, lerp(0.34 - 0.13 * t, 0, go), lerp(0.13 - 0.03 * t, 0, go));
    page.group.scale.setScalar(0.9); page.marks.forEach((m) => m.show(0)); page.group.updateMatrixWorld();
    const seat = new THREE.Vector3(1.75, page.PH / 2 + 0.38, 0.05).applyMatrix4(page.group.matrixWorld);
    const b = drop(t, 0.5, seat.toArray(), 0.42); bead.set(b.p, b.r, { squash: b.squash, lit: 0.35 });
  } };
}

/* ---------------- filing · 4–9 · the bead reads the line, the line stands up ---------------- */
function shotProof(stage, bead, page) {
  const group = new THREE.Group(), T = CUT.one, QH = 0.42 + R.quote.length * 0.62;
  const card = slab(5.2, QH, 220, (g, w, h) => {
    box(g, 0, 0, w, h, 40, '#ffffff'); g.font = '600 91px Geist'; g.letterSpacing = '-3.2px';
    const fit = Math.min(91, (91 * (w - 116)) / Math.max(...R.quote.map((q) => g.measureText(q).width)));
    R.quote.forEach((s, i) => text(g, s, 58, 126 + i * 136, { size: fit, weight: 600, color: i === R.quote.length - 1 ? (R.tone ? '#c62828' : GREEN) : '#18181b', track: -0.035 }));
  }, { depth: 0.12, radius: 0.18 });
  group.add(card);
  const far = path([{ t: T, p: [1.4, -0.6, 25], l: [0, -0.1, 0] }, { t: T + 1, p: [0.4, -0.2, 22.4], l: [0, 0, 0] }, { t: T + 5, p: [0, 0, 21], l: [0, 0, 0] }]);
  const [first, last] = [page.marks[0].at, page.marks[page.marks.length - 1].at];
  const left = Math.min(first.x, last.x), right = Math.max(first.x + first.w, last.x + last.w), cx = (left + right) / 2, cy = (first.y + last.y) / 2;
  const NEAR = clamp((right - left) * 3.75, 11.8, 17); // the whole quote in frame, however wide it runs
  return { group, page: true, update(t) {
    const s = t - T, land = seg(s, 0, 0.5, E.out4), zoom = seg(s, 0.95, 1.75, E.io3), read = seg(s, 1.65, 2.55, E.sine), up = spring(s - 2.7, 1.5, 5.5), c = far(t);
    stage.look({ bg: LIGHT, env: 1.05, keyI: 2, rimI: 0.8, dir: [-5, 8, 9], span: 9, aperture: 0.0005, maxblur: 0.004 });
    page.group.position.set(0, lerp(-6, -0.75, land), lerp(4, 0, land)); page.group.rotation.set(-0.06 * (1 - land), -0.1 * (1 - zoom), 0); page.group.scale.setScalar(1);
    page.group.updateMatrixWorld();
    // in until the sentence can be read on a phone, the line a little above the middle and the quote below it
    const at = new THREE.Vector3(cx, cy, 0).applyMatrix4(page.group.matrixWorld), look = [at.x, at.y - 0.5, 0], near = NEAR - 0.18 * Math.max(0, s - 1.75), mix3 = (a, b) => a.map((v, n) => lerp(v, b[n], zoom));
    const pose = { p: mix3(c.p, [look[0], look[1], near]), l: mix3(c.l, look), fov: 30, roll: 1.6 * (1 - land) };
    stage.pose(pose);
    const k = stage.dist / 21, m = page.marks[page.marks.length - 1], lines = page.marks.length;
    page.marks.forEach((q, i) => q.show(clamp(read * lines - i)));
    const on = new THREE.Vector3(m.at.x + m.at.w * clamp(read * lines - lines + 1), m.at.y, 0.2).applyMatrix4(page.group.matrixWorld), cardY = pose.l[1] - 2.0 * k;
    card.visible = up > 0.001; card.scale.set(lerp(0.45, 1, up) * k, lerp(0.1, 1, up) * k, k); card.position.set(pose.l[0], lerp(on.y, cardY, up), lerp(0.2, 0.7, up)); card.rotation.set(0, 0.1 * (1 - up), 0);
    const fall = seg(s, 1.38, 1.62, E.in2), q = hops([{ at: T, leave: T + 2.6, p: on.toArray() }, { at: T + 3.2, p: [pose.l[0] + 2.0 * k, cardY + (QH / 2 + 0.36) * k, 0.75] }], t, 0.8);
    if (s < 1.62) q[1] += 4 * (1 - fall);
    bead.set(q, s < 1.38 ? 0 : 0.34 * k, { squash: 0.28 * Math.exp(-14 * Math.max(0, s - 3.2)) * (s > 3.2), lit: 0.15 });
  } };
}

/* ---------------- filing · 9–13 · the delivery bar rolls out, month by month ---------------- */
function shotDue(stage, bead) {
  const group = new THREE.Group(), T = CUT.two, n = R.months.length - 1, GAP = 1.6, L = n * GAP, X0 = 0.55;
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(80, 80), new THREE.MeshStandardMaterial({ color: '#0a0e0c', roughness: 0.75, envMapIntensity: 0.12 })); floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; group.add(floor);
  const lines = R.months.map((s, i) => {
    const z = -i * GAP, rule = new THREE.Mesh(new THREE.PlaneGeometry(6.4, 0.03), new THREE.MeshBasicMaterial({ color: '#2f3a34' }));
    const name = label(s, 0.85, { color: '#ffffff' }); flat(name, -2.75, 0.02, z - 0.08); flat(rule, 0, 0.012, z + 0.5); group.add(rule, name); return name;
  });
  const geo = roundedSlab(1.25, 1, 0.12, 0.34); geo.rotateX(-Math.PI / 2); geo.translate(0, 0.17, -0.5);
  const bar = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: '#1c9f4c', roughness: 0.35, emissive: BRIGHT, emissiveIntensity: 0.25 })); bar.castShadow = true; bar.position.set(X0 + 0.7, 0, 0.35); group.add(bar);
  const cam = path([{ t: T, p: [-2.6, 4.2, 12], l: [0.4, 0.9, -3], fov: 34, roll: -4 }, { t: T + 1, p: [-1.4, 8, 15], l: [0.1, 0.4, -6], fov: 34, roll: -1.5 }, { t: T + 2.2, p: [-0.4, 12.2, 17], l: [0, 0, -8.5], fov: 34, roll: 0 }, { t: T + 3.1, p: [0, 13, 17], l: [0, 0, -8.7], fov: 34, roll: 0 }, { t: T + 4, p: [0.2, 13.2, 16.5], l: [0, 0, -8.7], fov: 34, roll: 0 }]);
  return { group, update(t) {
    const s = t - T, k = seg(s, 0.15, 2.5, (x) => lerp(E.sine(x), E.out2(x), 0.4)), len = 0.5 + k * L;
    stage.look({ bg: DARK, fog: [24, 46], env: 0.55, keyI: 1, rimI: 1.6, rimC: '#7df0a8', at: [0, 0, -4], dir: [-5, 10, 5], span: 11, aperture: 0.0007, maxblur: 0.005 });
    stage.pose(cam(t));
    bar.scale.z = len;
    lines.forEach((m, i) => { const on = seg(k * n, i - 0.3, i + 0.1); m.material.opacity = lerp(0.35, 1, on); });
    const a = Math.max(0, s - 2.5);
    bead.set([bar.position.x, 0.34 + 0.62 + 0.45 * hop(clamp(a / 0.4)) * (a < 0.4), bar.position.z - len + 0.55], 0.62, { lit: 0.7, squash: 0.2 * Math.exp(-14 * Math.max(0, a - 0.4)) * (a > 0.4) });
  } };
}

/* ---------------- filing · 9–13 · where no month is given: the day's filings, and the one the bead picks out ---------------- */
function shotOneOf(stage, bead, page) {
  const group = new THREE.Group(), T = CUT.two, air = storm(56, 2.6); group.add(air.mesh);
  const cam = path([{ t: T, p: [-1.8, -0.8, 25], l: [0, -0.6, 0], fov: 30, roll: 3 }, { t: T + 1.6, p: [-0.4, -0.3, 23], l: [0, -0.4, 0], fov: 30, roll: 0.6 }, { t: T + 4, p: [0.5, -0.2, 21.6], l: [0, -0.4, 0], fov: 30, roll: 0 }]);
  return { group, page: true, update(t) {
    const s = t - T, up = spring(s - 0.5, 1.4, 5), seat = s > 1.4;
    stage.look({ bg: DARK, fog: [20, 36], env: 0.5, keyI: 0.9, rimI: 1.4, rimC: '#7df0a8', dir: [-5, 9, 9], span: 9, aperture: 0.0011, maxblur: 0.008 });
    stage.pose(cam(t)); air.update(t + 2);
    page.group.position.set(0, lerp(-9, -2.9, up) + 0.06 * Math.sin(t * 1.3), lerp(-6, 0.6, up)); page.group.rotation.set(-0.12, 0.2 - 0.06 * s, 0.03); page.group.scale.setScalar(0.86);
    page.marks.forEach((m) => m.show(1)); page.group.updateMatrixWorld();
    const b = drop(t, T + 1.5, new THREE.Vector3(1.75, page.PH / 2 + 0.4, 0.05).applyMatrix4(page.group.matrixWorld).toArray(), s > 1.05 ? 0.42 : 0, 4);
    bead.set(b.p, b.r, { lit: 0.8, squash: seat ? b.squash : 0 });
  } };
}

/* ---------------- ipo · 0–4 · the last leaf of the calendar ---------------- */
function shotDay(stage, bead) {
  const group = new THREE.Group(), W = 4.5, H = 4.7;
  const leaf = (d) => slab(W, H, 200, (g, w, h) => {
    box(g, 0, 0, w, h, 34, '#ffffff'); g.save(); g.beginPath(); g.roundRect(0, 0, w, h, 34); g.clip(); g.fillStyle = '#18181b'; g.fillRect(0, 0, w, 190); g.restore();
    text(g, d.month, w / 2, 128, { size: 92, weight: 600, color: '#ffffff', align: 'center', track: -0.03 });
    text(g, d.day, w / 2, 650, { size: 520, weight: 700, color: d === R.today ? '#18181b' : '#a1a1aa', align: 'center', track: -0.06 });
    if (d === R.today) text(g, R.weekday, w / 2, 822, { size: 84, weight: 500, color: '#3f3f46', align: 'center' });
  }, { depth: 0.1, radius: 0.17 });
  const today = leaf(R.today), gone = R.gone.map(leaf); group.add(today, ...gone);
  const cam = path([{ t: 0, p: [2.6, 0.4, 24.5], l: [0, 0, 0], fov: 30, roll: -3 }, { t: 1.6, p: [0.6, 0.2, 22.2], l: [0, 0, 0], fov: 30, roll: -0.6 }, { t: 4, p: [-1.0, 0, 20.8], l: [0, -0.1, 0], fov: 30, roll: 0.8 }]);
  return { group, update(t) {
    stage.look({ bg: GREEN, env: 1, keyI: 1.9, rimI: 0.9, rimC: '#d9ffe6', dir: [-5, 9, 9], span: 9, aperture: 0.0011, maxblur: 0.008 });
    stage.pose(cam(t));
    const a = Math.max(0, t - 1), dip = Math.exp(-5 * a) * Math.sin(a * 17) * (t > 1);
    today.position.set(0, -2.15 - 0.22 * dip, 0); today.rotation.set(0.05 * dip, -0.16 + 0.05 * t, 0.05 * dip);
    // the days that have gone are already tearing off in the first frame
    gone.forEach((m, i) => { const k = Math.max(0, t + 0.62 - 0.16 * i), side = i % 2 ? 1 : -1; m.scale.setScalar(0.62); m.position.set(side * (2.2 + 2.1 * k), (i ? 0.6 : -2.6) + 1.2 * k - 4.6 * k * k, 1.2 + 1.5 * k); m.rotation.set(-0.5 * k, side * 0.9 * k, -side * 1.25 * k); m.visible = k < 2.4; });
    today.updateMatrixWorld();
    const b = drop(t, 1, new THREE.Vector3(1.35, H / 2 + 0.44, 0).applyMatrix4(today.matrixWorld).toArray(), 0.46);
    bead.set(b.p, b.r, { squash: b.squash, lit: 0.2 });
  } };
}

/* ---------------- ipo · 4–13 · one track, one stand per issue ---------------- */
function shotIssues(stage, bead) {
  const group = new THREE.Group(), GAP = 9, W = 5.3, H = 5.5, TOP = H - 0.35, AT = TURNS, LAST = AT.length - 1;
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(120, 80), new THREE.MeshStandardMaterial({ color: '#0a0e0c', roughness: 0.7, envMapIntensity: 0.12 })); floor.rotation.x = -Math.PI / 2; floor.position.y = -0.35; floor.receiveShadow = true; group.add(floor);
  const stands = R.ipos.map((d, i) => {
    const s = slab(W, H, 200, (g, w, h) => box(g, 0, 0, w, h, 40, '#ffffff'), { depth: 0.36, radius: 0.2 });
    const rows = [['Price band', d.band], ['One lot', d.lot, d.shares], ['Issue size', d.size]].filter(([, v]) => v).map(([k, v, small], n) => {
      const row = plate(W, 1.6, 200, (g, w, h) => {
        if (n) { g.fillStyle = '#e4e4e7'; g.fillRect(70, 0, w - 140, 3); }
        text(g, k, 70, 98, { size: 62, weight: 500, color: '#52525b' });
        text(g, v, 66, 244, { size: 158, weight: 600, color: k === 'One lot' ? GREEN : '#18181b', track: -0.045 });
        if (small) text(g, small, w - 70, 98, { size: 62, weight: 500, color: '#52525b', align: 'right' });
      });
      row.position.set(0, H / 2 - 1.08 - n * 1.68, 0.2); NO_DEPTH.push(row); s.add(row); return row;
    });
    s.position.set(i * GAP, H / 2 - 0.35, 0); group.add(s); return { s, rows };
  });
  const REST = TURN - 0.9, DRIFT = 0.735 / REST, x0 = (i) => i * GAP - 0.35, x1 = (i) => x0(i) + DRIFT * REST;
  const camX = (t) => {
    const i = clamp(AT.filter((a) => t >= a + TURN - 0.45).length, 0, LAST), a = AT[i] + 0.45;
    if (t >= a || !i) return x0(i) + DRIFT * (t - a);
    const d = 0.9, x = (t - a + d) / d, x2 = x * x, x3 = x2 * x; // Hermite, leaving and arriving at the drift's speed
    return (2 * x3 - 3 * x2 + 1) * x1(i - 1) + (x3 - 2 * x2 + x) * d * DRIFT + (3 * x2 - 2 * x3) * x0(i) + (x3 - x2) * d * DRIFT;
  };
  const cam = (t) => { const k = 1 - seg(t, AT[0], AT[0] + 1, E.out3), x = camX(t); return { p: [x + 1.6 * k, 3.4, 21.6 + 4 * k], l: [x, 3.5, 0], fov: 30, roll: -2 * k }; };
  return { group, update(t) {
    const c = cam(t), i = AT.filter((a) => t >= a - 0.2).length - 1;
    stage.look({ bg: DARK, fog: [26, 48], env: 0.7, keyI: 1.4, rimI: 0.9, rimC: '#7df0a8', at: [c.l[0], 1, 0], dir: [-5, 9, 9], span: 9, aperture: 0.0008, maxblur: 0.006 });
    stage.pose(c);
    stands.forEach(({ s, rows }, n) => {
      const a = Math.max(0, t - AT[n] - 0.5), dip = Math.exp(-6 * a) * Math.sin(a * 20) * (t > AT[n] + 0.5);
      s.rotation.set(0.03 * dip, 0.1 - 0.05 * clamp(t - AT[n], -1, 3), 0); s.position.y = H / 2 - 0.35 - 0.12 * dip;
      rows.forEach((r, j) => { const k = j ? seg(t, AT[n] + 0.1 + j * 0.25, AT[n] + 0.5 + j * 0.25, E.outExpo) : 1; r.visible = k > 0; r.material.opacity = k; r.position.x = 0.9 * (1 - k); });
    });
    const spot = (n) => [n * GAP + 1.7, TOP + 0.4, 0];
    const p = t < AT[0] + 0.5 ? drop(t, AT[0] + 0.5, spot(0), 0.42).p : hops(AT.map((a, n) => ({ at: a + 0.5, leave: a + TURN - 0.2, p: spot(n) })), t, 2.2);
    const since = Math.max(0, t - AT[clamp(i, 0, LAST)] - 0.5);
    bead.set(p, 0.42, { lit: 0.6, squash: 0.28 * Math.exp(-14 * since) * (since > 0) });
  } };
}
