/* Shared tools for the film: easing, a camera path whose joins never stop dead, canvas text, the stage. */
/** The film comes in two shapes from one set of scenes: 16:9, and 9:16 when <html class="tall">. */
const TALL = document.documentElement.classList.contains('tall'), pick = (wide, tall) => (TALL ? tall : wide);
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, k) => a + (b - a) * k;
const E = {
  lin: (x) => x,
  in2: (x) => x * x, in3: (x) => x ** 3, in4: (x) => x ** 4,
  out2: (x) => 1 - (1 - x) ** 2, out3: (x) => 1 - (1 - x) ** 3, out4: (x) => 1 - (1 - x) ** 4,
  outExpo: (x) => (x >= 1 ? 1 : 1 - 2 ** (-10 * x)),
  io2: (x) => (x < 0.5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2),
  io3: (x) => (x < 0.5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2),
  io5: (x) => (x < 0.5 ? 16 * x ** 5 : 1 - (-2 * x + 2) ** 5 / 2),
  sine: (x) => 0.5 - Math.cos(Math.PI * x) / 2,
  back: (x) => 1 + 2.4 * (x - 1) ** 3 + 1.4 * (x - 1) ** 2,
};
/** Eased progress of t from a to b. */
const seg = (t, a, b, e = E.lin) => e(clamp((t - a) / (b - a)));
/** A damped spring from 0 to 1: `f` swings a second, `k` how fast it dies. */
const spring = (t, f = 2.2, k = 6) => (t <= 0 ? 0 : 1 - Math.exp(-k * t) * Math.cos(2 * Math.PI * f * t));
/** One hop between two heights: 0 at both ends, 1 at the top. */
const hop = (k) => 4 * k * (1 - k);

/**
 * A path through poses, each { t, ...numbers or arrays }. Joins carry speed (the last film's camera
 * stopped at every key and read as jitter); `stop: true` on a key rests there.
 */
function path(keys) {
  const flat = keys.map(({ t, stop, ...rest }) => ({ t, stop, v: Object.values(rest).flat() }));
  const shape = Object.entries(keys[0]).filter(([k]) => k !== 't' && k !== 'stop').map(([k, v]) => [k, Array.isArray(v) ? v.length : 0]);
  const slope = flat.map((k, i) => k.v.map((_, j) => {
    const a = flat[i - 1], b = flat[i + 1];
    return !a || !b || k.stop ? 0 : (b.v[j] - a.v[j]) / (b.t - a.t);
  }));
  return (t) => {
    let i = flat.findIndex((k, n) => n > 0 && t < k.t) - 1;
    if (i < 0) i = t < flat[0].t ? 0 : flat.length - 2;
    const a = flat[i], b = flat[i + 1], d = b.t - a.t, x = clamp((t - a.t) / d), x2 = x * x, x3 = x2 * x;
    const v = a.v.map((p, j) => (2 * x3 - 3 * x2 + 1) * p + (x3 - 2 * x2 + x) * d * slope[i][j] + (3 * x2 - 2 * x3) * b.v[j] + (x3 - x2) * d * slope[i + 1][j]);
    const out = {};
    let n = 0;
    for (const [k, len] of shape) { out[k] = len ? v.slice(n, n + len) : v[n]; n += len || 1; }
    return out;
  };
}

