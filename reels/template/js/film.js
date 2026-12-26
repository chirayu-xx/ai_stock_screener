/* What the reels take from the launch film: the bead, the hallmark, the floor and the end. */
const INK = '#18181b', LIGHT = '#f4f5f3', DARK = '#0b0f0d', GREEN = '#15803d', BRIGHT = '#22c55e';
const colA = new THREE.Color(), colB = new THREE.Color();
const mix = (a, b, k) => `#${colA.set(a).lerp(colB.set(b), clamp(k)).getHexString()}`;
/** Where a body is, given its landings [{ at, p, leave }]: it rests, then arcs `h` high to the next one. */
function hops(list, t, h = 1) {
  let i = list.findIndex((s, n) => n > 0 && t < s.at) - 1;
  if (i < 0) return t < list[0].at ? list[0].p.slice() : list[list.length - 1].p.slice();
  const a = list[i], b = list[i + 1], k = clamp((t - (a.leave ?? a.at)) / (b.at - (a.leave ?? a.at)));
  return [lerp(a.p[0], b.p[0], k), lerp(a.p[1], b.p[1], k) + (b.h ?? h) * hop(k), lerp(a.p[2], b.p[2], k)];
}
function makeBead(stage) {
  const mat = new THREE.MeshPhysicalMaterial({ color: GREEN, roughness: 0.16, clearcoat: 1, clearcoatRoughness: 0.04, envMapIntensity: 1.15 });
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 96, 64), mat);
  mesh.castShadow = true;
  const halo = canvasTexture(256, 256, (g) => {
    const r = g.createRadialGradient(128, 128, 0, 128, 128, 128);
    for (let i = 0; i <= 12; i += 1) r.addColorStop(i / 12, `rgba(34,197,94,${(0.8 * (1 - i / 12) ** 3).toFixed(4)})`);
    g.fillStyle = r; g.fillRect(0, 0, 256, 256);
  });
  const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: halo, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
  glow.scale.setScalar(7);
  stage.light.push(glow);
  const lamp = new THREE.PointLight(BRIGHT, 0, 14, 1.6);
  const bead = new THREE.Group();
  bead.add(mesh, glow, lamp);
  stage.scene.add(bead);
  return {
    group: bead, mesh, mat,
    /** p: centre, r: radius, lit 0–1: how much it shines of itself, squash: flattened by a landing. */
    set(p, r, { lit = 0, squash = 0, shadow = true, color = GREEN } = {}) {
      bead.visible = r > 0.001;
      bead.position.set(...p); bead.scale.setScalar(Math.max(r, 0.001));
      mesh.scale.set(1 + squash * 0.5, 1 - squash, 1 + squash * 0.5);
      mesh.castShadow = shadow;
      mat.color.set(color); mat.emissive.set(BRIGHT); mat.emissiveIntensity = 0.35 * lit;
      glow.material.opacity = 0.55 * lit; glow.visible = lit > 0.01;
      lamp.intensity = 26 * lit; lamp.distance = 16;
    },
  };
}
const SEAT = [1.4, 1.4, 0], SEAT_R = 0.7;
function makeHallmark() {
  const g = new THREE.Group();
  OM3.ready(OM3.read('assets/logo.svg', 'text').then((svg) => {
    const mark = new THREE.SVGLoader().parse(svg).paths.filter((p) => p.userData.style.fill === INK);
    const geo = new THREE.ExtrudeGeometry(mark.flatMap((p) => THREE.SVGLoader.createShapes(p)), { depth: 7, bevelEnabled: true, bevelSize: 0.32, bevelThickness: 0.32, bevelOffset: -0.32, bevelSegments: 5, curveSegments: 40 });
    geo.translate(-24, -24, -3.5); geo.scale(0.1, -0.1, 0.1);
    // the flip turned the faces inside out
    const ix = geo.index, pos = geo.attributes.position;
    if (ix) for (let i = 0; i < ix.count; i += 3) { const a = ix.getX(i); ix.setX(i, ix.getX(i + 1)); ix.setX(i + 1, a); }
    else for (const at of [pos, geo.attributes.uv]) for (let i = 0; i < at.count; i += 3) for (let c = 0; c < at.itemSize; c += 1) { const a = at.getComponent(i, c); at.setComponent(i, c, at.getComponent(i + 1, c)); at.setComponent(i + 1, c, a); }
    geo.computeVertexNormals();
    const m = new THREE.Mesh(geo, new THREE.MeshPhysicalMaterial({ color: '#101012', roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.12, envMapIntensity: 1.25 }));
    m.castShadow = m.receiveShadow = true;
    g.add(m);
  }));
  return g;
}
/** A floor that is only its shadows, so the ground stays one seamless colour. */
function shadowFloor(y, opacity = 0.2, size = 200) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(size, size), new THREE.ShadowMaterial({ color: '#0c1a12', opacity }));
  m.rotation.x = -Math.PI / 2; m.position.y = y; m.receiveShadow = true;
  return m;
}
const flat = (m, x, y, z) => { m.rotation.x = -Math.PI / 2; m.position.set(x, y, z); return m; };
/** Text on its own plate, its left edge at 0. */
function label(s, size, { color = '#f5f7f5', weight = 600, w = s.length * size * 0.62 + size, side } = {}) {
  const px = 150, m = plate(w, size * 1.5, px, (g, W, H) => text(g, s, 2, H * 0.72, { size: size * px, weight, color, track: -0.03 }), { side });
  m.geometry.translate(w / 2, 0, 0);
  return m;
}
function shotEnd(stage, bead, hallmark) {
  const group = new THREE.Group();
  group.add(shadowFloor(-2.1, 0.24));
  const cam = path(pick([
    { t: 34, p: [1.4, 1.35, 17.0], l: [1.2, 1.2, 0], fov: 32, roll: 0 },
    { t: 34.7, p: [-0.4, 1.05, 14.9], l: [-1.7, 0.5, 0], fov: 31, roll: 0 },
    { t: 35.7, p: [-1.9, 0.75, 13.7], l: [-2.95, 0.05, 0], fov: 30, roll: 0 },
    { t: 39.5, p: [-2.4, 0.7, 13.6], l: [-3.0, 0.05, 0], fov: 30, roll: 0, stop: true },
  ], [
    { t: 34, p: [0.9, 1.3, 25], l: [0.8, 1.2, 0], fov: 32, roll: 0 },
    { t: 34.5, p: [0.3, 0.8, 24.4], l: [0.2, -1.1, 0], fov: 31, roll: 0 },
    { t: 35.2, p: [-0.4, 0.5, 24.2], l: [0, -2.75, 0], fov: 30, roll: 0 },
    { t: 39.5, p: [-0.7, 0.45, 23.9], l: [0, -2.75, 0], fov: 30, roll: 0, stop: true },
  ]));
  return {
    group,
    update(t) {
      const c = cam(t), day = seg(t, 34, 34.22, E.out2), s = t - 34;
      stage.look({ bg: mix(DARK, LIGHT, day), env: lerp(0.45, 1.05, day), keyI: lerp(0.3, 2.1, day), rimI: 0.8, at: [0, 0, 0], dir: [-5, 9, 7], span: 7, aperture: 0.0011, maxblur: 0.008 });
      stage.pose(c);
      hallmark.visible = true; hallmark.position.set(0, 0, -0.32 * Math.exp(-7 * s) * Math.sin(s * 17));
      hallmark.rotation.set(-0.05 * Math.exp(-5 * s) * Math.sin(s * 15), -0.2 * E.io2(clamp(s / 2)), 0);
      hallmark.updateMatrixWorld();
      bead.set(new THREE.Vector3(...SEAT).applyMatrix4(hallmark.matrixWorld).toArray(), SEAT_R, { lit: 0.8 * (1 - seg(t, 34, 34.5)) });
    },
  };
}