/** A canvas texture, drawn once the brand font is there. */
const FONTS = Promise.all(['400', '500', '600', '700'].map((w) => document.fonts.load(`${w} 40px Geist`, 'A₹→')));
function canvasTexture(w, h, draw) {
  const c = document.createElement('canvas');
  c.width = Math.round(w); c.height = Math.round(h);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 16;
  tex.generateMipmaps = true;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.redraw = () => { const g = c.getContext('2d'); g.clearRect(0, 0, c.width, c.height); g.textBaseline = 'alphabetic'; draw(g, c.width, c.height); tex.needsUpdate = true; };
  OM3.ready(FONTS.then(tex.redraw));
  return tex;
}
function text(g, s, x, y, { size = 40, weight = 500, color = '#09090b', align = 'left', track = -0.015 } = {}) {
  g.font = `${weight} ${size}px Geist`;
  g.letterSpacing = `${track * size}px`;
  g.textAlign = align;
  g.fillStyle = color;
  g.fillText(s, x, y);
  return g.measureText(s).width;
}
function box(g, x, y, w, h, r, fill, stroke, lw = 2) {
  g.beginPath(); g.roundRect(x, y, w, h, r);
  if (fill) { g.fillStyle = fill; g.fill(); }
  if (stroke) { g.strokeStyle = stroke; g.lineWidth = lw; g.stroke(); }
}
/** A flat plate of drawn interface, w × h units at `px` canvas pixels a unit. */
function plate(w, h, px, draw, o = {}) {
  const tex = canvasTexture(w * px, h * px, draw);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: o.opacity ?? 1, side: o.side ?? THREE.FrontSide, depthWrite: false }));
  m.userData.tex = tex;
  return m;
}
// Things the lens must not measure: glows, and drawn faces, whose clear corners would count as solid. The body behind a face is measured.
const NO_DEPTH = [];
/** A plate with a body behind it, so it has an edge and throws a shadow. */
function slab(w, h, px, draw, o = {}) {
  const g = new THREE.Group(), d = o.depth ?? 0.08;
  const body = new THREE.Mesh(roundedSlab(w, h, o.radius ?? 0.14, d), new THREE.MeshStandardMaterial({ color: o.color || '#ffffff', roughness: 0.6, envMapIntensity: 0.5, emissive: o.color ? '#000000' : '#ffffff', emissiveIntensity: 0.35 }));
  body.castShadow = true; body.receiveShadow = o.receive ?? false;
  const face = plate(w, h, px, draw);
  face.position.z = d / 2 + 0.006;
  NO_DEPTH.push(face);
  g.add(body, face);
  g.userData = { body, face };
  return g;
}
function roundedSlab(w, h, r, d) {
  const s = new THREE.Shape(), x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0);
  s.lineTo(x + w, y + h - r); s.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2);
  s.lineTo(x + r, y + h); s.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI);
  s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5);
  const b = Math.min(0.02, d / 4), geo = new THREE.ExtrudeGeometry(s, { depth: d - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelOffset: -b, bevelSegments: 3, curveSegments: 10 });
  geo.translate(0, 0, -d / 2 + b);
  return geo;
}

/** Renderer, soft-box studio, depth of field. Colours leave as written: no tone curve over the interface. */
function makeStage(canvas) {
  const [W, H] = pick([1920, 1080], [1080, 1920]);
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(1); renderer.setSize(W, H, false);
  renderer.toneMapping = THREE.NoToneMapping;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#f4f5f3');
  scene.fog = new THREE.Fog('#f4f5f3', 1e4, 2e4);
  const camera = new THREE.PerspectiveCamera(30, W / H, 0.05, 400);

  const cv = document.createElement('canvas'); cv.width = 1024; cv.height = 512;
  const g = cv.getContext('2d'), sky = g.createLinearGradient(0, 0, 0, 512);
  sky.addColorStop(0, '#cfd6d2'); sky.addColorStop(0.45, '#8b938e'); sky.addColorStop(0.54, '#3a403c'); sky.addColorStop(1, '#8d9791');
  g.fillStyle = sky; g.fillRect(0, 0, 1024, 512);
  g.filter = 'blur(7px)'; g.fillStyle = '#fff';
  [[150, 60, 210, 130], [560, 90, 90, 190], [800, 40, 170, 60], [430, 30, 60, 60]].forEach((b) => g.fillRect(...b));
  g.fillStyle = '#0b0f0d'; g.fillRect(380, 200, 120, 90); g.fillRect(700, 170, 60, 130);
  const eq = new THREE.CanvasTexture(cv); eq.mapping = THREE.EquirectangularReflectionMapping; eq.colorSpace = THREE.SRGBColorSpace;
  scene.environment = new THREE.PMREMGenerator(renderer).fromEquirectangular(eq).texture;

  const key = new THREE.DirectionalLight('#ffffff', 2);
  key.castShadow = true; key.shadow.mapSize.set(2048, 2048); key.shadow.radius = 7;
  key.shadow.bias = -0.0005; key.shadow.normalBias = 0.03;
  const rim = new THREE.DirectionalLight('#ffffff', 1);
  scene.add(key, key.target, rim, rim.target);

  const rt = new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new THREE.EffectComposer(renderer, rt);
  composer.setPixelRatio(1); composer.setSize(W, H);
  composer.addPass(new THREE.RenderPass(scene, camera));
  const bokeh = new THREE.BokehPass(scene, camera, { focus: 10, aperture: 0.001, maxblur: 0.006 });
  if (!window.REEL?.light) composer.addPass(bokeh); // `light`: drawn without a graphics card, where the lens blur is most of the work
  composer.addPass(new THREE.OutputPass());

  // three's blur lets a sharp card bleed into the soft ground beside it, a ragged halo. Here a neighbour only
  // lends its colour if it is itself blurred that far, or lies behind.
  const fs = bokeh.materialBokeh.fragmentShader;
  bokeh.materialBokeh.fragmentShader = fs.slice(0, fs.indexOf('void main()')) + `
    // nearest of a pixel and its neighbours: a card's half-covered edge pixels belong to the card. Empty ground reads a hair past 1, hence the min.
    float zAt( vec2 p ) {
      vec2 o = vec2( ${(1 / W).toFixed(8)}, ${(1 / H).toFixed(8)} );
      float d = min( min( getDepth( p + vec2( o.x, 0.0 ) ), getDepth( p - vec2( o.x, 0.0 ) ) ), min( getDepth( p + vec2( 0.0, o.y ) ), getDepth( p - vec2( 0.0, o.y ) ) ) );
      return getViewZ( min( min( d, getDepth( p ) ), 0.99999 ) );
    }
    float coc( float z ) { return min( abs( focus + z ) * aperture, maxblur ) * 0.4; }
    void main() {
      float z = zAt( vUv ), r = coc( z ), sum = 1.0;
      vec4 col = texture2D( tColor, vUv );
      if ( r > 0.0003 ) for ( int i = 1; i < 56; i ++ ) {
        float k = sqrt( float( i ) / 56.0 ), a = float( i ) * 2.39996;
        vec2 uv = vUv + vec2( cos( a ), sin( a ) * aspect ) * r * k;
        float sz = zAt( uv );
        float w = sz < z - 0.4 ? 1.0 : smoothstep( 0.5, 1.0, coc( sz ) / ( r * k ) );
        col += texture2D( tColor, uv ) * w; sum += w;
      }
      gl_FragColor = vec4( ( col / sum ).rgb, 1.0 );
    }`;
  const light = NO_DEPTH, raw = bokeh.render.bind(bokeh);
  bokeh.render = (...a) => {
    const was = light.map((m) => m.visible), bg = scene.background;
    light.forEach((m) => { m.visible = false; });
    scene.background = null; // or its colour is painted into the depth and read as a distance
    raw(...a);
    scene.background = bg; light.forEach((m, i) => { m.visible = was[i]; });
  };

  const from = new THREE.Vector3();
  return {
    W, H, renderer, scene, camera, key, rim, light,
    /** Ground, lights and lens for this instant. */
    look({ bg, fog, env = 1, keyI = 2, rimI = 1, rimC = '#ffffff', at = [0, 0, 0], dir = [4, 9, 6], span = 8, aperture = 0.0008, maxblur = 0.006, focus }) {
      scene.background.set(bg); scene.fog.color.set(bg);
      [scene.fog.near, scene.fog.far] = fog || [1e4, 2e4];
      scene.environmentIntensity = env;
      key.intensity = keyI; key.target.position.set(...at); key.position.set(...at).add(from.set(...dir));
      rim.intensity = rimI; rim.color.set(rimC); rim.target.position.set(...at); rim.position.set(...at).add(from.set(-dir[0], dir[1] * 0.5, -dir[2]));
      const c = key.shadow.camera;
      if (c.right !== span) { Object.assign(c, { left: -span, right: span, top: span, bottom: -span, near: 0.1, far: span * 8 }); c.updateProjectionMatrix(); }
      bokeh.uniforms.aperture.value = aperture; bokeh.uniforms.maxblur.value = maxblur; this.focus = focus;
    },
    pose({ p, l, fov = 30, roll = 0 }) {
      camera.position.set(...p); camera.up.set(0, 1, 0); camera.lookAt(...l); camera.rotateZ((roll * Math.PI) / 180);
      if (camera.fov !== fov) { camera.fov = fov; camera.updateProjectionMatrix(); }
      this.dist = Math.hypot(p[0] - l[0], p[1] - l[1], p[2] - l[2]);
    },
    render() { bokeh.uniforms.focus.value = this.focus ?? this.dist; composer.render(); },
  };
}
