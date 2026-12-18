/* =====================================================================
   成人式・祭り — 蓝调时刻的町屋本通   (Three.js r128, 无模块依赖)
   依构图设计文档逐节实现：
     1 透视相机 1.7m 人眼高度 + 微微仰角
     2 青石板微曲本通 → 朱红大鸟居 → 石阶 → 神社本殿
     3 二层町屋（格子戸/瓦屋顶 InstancedMesh/阳台/暖帘）
     4 红白提灯长廊（CatmullRomCurve3 麻绳 + 自发光 + 暖点光）
     5 屋台（たこ焼き/りんご飴/金魚すくい/氷）、幟、注连绳+纸垂
     6 振袖少女 / 纹付羽织袴 / 摊主 / 老人孩童（鼓掌）
     7 蓝调时刻 Shader 天空、冷主光 + 暖点光、FogExp2、UnrealBloom
     8 微风摆动（灯笼/暖帘/袖摆/幟）、炊烟+细雪粒子、OrbitControls、黄昏⇄夜景
   ===================================================================== */
(function () {
  'use strict';

  /* ---------------- 启动与兜底 ---------------- */
  const QS = new URLSearchParams(location.search);
  const LITE = QS.has('lite');
  const STATIC = QS.has('static');
  const stage = document.getElementById('stage3d') || document.getElementById('stage');
  const loader = document.getElementById('loader');
  function fail(msg) {
    if (loader) loader.style.display = 'none';
    const fb = document.getElementById('fallback');
    if (fb) { fb.hidden = false; const m = document.getElementById('fbMsg'); if (m && msg) m.textContent = msg; }
  }
  if (!window.THREE) { fail('未能加载 three.min.js，请确认 js/ 目录与本页面在同一文件夹。'); return; }

  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance', preserveDrawingBuffer: QS.has('shot') });
  } catch (e) { fail('当前浏览器无法创建 WebGL 上下文。'); return; }

  renderer.setPixelRatio(LITE ? 0.5 : Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.shadowMap.enabled = !LITE;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  if (THREE.sRGBEncoding !== undefined) renderer.outputEncoding = THREE.sRGBEncoding;
  if (THREE.ACESFilmicToneMapping !== undefined) {
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.12;
  }
  stage.appendChild(renderer.domElement);

  /* ---------------- 场景 / 相机 / 控制 ---------------- */
  const scene = new THREE.Scene();
  const FOG_DAY = 0x1b1734, FOG_NIGHT = 0x0c0a1a;
  scene.fog = new THREE.FogExp2(FOG_DAY, 0.013);

  const camera = new THREE.PerspectiveCamera(58, 1, 0.1, 420);
  camera.position.set(0.4, 1.7, 15.4);

  const controls = new THREE.OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 3.3, -6.5);
  controls.enableDamping = true;
  controls.dampingFactor = 0.07;
  controls.maxPolarAngle = 1.52;
  controls.minDistance = 1.1;
  controls.maxDistance = 48;
  controls.rotateSpeed = 0.55;
  controls.zoomSpeed = 0.85;
  controls.panSpeed = 0.7;

  const clock = new THREE.Clock();
  const swayList = [];      // { obj, axis, base, amp, speed, phase }
  const glowMats = [];      // 夜景时增强自发光 { mat, day, night }
  const warmLights = [];    // 暖色点光（带闪烁） { light, base, phase }
  const clickTweens = [];   // 预留

  /* ---------------- 通用小工具 ---------------- */
  function stdMat(color, rough, metal, extra) {
    return new THREE.MeshStandardMaterial(Object.assign({
      color: color,
      roughness: rough === undefined ? 0.82 : rough,
      metalness: metal || 0
    }, extra || {}));
  }
  function lambert(color, extra) {
    return new THREE.MeshLambertMaterial(Object.assign({ color: color }, extra || {}));
  }
  function mesh(parent, geo, mat, x, y, z, cast) {
    const m = new THREE.Mesh(geo, mat);
    m.position.set(x || 0, y || 0, z || 0);
    if (cast !== false) m.castShadow = true;
    parent.add(m);
    return m;
  }
  function rnd(a, b) { return a + Math.random() * (b - a); }
  function lighten(hex, k) {
    const c = new THREE.Color(hex);
    c.lerp(new THREE.Color(0xffffff), k);
    return c;
  }
  function addSway(obj, axis, amp, speed, phase, base) {
    swayList.push({ obj, axis, amp, base: base || 0, speed: speed || 1, phase: phase === undefined ? Math.random() * 6.28 : phase });
  }

  const JP_FONT = '"Yu Mincho","Yu Gothic","MS Mincho","MS Gothic","Hiragino Mincho ProN","Noto Serif CJK JP","SimSun",serif';

  function canvasTex(w, h, draw, linear) {
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    draw(c.getContext('2d'), w, h);
    const t = new THREE.CanvasTexture(c);
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    if (!linear && THREE.sRGBEncoding !== undefined) t.encoding = THREE.sRGBEncoding;
    t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy ? renderer.capabilities.getMaxAnisotropy() : 1);
    return t;
  }
  function roundRect(g, x, y, w, h, r) {
    g.beginPath();
    g.moveTo(x + r, y); g.lineTo(x + w - r, y); g.quadraticCurveTo(x + w, y, x + w, y + r);
    g.lineTo(x + w, y + h - r); g.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    g.lineTo(x + r, y + h); g.quadraticCurveTo(x, y + h, x, y + h - r);
    g.lineTo(x, y + r); g.quadraticCurveTo(x, y, x + r, y); g.closePath();
  }

  /* =====================================================================
     1. 蓝调时刻天空（渐变 Shader 球 + 星点 + 地平线琥珀辉光）
     ===================================================================== */
  const skyUniforms = {
    uTop: { value: new THREE.Color(0x0b1238) },
    uMid: { value: new THREE.Color(0x2e2c66) },
    uHor: { value: new THREE.Color(0xd9814e) },
    uGlow: { value: new THREE.Color(0xff9a52) },
    uStars: { value: 1.0 }
  };
  const skyMat = new THREE.ShaderMaterial({
    side: THREE.BackSide, fog: false, depthWrite: false,
    uniforms: skyUniforms,
    vertexShader: [
      'varying vec3 vDir;',
      'void main(){ vDir = normalize(position);',
      '  gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }'
    ].join('\n'),
    fragmentShader: [
      'varying vec3 vDir;',
      'uniform vec3 uTop,uMid,uHor,uGlow; uniform float uStars;',
      'float hash(vec3 p){ p = fract(p*0.3183099 + vec3(0.11,0.17,0.13)); p *= 17.0;',
      '  return fract(p.x*p.y*p.z*(p.x+p.y+p.z)); }',
      'void main(){',
      '  vec3 d = normalize(vDir); float h = d.y;',
      '  vec3 col = mix(uMid, uTop, smoothstep(0.03, 0.62, h));',
      '  col = mix(col, uHor, smoothstep(0.20, -0.03, h) * 0.94);',
      '  vec3 sunDir = normalize(vec3(-0.12, 0.05, -1.0));',
      '  float s = max(dot(d, sunDir), 0.0);',
      '  col += uGlow * pow(s, 5.0) * 0.50 * smoothstep(0.42, -0.03, h);',
      '  col += uGlow * pow(s, 24.0) * 0.42;',
      '  if (uStars > 0.0 && h > 0.05) {',
      '    vec3 q = floor(d * 340.0);',
      '    float r = hash(q);',
      '    float star = smoothstep(0.9965, 1.0, r);',
      '    col += vec3(0.80,0.87,1.0) * star * smoothstep(0.05, 0.34, h) * uStars * 0.85;',
      '  }',
      '  gl_FragColor = vec4(col, 1.0);',
      '}'
    ].join('\n')
  });
  const sky = new THREE.Mesh(new THREE.SphereGeometry(190, 32, 24), skyMat);
  sky.frustumCulled = false;
  scene.add(sky);

  // 月亮（高空冷光盘 + 柔光）
  function radialTexture(size, stops) {
    const c = document.createElement('canvas'); c.width = c.height = size;
    const g = c.getContext('2d');
    const gr = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    stops.forEach(s => gr.addColorStop(s[0], s[1]));
    g.fillStyle = gr; g.fillRect(0, 0, size, size);
    return new THREE.CanvasTexture(c);
  }
  const TEX_MOON = radialTexture(128, [[0, 'rgba(238,244,255,1)'], [0.28, 'rgba(228,238,255,0.95)'], [0.42, 'rgba(190,208,255,0.25)'], [1, 'rgba(160,180,255,0)']]);
  const moon = new THREE.Sprite(new THREE.SpriteMaterial({ map: TEX_MOON, color: 0xdfe8ff, transparent: true, opacity: 0.95, fog: false, depthWrite: false }));
  moon.position.set(-58, 52, -120);
  moon.scale.set(17, 17, 1);
  scene.add(moon);

  /* =====================================================================
     2. 灯光：冷色主光（低角度长影） + 半球环境光 + 暖色点光
     ===================================================================== */
  const hemi = new THREE.HemisphereLight(0x6c7cb6, 0x2a211b, 0.55);
  scene.add(hemi);

  const dir = new THREE.DirectionalLight(0xa9bdee, 0.85);
  dir.position.set(-13, 9.5, 12);
  dir.target.position.set(0.5, 0, -5);
  dir.castShadow = true;
  dir.shadow.mapSize.set(LITE ? 512 : 2048, LITE ? 512 : 2048);
  dir.shadow.camera.left = -18; dir.shadow.camera.right = 18;
  dir.shadow.camera.top = 20; dir.shadow.camera.bottom = -20;
  dir.shadow.camera.near = 1; dir.shadow.camera.far = 64;
  dir.shadow.bias = -0.0008;
  dir.shadow.normalBias = 0.025;
  scene.add(dir); scene.add(dir.target);

  function addWarm(x, y, z, intensity, dist, color) {
    const p = new THREE.PointLight(color || 0xffa055, intensity, dist || 10, 2);
    p.position.set(x, y, z);
    scene.add(p);
    warmLights.push({ light: p, base: intensity, phase: Math.random() * 6.28 });
    return p;
  }

  /* =====================================================================
     3. 纹理与材质工具（青石板 / 町屋立面 / 暖帘 / 招牌 / 条纹棚 / 提灯）
     ===================================================================== */
  const TEX = {};

  // --- 青石板路面：map + roughnessMap + bumpMap（微湿反光） ---
  TEX.stoneMap = canvasTex(512, 512, (g, W, H) => {
    g.fillStyle = '#23222b'; g.fillRect(0, 0, W, H);
    const rows = 7, rh = H / rows;
    let seed = 3;
    const rndS = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (let r = 0; r < rows; r++) {
      let x = -rndS() * 60;
      while (x < W) {
        const w = 48 + rndS() * 70;
        const l = 34 + rndS() * 16;
        const hue = 218 + rndS() * 16, sat = 7 + rndS() * 6;
        g.fillStyle = 'hsl(' + hue + ',' + sat + '%,' + l + '%)';
        roundRect(g, x + 2.5, r * rh + 2.5, w - 5, rh - 5, 4); g.fill();
        // 石面斑驳
        g.fillStyle = 'rgba(255,255,255,0.045)';
        for (let k = 0; k < 5; k++) { g.beginPath(); g.arc(x + rndS() * w, r * rh + rndS() * rh, 2 + rndS() * 7, 0, 6.28); g.fill(); }
        g.fillStyle = 'rgba(0,0,0,0.10)';
        for (let k = 0; k < 3; k++) { g.beginPath(); g.arc(x + rndS() * w, r * rh + rndS() * rh, 3 + rndS() * 8, 0, 6.28); g.fill(); }
        x += w;
      }
    }
    // 湿气水渍
    for (let i = 0; i < 14; i++) {
      const gr = g.createRadialGradient(rndS() * W, rndS() * H, 0, rndS() * W, rndS() * H, 70 + rndS() * 80);
      gr.addColorStop(0, 'rgba(10,10,22,0.22)'); gr.addColorStop(1, 'rgba(10,10,22,0)');
      g.fillStyle = gr; g.fillRect(0, 0, W, H);
    }
  });
  TEX.stoneRough = canvasTex(512, 512, (g, W, H) => {
    g.fillStyle = '#8a8a8a'; g.fillRect(0, 0, W, H);     // 灰缝较粗糙
    const rows = 7, rh = H / rows;
    let seed = 11;
    const rndS = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (let r = 0; r < rows; r++) {
      let x = -rndS() * 60;
      while (x < W) {
        const w = 48 + rndS() * 70;
        const v = 70 + rndS() * 70;                      // 石面较光滑（暗=光滑）
        g.fillStyle = 'rgb(' + v + ',' + v + ',' + v + ')';
        roundRect(g, x + 2.5, r * rh + 2.5, w - 5, rh - 5, 4); g.fill();
        x += w;
      }
    }
    for (let i = 0; i < 10; i++) {                        // 水渍镜面区域
      const gr = g.createRadialGradient(rndS() * W, rndS() * H, 0, rndS() * W, rndS() * H, 60 + rndS() * 70);
      gr.addColorStop(0, 'rgba(20,20,20,0.8)'); gr.addColorStop(1, 'rgba(20,20,20,0)');
      g.fillStyle = gr; g.fillRect(0, 0, W, H);
    }
  }, true);

  // --- 町屋一层立面（格子戸 + 暖光障子 + 门洞） ---
  function drawLowerFacade(g, W, H, mode) {
    const glow = mode === 'glow';
    if (glow) { g.fillStyle = '#000'; g.fillRect(0, 0, W, H); }
    else {
      g.fillStyle = '#3b2c20'; g.fillRect(0, 0, W, H);
      for (let x = 0; x < W; x += 24) {
        g.fillStyle = 'rgba(0,0,0,' + (0.10 + 0.10 * ((x / 24) % 2)) + ')';
        g.fillRect(x, 0, 2, H);
      }
      for (let i = 0; i < 700; i++) {
        g.fillStyle = 'rgba(0,0,0,' + (Math.random() * 0.09) + ')';
        g.fillRect(Math.random() * W, Math.random() * H, 2, 6 + Math.random() * 14);
      }
      g.fillStyle = '#2a1f15'; g.fillRect(0, 0, W, 32);           // 顶梁
      g.fillStyle = 'rgba(255,214,150,0.10)'; g.fillRect(0, 32, W, 4);
      g.fillStyle = '#5f5a53'; g.fillRect(0, H - 26, W, 26);      // 石基
      g.fillStyle = 'rgba(0,0,0,0.3)'; g.fillRect(0, H - 26, W, 3);
    }
    // 两侧格子窗（障子透暖光 + 木格栅）
    function lattice(x, y, w, h) {
      if (!glow) { g.fillStyle = '#281d13'; g.fillRect(x - 8, y - 8, w + 16, h + 16); }
      const gr = g.createLinearGradient(0, y, 0, y + h);
      gr.addColorStop(0, glow ? '#ffd79e' : '#ffd39a');
      gr.addColorStop(1, glow ? '#e8964c' : '#e0934b');
      g.fillStyle = gr; g.fillRect(x, y, w, h);
      // 竖格栅
      g.fillStyle = 'rgba(18,12,8,0.92)';
      for (let i = 0; i <= w; i += 12) g.fillRect(x + i - 2, y, 4, h);
      g.fillRect(x - 4, y + h * 0.34 - 2, w + 8, 5);
      g.fillRect(x - 4, y + h * 0.68 - 2, w + 8, 5);
      if (!glow) {
        g.fillStyle = 'rgba(0,0,0,0.25)'; g.fillRect(x - 6, y - 6, w + 12, 4);
      }
    }
    lattice(28, 96, 118, 168);
    lattice(366, 96, 118, 168);
    // 窗下木板
    if (!glow) {
      g.fillStyle = '#463424'; g.fillRect(16, 272, 142, H - 272 - 30); g.fillRect(354, 272, 142, H - 272 - 30);
      g.fillStyle = 'rgba(0,0,0,0.28)';
      for (let i = 0; i < 6; i++) { g.fillRect(16, 280 + i * 15, 142, 2); g.fillRect(354, 280 + i * 15, 142, 2); }
    }
    // 中央门洞
    const dx = 172, dw = 168, dy = 78, dh = H - 30 - dy;
    if (!glow) { g.fillStyle = '#1c130c'; g.fillRect(dx - 10, dy - 10, dw + 20, dh + 10); }
    const dgr = g.createLinearGradient(0, dy, 0, dy + dh);
    dgr.addColorStop(0, glow ? '#c9834a' : '#6d4a2e');
    dgr.addColorStop(0.35, glow ? '#8c5427' : '#2a1b10');
    dgr.addColorStop(1, glow ? '#5a3010' : '#170e08');
    g.fillStyle = dgr; g.fillRect(dx, dy, dw, dh);
    // 门中缝与拉手
    g.fillStyle = glow ? 'rgba(255,214,150,0.85)' : 'rgba(0,0,0,0.6)';
    g.fillRect(dx + dw / 2 - 2, dy, 4, dh);
    g.fillStyle = 'rgba(255,200,120,0.10)';
    for (let i = 0; i < 5; i++) g.fillRect(dx + 22, dy + 30 + i * 34, dw - 44, 3);
    if (!glow) {
      g.strokeStyle = '#2e2014'; g.lineWidth = 12;
      g.strokeRect(dx - 6, dy - 6, dw + 12, dh + 8);
    }
  }
  TEX.lowerMap = canvasTex(512, 400, (g, W, H) => drawLowerFacade(g, W, H, 'map'));
  TEX.lowerGlow = canvasTex(512, 400, (g, W, H) => drawLowerFacade(g, W, H, 'glow'));
  TEX.lowerMap.repeat.set(1, 1); TEX.lowerGlow.repeat.set(1, 1);

  // --- 町屋二层立面（灰泥墙 + 障子窗） ---
  function drawUpperFacade(g, W, H, mode, plaster, wood) {
    const glow = mode === 'glow';
    if (glow) { g.fillStyle = '#000'; g.fillRect(0, 0, W, H); }
    else {
      g.fillStyle = plaster; g.fillRect(0, 0, W, H);
      for (let i = 0; i < 500; i++) {                       // 灰泥肌理
        g.fillStyle = 'rgba(' + (i % 2 ? '255,245,225' : '30,20,10') + ',' + (0.02 + Math.random() * 0.05) + ')';
        g.fillRect(Math.random() * W, Math.random() * H, 6 + Math.random() * 20, 3 + Math.random() * 8);
      }
      g.fillStyle = wood;
      g.fillRect(0, 0, 26, H); g.fillRect(W - 26, 0, 26, H); g.fillRect(0, 0, W, 20); g.fillRect(0, H - 16, W, 16);
      g.fillRect(W / 2 - 9, 0, 18, H);
      g.fillStyle = 'rgba(0,0,0,0.22)'; g.fillRect(26, 0, 4, H); g.fillRect(W - 30, 0, 4, H);
    }
    function shoji(x, y, w, h) {
      if (!glow) { g.fillStyle = '#36271a'; g.fillRect(x - 10, y - 10, w + 20, h + 20); }
      const gr = g.createLinearGradient(0, y, 0, y + h);
      gr.addColorStop(0, glow ? '#ffe4b4' : '#f6d9ac');
      gr.addColorStop(1, glow ? '#f0a85c' : '#e7b278');
      g.fillStyle = gr; g.fillRect(x, y, w, h);
      g.fillStyle = glow ? 'rgba(14,9,5,0.95)' : '#33251a';
      for (let i = 0; i <= 5; i++) g.fillRect(x + (w / 5) * i - 2, y, 4, h);
      for (let j = 0; j <= 4; j++) g.fillRect(x, y + (h / 4) * j - 2, w, 4);
      if (!glow) { g.strokeStyle = '#2b1e13'; g.lineWidth = 8; g.strokeRect(x - 4, y - 4, w + 8, h + 8); }
    }
    shoji(62, 74, 152, 168);
    shoji(298, 74, 152, 168);
    // 小欄間
    if (!glow) {
      g.fillStyle = '#4a3624'; g.fillRect(46, H - 62, W - 92, 30);
      g.fillStyle = '#2c1f14';
      for (let x = 56; x < W - 56; x += 22) g.fillRect(x, H - 58, 6, 22);
    }
  }
  TEX.upperMaps = [], TEX.upperGlows = [];
  [
    ['#c8b18d', '#4a3626'],   // 米色灰泥 + 深木
    ['#b99f7d', '#3f2e20'],   // 赭黄
    ['#a9a196', '#473628'],   // 灰白
    ['#c2a682', '#523a26']    // 暖土
  ].forEach(p => {
    TEX.upperMaps.push(canvasTex(512, 300, (g, W, H) => drawUpperFacade(g, W, H, 'map', p[0], p[1])));
    TEX.upperGlows.push(canvasTex(512, 300, (g, W, H) => drawUpperFacade(g, W, H, 'glow', p[0], p[1])));
  });

  const matLower = new THREE.MeshStandardMaterial({
    map: TEX.lowerMap, emissiveMap: TEX.lowerGlow, emissive: 0xffffff,
    emissiveIntensity: 0.72, roughness: 0.86, metalness: 0.02
  });
  glowMats.push({ mat: matLower, day: 0.72, night: 1.35 });
  const matUpper = TEX.upperMaps.map((m, i) => {
    const mat = new THREE.MeshStandardMaterial({
      map: m, emissiveMap: TEX.upperGlows[i], emissive: 0xffffff,
      emissiveIntensity: 0.62, roughness: 0.9, metalness: 0.0
    });
    glowMats.push({ mat, day: 0.62, night: 1.25 });
    return mat;
  });

  // --- 暖帘（三幅裁片，竖排家纹 + 店名） ---
  function norenTex(text, bg) {
    return canvasTex(768, 384, (g, W, H) => {
      g.fillStyle = bg; g.fillRect(0, 0, W, H);
      // 布纹
      for (let i = 0; i < 300; i++) { g.fillStyle = 'rgba(0,0,0,' + (Math.random() * 0.07) + ')'; g.fillRect(Math.random() * W, Math.random() * H, 2, 10); }
      for (let i = 0; i < 10; i++) { g.fillStyle = 'rgba(255,255,255,0.035)'; g.fillRect(i * 38 + 6, 0, 3, H); }
      // 顶部穿竿带
      g.fillStyle = 'rgba(0,0,0,0.35)'; g.fillRect(0, 0, W, 14);
      // 三幅之间的开衩线
      g.fillStyle = 'rgba(0,0,0,0.55)'; g.fillRect(W / 3 - 2, 0, 4, H); g.fillRect(W * 2 / 3 - 2, 0, 4, H);
      // 家纹（中幅上方）
      g.strokeStyle = '#f2ecdc'; g.lineWidth = 9;
      g.beginPath(); g.arc(W / 2, 108, 46, 0, 6.28); g.stroke();
      g.beginPath(); g.arc(W / 2, 108, 18, 0, 6.28); g.fillStyle = '#f2ecdc'; g.fill();
      // 墨字店名（竖排跨中幅）
      g.fillStyle = '#f2ecdc'; g.textAlign = 'center'; g.textBaseline = 'middle';
      const chars = text.split('');
      g.font = 'bold ' + (chars.length > 2 ? 78 : 96) + 'px ' + JP_FONT;
      const y0 = 205, step = chars.length > 2 ? 76 : 92;
      chars.forEach((ch, i) => g.fillText(ch, W / 2, y0 + i * step - (chars.length - 1) * step / 2 + 20));
    });
  }
  const norenMatCache = {};
  function norenMats(text, bg) {
    const key = text + '|' + bg;
    if (norenMatCache[key]) return norenMatCache[key];
    const tex = norenTex(text, bg);
    const arr = [];
    for (let i = 0; i < 3; i++) {
      const t = tex.clone(); t.needsUpdate = true;
      t.wrapS = THREE.ClampToEdgeWrapping;
      t.repeat.set(1 / 3, 1); t.offset.set(i / 3, 0);
      arr.push(new THREE.MeshLambertMaterial({ map: t, side: THREE.DoubleSide, emissive: 0x1a1208 }));
    }
    norenMatCache[key] = arr;
    return arr;
  }

  // --- 竖招牌 / 横屋台看板 ---
  function vSignTex(text) {
    return canvasTex(128, 420, (g, W, H) => {
      g.fillStyle = '#5d4326'; g.fillRect(0, 0, W, H);
      for (let i = 0; i < 40; i++) { g.fillStyle = 'rgba(0,0,0,' + Math.random() * 0.12 + ')'; g.fillRect(0, Math.random() * H, W, 2); }
      g.strokeStyle = '#2c1d10'; g.lineWidth = 8; g.strokeRect(4, 4, W - 8, H - 8);
      g.fillStyle = '#f4e8cc'; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = 'bold 80px ' + JP_FONT;
      const chars = text.split('');
      chars.forEach((ch, i) => g.fillText(ch, W / 2, H / (chars.length + 1) * (i + 1)));
    });
  }
  function signTex(text, bg, fg, w, h, fontSize) {
    w = w || 384; h = h || 150;
    return canvasTex(w, h, (g, W, H) => {
      g.fillStyle = bg; g.fillRect(0, 0, W, H);
      g.strokeStyle = fg; g.lineWidth = 6; g.strokeRect(8, 8, W - 16, H - 16);
      g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle';
      let fs = fontSize || Math.floor(H * 0.56);
      g.font = 'bold ' + fs + 'px ' + JP_FONT;
      // 自动缩字
      while (g.measureText(text).width > W - 48 && fs > 16) { fs -= 4; g.font = 'bold ' + fs + 'px ' + JP_FONT; }
      g.fillText(text, W / 2, H / 2 + 4);
    });
  }
  function signMat(tex) {
    const m = new THREE.MeshStandardMaterial({ map: tex, emissiveMap: tex, emissive: 0xffffff, emissiveIntensity: 0.32, roughness: 0.8, side: THREE.DoubleSide });
    glowMats.push({ mat: m, day: 0.32, night: 0.78 });
    return m;
  }

  // --- 提灯（ちょうちん）贴图：红 / 白，各带「祭」「成人式」字样 ---
  function lanternTex(bg, fg, text, band) {
    return canvasTex(512, 256, (g, W, H) => {
      const gr = g.createLinearGradient(0, 0, 0, H);
      gr.addColorStop(0, bg[0]); gr.addColorStop(0.5, bg[1]); gr.addColorStop(1, bg[0]);
      g.fillStyle = gr; g.fillRect(0, 0, W, H);
      // 竹骨横筋
      g.strokeStyle = 'rgba(0,0,0,0.20)'; g.lineWidth = 2;
      for (let y = 12; y < H; y += 15) { g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); }
      // 上下黑箍
      g.fillStyle = band; g.fillRect(0, 0, W, 16); g.fillRect(0, H - 16, W, 16);
      // 文字（UV 横向两处，正反可见）
      g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = 'bold 86px ' + JP_FONT;
      const chars = text.split('');
      [0.25, 0.75].forEach(u => {
        if (chars.length === 1) g.fillText(chars[0], W * u, H * 0.52);
        else {
          g.font = 'bold 56px ' + JP_FONT;
          chars.forEach((ch, i) => g.fillText(ch, W * u, H * (0.5 + (i - (chars.length - 1) / 2) * 0.30)));
        }
      });
    });
  }
  TEX.lanternRed = lanternTex(['#a8231c', '#e2452f'], '#2a0a08', '祭', '#20100c');
  TEX.lanternWhite = lanternTex(['#efe2c4', '#fff6e2'], '#b22c1e', '成人式', '#261a12');
  function lanternMat(tex, ei) {
    const m = new THREE.MeshLambertMaterial({ map: tex, emissive: 0xffffff, emissiveMap: tex, emissiveIntensity: ei });
    glowMats.push({ mat: m, day: ei, night: ei * 1.75 });
    return m;
  }
  const matLanternRed = lanternMat(TEX.lanternRed, 0.8);
  const matLanternWhite = lanternMat(TEX.lanternWhite, 0.62);

  // 柔光 / 光晕贴图
  TEX.glow = radialTexture(128, [[0, 'rgba(255,214,150,0.95)'], [0.32, 'rgba(255,160,80,0.42)'], [1, 'rgba(255,120,40,0)']]);
  TEX.snow = radialTexture(64, [[0, 'rgba(255,255,255,1)'], [0.45, 'rgba(255,255,255,0.75)'], [1, 'rgba(255,255,255,0)']]);
  TEX.steam = radialTexture(128, [[0, 'rgba(255,248,238,0.55)'], [0.5, 'rgba(255,245,232,0.22)'], [1, 'rgba(255,240,225,0)']]);
  TEX.pool = canvasTex(128, 256, (g, W, H) => {
    const gr = g.createRadialGradient(W / 2, H / 2, 4, W / 2, H / 2, H / 2);
    gr.addColorStop(0, 'rgba(255,180,105,0.85)'); gr.addColorStop(0.35, 'rgba(255,150,75,0.35)'); gr.addColorStop(1, 'rgba(255,130,60,0)');
    g.fillStyle = gr; g.fillRect(0, 0, W, H);
    // 竖向倒影条纹
    g.globalCompositeOperation = 'destination-out';
    for (let i = 0; i < 16; i++) { g.fillStyle = 'rgba(0,0,0,' + (0.12 + Math.random() * 0.2) + ')'; g.fillRect(Math.random() * W, 0, 2 + Math.random() * 4, H); }
  });

  function addGlowSprite(x, y, z, size, opacity, color, parent) {
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({
      map: TEX.glow, color: color || 0xffc27a, transparent: true, opacity: opacity === undefined ? 0.45 : opacity,
      blending: THREE.AdditiveBlending, depthWrite: false
    }));
    sp.position.set(x || 0, y || 0, z || 0);
    sp.scale.set(size, size, 1);
    (parent || scene).add(sp);
    return sp;
  }
  function addPool(x, z, w, l, opacity, color) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, l), new THREE.MeshBasicMaterial({
      map: TEX.pool, transparent: true, opacity: opacity === undefined ? 0.5 : opacity,
      color: color || 0xffb070, blending: THREE.AdditiveBlending, depthWrite: false, fog: true
    }));
    m.rotation.x = -Math.PI / 2;
    m.position.set(x, 0.045, z);
    m.renderOrder = 2;
    scene.add(m);
    return m;
  }

  /* =====================================================================
     4. 地面 + 微曲青石板本通
     ===================================================================== */
  const groundMat = stdMat(0x38342f, 0.95, 0.04);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(140, 140), groundMat);
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.025;
  ground.receiveShadow = true;
  scene.add(ground);

  const roadCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.2, 0, 19),
    new THREE.Vector3(1.0, 0, 11),
    new THREE.Vector3(-0.85, 0, 3.5),
    new THREE.Vector3(0.75, 0, -4.5),
    new THREE.Vector3(0.0, 0, -11),
    new THREE.Vector3(0.0, 0, -15.0)
  ]);
  function ribbonGeometry(curve, width, segs, vRepeat, uRepeat, y) {
    const pos = [], uv = [], idx = [];
    for (let i = 0; i <= segs; i++) {
      const t = i / segs;
      const p = curve.getPoint(t), tan = curve.getTangent(t);
      let nx = -tan.z, nz = tan.x; const L = Math.hypot(nx, nz) || 1; nx /= L; nz /= L;
      const hw = width / 2;
      pos.push(p.x + nx * hw, y, p.z + nz * hw, p.x - nx * hw, y, p.z - nz * hw);
      uv.push(0, t * vRepeat, uRepeat, t * vRepeat);
      if (i < segs) { const a = i * 2, b = a + 1, c = a + 2, d = a + 3; idx.push(a, b, c, b, d, c); }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    geo.setIndex(idx); geo.computeVertexNormals();
    return geo;
  }
  const roadMat = new THREE.MeshStandardMaterial({
    map: TEX.stoneMap, roughnessMap: TEX.stoneRough, bumpMap: TEX.stoneMap, bumpScale: 0.035,
    color: 0xb8b6c4, roughness: 0.62, metalness: 0.30
  });
  const road = new THREE.Mesh(ribbonGeometry(roadCurve, 4.9, 90, 9.5, 2.2, 0.02), roadMat);
  road.receiveShadow = true;
  scene.add(road);

  // 街道两侧的浅石边（缘石）
  const curbMat = stdMat(0x6e6a66, 0.8, 0.08);
  [-1, 1].forEach(side => {
    const pts = [];
    for (let i = 0; i <= 30; i++) {
      const t = i / 30, p = roadCurve.getPoint(t), tan = roadCurve.getTangent(t);
      let nx = -tan.z, nz = tan.x; const L = Math.hypot(nx, nz) || 1; nx /= L; nz /= L;
      pts.push(new THREE.Vector3(p.x + side * nx * 2.52, 0.055, p.z + side * nz * 2.52));
    }
    const c = new THREE.CatmullRomCurve3(pts);
    const curb = new THREE.Mesh(new THREE.TubeGeometry(c, 60, 0.09, 5, false), curbMat);
    curb.receiveShadow = true; curb.castShadow = false;
    scene.add(curb);
  });

  /* =====================================================================
     5. 町屋（二层木造：格子戸立面 / 瓦屋顶 InstancedMesh / 阳台 / 暖帘 / 招牌）
     ===================================================================== */
  const HOUSE_D = 3.4, HOUSE_W = 3.3, H1 = 2.68;
  const matHouseWood = stdMat(0x4a3828, 0.88);
  const matHouseWoodDark = stdMat(0x2e2118, 0.9);
  const matRoofBase = stdMat(0x3c424c, 0.7, 0.15);
  const matRoofTile = stdMat(0x5c6470, 0.55, 0.2);
  const matBalcony = stdMat(0x4d3b2a, 0.85);
  const matEaveTile = stdMat(0x4a515c, 0.6, 0.15);

  function buildHouse(o) {
    // 局部坐标：x 沿立面宽度，y 向上，z 朝街面（立面在 z=+d/2）
    const g = new THREE.Group();
    const w = HOUSE_W, d = HOUSE_D, h1 = H1, h2 = o.h2, rh = o.rh || 1.55;
    const topY = h1 + h2 + rh;

    // 主体木构箱（作侧墙/背墙/结构）
    const body = mesh(g, new THREE.BoxGeometry(w - 0.02, h1 + h2, d - 0.06), matHouseWood, 0, (h1 + h2) / 2, -0.03);
    body.receiveShadow = true;

    // 一层立面（贴图平面）
    const f1 = mesh(g, new THREE.PlaneGeometry(w, h1), matLower, 0, h1 / 2, d / 2 + 0.005, false);
    f1.receiveShadow = true;

    // 二层立面
    const up = mesh(g, new THREE.PlaneGeometry(w - 0.04, h2), matUpper[o.variant % matUpper.length], 0, h1 + h2 / 2, d / 2 - 0.035, false);
    up.receiveShadow = true;
    // 二层两侧木柱（层间）
    const band = mesh(g, new THREE.BoxGeometry(w + 0.04, 0.14, 0.22), matHouseWoodDark, 0, h1 + 0.03, d / 2 + 0.03);
    band.castShadow = false;

    // 二层凸出阳台 + 木栏杆
    const balD = 0.42, balW = w * 0.88;
    const bal = mesh(g, new THREE.BoxGeometry(balW, 0.08, balD), matBalcony, 0, h1 + 0.06, d / 2 + balD / 2 - 0.02);
    bal.castShadow = true;
    // 支托
    [-1, 0, 1].forEach(k => {
      mesh(g, new THREE.BoxGeometry(0.1, 0.16, balD * 0.9), matHouseWoodDark, k * balW * 0.42, h1 - 0.06, d / 2 + balD / 2 - 0.04).castShadow = false;
    });
    // 栏杆：上扶手下横档 + 立柱
    mesh(g, new THREE.BoxGeometry(balW, 0.055, 0.06), matBalcony, 0, h1 + 0.62, d / 2 + balD - 0.03);
    mesh(g, new THREE.BoxGeometry(balW, 0.04, 0.05), matBalcony, 0, h1 + 0.34, d / 2 + balD - 0.03).castShadow = false;
    const nPosts = 7;
    for (let i = 0; i < nPosts; i++) {
      const px = -balW / 2 + (balW / (nPosts - 1)) * i;
      mesh(g, new THREE.BoxGeometry(0.05, 0.56, 0.05), matBalcony, px, h1 + 0.36, d / 2 + balD - 0.03).castShadow = false;
    }
    // 阳台上的小盆栽/灯笼点缀
    if (o.planter) {
      const pm = mesh(g, new THREE.CylinderGeometry(0.11, 0.08, 0.16, 8), stdMat(0x5a4636, 0.85), o.planter, h1 + 0.18, d / 2 + balD * 0.55);
      mesh(g, new THREE.SphereGeometry(0.14, 8, 6), stdMat(0x33513a, 0.9), o.planter, h1 + 0.36, d / 2 + balD * 0.55).scale.set(1, 0.9, 1);
    }

    // 一层庇（小屋檐，带瓦）
    const hisashi = mesh(g, new THREE.BoxGeometry(w + 0.16, 0.06, 0.82), matEaveTile, 0, h1 + 0.02, d / 2 + 0.36);
    hisashi.rotation.x = 0.30;
    hisashi.castShadow = true;

    // 大屋顶（前坡 + 后坡 + 栋 + 瓦垄 InstancedMesh）
    const eaveZ = d / 2 + 0.78;
    const eaveY = h1 + h2 - 0.02;
    const slopeLen = Math.hypot(rh, eaveZ);
    const slopeAng = Math.atan2(rh, eaveZ);
    const roofGeo = new THREE.BoxGeometry(w + 0.72, 0.1, slopeLen);
    // 前坡（朝街）
    const fSlope = new THREE.Mesh(roofGeo, matRoofBase);
    fSlope.position.set(0, (topY + eaveY) / 2, eaveZ / 2);
    fSlope.rotation.x = slopeAng;
    fSlope.castShadow = true;
    g.add(fSlope);
    // 后坡
    const bSlope = new THREE.Mesh(roofGeo, matRoofBase);
    bSlope.position.set(0, (topY + eaveY) / 2, -eaveZ / 2);
    bSlope.rotation.x = -slopeAng;
    bSlope.castShadow = true;
    g.add(bSlope);
    // 栋（屋脊）与鬼瓦
    mesh(g, new THREE.BoxGeometry(w + 0.84, 0.17, 0.26), stdMat(0x31363f, 0.6, 0.2), 0, topY + 0.06, 0);
    [-1, 1].forEach(s => mesh(g, new THREE.BoxGeometry(0.16, 0.26, 0.3), stdMat(0x2c3139, 0.6, 0.2), s * (w + 0.86) / 2, topY + 0.08, 0));

    // 瓦垄：前坡 InstancedMesh（半圆柱沿坡向排布）
    const tileCount = Math.floor((w + 0.6) / 0.255);
    const tileGeo = new THREE.CylinderGeometry(0.048, 0.048, slopeLen, 6, 1);
    const tiles = new THREE.InstancedMesh(tileGeo, matRoofTile, tileCount);
    const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), eul = new THREE.Euler();
    const nrm = new THREE.Vector3(0, Math.cos(slopeAng), Math.sin(slopeAng)).multiplyScalar(0.075);
    const cY = (topY + eaveY) / 2, cZ = eaveZ / 2;
    for (let i = 0; i < tileCount; i++) {
      const x = -(w + 0.5) / 2 + 0.12 + i * ((w + 0.5 - 0.1) / (tileCount - 1));
      eul.set(slopeAng + Math.PI / 2, 0, 0);
      q.setFromEuler(eul);
      m4.compose(new THREE.Vector3(x, cY + nrm.y, cZ + nrm.z), q, new THREE.Vector3(1, 1, 1));
      tiles.setMatrixAt(i, m4);
    }
    tiles.instanceMatrix.needsUpdate = true;
    tiles.castShadow = true;
    g.add(tiles);
    // 檐口瓦当
    mesh(g, new THREE.BoxGeometry(w + 0.74, 0.09, 0.09), stdMat(0x434a55, 0.55, 0.2), 0, eaveY + 0.02, eaveZ + 0.03).castShadow = false;

    // 暖帘（三幅，可摆动）
    if (o.noren) {
      const mats = norenMats(o.noren[0], o.noren[1]);
      const stripW = 0.42, stripH = 0.62;
      for (let i = 0; i < 3; i++) {
        const pv = new THREE.Group();
        pv.position.set((i - 1) * stripW, 2.08, d / 2 + 0.17);
        const geo = new THREE.PlaneGeometry(stripW - 0.012, stripH);
        geo.translate(0, -stripH / 2, 0);     // 原点在顶边
        const m = new THREE.Mesh(geo, mats[i]);
        m.castShadow = false;
        pv.add(m);
        g.add(pv);
        addSway(pv, 'x', 0.055, 1.2 + Math.random() * 0.4, Math.random() * 6.28, 0.04);
      }
      // 暖帘竹竿
      mesh(g, new THREE.CylinderGeometry(0.022, 0.022, stripW * 3 + 0.16, 6), matHouseWoodDark, 0, 2.09, d / 2 + 0.17).rotation.z = Math.PI / 2;
    }

    // 竖招牌
    if (o.sign) {
      const sm = signMat(vSignTex(o.sign));
      const sign = mesh(g, new THREE.PlaneGeometry(0.3, 1.02), sm, -w / 2 + 0.32, 1.86, d / 2 + 0.13, false);
      sign.castShadow = false;
      mesh(g, new THREE.BoxGeometry(0.34, 0.05, 0.1), matHouseWoodDark, -w / 2 + 0.32, 2.4, d / 2 + 0.1).castShadow = false;
    }

    // 檐下注连绳（部分町屋）
    if (o.shimenawa) {
      const rope = new THREE.Mesh(new THREE.TorusGeometry(0.86, 0.05, 6, 22, Math.PI), stdMat(0xc9b26a, 0.95));
      rope.position.set(0, 2.42, d / 2 + 0.28); rope.rotation.z = Math.PI;
      g.add(rope);
      for (let i = -2; i <= 2; i++) {
        const sh = makeShide(0.13, 0.34);
        sh.position.set(i * 0.34, 2.36 - Math.cos(i * 0.6) * 0.1, d / 2 + 0.3);
        g.add(sh);
        addSway(sh, 'z', 0.10, 1.5, Math.random() * 6.28, 0);
      }
    }
    // 一层檐下暖光（照亮门口与暖帘）
    if (o.light) {
      const wp = new THREE.Vector3(o.light.x || 0, 2.25, d / 2 + 0.55);
      wp.applyAxisAngle(new THREE.Vector3(0, 1, 0), o.rotY);
      const world = new THREE.Vector3(o.px + wp.x, wp.y, o.pz + wp.z);
      addGlowSprite(world.x, world.y, world.z, 1.8, 0.34, 0xffb870);
      addPool(world.x * 0.94, world.z + 0.3, 2.6, 3.2, 0.24, 0xffa860);
    }
    return g;
  }

  // 纸垂（白紙のジグザグ）— canvas 透明贴图
  const TEX_SHIDE = (function () {
    const c = document.createElement('canvas'); c.width = 64; c.height = 160;
    const g = c.getContext('2d');
    g.fillStyle = '#f6f2e8';
    g.beginPath();
    g.moveTo(24, 0); g.lineTo(40, 0); g.lineTo(40, 34); g.lineTo(58, 42); g.lineTo(58, 62);
    g.lineTo(34, 72); g.lineTo(52, 84); g.lineTo(52, 108); g.lineTo(30, 120); g.lineTo(44, 160);
    g.lineTo(28, 160); g.lineTo(14, 118); g.lineTo(36, 104); g.lineTo(36, 88); g.lineTo(18, 78);
    g.lineTo(18, 56); g.lineTo(22, 50); g.lineTo(24, 34); g.closePath(); g.fill();
    g.fillStyle = 'rgba(0,0,0,0.10)'; g.fillRect(24, 0, 4, 160);
    const t = new THREE.CanvasTexture(c);
    if (THREE.sRGBEncoding !== undefined) t.encoding = THREE.sRGBEncoding;
    return t;
  })();
  function makeShide(w, h) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshLambertMaterial({
      map: TEX_SHIDE, transparent: true, alphaTest: 0.35, side: THREE.DoubleSide, emissive: 0x3a342a
    }));
    m.castShadow = false;
    return m;
  }

  // 左右两排町屋
  const shops = [
    ['茶屋', '#22355c'], ['酒処', '#5a2334'], ['甘味', '#22355c'], ['団子', '#5a2334'], ['呉服', '#2a3a4a'], ['花屋', '#5a2334'], ['書房', '#22355c']
  ];
  const houseZ = [12.6, 9.05, 5.5, 1.95, -1.6, -5.15, -8.7];
  const houseRowX = 5.05 + HOUSE_D / 2;   // 立面落在 |x|=5.05
  houseZ.forEach((z, i) => {
    [-1, 1].forEach(side => {
      const idx = (i + (side > 0 ? 3 : 0)) % shops.length;
      const h2 = 2.05 + ((i + (side > 0 ? 1 : 0)) % 2) * 0.28;
      const o = {
        h2: h2,
        rh: 1.45 + (i % 3) * 0.14,
        variant: (i + (side > 0 ? 2 : 0)) % 4,
        noren: shops[idx],
        sign: shops[(idx + 2) % shops.length][0],
        planter: (i % 3 === 1) ? (i % 2 ? 0.7 : -0.7) : 0,
        shimenawa: i === 3,
        rotY: side > 0 ? -Math.PI / 2 : Math.PI / 2,
        px: side * houseRowX, pz: z
      };
      if (i === 0 || i === 2) o.light = { x: 0 };
      const house = buildHouse(o);
      house.position.set(o.px, 0, z);
      house.rotation.y = o.rotY;
      scene.add(house);
    });
  });

  // 背景层叠町屋（远景天际线：更暗、无暖帘、只做体块+瓦顶）
  const matBgWall = stdMat(0x3d3348, 0.95);
  const matBgRoof = stdMat(0x2a2c3c, 0.9);
  function bgHouse(x, z, w, h, d, ry) {
    const g = new THREE.Group();
    const b = mesh(g, new THREE.BoxGeometry(w, h, d), matBgWall, 0, h / 2, 0);
    b.receiveShadow = true;
    const roof = mesh(g, new THREE.ConeGeometry(Math.max(w, d) * 0.78, h * 0.42, 4), matBgRoof, 0, h + h * 0.21, 0);
    roof.rotation.y = Math.PI / 4;
    // 暖窗
    for (let k = 0; k < 3; k++) {
      const win = mesh(g, new THREE.PlaneGeometry(0.42, 0.5), new THREE.MeshBasicMaterial({ color: 0xffc478 }), -w / 3 + k * w / 3, h * 0.45, d / 2 + 0.02, false);
      win.material.color.multiplyScalar(0.85);
    }
    g.position.set(x, 0, z); g.rotation.y = ry || 0;
    scene.add(g);
  }
  [[-10.2, 11, 3.2, 5.6, 3.4, Math.PI / 2], [-10.6, 4.5, 3.4, 6.2, 3.4, Math.PI / 2], [-10.2, -2, 3.2, 5.4, 3.4, Math.PI / 2],
   [-10.8, -8.2, 3.6, 6.0, 3.4, Math.PI / 2], [10.2, 11.6, 3.2, 5.6, 3.4, -Math.PI / 2], [10.8, 5.2, 3.4, 6.4, 3.4, -Math.PI / 2],
   [10.2, -1.2, 3.2, 5.5, 3.4, -Math.PI / 2], [10.8, -7.6, 3.4, 6.1, 3.4, -Math.PI / 2],
   [-14.5, 9, 4.2, 7.4, 4, Math.PI / 2], [14.8, 8, 4.2, 7.0, 4, -Math.PI / 2], [-15, -5, 4.2, 7.8, 4, Math.PI / 2],
   [15, -4.5, 4.2, 7.6, 4, -Math.PI / 2], [-9, -15.5, 3.6, 6.0, 3.6, Math.PI / 2], [9, -15.5, 3.6, 6.2, 3.6, -Math.PI / 2]
  ].forEach(p => bgHouse(p[0], p[1], p[2], p[3], p[4], p[5]));

  // 远处五重塔剪影（左后方天际线）
  (function pagoda() {
    const g = new THREE.Group();
    const m = matBgWall, mr = matBgRoof, gold = stdMat(0x8a7838, 0.5, 0.4);
    let y = 0, w = 3.6;
    for (let i = 0; i < 5; i++) {
      mesh(g, new THREE.BoxGeometry(w * 0.62, 1.5, w * 0.62), m, 0, y + 0.75, 0);
      const roof = mesh(g, new THREE.ConeGeometry(w * 0.92, 0.62, 4), mr, 0, y + 1.62, 0);
      roof.rotation.y = Math.PI / 4;
      y += 1.72; w *= 0.86;
    }
    mesh(g, new THREE.CylinderGeometry(0.06, 0.09, 3.2, 6), gold, 0, y + 1.1, 0);
    for (let k = 0; k < 4; k++) mesh(g, new THREE.SphereGeometry(0.14, 6, 5), gold, 0, y + 0.5 + k * 0.45, 0).castShadow = false;
    g.position.set(-22, 0, -38);
    scene.add(g);
  })();

  /* =====================================================================
     6. 视觉地标：朱红大鸟居 + 石阶 + 神社本殿 + 青苔石灯笼 + 注连绳
     ===================================================================== */
  const TORII_Z = -13.8;
  const matVermilion = stdMat(0xc73a26, 0.32, 0.12);     // 漆面光泽
  const matToriiBlack = stdMat(0x1e1b1c, 0.5, 0.2);
  const matGold = stdMat(0xc9a24a, 0.35, 0.5);

  function buildTorii() {
    const g = new THREE.Group();
    // 柱（微向内倾 1°）
    [-2.75, 2.75].forEach(x => {
      const p = new THREE.Mesh(new THREE.CylinderGeometry(0.23, 0.31, 5.5, 16), matVermilion);
      p.position.set(x, 2.75, 0); p.rotation.z = x > 0 ? 0.02 : -0.02;
      p.castShadow = true; g.add(p);
      // 龟腹（黑色柱基）
      const base = mesh(g, new THREE.CylinderGeometry(0.36, 0.42, 0.34, 16), matToriiBlack, x, 0.17, 0);
      mesh(g, new THREE.CylinderGeometry(0.44, 0.46, 0.1, 16), matToriiBlack, x, 0.05, 0);
      // 根卷
      mesh(g, new THREE.CylinderGeometry(0.33, 0.33, 0.22, 16), matToriiBlack, x, 0.45, 0).castShadow = false;
    });
    // 贯（第二横木，出头）
    mesh(g, new THREE.BoxGeometry(7.6, 0.3, 0.42), matVermilion, 0, 4.3, 0);
    // 楔
    [-2.34, 2.34].forEach(x => mesh(g, new THREE.BoxGeometry(0.16, 0.2, 0.5), matToriiBlack, x, 4.48, 0).castShadow = false);
    // 额束 + 匾额（金文字「成人式」）
    mesh(g, new THREE.BoxGeometry(0.52, 0.86, 0.16), matToriiBlack, 0, 4.98, 0);
    mesh(g, new THREE.BoxGeometry(0.58, 0.06, 0.2), matGold, 0, 5.41, 0).castShadow = false;
    mesh(g, new THREE.BoxGeometry(0.58, 0.06, 0.2), matGold, 0, 4.55, 0).castShadow = false;
    const plaqueTex = canvasTex(160, 288, (c, W, H) => {
      c.fillStyle = '#16110e'; c.fillRect(0, 0, W, H);
      c.strokeStyle = '#c9a24a'; c.lineWidth = 8; c.strokeRect(8, 8, W - 16, H - 16);
      c.fillStyle = '#e8c15e'; c.textAlign = 'center'; c.textBaseline = 'middle';
      c.font = 'bold 72px ' + JP_FONT;
      ['成', '人', '式'].forEach((ch, i) => c.fillText(ch, W / 2, 72 + i * 74));
    });
    const plaqueMat = new THREE.MeshStandardMaterial({ map: plaqueTex, emissiveMap: plaqueTex, emissive: 0xffffff, emissiveIntensity: 0.55, roughness: 0.6 });
    glowMats.push({ mat: plaqueMat, day: 0.55, night: 1.0 });
    [-1, 1].forEach(s => {
      const pl = mesh(g, new THREE.PlaneGeometry(0.44, 0.78), plaqueMat, 0, 4.98, s * 0.085, false);
      if (s < 0) pl.rotation.y = Math.PI;
    });
    // 岛木（红）与笠木（黑，两端上翘）
    mesh(g, new THREE.BoxGeometry(8.5, 0.24, 0.5), matVermilion, 0, 5.55, 0);
    mesh(g, new THREE.BoxGeometry(6.6, 0.3, 0.62), matToriiBlack, 0, 5.86, 0);
    [-1, 1].forEach(s => {
      const tip = mesh(g, new THREE.BoxGeometry(1.9, 0.3, 0.6), matToriiBlack, s * 4.12, 5.98, 0);
      tip.rotation.z = s * 0.17;
      const tip2 = mesh(g, new THREE.BoxGeometry(1.1, 0.055, 0.68), matToriiBlack, s * 4.42, 6.18, 0);
      tip2.rotation.z = s * 0.30; tip2.castShadow = false;
      const redTip = mesh(g, new THREE.BoxGeometry(1.35, 0.22, 0.5), matVermilion, s * 3.86, 5.60, 0);
      redTip.rotation.z = s * 0.13;
    });
    // 注连绳（稻草粗绳，悬于贯下）+ 纸垂
    const rope = new THREE.Mesh(new THREE.TorusGeometry(2.1, 0.095, 8, 30, Math.PI), stdMat(0xc9b26a, 0.95));
    rope.position.set(0, 4.02, 0); rope.rotation.z = Math.PI; rope.scale.y = 0.36;
    rope.castShadow = true; g.add(rope);
    // 稻草垂穗
    for (let i = -3; i <= 3; i++) {
      const x = i * 0.55;
      const yy = 4.02 - 2.1 * 0.36 * Math.sqrt(Math.max(0, 1 - Math.pow(x / 2.1, 2)));
      const tassel = mesh(g, new THREE.CylinderGeometry(0.035, 0.05, 0.26, 6), stdMat(0xb69f58, 0.95), x, yy - 0.19, 0.02).castShadow = false;
      if (i % 1 === 0 && Math.abs(i) < 3.5) {
        const sh = makeShide(0.16, 0.4);
        sh.position.set(x + 0.2, yy - 0.3, 0.04);
        g.add(sh);
        addSway(sh, 'z', 0.09, 1.4, Math.random() * 6.28, 0);
      }
    }
    // 鸟居基座暖光与光晕
    addWarm(0, 1.6, 0.9, 0.95, 11, 0xff9c58);
    addGlowSprite(-2.75, 0.7, 0.5, 2.2, 0.42, 0xff9a52);
    addGlowSprite(2.75, 0.7, 0.5, 2.2, 0.42, 0xff9a52);
    return g;
  }
  const torii = buildTorii();
  torii.position.set(0, 0, TORII_Z);
  scene.add(torii);
  addPool(0, TORII_Z + 2.4, 6.5, 6.5, 0.34);

  // 石阶（10 级）+ 两侧石墙扶手
  const STEP_N = 10, STEP_H = 0.27, STEP_T = 0.46, STEP_W0 = 6.8;
  const stepsG = new THREE.Group();
  const matStep = stdMat(0x8a857a, 0.9, 0.02);
  const matStepMoss = stdMat(0x6f7763, 0.95, 0.0);
  for (let i = 0; i < STEP_N; i++) {
    const st = mesh(stepsG, new THREE.BoxGeometry(STEP_W0 - i * 0.11, STEP_H, STEP_T + 0.02), i % 3 === 1 ? matStepMoss : matStep,
      0, STEP_H / 2 + i * STEP_H, -(STEP_T / 2) - i * STEP_T);
    st.receiveShadow = true;
  }
  const STEP_FRONT_Z = -14.6;
  stepsG.position.set(0, 0, STEP_FRONT_Z);
  scene.add(stepsG);
  const STAIR_TOP_Y = STEP_N * STEP_H, STAIR_END_Z = STEP_FRONT_Z - STEP_N * STEP_T;
  [-3.65, 3.65].forEach(x => {
    const wall = mesh(scene, new THREE.BoxGeometry(0.55, 2.4, 5.0), matStepMoss, x, 1.2, (STEP_FRONT_Z + STAIR_END_Z) / 2 - 0.1);
    wall.receiveShadow = true;
    const cap = mesh(scene, new THREE.BoxGeometry(0.72, 0.14, 5.9), matStep, x, 2.5, (STEP_FRONT_Z + STAIR_END_Z) / 2 - 0.1);
    cap.rotation.x = 0.5;
  });

  // 神社平台（石垣）
  const PLAT_TOP = STAIR_TOP_Y, PLAT_Z0 = STAIR_END_Z - 0.1, PLAT_Z1 = -30;
  const plat = mesh(scene, new THREE.BoxGeometry(12.5, PLAT_TOP, PLAT_Z0 - PLAT_Z1), matStep, 0, PLAT_TOP / 2, (PLAT_Z0 + PLAT_Z1) / 2);
  plat.receiveShadow = true;
  // 平台前缘石栏（低）
  const platEdge = mesh(scene, new THREE.BoxGeometry(12.7, 0.16, 0.34), matStepMoss, 0, PLAT_TOP + 0.08, PLAT_Z0 + 0.1).castShadow = false;

  // 神社本殿（镇守之社，铜绿屋顶 + 朱柱 + 千木）
  (function shrine() {
    const g = new THREE.Group();
    const zC = -24.2, y0 = PLAT_TOP;
    const matWoodShrine = stdMat(0x7a4a30, 0.85);
    const matWallShrine = stdMat(0xe9e0cc, 0.9);
    const matRoofShrine = stdMat(0x3d6a58, 0.55, 0.3);   // 铜葺き
    // 石基 + 木台
    mesh(g, new THREE.BoxGeometry(6.0, 0.5, 4.6), matStep, 0, y0 + 0.25, zC);
    mesh(g, new THREE.BoxGeometry(5.0, 0.2, 3.6), matWoodShrine, 0, y0 + 0.6, zC);
    // 正阶（小台阶）
    for (let i = 0; i < 3; i++) mesh(g, new THREE.BoxGeometry(1.8, 0.12, 0.34), matWoodShrine, 0, y0 + 0.14 + i * 0.16, zC + 2.05 + (2 - i) * 0.3 - 0.3);
    // 朱柱
    [[-2.1, 1.45], [2.1, 1.45], [-2.1, -1.5], [2.1, -1.5], [-0.75, 1.55], [0.75, 1.55]].forEach(p => {
      const col = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.15, 2.5, 12), matVermilion);
      col.position.set(p[0], y0 + 0.7 + 1.25 - 0.05, zC + p[1]); col.castShadow = true; g.add(col);
    });
    // 墙体（白壁）
    mesh(g, new THREE.BoxGeometry(4.0, 2.2, 2.6), matWallShrine, 0, y0 + 1.8, zC - 0.3);
    // 正面开间：暗色内殿 + 暖光帘幕
    const inner = canvasTex(256, 256, (c, W, H) => {
      const gr = c.createRadialGradient(W / 2, H * 0.62, 10, W / 2, H * 0.55, W * 0.72);
      gr.addColorStop(0, '#ffcf8a'); gr.addColorStop(0.35, '#d6853e'); gr.addColorStop(0.75, '#4a2413'); gr.addColorStop(1, '#1c0e08');
      c.fillStyle = gr; c.fillRect(0, 0, W, H);
      c.fillStyle = 'rgba(20,10,6,0.55)';
      for (let i = 0; i < 7; i++) c.fillRect(26 + i * 32, 0, 4, H);
      c.fillStyle = '#e8c15e'; c.beginPath(); c.arc(W / 2, H * 0.42, 20, 0, 6.28); c.fill();
    });
    const innerMat = new THREE.MeshStandardMaterial({ map: inner, emissiveMap: inner, emissive: 0xffffff, emissiveIntensity: 0.9, roughness: 0.9 });
    glowMats.push({ mat: innerMat, day: 0.9, night: 1.6 });
    mesh(g, new THREE.PlaneGeometry(3.6, 2.1), innerMat, 0, y0 + 1.85, zC + 1.06, false);
    // 正面格子栏
    for (let i = -4; i <= 4; i++) mesh(g, new THREE.BoxGeometry(0.045, 2.1, 0.05), matWoodShrine, i * 0.42, y0 + 1.85, zC + 1.12).castShadow = false;
    // 横梁
    mesh(g, new THREE.BoxGeometry(4.6, 0.2, 0.26), matVermilion, 0, y0 + 3.0, zC + 1.35);
    mesh(g, new THREE.BoxGeometry(4.8, 0.16, 0.22), matVermilion, 0, y0 + 2.86, zC - 1.5);
    // 屋顶（入母屋風：前后大坡 + 山墙 + 栋）
    const roofY = y0 + 3.12, rh2 = 1.75, halfD = 2.35;
    const slopeLen2 = Math.hypot(rh2, halfD), ang2 = Math.atan2(rh2, halfD);
    const rg = new THREE.BoxGeometry(6.4, 0.16, slopeLen2 + 0.25);
    const rf = new THREE.Mesh(rg, matRoofShrine); rf.position.set(0, roofY + rh2 / 2, zC + halfD / 2); rf.rotation.x = ang2; rf.castShadow = true; g.add(rf);
    const rb = new THREE.Mesh(rg, matRoofShrine); rb.position.set(0, roofY + rh2 / 2, zC - halfD / 2); rb.rotation.x = -ang2; rb.castShadow = true; g.add(rb);
    // 山墙三角（用 4 面锥压扁）
    const gable = new THREE.Mesh(new THREE.CylinderGeometry(0.01, 2.4, rh2 + 0.3, 3, 1), matWallShrine);
    gable.scale.set(1.35, 1, 0.42); gable.rotation.y = 0; gable.position.set(0, roofY + rh2 / 2 + 0.04, zC - 0.05);
    g.add(gable);
    // 栋 + 千木 + 坚鱼木
    mesh(g, new THREE.BoxGeometry(6.5, 0.2, 0.34), stdMat(0x2d4f42, 0.55, 0.3), 0, roofY + rh2 + 0.08, zC);
    [-2.75, 2.75].forEach(sx => {
      [-1, 1].forEach(dir => {
        const ch = mesh(g, new THREE.BoxGeometry(0.13, 1.5, 0.16), stdMat(0x2d4f42, 0.55, 0.3), sx, roofY + rh2 + 0.72, zC + dir * 0.02);
        ch.rotation.z = dir * 0.42; ch.rotation.x = 0;
      });
    });
    for (let i = 0; i < 4; i++) {
      const kt = mesh(g, new THREE.CylinderGeometry(0.075, 0.075, 0.95, 8), stdMat(0xd0b060, 0.7, 0.1), -1.8 + i * 1.2, roofY + rh2 + 0.26, zC);
      kt.rotation.x = Math.PI / 2;
    }
    // 注连绳 + 纸垂（正面梁下）
    const rp = new THREE.Mesh(new THREE.TorusGeometry(1.35, 0.075, 6, 22, Math.PI), stdMat(0xc9b26a, 0.95));
    rp.position.set(0, y0 + 2.86, zC + 1.42); rp.rotation.z = Math.PI; rp.scale.y = 0.4; g.add(rp);
    for (let i = -2; i <= 2; i++) {
      const sh = makeShide(0.15, 0.36);
      sh.position.set(i * 0.52, y0 + 2.62 + (Math.abs(i) === 1 ? 0.07 : 0), zC + 1.46);
      g.add(sh); addSway(sh, 'z', 0.1, 1.5, Math.random() * 6.28, 0);
    }
    // 提灯一对（神社檐下）
    [-1.45, 1.45].forEach(x => {
      const lan = new THREE.Mesh(new THREE.SphereGeometry(0.22, 12, 10), matLanternWhite);
      lan.scale.set(0.85, 1.15, 0.85); lan.position.set(x, y0 + 2.45, zC + 1.5);
      g.add(lan);
      addGlowSprite(x, y0 + 2.45, zC + 1.55, 1.3, 0.45, 0xffc27a, g);
    });
    // 神社暖光
    const wl = new THREE.PointLight(0xffa35c, 1.15, 13, 2);
    wl.position.set(0, y0 + 2.1, zC + 2.4); g.add(wl);
    warmLights.push({ light: wl, base: 1.15, phase: 1.2 });
    addGlowSprite(0, y0 + 1.8, zC + 1.7, 4.2, 0.42, 0xffb066, g);
    g.position.set(0, 0, 0);
    scene.add(g);
    addPool(0, zC + 3.6, 5.0, 4.0, 0.35);
  })();

  // 青苔石灯笼
  const ishidoroLights = [];
  function buildIshidoro(lit) {
    const g = new THREE.Group();
    const m = stdMat(0x7c8170, 0.95, 0.0);
    const moss = stdMat(0x5a6b4d, 0.98, 0.0);
    mesh(g, new THREE.CylinderGeometry(0.26, 0.34, 0.18, 8), m, 0, 0.09, 0);
    mesh(g, new THREE.CylinderGeometry(0.12, 0.15, 0.72, 8), m, 0, 0.54, 0);
    mesh(g, new THREE.CylinderGeometry(0.3, 0.22, 0.12, 8), moss, 0, 0.96, 0);
    // 火袋（四面发光窗）
    mesh(g, new THREE.BoxGeometry(0.34, 0.34, 0.34), m, 0, 1.2, 0);
    const fireMat = new THREE.MeshLambertMaterial({ color: 0xffc470, emissive: 0xffa040, emissiveIntensity: 1.1 });
    glowMats.push({ mat: fireMat, day: 1.1, night: 1.7 });
    [[0, 1.2, 0.175], [0, 1.2, -0.175], [0.175, 1.2, 0], [-0.175, 1.2, 0]].forEach((p, i) => {
      const w = mesh(g, new THREE.PlaneGeometry(0.17, 0.2), fireMat, p[0], p[1], p[2], false);
      if (i === 1) w.rotation.y = Math.PI;
      if (i === 2) w.rotation.y = Math.PI / 2;
      if (i === 3) w.rotation.y = -Math.PI / 2;
    });
    // 笠（顶盖）+ 宝珠
    const cap = mesh(g, new THREE.ConeGeometry(0.42, 0.26, 4), moss, 0, 1.5, 0);
    cap.rotation.y = Math.PI / 4;
    mesh(g, new THREE.SphereGeometry(0.075, 8, 6), m, 0, 1.7, 0);
    addGlowSprite(0, 1.2, 0, 1.15, 0.5, 0xffb060, g);
    return g;
  }
  [[-3.25, 0, TORII_Z + 0.55, true], [3.25, 0, TORII_Z + 0.55, false],
   [-2.9, PLAT_TOP, STAIR_END_Z + 0.0, false], [2.9, PLAT_TOP, STAIR_END_Z + 0.0, true]].forEach(p => {
    const l = buildIshidoro(p[3]);
    l.position.set(p[0], p[1], p[2]);
    scene.add(l);
  });
  addPool(-3.25, TORII_Z + 1.4, 1.5, 4, 0.4); addPool(3.25, TORII_Z + 1.4, 1.5, 4, 0.4);
  // 石阶中央暖光（照亮鸟居与台阶）
  addWarm(0, 1.4, STAIR_END_Z + 1.2, 0.75, 8, 0xffa358);

  // 远景山峦剪影（层叠，紫蓝夜色）
  const matMountain = new THREE.MeshLambertMaterial({ color: 0x1a1833 });
  const matMountain2 = new THREE.MeshLambertMaterial({ color: 0x14132a });
  [[-42, -70, 26, 15], [-16, -78, 30, 19], [10, -74, 22, 13], [34, -68, 26, 16], [58, -76, 24, 12],
   [-60, -60, 20, 10], [68, -58, 18, 9], [0, -95, 46, 26]].forEach((p, i) => {
    const mt = new THREE.Mesh(new THREE.ConeGeometry(p[2], p[3], 6), i === 7 ? matMountain2 : matMountain);
    mt.position.set(p[0], p[3] / 2 - 1.5, p[1]);
    mt.rotation.y = i * 0.7;
    scene.add(mt);
  });

  /* =====================================================================
     7. 漫天红白提灯长廊（CatmullRomCurve3 弧形麻绳 + 自发光提灯 + 暖点光）
     ===================================================================== */
  // 提灯轮廓（ちょうちん型：中鼓、上下收）
  const lanternGeo = (function () {
    const pts = [
      new THREE.Vector2(0.001, 0.0), new THREE.Vector2(0.085, 0.012), new THREE.Vector2(0.15, 0.06),
      new THREE.Vector2(0.178, 0.13), new THREE.Vector2(0.186, 0.19), new THREE.Vector2(0.178, 0.25),
      new THREE.Vector2(0.15, 0.32), new THREE.Vector2(0.085, 0.368), new THREE.Vector2(0.001, 0.38)
    ];
    const g = new THREE.LatheGeometry(pts, 14);
    g.translate(0, -0.48, 0);   // 顶部位于 y=-0.10（挂绳之下）
    return g;
  })();
  const lanternCapGeo = new THREE.CylinderGeometry(0.075, 0.075, 0.03, 10);
  const lanternCapMat = stdMat(0x1c1512, 0.7);
  const lanternStringMat = stdMat(0x2a231c, 0.8);
  const lanternStringGeo = new THREE.CylinderGeometry(0.006, 0.006, 0.12, 4);

  const ARC_Z = [12.3, 8.7, 5.1, 1.5, -2.1, -5.7, -9.3];
  const ARC_WARM_IDX = { 0: 1, 2: 1, 4: 1, 6: 1 };  // 其中 4 道加真实点光（其余用光晕/地面灯池）
  ARC_Z.forEach((z, ai) => {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-4.95, 4.62, z + 0.12),
      new THREE.Vector3(-2.5, 4.18, z - 0.06),
      new THREE.Vector3(0, 3.86, z + 0.06),
      new THREE.Vector3(2.5, 4.18, z - 0.06),
      new THREE.Vector3(4.95, 4.62, z + 0.12)
    ]);
    const ropeMesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 30, 0.024, 5, false), stdMat(0x3a3126, 0.95));
    ropeMesh.castShadow = false;
    scene.add(ropeMesh);
    // 端头系柱
    [-4.95, 4.95].forEach(x => mesh(scene, new THREE.CylinderGeometry(0.05, 0.05, 0.25, 6), matToriiBlack, x, 4.62, z + 0.12).castShadow = false);

    const n = 11;
    for (let i = 0; i < n; i++) {
      const t = (i + 0.5) / n;
      const p = curve.getPoint(t);
      const isRed = i % 2 === 0;
      const pivot = new THREE.Group();
      pivot.position.copy(p);
      // 挂绳
      const str = new THREE.Mesh(lanternStringGeo, lanternStringMat); str.position.y = -0.05; pivot.add(str);
      // 提灯本体
      const body = new THREE.Mesh(lanternGeo, isRed ? matLanternRed : matLanternWhite);
      body.castShadow = false;
      pivot.add(body);
      // 上下黑箍
      const capT = new THREE.Mesh(lanternCapGeo, lanternCapMat); capT.position.y = -0.115; pivot.add(capT);
      const capB = new THREE.Mesh(lanternCapGeo, lanternCapMat); capB.position.y = -0.465; pivot.add(capB);
      // 光晕
      addGlowSprite(0, -0.28, 0, isRed ? 0.85 : 0.72, isRed ? 0.36 : 0.28, isRed ? 0xff9a58 : 0xffc47e, pivot);
      scene.add(pivot);
      // 微风摆动（绕绳方向 x 轴 + 轻微 z 轴）
      addSway(pivot, 'x', 0.075, 0.9 + Math.random() * 0.6, Math.random() * 6.28, 0);
      addSway(pivot, 'z', 0.035, 0.6 + Math.random() * 0.5, Math.random() * 6.28, 0);
    }
    // 暖色点光（半数列）+ 地面倒影灯池（全部）
    if (ARC_WARM_IDX[ai]) addWarm(0, 3.05, z, 0.85, 11.5, 0xffa258);
    addPool(0, z + 0.8, 5.6, 4.2, 0.18, 0xffa868);
  });

  /* =====================================================================
     8. 街道屋台（たこ焼き・りんご飴・金魚すくい・氷）：条纹棚 / 招牌 / 炊烟
     ===================================================================== */
  const steamEmitters = [];
  const stalls = [];      // 供后文放置摊主
  const fishes = [];      // 金鱼游动动画

  function stripeTex(a, b, reps) {
    const t = canvasTex(128, 64, (g, W, H) => {
      for (let i = 0; i < 8; i++) { g.fillStyle = i % 2 ? b : a; g.fillRect(i * (W / 8), 0, W / 8 + 1, H); }
      g.fillStyle = 'rgba(0,0,0,0.10)'; g.fillRect(0, H - 8, W, 8);
    });
    t.repeat.set(reps || 1, 1);
    return t;
  }
  const STALL_DEF = {
    tako: { name: 'たこ焼き', bg: '#231a12', fg: '#f6dfa8', a: '#c0392b', b: '#f4ecdc', cloth: '#8a2a22', steam: true },
    candy: { name: 'りんご飴', bg: '#f6ead0', fg: '#b02a1c', a: '#e0a73a', b: '#f6eedc', cloth: '#5a2334', steam: false },
    kingyo: { name: '金魚すくい', bg: '#1b2b48', fg: '#f2ead8', a: '#2a5a8c', b: '#f4ecdc', cloth: '#22355c', steam: false },
    kori: { name: '氷', bg: '#2a5f8e', fg: '#ffffff', a: '#3f8cc0', b: '#f4ecdc', cloth: '#2a5f8e', steam: true }
  };
  const matStallWood = stdMat(0x6a5138, 0.88);
  const matStallWoodDk = stdMat(0x3d2d1f, 0.9);
  const matCounterTop = stdMat(0x8a6e4c, 0.8);

  const stallBackdropTex = canvasTex(256, 256, (g, W, H) => {
    const gr = g.createRadialGradient(W / 2, H * 0.55, 10, W / 2, H * 0.5, W * 0.75);
    gr.addColorStop(0, '#ffbe72'); gr.addColorStop(0.4, '#a85a2c'); gr.addColorStop(0.8, '#3a2014'); gr.addColorStop(1, '#1c100a');
    g.fillStyle = gr; g.fillRect(0, 0, W, H);
  });

  function buildYatai(typeKey, x, z, rotY, withLight) {
    const def = STALL_DEF[typeKey];
    const g = new THREE.Group();
    // 台身
    const counter = mesh(g, new THREE.BoxGeometry(1.95, 0.84, 0.8), matStallWood, 0, 0.42, 0);
    counter.receiveShadow = true;
    mesh(g, new THREE.BoxGeometry(2.06, 0.06, 0.9), matCounterTop, 0, 0.87, 0);
    // 前帘（店名竖排布）
    const cloth = canvasTex(384, 256, (c, W, H) => {
      c.fillStyle = def.cloth; c.fillRect(0, 0, W, H);
      c.fillStyle = 'rgba(255,255,255,0.08)';
      for (let i = 0; i < 10; i++) c.fillRect(i * 40 + 8, 0, 6, H);
      c.fillStyle = '#f4ecdc'; c.textAlign = 'center'; c.textBaseline = 'middle';
      c.font = 'bold 62px ' + JP_FONT;
      c.save(); c.translate(W - 46, H / 2); c.fillText('祭', 0, 0); c.restore();
      c.beginPath(); c.arc(52, 52, 30, 0, 6.28); c.strokeStyle = '#f4ecdc'; c.lineWidth = 6; c.stroke();
      c.font = 'bold 34px ' + JP_FONT; c.fillText('祭', 52, 53);
      c.font = 'bold 44px ' + JP_FONT;
      const nm = def.name;
      for (let i = 0; i < nm.length; i++) { c.save(); c.translate(W / 2, 48 + i * 0); c.restore(); }
    });
    const clothFront = mesh(g, new THREE.PlaneGeometry(1.95, 0.82), new THREE.MeshLambertMaterial({ map: cloth, emissive: 0x1c130a }), 0, 0.43, 0.405, false);
    // 立柱
    [[-0.96, 0.42], [0.96, 0.42], [-0.96, -0.4], [0.96, -0.4]].forEach(p => {
      mesh(g, new THREE.CylinderGeometry(0.035, 0.04, 2.06, 6), matStallWoodDk, p[0], 1.03, p[1]);
    });
    // 后帘（内亮 backdrop）
    const backMat = new THREE.MeshStandardMaterial({ map: stallBackdropTex, emissiveMap: stallBackdropTex, emissive: 0xffffff, emissiveIntensity: 0.75, roughness: 0.9, side: THREE.DoubleSide });
    glowMats.push({ mat: backMat, day: 0.75, night: 1.35 });
    mesh(g, new THREE.PlaneGeometry(1.9, 1.95), backMat, 0, 1.0, -0.44, false);
    // 条纹帆布棚（前低后高）+ 前檐垂帘
    const stTex = stripeTex(def.a, def.b, 4);
    const awnMat = new THREE.MeshLambertMaterial({ map: stTex, side: THREE.DoubleSide, emissive: 0x1a120c });
    const awn = mesh(g, new THREE.BoxGeometry(2.2, 0.05, 1.36), awnMat, 0, 2.06, 0.14);
    awn.rotation.x = 0.17;
    const valMat = new THREE.MeshLambertMaterial({ map: stripeTex(def.a, def.b, 1), side: THREE.DoubleSide, emissive: 0x1a120c });
    valMat.map.repeat.set(4, 1);
    const valance = mesh(g, new THREE.PlaneGeometry(2.2, 0.26), valMat, 0, 1.86, 0.79, false);
    // 招牌
    const sTex = signTex(def.name, def.bg, def.fg, 384, 150, 78);
    const sign = mesh(g, new THREE.PlaneGeometry(1.3, 0.36), signMat(sTex), 0, 1.80, 0.87, false);
    sign.rotation.x = -0.06;
    mesh(g, new THREE.BoxGeometry(1.36, 0.05, 0.04), matStallWoodDk, 0, 1.985, 0.86).castShadow = false;
    // 檐下小灯泡
    [-0.72, 0, 0.72].forEach(bx => {
      const bulb = mesh(g, new THREE.SphereGeometry(0.035, 6, 6), new THREE.MeshBasicMaterial({ color: 0xffd9a0 }), bx, 1.79, 0.72, false);
      addGlowSprite(bx, 1.79, 0.74, 0.55, 0.5, 0xffc070, g);
    });
    // 台面道具
    if (typeKey === 'tako') {
      const plate = mesh(g, new THREE.BoxGeometry(0.86, 0.07, 0.46), stdMat(0x232326, 0.5, 0.4), 0, 0.94, 0.02);
      for (let r = 0; r < 3; r++) for (let c = 0; c < 5; c++) {
        const ball = mesh(g, new THREE.SphereGeometry(0.043, 8, 6), stdMat(0x9a5f2c, 0.55), -0.3 + c * 0.15, 0.99, -0.13 + r * 0.13);
        ball.castShadow = false;
      }
      // 牙签 & 纸船
      const tray = mesh(g, new THREE.BoxGeometry(0.3, 0.05, 0.18), stdMat(0xf0e6cc, 0.8), 0.62, 0.93, 0.14);
      for (let i = 0; i < 4; i++) mesh(g, new THREE.SphereGeometry(0.036, 8, 6), stdMat(0x9a5f2c, 0.55), 0.54 + (i % 2) * 0.12, 0.97, 0.08 + Math.floor(i / 2) * 0.1).castShadow = false;
    } else if (typeKey === 'candy') {
      const rack = mesh(g, new THREE.BoxGeometry(0.78, 0.07, 0.2), stdMat(0x3a2c20, 0.8), 0, 0.93, 0.05);
      const appleMats = [stdMat(0xb01e18, 0.12, 0.15), stdMat(0xb01e18, 0.12, 0.15), stdMat(0xd63a5a, 0.14, 0.1), stdMat(0x6a9a3a, 0.16, 0.1)];
      for (let i = 0; i < 6; i++) {
        const sx = -0.46 + i * 0.185;
        mesh(g, new THREE.CylinderGeometry(0.011, 0.011, 0.34, 5), stdMat(0xe0cf9c, 0.75), sx, 1.12, 0.05).castShadow = false;
        const apple = mesh(g, new THREE.SphereGeometry(0.068, 12, 10), appleMats[i % 4], sx, 1.33, 0.05);
        apple.castShadow = false;
      }
      // 玻璃糖罐
      mesh(g, new THREE.CylinderGeometry(0.08, 0.09, 0.2, 10), stdMat(0xd8e6f0, 0.15, 0.1, { transparent: true, opacity: 0.75 }), -0.7, 1.0, -0.12);
    } else if (typeKey === 'kingyo') {
      const tub = mesh(g, new THREE.CylinderGeometry(0.44, 0.38, 0.26, 16), stdMat(0x35506a, 0.6, 0.25), 0, 0.99, 0.02);
      const water = mesh(g, new THREE.CylinderGeometry(0.41, 0.41, 0.02, 16), new THREE.MeshStandardMaterial({ color: 0x3f7fb0, roughness: 0.06, metalness: 0.5, emissive: 0x16415f, emissiveIntensity: 0.6 }), 0, 1.115, 0.02, false);
      // 金鱼（动画绕圈）
      const fishCols = [0xe8552a, 0xf08a3a, 0xe03a2a, 0xf0b03a, 0xe8552a, 0xd83a52];
      for (let i = 0; i < 6; i++) {
        const fg = new THREE.Group();
        const body = mesh(fg, new THREE.SphereGeometry(0.05, 8, 6), new THREE.MeshLambertMaterial({ color: fishCols[i], emissive: fishCols[i], emissiveIntensity: 0.35 }), 0, 0, 0, false);
        body.scale.set(1.5, 0.8, 0.7);
        const tail = mesh(fg, new THREE.ConeGeometry(0.035, 0.08, 4), stdMat(fishCols[i], 0.6), -0.09, 0, 0, false);
        tail.rotation.z = Math.PI / 2; tail.scale.set(1, 1, 0.3);
        fg.position.set(0, 1.14, 0);
        g.add(fg);
        fishes.push({ g: fg, r: 0.12 + i * 0.045, speed: 0.6 + (i % 3) * 0.25, phase: i * 1.1, sign: i % 2 ? 1 : -1 });
      }
      // 纸捞网
      mesh(g, new THREE.CylinderGeometry(0.008, 0.008, 0.3, 4), stdMat(0xd9a441, 0.6), 0.62, 1.02, 0.16).rotation.z = 0.5;
      mesh(g, new THREE.TorusGeometry(0.075, 0.012, 4, 12), stdMat(0xf2ead8, 0.8), 0.7, 1.13, 0.16).rotation.x = Math.PI / 2;
    } else if (typeKey === 'kori') {
      // 冰块 + 刨冰机 + 糖浆瓶
      mesh(g, new THREE.BoxGeometry(0.42, 0.32, 0.34), new THREE.MeshStandardMaterial({ color: 0xbfe4f2, roughness: 0.15, metalness: 0.05, transparent: true, opacity: 0.85, emissive: 0x3a7a9a, emissiveIntensity: 0.35 }), -0.42, 1.06, 0);
      const machine = mesh(g, new THREE.BoxGeometry(0.3, 0.5, 0.28), stdMat(0x3f6e9a, 0.5, 0.2), 0.25, 1.15, -0.05);
      mesh(g, new THREE.CylinderGeometry(0.1, 0.08, 0.12, 10), stdMat(0xd8e6f0, 0.3, 0.2), 0.25, 1.46, -0.05).castShadow = false;
      const bowl = mesh(g, new THREE.ConeGeometry(0.11, 0.14, 10), stdMat(0xf4f0e8, 0.7), 0.25, 0.99, 0.22);
      bowl.rotation.x = Math.PI;
      mesh(g, new THREE.SphereGeometry(0.085, 8, 6), stdMat(0xe84a5a, 0.45), 0.25, 1.06, 0.22).castShadow = false;
      [[-0.72, 0xe84a5a], [-0.62, 0x4aa85a], [-0.52, 0x4a7ae8]].forEach(b => {
        mesh(g, new THREE.CylinderGeometry(0.035, 0.04, 0.22, 8), stdMat(b[1], 0.25, 0.05, { transparent: true, opacity: 0.85 }), b[0], 1.02, 0.22).castShadow = false;
      });
    }
    // 暖光 / 光晕 / 灯池
    if (withLight) {
      const p = new THREE.PointLight(0xffa45a, 0.8, 7.5, 2);
      p.position.set(0, 1.7, 0.5); g.add(p);
      warmLights.push({ light: p, base: 0.8, phase: Math.random() * 6 });
    }
    addGlowSprite(0, 1.45, 0.5, 2.4, 0.4, 0xffb066, g);

    g.position.set(x, 0, z); g.rotation.y = rotY;
    scene.add(g);
    g.updateMatrixWorld(true);

    // 炊烟发射点（世界坐标）
    if (def.steam) {
      const wp = new THREE.Vector3(0, 1.15, 0.05).applyMatrix4(g.matrixWorld);
      steamEmitters.push({ x: wp.x, y: wp.y, z: wp.z });
    }
    // 地面灯池（世界坐标，略向街心偏移）
    const poolP = new THREE.Vector3(0, 0, 1.25).applyMatrix4(g.matrixWorld);
    addPool(poolP.x, poolP.z, 2.6, 2.2, 0.22, 0xffab62);

    stalls.push({ x, z, rotY, type: typeKey });
    return g;
  }

  // 两侧交错布置 10 间屋台（左面朝 +x：rotY=+PI/2；右面朝 -x：rotY=-PI/2）
  const stallLayout = [
    [-3.45, 11.4, 'tako', true], [3.45, 9.9, 'candy', false],
    [-3.45, 7.4, 'candy', false], [3.45, 5.6, 'kingyo', true],
    [-3.45, 2.9, 'kingyo', false], [3.45, 0.9, 'tako', true],
    [-3.45, -1.6, 'kori', false], [3.45, -3.4, 'candy', false],
    [-3.5, -6.0, 'tako', true], [3.5, -7.8, 'kingyo', false],
    [-3.55, -9.8, 'candy', false], [3.55, -11.2, 'kori', false]
  ];
  stallLayout.forEach(s => {
    buildYatai(s[2], s[0], s[1], s[0] > 0 ? -Math.PI / 2 : Math.PI / 2, s[3]);
  });

  // 幟（成人式 / 奉納 / 祭）
  function noboriTex(text, bg, fg) {
    return canvasTex(192, 560, (g, W, H) => {
      g.fillStyle = '#f6f1e4'; g.fillRect(0, 0, W, H);
      g.fillStyle = bg; g.fillRect(0, 0, 26, H); g.fillRect(W - 26, 0, 26, H);
      g.fillRect(0, 0, W, 20); g.fillRect(0, H - 20, W, 20);
      g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle';
      const chars = text.split('');
      const fs = chars.length > 2 ? 92 : 118;
      g.font = 'bold ' + fs + 'px ' + JP_FONT;
      const step = (H - 120) / chars.length;
      chars.forEach((ch, i) => g.fillText(ch, W / 2, 80 + step * (i + 0.5)));
    });
  }
  function addNobori(x, z, text, bg, fg, ry) {
    const g = new THREE.Group();
    mesh(g, new THREE.CylinderGeometry(0.032, 0.045, 3.7, 6), stdMat(0x6a5a44, 0.85), 0, 1.85, 0);
    mesh(g, new THREE.CylinderGeometry(0.022, 0.022, 0.85, 5), stdMat(0x6a5a44, 0.85), 0.42, 3.62, 0).rotation.z = Math.PI / 2;
    const tex = noboriTex(text, bg, fg);
    const mat = new THREE.MeshLambertMaterial({ map: tex, side: THREE.DoubleSide, emissive: 0xffffff, emissiveMap: tex, emissiveIntensity: 0.22 });
    glowMats.push({ mat, day: 0.22, night: 0.45 });
    const geo = new THREE.PlaneGeometry(0.78, 2.3);
    geo.translate(0.43, -1.15, 0);     // 顶边为轴，挂在横竿下
    const flag = new THREE.Mesh(geo, mat);
    flag.position.set(0, 3.6, 0);
    flag.castShadow = true;
    g.add(flag);
    addSway(flag, 'y', 0.09, 0.85 + Math.random() * 0.3, Math.random() * 6.28, 0.12);
    g.position.set(x, 0, z); g.rotation.y = ry || 0;
    scene.add(g);
  }
  addNobori(-4.35, 10.2, '成人式', '#b02a1e', '#b02a1e', 0.4);
  addNobori(4.35, 7.6, '祭', '#b02a1e', '#b02a1e', -0.3);
  addNobori(-4.4, 0.4, '奉納', '#b02a1e', '#b02a1e', 0.35);
  addNobori(4.45, -2.6, '成人式', '#b02a1e', '#b02a1e', -0.4);
  addNobori(-4.5, -11.4, '奉納', '#b02a1e', '#b02a1e', 0.3);
  addNobori(4.5, -11.6, '祭', '#b02a1e', '#b02a1e', -0.3);

  /* =====================================================================
     9. 核心人物：振袖少女 / 纹付羽织袴 / 摊主 / 老人与孩童
        （风格化低多边形，面部简笔五官；默认面朝 +z）
     ===================================================================== */
  const SKIN = 0xf6d8c0, HAIR = 0x231a17;
  const people = [];
  const clappers = [];

  function addFace(head, r) {
    const eyeMat = new THREE.MeshStandardMaterial({ color: 0x241814, roughness: 0.4 });
    const eyeGeo = new THREE.SphereGeometry(1, 8, 6);
    [-1, 1].forEach(s => {
      const e = new THREE.Mesh(eyeGeo, eyeMat);
      e.position.set(s * r * 0.37, r * 0.05, r * 0.90);
      e.scale.set(r * 0.14, r * 0.20, r * 0.09);
      head.add(e);
      const hl = new THREE.Mesh(eyeGeo, new THREE.MeshBasicMaterial({ color: 0xfff6ea }));
      hl.position.set(s * r * 0.37 + r * 0.035, r * 0.05 + r * 0.05, r * 0.965);
      hl.scale.set(r * 0.05, r * 0.05, r * 0.02);
      head.add(hl);
    });
    const blushMat = new THREE.MeshBasicMaterial({ color: 0xf2a29c, transparent: true, opacity: 0.5 });
    [-1, 1].forEach(s => {
      const b = new THREE.Mesh(eyeGeo, blushMat);
      b.position.set(s * r * 0.58, -r * 0.18, r * 0.76);
      b.scale.set(r * 0.17, r * 0.09, r * 0.03);
      head.add(b);
    });
    const mouth = new THREE.Mesh(new THREE.TorusGeometry(r * 0.16, r * 0.036, 5, 10, Math.PI), new THREE.MeshBasicMaterial({ color: 0xb6504a }));
    mouth.position.set(0, -r * 0.30, r * 0.90);
    mouth.rotation.z = Math.PI; mouth.rotation.x = 0.3;
    head.add(mouth);
  }

  // ---------- 振袖和服少女（袖口垂膝 · 羽毛披肩 · 簪 · 草履足袋） ----------
  function furisode(o) {
    o = o || {};
    const g = new THREE.Group();
    const col = o.color !== undefined ? o.color : 0xc0392b;
    const fab = stdMat(col, 0.68);
    const lining = stdMat(o.lining !== undefined ? o.lining : lighten(col, 0.45), 0.68);
    const obiMat = stdMat(o.obi !== undefined ? o.obi : 0xd7a742, 0.5, 0.12);
    const white = stdMat(0xf5efe2, 0.8);
    const skinM = stdMat(SKIN, 0.72);

    // 足袋 + 草履
    [-1, 1].forEach(s => {
      mesh(g, new THREE.BoxGeometry(0.085, 0.05, 0.21), white, s * 0.075, 0.045, 0.06);
      mesh(g, new THREE.BoxGeometry(0.1, 0.025, 0.23), stdMat(0xb98c4a, 0.8), s * 0.075, 0.012, 0.06);
      mesh(g, new THREE.BoxGeometry(0.09, 0.02, 0.035), stdMat(0xb02a2a, 0.7), s * 0.075, 0.075, 0.12).castShadow = false; // 鼻绪
    });
    // 长着物（及踝长裙）
    const skirt = mesh(g, new THREE.CylinderGeometry(0.18, 0.27, 1.02, 16), fab, 0, 0.53, 0);
    skirt.receiveShadow = true;
    // 下摆花纹带
    mesh(g, new THREE.CylinderGeometry(0.262, 0.272, 0.11, 16), lining, 0, 0.1, 0).castShadow = false;
    // 上身
    mesh(g, new THREE.CylinderGeometry(0.148, 0.185, 0.42, 14), fab, 0, 1.2, 0);
    const sh = mesh(g, new THREE.SphereGeometry(0.175, 14, 9), fab, 0, 1.36, 0);
    sh.scale.set(1.22, 0.52, 0.82);
    // 帯 + 帯扬 + 帯缔
    mesh(g, new THREE.CylinderGeometry(0.193, 0.205, 0.23, 16), obiMat, 0, 1.03, 0);
    mesh(g, new THREE.CylinderGeometry(0.2, 0.2, 0.03, 16), stdMat(o.obijime !== undefined ? o.obijime : 0x8a2a3a, 0.45, 0.1), 0, 1.115, 0).castShadow = false;
    // 帯結び（太鼓 + 羽）
    const bow = new THREE.Group(); bow.position.set(0, 1.08, -0.2); g.add(bow);
    mesh(bow, new THREE.BoxGeometry(0.36, 0.27, 0.1), obiMat, 0, 0, 0);
    [-1, 1].forEach(s => {
      const wing = mesh(bow, new THREE.BoxGeometry(0.15, 0.36, 0.07), obiMat, s * 0.215, 0.04, 0);
      wing.rotation.z = s * 0.32;
      mesh(bow, new THREE.BoxGeometry(0.05, 0.3, 0.075), stdMat(0xf0d27a, 0.5), s * 0.1, 0.02, 0.065).castShadow = false;
    });
    mesh(bow, new THREE.BoxGeometry(0.1, 0.1, 0.1), stdMat(0xf0d27a, 0.5), 0, 0.01, 0.01).castShadow = false;
    // 白色襟（V 字）
    [-1, 1].forEach(s => {
      const c = mesh(g, new THREE.BoxGeometry(0.055, 0.3, 0.028), white, s * 0.048, 1.27, 0.128, false);
      c.rotation.z = s * 0.46; c.rotation.x = -0.1;
    });
    // 振袖（垂至膝下，可摆动）
    const sleeves = [];
    const sl = o.sleeveLen || 0.84;
    [-1, 1].forEach(s => {
      const pv = new THREE.Group();
      pv.position.set(s * 0.185, 1.34, 0);
      pv.rotation.z = s * 0.09;
      g.add(pv);
      mesh(pv, new THREE.BoxGeometry(0.17, sl - 0.06, 0.27), fab, s * 0.085, -sl / 2 + 0.05, 0);
      mesh(pv, new THREE.BoxGeometry(0.172, 0.12, 0.275), lining, s * 0.085, -sl + 0.12, 0).castShadow = false;
      // 袖底圆边（柔化直角）
      const roll = mesh(pv, new THREE.CylinderGeometry(0.045, 0.045, 0.168, 8), lining, s * 0.085, -sl + 0.045, 0, false);
      roll.rotation.z = Math.PI / 2;
      const rollF = mesh(pv, new THREE.CylinderGeometry(0.048, 0.048, 0.168, 8), fab, s * 0.085, -sl + 0.03, 0.075, false);
      rollF.rotation.z = Math.PI / 2;
      const rollB = mesh(pv, new THREE.CylinderGeometry(0.048, 0.048, 0.168, 8), fab, s * 0.085, -sl + 0.03, -0.075, false);
      rollB.rotation.z = Math.PI / 2;
      const capS = mesh(pv, new THREE.SphereGeometry(0.088, 10, 8), fab, s * 0.08, 0.0, 0);
      capS.scale.set(1, 0.85, 1.45);
      sleeves.push(pv);
      addSway(pv, 'z', 0.045, 1.25 + Math.random() * 0.4, Math.random() * 6.28, s * 0.09);
    });
    // 白色羽毛披肩（ショール）
    if (o.stole) {
      const stoleM = stdMat(0xf7f2e8, 1.0);
      const t = mesh(g, new THREE.TorusGeometry(0.19, 0.085, 9, 18), stoleM, 0, 1.43, 0);
      t.rotation.x = Math.PI / 2; t.scale.set(1.28, 1, 0.98);
      for (let i = 0; i < 11; i++) {
        const a = i / 11 * Math.PI * 2;
        const f = mesh(g, new THREE.SphereGeometry(0.082, 8, 6), stoleM, Math.cos(a) * 0.24, 1.425, Math.sin(a) * 0.165);
        f.scale.set(1, 0.9, 1); f.rotation.y = a;
      }
    }
    // 手中小物
    const item = o.item || null;
    if (item === 'fan') {
      const fg = new THREE.Group(); fg.position.set(0.3, 1.06, 0.2); fg.rotation.z = -0.55; g.add(fg);
      const fan = mesh(fg, new THREE.CircleGeometry(0.135, 10, 0, Math.PI), stdMat(0xe8b64c, 0.5), 0, 0, 0);
      fan.rotation.z = Math.PI;
      mesh(fg, new THREE.CylinderGeometry(0.008, 0.008, 0.12, 5), stdMat(0x6a4a2a, 0.6), 0, -0.06, 0, false);
    } else if (item === 'bag') {
      mesh(g, new THREE.BoxGeometry(0.14, 0.13, 0.075), stdMat(0xf0d9a8, 0.6), 0.29, 0.95, 0.13);
      const hd = mesh(g, new THREE.TorusGeometry(0.06, 0.012, 5, 10, Math.PI), stdMat(0xc9a04a, 0.5), 0.29, 1.02, 0.13, false);
    } else if (item === 'dango' || item === 'apple') {
      const dg = new THREE.Group(); dg.position.set(0.29, 1.1, 0.21); g.add(dg);
      mesh(dg, new THREE.CylinderGeometry(0.008, 0.008, 0.26, 5), stdMat(0xd8c090, 0.7), 0, 0, 0, false);
      if (item === 'dango') [0.07, 0.0, -0.07].forEach((yy, i) => mesh(dg, new THREE.SphereGeometry(0.036, 8, 8), stdMat(i === 0 ? 0xe8a0b4 : 0xf2ecd8, 0.6), 0, yy + 0.06, 0, false));
      else mesh(dg, new THREE.SphereGeometry(0.06, 10, 8), stdMat(0xb01e18, 0.12, 0.15), 0, 0.14, 0, false);
    }
    // 手
    [-1, 1].forEach(s => mesh(g, new THREE.SphereGeometry(0.036, 8, 6), skinM, s * 0.265, 0.9, 0.11));
    // 颈 + 头
    mesh(g, new THREE.CylinderGeometry(0.048, 0.058, 0.1, 8), skinM, 0, 1.43, 0);
    const head = new THREE.Group(); head.position.set(0, 1.54, 0); g.add(head);
    mesh(head, new THREE.SphereGeometry(0.123, 18, 14), skinM, 0, 0, 0);
    addFace(head, 0.123);
    // 发髻
    const hairM = stdMat(HAIR, 0.5, 0.08);
    const cap = mesh(head, new THREE.SphereGeometry(0.131, 18, 14, 0, Math.PI * 2, 0, Math.PI * 0.42), hairM, 0, 0.004, -0.012);
    cap.rotation.x = -0.16;
    // 前发（斜刘海）+ 后发
    const bang = mesh(head, new THREE.SphereGeometry(0.1, 12, 8), hairM, 0.035, 0.078, 0.058);
    bang.scale.set(1.08, 0.46, 0.58);
    const backHair0 = mesh(head, new THREE.SphereGeometry(0.108, 12, 10), hairM, 0, -0.012, -0.05);
    backHair0.scale.set(1.06, 1.0, 0.7);
    [-1, 1].forEach(s => {
      const sideHair = mesh(head, new THREE.SphereGeometry(0.052, 8, 8), hairM, s * 0.112, -0.005, 0.005);
      sideHair.scale.set(0.62, 1.15, 0.95);
    });
    if (o.hair === 'bun') {
      mesh(head, new THREE.SphereGeometry(0.066, 10, 8), hairM, 0, 0.115, -0.075);
      const k1 = mesh(head, new THREE.SphereGeometry(0.026, 6, 5), stdMat(0xe86a8a, 0.5), 0.085, 0.115, -0.01, false);
      mesh(head, new THREE.CylinderGeometry(0.007, 0.007, 0.18, 4), stdMat(0xe8c15e, 0.4), -0.1, 0.1, -0.02, false).rotation.z = 1.0;
    } else if (o.hair === 'shimada') {
      [-1, 1].forEach(s => {
        const w = mesh(head, new THREE.SphereGeometry(0.068, 10, 8), hairM, s * 0.115, 0.055, -0.02);
        w.scale.set(1.22, 0.85, 0.95);
      });
      const top = mesh(head, new THREE.SphereGeometry(0.07, 10, 8), hairM, 0, 0.125, -0.04);
      top.scale.set(1.25, 0.82, 1);
      // 簪（花 + 垂饰）
      const kf = new THREE.Group(); kf.position.set(0.115, 0.095, 0.045); head.add(kf);
      for (let i = 0; i < 5; i++) {
        const a = i / 5 * Math.PI * 2;
        mesh(kf, new THREE.SphereGeometry(0.024, 6, 5), stdMat(i % 2 ? 0xe8678a : 0xf2a0b8, 0.5), Math.cos(a) * 0.036, Math.sin(a) * 0.036, 0, false);
      }
      mesh(kf, new THREE.SphereGeometry(0.017, 6, 5), stdMat(0xf2d27a, 0.35, 0.3), 0, 0, 0.015, false);
      mesh(head, new THREE.CylinderGeometry(0.004, 0.004, 0.12, 4), stdMat(0xe8b64c, 0.5), -0.128, 0.0, 0.025, false).rotation.z = 0.12;
      mesh(head, new THREE.SphereGeometry(0.014, 5, 4), stdMat(0xe8678a, 0.5), -0.135, -0.065, 0.03, false);
      // 后发
      const backHair = mesh(head, new THREE.SphereGeometry(0.105, 10, 8), hairM, 0, -0.01, -0.055);
      backHair.scale.set(1.05, 1.0, 0.62);
    }
    if (o.scale) g.scale.setScalar(o.scale);
    g.userData = { head, sleeves };
    return g;
  }

  // ---------- 纹付羽织袴青年（深藏青/墨黑羽织 · 条纹袴 · 白色羽织纽 · 家纹） ----------
  function montsuki(o) {
    o = o || {};
    const g = new THREE.Group();
    const haoriM = stdMat(o.haori !== undefined ? o.haori : 0x1c2438, 0.72);
    const hakamaM = stdMat(o.hakama !== undefined ? o.hakama : 0x2e3644, 0.78);
    const pleatM = stdMat(0x1f2531, 0.8);
    const white = stdMat(0xf3eee2, 0.78);
    const skinM = stdMat(SKIN, 0.72);
    // 足袋 + 草履
    [-1, 1].forEach(s => {
      mesh(g, new THREE.BoxGeometry(0.09, 0.05, 0.22), white, s * 0.08, 0.04, 0.05);
      mesh(g, new THREE.BoxGeometry(0.105, 0.025, 0.24), stdMat(0x5a4632, 0.8), s * 0.08, 0.012, 0.05);
    });
    // 袴（A 字）
    const hak = mesh(g, new THREE.CylinderGeometry(0.195, 0.325, 0.94, 16), hakamaM, 0, 0.48, 0);
    hak.receiveShadow = true;
    // 袴前襞（纵向条纹）
    for (let i = -2; i <= 2; i++) {
      const p = mesh(g, new THREE.BoxGeometry(0.028, 0.84, 0.02), pleatM, i * 0.072, 0.47, 0.255 - Math.abs(i) * 0.028, false);
      p.rotation.x = -0.09;
    }
    // 袴腰 + 腰纽
    mesh(g, new THREE.CylinderGeometry(0.2, 0.21, 0.16, 16), stdMat(0x222836, 0.75), 0, 0.98, 0);
    mesh(g, new THREE.BoxGeometry(0.42, 0.05, 0.03), white, 0, 0.98, 0.2, false);
    // 羽织
    mesh(g, new THREE.CylinderGeometry(0.19, 0.224, 0.6, 16), haoriM, 0, 1.26, 0);
    const sh = mesh(g, new THREE.SphereGeometry(0.2, 14, 9), haoriM, 0, 1.52, 0);
    sh.scale.set(1.24, 0.5, 0.82);
    // 背家纹
    const crestM = new THREE.MeshStandardMaterial({ color: 0xf3eee2, roughness: 0.7, side: THREE.DoubleSide });
    const crest = new THREE.Mesh(new THREE.CircleGeometry(0.085, 20), crestM);
    crest.position.set(0, 1.33, -0.212); crest.rotation.y = Math.PI; g.add(crest);
    // 胸前小纹 + 羽织纽
    mesh(g, new THREE.BoxGeometry(0.46, 0.045, 0.03), white, 0, 1.2, 0.198, false);
    mesh(g, new THREE.SphereGeometry(0.034, 8, 6), white, 0, 1.2, 0.21, false);
    // 白色襟
    [-1, 1].forEach(s => {
      const c = mesh(g, new THREE.BoxGeometry(0.062, 0.38, 0.028), white, s * 0.055, 1.33, 0.165, false);
      c.rotation.z = s * 0.34; c.rotation.x = -0.06;
    });
    // 手臂（肩部枢轴，可摆姿态）
    const arms = [];
    [-1, 1].forEach(s => {
      const pv = new THREE.Group(); pv.position.set(s * 0.25, 1.48, 0); g.add(pv);
      mesh(pv, new THREE.CylinderGeometry(0.06, 0.066, 0.48, 8), haoriM, 0, -0.24, 0);
      mesh(pv, new THREE.SphereGeometry(0.046, 8, 6), skinM, 0, -0.5, 0);
      pv.rotation.z = s * 0.13;
      arms.push(pv);
    });
    // 姿态
    const armR = arms[1], armL = arms[0];
    if (o.pose === 'selfie') {
      armR.rotation.x = -2.05; armR.rotation.z = 0.1;
      const phone = new THREE.Group();
      phone.position.set(0, -0.56, 0.03); phone.rotation.x = 2.05 - Math.PI / 2 + 0.35;
      armR.add(phone);
      const pm = new THREE.MeshStandardMaterial({ color: 0x15161c, roughness: 0.35, metalness: 0.4 });
      mesh(phone, new THREE.BoxGeometry(0.085, 0.16, 0.014), pm, 0, 0, 0, false);
      const scr = new THREE.Mesh(new THREE.PlaneGeometry(0.072, 0.14), new THREE.MeshBasicMaterial({ color: 0xffe6c0 }));
      scr.position.set(0, 0, -0.009); scr.rotation.y = Math.PI; phone.add(scr);
      const camDot = mesh(phone, new THREE.CylinderGeometry(0.014, 0.014, 0.006, 8), stdMat(0x2a2c34, 0.3, 0.5), 0.02, 0.05, 0.01, false);
      camDot.rotation.x = Math.PI / 2;
      addGlowSprite(0, 0, -0.04, 0.34, 0.55, 0xbfe0ff, phone);
      // 左腕自然下垂微曲
      armL.rotation.x = -0.25;
    } else if (o.pose === 'armAround') {
      armR.rotation.z = 1.8; armR.rotation.x = -0.25;
      armL.rotation.x = -0.2; armL.rotation.z = -0.2;
    } else if (o.pose === 'receive') {
      armR.rotation.x = -1.42; armR.rotation.z = 0.05;
      armL.rotation.x = -0.15;
      // 手中纸船（章鱼烧）
      const cup = mesh(armR, new THREE.BoxGeometry(0.16, 0.06, 0.1), stdMat(0xf0e6cc, 0.8), 0, -0.54, 0.07, false);
      for (let i = 0; i < 3; i++) mesh(armR, new THREE.SphereGeometry(0.032, 7, 6), stdMat(0x9a5f2c, 0.55), -0.045 + i * 0.045, -0.5, 0.07, false);
      mesh(armR, new THREE.CylinderGeometry(0.005, 0.005, 0.12, 4), stdMat(0xe0cf9c, 0.7), 0.05, -0.47, 0.07, false).rotation.z = 0.4;
    } else {
      armL.rotation.x = -0.12; armR.rotation.x = -0.18;
    }
    // 颈 + 头
    mesh(g, new THREE.CylinderGeometry(0.05, 0.06, 0.1, 8), skinM, 0, 1.59, 0);
    const head = new THREE.Group(); head.position.set(0, 1.69, 0); g.add(head);
    mesh(head, new THREE.SphereGeometry(0.116, 18, 14), skinM, 0, 0, 0);
    addFace(head, 0.116);
    const hairM = stdMat(o.hairColor !== undefined ? o.hairColor : HAIR, 0.5, 0.08);
    const cap = mesh(head, new THREE.SphereGeometry(0.124, 18, 14, 0, Math.PI * 2, 0, Math.PI * 0.40), hairM, 0, 0.004, -0.012);
    cap.rotation.x = -0.14;
    const bang = mesh(head, new THREE.SphereGeometry(0.096, 12, 8), hairM, 0.015, 0.076, 0.045);
    bang.scale.set(1.1, 0.44, 0.58);
    const backHairM = mesh(head, new THREE.SphereGeometry(0.103, 12, 10), hairM, 0, -0.01, -0.048);
    backHairM.scale.set(1.04, 0.98, 0.7);
    [-1, 1].forEach(s => {
      const sh2 = mesh(head, new THREE.SphereGeometry(0.048, 8, 8), hairM, s * 0.107, -0.005, 0.004);
      sh2.scale.set(0.6, 1.1, 0.9);
    });
    if (o.scale) g.scale.setScalar(o.scale);
    g.userData = { head, arms };
    return g;
  }

  // ---------- 便装人物（老人 / 孩童 / 围观者），可配置鼓掌 ----------
  function casual(o) {
    o = o || {};
    const g = new THREE.Group();
    const coatM = stdMat(o.coat, 0.88);
    const pantsM = stdMat(o.pants !== undefined ? o.pants : 0x33383f, 0.88);
    const skinM = stdMat(SKIN, 0.72);
    // 腿 + 鞋
    [-1, 1].forEach(s => {
      mesh(g, new THREE.CylinderGeometry(0.062, 0.055, 0.6, 8), pantsM, s * 0.078, 0.3, 0);
      mesh(g, new THREE.BoxGeometry(0.095, 0.06, 0.18), stdMat(0x2a2622, 0.8), s * 0.078, 0.03, 0.035);
    });
    // 大衣
    mesh(g, new THREE.CylinderGeometry(0.17, 0.215, 0.76, 14), coatM, 0, 0.98, 0).receiveShadow = true;
    const sh = mesh(g, new THREE.SphereGeometry(0.175, 12, 8), coatM, 0, 1.33, 0);
    sh.scale.set(1.15, 0.45, 0.8);
    // 围巾
    if (o.scarf !== undefined) {
      const sc = mesh(g, new THREE.TorusGeometry(0.112, 0.052, 8, 16), stdMat(o.scarf, 0.96), 0, 1.37, 0);
      sc.rotation.x = Math.PI / 2;
      mesh(g, new THREE.BoxGeometry(0.09, 0.34, 0.045), stdMat(o.scarf, 0.96), 0.09, 1.18, 0.15).rotation.x = 0.08;
    }
    // 手臂
    const arms = [];
    [-1, 1].forEach(s => {
      const pv = new THREE.Group(); pv.position.set(s * 0.21, 1.27, 0); g.add(pv);
      mesh(pv, new THREE.CylinderGeometry(0.055, 0.05, 0.46, 8), coatM, 0, -0.23, 0);
      mesh(pv, new THREE.SphereGeometry(0.042, 8, 6), skinM, 0, -0.47, 0);
      pv.rotation.z = s * 0.16;
      arms.push(pv);
    });
    if (o.clap) {
      arms[0].rotation.x = -1.2; arms[1].rotation.x = -1.2;
    } else {
      arms[0].rotation.x = -0.1; arms[1].rotation.x = -0.15;
    }
    // 颈 + 头
    mesh(g, new THREE.CylinderGeometry(0.045, 0.055, 0.08, 8), skinM, 0, 1.4, 0);
    const head = new THREE.Group(); head.position.set(0, 1.5, 0); g.add(head);
    mesh(head, new THREE.SphereGeometry(0.11, 16, 12), skinM, 0, 0, 0);
    addFace(head, 0.11);
    const hairM = stdMat(o.hairColor !== undefined ? o.hairColor : 0x2b241e, 0.7, 0.02);
    if (o.beanie !== undefined) {
      const bm = mesh(head, new THREE.SphereGeometry(0.118, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.42), stdMat(o.beanie, 0.96), 0, 0.012, -0.004);
      const fringe = mesh(head, new THREE.SphereGeometry(0.1, 10, 8), hairM, 0, 0.068, 0.042);
      fringe.scale.set(1.02, 0.36, 0.55);
      mesh(head, new THREE.SphereGeometry(0.03, 8, 6), stdMat(0xf2ecdc, 0.95), 0, 0.13, 0);
      mesh(head, new THREE.TorusGeometry(0.115, 0.026, 6, 16), stdMat(o.beanie, 0.96), 0, 0.015, 0).rotation.x = Math.PI / 2;
    } else {
      const cap = mesh(head, new THREE.SphereGeometry(0.117, 16, 12, 0, Math.PI * 2, 0, Math.PI * 0.40), hairM, 0, 0.004, -0.012);
      cap.rotation.x = -0.14;
      const bangC = mesh(head, new THREE.SphereGeometry(0.092, 10, 8), hairM, 0.01, 0.07, 0.04);
      bangC.scale.set(1.06, 0.4, 0.56);
      const backC = mesh(head, new THREE.SphereGeometry(0.098, 10, 8), hairM, 0, -0.01, -0.046);
      backC.scale.set(1.03, 0.98, 0.68);
      if (o.bun) mesh(head, new THREE.SphereGeometry(0.055, 8, 6), hairM, 0, 0.085, -0.085);
    }
    if (o.scale) g.scale.setScalar(o.scale);
    g.userData = { head, arms, clap: !!o.clap };
    return g;
  }

  // ---------- 屋台摊主（法被 + 钵卷 + 白围裙） ----------
  function vendor(o) {
    o = o || {};
    const g = new THREE.Group();
    const happi = stdMat(o.happi !== undefined ? o.happi : 0x23345a, 0.85);
    const skinM = stdMat(SKIN, 0.72);
    // 围裙（前）
    mesh(g, new THREE.BoxGeometry(0.42, 0.52, 0.04), stdMat(0xf0e8d8, 0.9), 0, 0.78, 0.17, false);
    // 法被躯干
    mesh(g, new THREE.CylinderGeometry(0.18, 0.215, 0.72, 14), happi, 0, 0.98, 0);
    const sh = mesh(g, new THREE.SphereGeometry(0.18, 12, 8), happi, 0, 1.33, 0);
    sh.scale.set(1.18, 0.46, 0.82);
    // 白襟 + 法被帯
    [-1, 1].forEach(s => {
      const c = mesh(g, new THREE.BoxGeometry(0.06, 0.46, 0.028), stdMat(0xf3eee2, 0.8), s * 0.05, 1.18, 0.158, false);
      c.rotation.z = s * 0.22;
    });
    mesh(g, new THREE.BoxGeometry(0.44, 0.06, 0.04), stdMat(0xf3eee2, 0.8), 0, 0.86, 0.175, false);
    // 手臂：右臂向前递物
    const arms = [];
    [-1, 1].forEach(s => {
      const pv = new THREE.Group(); pv.position.set(s * 0.23, 1.28, 0); g.add(pv);
      mesh(pv, new THREE.CylinderGeometry(0.055, 0.052, 0.44, 8), happi, 0, -0.22, 0);
      mesh(pv, new THREE.SphereGeometry(0.04, 8, 6), skinM, 0, -0.45, 0);
      pv.rotation.z = s * 0.14;
      arms.push(pv);
    });
    arms[1].rotation.x = -1.25; arms[1].rotation.z = 0.02;
    // 递出的食物（章鱼烧纸船 / 苹果糖）
    if (o.give === 'tako') {
      mesh(arms[1], new THREE.BoxGeometry(0.15, 0.055, 0.1), stdMat(0xf0e6cc, 0.8), 0, -0.48, 0.06, false);
      for (let i = 0; i < 3; i++) mesh(arms[1], new THREE.SphereGeometry(0.03, 7, 6), stdMat(0x9a5f2c, 0.55), -0.04 + i * 0.04, -0.445, 0.06, false);
    } else if (o.give === 'candy') {
      mesh(arms[1], new THREE.CylinderGeometry(0.007, 0.007, 0.24, 4), stdMat(0xe0cf9c, 0.7), 0, -0.46, 0.16, false);
      mesh(arms[1], new THREE.SphereGeometry(0.055, 9, 8), stdMat(0xb01e18, 0.12, 0.15), 0, -0.36, 0.16, false);
    }
    // 头 + 钵卷
    mesh(g, new THREE.CylinderGeometry(0.045, 0.055, 0.08, 8), skinM, 0, 1.42, 0);
    const head = new THREE.Group(); head.position.set(0, 1.53, 0); g.add(head);
    mesh(head, new THREE.SphereGeometry(0.112, 16, 12), skinM, 0, 0, 0);
    addFace(head, 0.112);
    const hairM = stdMat(0x241c18, 0.6);
    const cap = mesh(head, new THREE.SphereGeometry(0.119, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.40), hairM, 0, 0.004, -0.012);
    cap.rotation.x = -0.14;
    const bangV = mesh(head, new THREE.SphereGeometry(0.094, 10, 8), hairM, 0.01, 0.07, 0.042);
    bangV.scale.set(1.06, 0.4, 0.56);
    const backV = mesh(head, new THREE.SphereGeometry(0.1, 10, 8), hairM, 0, -0.01, -0.046);
    backV.scale.set(1.03, 0.98, 0.68);
    mesh(head, new THREE.CylinderGeometry(0.121, 0.121, 0.036, 16), stdMat(0xf3eee2, 0.85), 0, 0.035, 0, false);
    const tail = mesh(head, new THREE.BoxGeometry(0.03, 0.12, 0.02), stdMat(0xf3eee2, 0.85), 0.05, -0.03, -0.115, false);
    tail.rotation.z = 0.35;
    if (o.scale) g.scale.setScalar(o.scale);
    g.userData = { head, arms };
    return g;
  }

  // ---------- 人物落位 ----------
  function placePerson(g, x, y, z, ry, opts) {
    g.position.set(x, y || 0, z);
    g.rotation.y = ry || 0;
    scene.add(g);
    const p = { g, phase: Math.random() * 6.28, baseY: y || 0, head: g.userData.head, kind: 'idle' };
    people.push(p);
    if (g.userData.clap) { clappers.push(g); p.kind = 'clap'; }
    return p;
  }

  // —— 群 A：本通中央交谈的三位振袖少女（主视觉焦点） ——
  const furColors = { red: 0xc0392b, pink: 0xe8a0b4, blue: 0x2a4a8a, yellow: 0xe8c860, plum: 0x7a5a9e, green: 0x5f8a6a };
  const girlA1 = furisode({ color: furColors.red, obi: 0xd7a742, hair: 'shimada', stole: false, item: 'fan', lining: 0xf2d8a8 });
  placePerson(girlA1, 0.45, 0, 6.25, -0.52);
  const girlA2 = furisode({ color: furColors.pink, obi: 0xb02a3a, hair: 'bun', stole: true, item: 'bag', lining: 0xf6e2ea });
  placePerson(girlA2, -0.55, 0, 5.45, 0.58);
  const girlA3 = furisode({ color: furColors.blue, obi: 0xe8b64c, hair: 'shimada', stole: false, item: 'bag', lining: 0xcfe0f2 });
  placePerson(girlA3, 0.98, 0, 5.35, -0.78);

  // —— 群 B：自拍的纹付青年 + 勾肩搭背的好友 + 两位振袖 ——
  const girlB1 = furisode({ color: furColors.yellow, obi: 0x8a2a3a, hair: 'bun', stole: true, item: 'bag', lining: 0xfbf0cc });
  placePerson(girlB1, -0.55, 0, 1.85, 0.62);
  const girlB2 = furisode({ color: furColors.plum, obi: 0xe0d8c0, hair: 'shimada', stole: false, item: 'fan', lining: 0xe2d4ee });
  placePerson(girlB2, 0.72, 0, 2.12, -0.42);
  const manSelfie = montsuki({ pose: 'selfie', haori: 0x1c2438, hakama: 0x2e3644 });
  placePerson(manSelfie, 0.08, 0, 0.86, -0.12);
  const manBuddy = montsuki({ pose: 'armAround', haori: 0x14171b, hakama: 0x3a4048 });
  placePerson(manBuddy, -0.92, 0, 0.98, 0.42);
  // 自拍手机屏的冷光点（照亮脸部）
  addGlowSprite(0.36, 1.72, 1.52, 0.7, 0.4, 0xcfe4ff);

  // —— 群 C：屋台前接过小吃的青年与同伴 ——
  const manReceive = montsuki({ pose: 'receive', haori: 0x222a3e, hakama: 0x2c3340 });
  placePerson(manReceive, -2.42, 0, 2.72, -Math.PI / 2 + 0.1);
  const girlC = furisode({ color: furColors.blue, obi: 0xe8b64c, hair: 'bun', stole: true, item: 'apple', lining: 0xcfe0f2 });
  placePerson(girlC, -2.2, 0, 1.92, -1.15);

  // —— 群 C2：右侧章鱼烧屋台前的两位客人 ——
  const girlC2 = furisode({ color: furColors.green, obi: 0xe8b64c, hair: 'shimada', stole: true, item: 'dango', lining: 0xd8ecd8 });
  placePerson(girlC2, 2.38, 0, 1.18, 1.35);
  const manC2 = montsuki({ haori: 0x2a3040, hakama: 0x2c3340 });
  placePerson(manC2, 2.36, 0, 0.38, 1.72);

  // —— 群 F：街道中段漫步的两对年轻人 ——
  const girlF1 = furisode({ color: furColors.pink, obi: 0xd7a742, hair: 'bun', stole: true, item: 'bag', lining: 0xf6e2ea });
  placePerson(girlF1, -1.05, 0, -2.45, 0.32);
  const manF1 = montsuki({ haori: 0x1c2438, hakama: 0x343c4a });
  placePerson(manF1, -0.25, 0, -2.8, -0.12);
  const girlF2 = furisode({ color: furColors.blue, obi: 0xe0d8c0, hair: 'shimada', stole: false, item: 'fan', lining: 0xcfe0f2 });
  placePerson(girlF2, 0.72, 0, -6.45, Math.PI - 0.28);
  const manF2 = montsuki({ haori: 0x14171b, hakama: 0x3a4048 });
  placePerson(manF2, 0.02, 0, -6.12, Math.PI + 0.2);

  // —— 群 D：路边鼓掌祝福的老人与孩童 ——
  const elderM = casual({ coat: 0x5a4f42, pants: 0x40382f, scarf: 0x8a3a34, hairColor: 0xb8b2a6, clap: true });
  placePerson(elderM, 2.92, 0, 7.95, -1.2);
  const elderF = casual({ coat: 0x6a5a7e, pants: 0x3f3a46, scarf: 0xd9c9a8, hairColor: 0xa9a39a, bun: true, clap: true, scale: 0.93 });
  placePerson(elderF, 3.32, 0, 7.28, -1.34);
  const kid1 = casual({ coat: 0xc05a3a, pants: 0x35455a, beanie: 0xe8d9a0, clap: true, scale: 0.62 });
  placePerson(kid1, 2.26, 0, 8.38, -1.0);
  const kid2 = casual({ coat: 0x4a7a9b, pants: 0x44403a, beanie: 0xd06a4a, clap: true, scale: 0.58 });
  placePerson(kid2, 2.6, 0, 6.6, -0.86);

  // —— 群 E：鸟居前走向神社的背影 + 石阶上的回望 ——
  const girlE1 = furisode({ color: furColors.pink, obi: 0xb02a3a, hair: 'bun', stole: true, item: 'bag' });
  placePerson(girlE1, 0.9, 0, -9.55, Math.PI + 0.18);
  const girlE2 = furisode({ color: furColors.blue, obi: 0xe8b64c, hair: 'shimada', stole: false, item: 'fan' });
  placePerson(girlE2, 1.55, 0, -10.2, Math.PI - 0.14);
  const manE = montsuki({ haori: 0x1a2030, hakama: 0x2e3644 });
  placePerson(manE, -0.72, 0, -9.9, Math.PI + 0.28);
  const girlStep = furisode({ color: furColors.yellow, obi: 0x8a2a3a, hair: 'bun', stole: true, item: 'dango' });
  placePerson(girlStep, 1.38, STEP_H * 4, -16.1, Math.PI - 0.22);
  const manStep = montsuki({ haori: 0x14171b, hakama: 0x3a4048 });
  placePerson(manStep, -1.2, STEP_H * 3, -16.55, Math.PI + 0.25);

  // —— 屋台摊主（逐摊落位，右臂递物） ——
  stalls.forEach((s, i) => {
    const local = new THREE.Vector3(0.12, 0, -0.02).applyAxisAngle(new THREE.Vector3(0, 1, 0), s.rotY);
    const give = s.type === 'tako' ? 'tako' : (s.type === 'candy' ? 'candy' : null);
    const v = vendor({
      happi: ['#23345a', '#5a2334', '#22355c'][i % 3],
      give: give,
      scale: 0.98
    });
    v.position.set(s.x + local.x, 0, s.z + local.z);
    v.rotation.y = s.rotY;
    scene.add(v);
    people.push({ g: v, phase: Math.random() * 6.28, baseY: 0, head: v.userData.head, kind: 'vendor' });
  });

  /* =====================================================================
     10. 空气粒子：炊烟（屋台上方） + 细雪（一月成人式） + 灯下微尘
     ===================================================================== */
  // --- 细雪 ---
  const SNOW_N = 680;
  const snowGeo = new THREE.BufferGeometry();
  const snowPos = new Float32Array(SNOW_N * 3);
  const snowData = [];
  for (let i = 0; i < SNOW_N; i++) {
    snowPos[i * 3] = rnd(-13, 13);
    snowPos[i * 3 + 1] = rnd(0, 15);
    snowPos[i * 3 + 2] = rnd(-17, 19);
    snowData.push({ vy: rnd(0.55, 1.25), ph: rnd(0, 6.28), sw: rnd(0.08, 0.3), vz: rnd(-0.12, 0.12) });
  }
  snowGeo.setAttribute('position', new THREE.BufferAttribute(snowPos, 3));
  const snowMat = new THREE.PointsMaterial({
    map: TEX.snow, color: 0xffffff, size: 0.11, transparent: true, opacity: 0.85,
    depthWrite: false, sizeAttenuation: true, blending: THREE.NormalBlending
  });
  const snow = new THREE.Points(snowGeo, snowMat);
  snow.frustumCulled = false;
  scene.add(snow);

  // --- 炊烟（每处发射点一个 Points 组） ---
  const STEAM_PER = 34;
  const steamGroups = [];
  steamEmitters.forEach(em => {
    const geo = new THREE.BufferGeometry();
    const arr = new Float32Array(STEAM_PER * 3);
    const data = [];
    for (let i = 0; i < STEAM_PER; i++) {
      const life = Math.random();
      data.push({ life, spd: rnd(0.28, 0.5), drift: rnd(0, 6.28), sway: rnd(0.1, 0.28), ox: rnd(-0.2, 0.2), oz: rnd(-0.16, 0.16) });
      arr[i * 3] = em.x; arr[i * 3 + 1] = em.y + life * 2.0; arr[i * 3 + 2] = em.z;
    }
    geo.setAttribute('position', new THREE.BufferAttribute(arr, 3));
    const mat = new THREE.PointsMaterial({
      map: TEX.steam, color: 0xfff2e2, size: 0.78, transparent: true, opacity: 0.42,
      depthWrite: false, sizeAttenuation: true
    });
    const pts = new THREE.Points(geo, mat);
    pts.frustumCulled = false;
    scene.add(pts);
    steamGroups.push({ pts, geo, data, em, arr });
  });

  // --- 灯笼下的暖色微尘（光点随风飘） ---
  const MOTE_N = 150;
  const moteGeo = new THREE.BufferGeometry();
  const motePos = new Float32Array(MOTE_N * 3);
  const moteData = [];
  for (let i = 0; i < MOTE_N; i++) {
    motePos[i * 3] = rnd(-4.8, 4.8);
    motePos[i * 3 + 1] = rnd(1.2, 4.6);
    motePos[i * 3 + 2] = rnd(-13, 15);
    moteData.push({ ph: rnd(0, 6.28), sp: rnd(0.15, 0.45), vy: rnd(-0.03, 0.07) });
  }
  moteGeo.setAttribute('position', new THREE.BufferAttribute(motePos, 3));
  const moteMat = new THREE.PointsMaterial({
    map: TEX.glow, color: 0xffb060, size: 0.12, transparent: true, opacity: 0.7,
    depthWrite: false, blending: THREE.AdditiveBlending, sizeAttenuation: true
  });
  const motes = new THREE.Points(moteGeo, moteMat);
  motes.frustumCulled = false;
  scene.add(motes);

  /* =====================================================================
     11. 后处理（UnrealBloom 柔光）— 失败时自动退回直接渲染
     ===================================================================== */
  let composer = null, bloomPass = null, outputPass = null;
  const OutputShader = {
    uniforms: { tDiffuse: { value: null }, uExposure: { value: 1.0 } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: [
      'uniform sampler2D tDiffuse; uniform float uExposure; varying vec2 vUv;',
      'vec3 aces(vec3 x){ const float a=2.51, b=0.03, c=2.43, d=0.59, e=0.14; return clamp((x*(a*x+b))/(x*(c*x+d)+e), 0.0, 1.0); }',
      'void main(){',
      '  vec3 col = texture2D(tDiffuse, vUv).rgb * uExposure;',
      '  col = aces(col);',
      '  gl_FragColor = vec4(col, 1.0);',
      '}'
    ].join('\n')
  };
  try {
    if (!LITE && window.THREE.EffectComposer && window.THREE.RenderPass && window.THREE.UnrealBloomPass && window.THREE.ShaderPass) {
      composer = new THREE.EffectComposer(renderer);
      composer.addPass(new THREE.RenderPass(scene, camera));
      bloomPass = new THREE.UnrealBloomPass(new THREE.Vector2(stage.clientWidth || 800, stage.clientHeight || 600), 0.42, 0.6, 0.82);
      composer.addPass(bloomPass);
      outputPass = new THREE.ShaderPass(OutputShader);
      composer.addPass(outputPass);
      renderer.toneMapping = THREE.NoToneMapping;   // 由 OutputPass 统一做 ACES + sRGB
    }
  } catch (e) { composer = null; bloomPass = null; outputPass = null; }

  /* =====================================================================
     12. 交互：视角预设 / 飞行补间 / 黄昏⇄夜景 / 漫游
     ===================================================================== */
  const VIEWS = [
    { label: '街中视点', pos: [0.4, 1.7, 15.4], tgt: [0, 3.6, -6.5] },
    { label: '灯笼长廊', pos: [0.3, 1.75, 4.2], tgt: [0, 4.2, -2.4] },
    { label: '振袖少女', pos: [1.9, 1.38, 8.55], tgt: [-0.12, 1.05, 5.8] },
    { label: '屋台', pos: [0.25, 1.55, -3.55], tgt: [-3.3, 1.28, -6.0] },
    { label: '鸟居・神社', pos: [0.4, 1.7, -8.0], tgt: [0, 3.6, -16.5] },
    { label: '俯瞰全景', pos: [14, 13.5, 16], tgt: [0, 1.2, -4] }
  ];
  let tween = null;
  function flyTo(posArr, tgtArr, dur) {
    tween = {
      t: 0, dur: dur || 1.35,
      fp: camera.position.clone(), ft: controls.target.clone(),
      tp: new THREE.Vector3(posArr[0], posArr[1], posArr[2]),
      tt: new THREE.Vector3(tgtArr[0], tgtArr[1], tgtArr[2])
    };
  }
  const easeInOut = t => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;

  // 夜景
  let night = false;
  const SKY_DAY = { top: 0x0b1238, mid: 0x2a2a60, hor: 0xc9743f, glow: 0xff9a52, fog: FOG_DAY, dens: 0.013 };
  const SKY_NIGHT = { top: 0x040718, mid: 0x14153a, hor: 0x5e2f22, glow: 0xc25a2a, fog: FOG_NIGHT, dens: 0.017 };
  function applyMode() {
    const c = night ? SKY_NIGHT : SKY_DAY;
    skyUniforms.uTop.value.setHex(c.top);
    skyUniforms.uMid.value.setHex(c.mid);
    skyUniforms.uHor.value.setHex(c.hor);
    skyUniforms.uGlow.value.setHex(c.glow);
    skyUniforms.uStars.value = night ? 1.45 : 0.85;
    scene.fog.color.setHex(c.fog);
    scene.fog.density = c.dens;
    hemi.intensity = night ? 0.30 : 0.55;
    dir.intensity = night ? 0.26 : 0.85;
    moon.material.opacity = night ? 1.0 : 0.9;
    glowMats.forEach(gm => { gm.mat.emissiveIntensity = night ? gm.night : gm.day; });
    if (bloomPass) {
      bloomPass.strength = night ? 0.50 : 0.30;
      bloomPass.threshold = night ? 0.74 : 0.90;
      bloomPass.radius = night ? 0.62 : 0.55;
    }
    if (outputPass) outputPass.uniforms.uExposure.value = night ? 0.84 : 0.95;
  }
  function warmFactor() { return night ? 1.55 : 1.0; }

  // 夜景切换（暴露 API；宿主页面自己接线按钮，避免 id 冲突）
  function setNight(on) { night = on; applyMode(); }
  function toggleNight() { night = !night; applyMode(); return night; }

  // 漫游（自动环绕）
  let roam = false;
  function setRoam(on) {
    roam = on;
    controls.autoRotate = on;
    controls.autoRotateSpeed = 0.7;
    if (on) flyTo([-8.6, 3.4, 10.6], [0, 2.0, -2.6], 1.5);
  }
  controls.addEventListener('start', () => { if (roam) { roam = false; controls.autoRotate = false; } });

  // 重置视角（暴露 API）
  function resetView() {
    if (roam) { roam = false; controls.autoRotate = false; }
    if (night) { night = false; applyMode(); }
    flyTo(VIEWS[0].pos, VIEWS[0].tgt, 1.2);
  }

  // ?view=N / ?night / ?cam=x,y,z&tgt=x,y,z（调试入口，无按钮 UI）
  (function () {
    const vi = parseInt(QS.get('view'), 10);
    if (!isNaN(vi) && VIEWS[vi]) {
      camera.position.set(VIEWS[vi].pos[0], VIEWS[vi].pos[1], VIEWS[vi].pos[2]);
      controls.target.set(VIEWS[vi].tgt[0], VIEWS[vi].tgt[1], VIEWS[vi].tgt[2]);
      controls.update();
    }
    if (QS.has('night')) { night = true; applyMode(); }
    const camQ = QS.get('cam'), tgtQ = QS.get('tgt');
    if (camQ && tgtQ) {
      const cp = camQ.split(',').map(Number), tg = tgtQ.split(',').map(Number);
      if (cp.length === 3 && tg.length === 3) {
        camera.position.set(cp[0], cp[1], cp[2]);
        controls.target.set(tg[0], tg[1], tg[2]);
        controls.update();
      }
    }
  })();

  /* =====================================================================
     13. 尺寸与渲染循环
     ===================================================================== */
  function resize() {
    const w = stage.clientWidth || window.innerWidth;
    const h = stage.clientHeight || window.innerHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (composer) composer.setSize(w, h);
  }
  window.addEventListener('resize', resize);
  resize();

  const tmpV = new THREE.Vector3();
  let lastNightForFlicker = -1;

  let running = true;
  let frameCount = 0;
  function animate() {
    if (!running) return;
    frameCount++;
    window.__frames = frameCount;
    if (!STATIC || frameCount < 2) requestAnimationFrame(animate);
    const dt = Math.min(clock.getDelta(), 0.05);
    const t = clock.elapsedTime;

    // 相机飞行补间
    if (tween) {
      tween.t += dt / tween.dur;
      const k = easeInOut(Math.min(tween.t, 1));
      camera.position.lerpVectors(tween.fp, tween.tp, k);
      controls.target.lerpVectors(tween.ft, tween.tt, k);
      if (tween.t >= 1) tween = null;
    }
    controls.update();

    // 微风摆动（灯笼 / 暖帘 / 袖摆 / 幟 / 纸垂）
    for (let i = 0; i < swayList.length; i++) {
      const s = swayList[i];
      s.obj.rotation[s.axis] = s.base + s.amp * Math.sin(t * s.speed + s.phase);
    }
    // 暖光轻微闪烁
    const wf = warmFactor();
    for (let i = 0; i < warmLights.length; i++) {
      const wl = warmLights[i];
      wl.light.intensity = wl.base * wf * (1 + 0.055 * Math.sin(t * 6.3 + wl.phase) + 0.035 * Math.sin(t * 11.7 + wl.phase * 2.1));
    }
    // 人物：轻微呼吸起伏 / 点头 / 转头 / 鼓掌
    for (let i = 0; i < people.length; i++) {
      const p = people[i];
      const g = p.g;
      g.position.y = p.baseY + 0.012 * Math.sin(t * 1.5 + p.phase);
      if (p.head) {
        if (p.kind === 'idle') {
          p.head.rotation.y = 0.2 * Math.sin(t * 0.55 + p.phase);
          p.head.rotation.x = 0.05 * Math.sin(t * 0.8 + p.phase * 1.7) + 0.02;
        } else if (p.kind === 'vendor') {
          p.head.rotation.y = 0.12 * Math.sin(t * 0.5 + p.phase);
          p.head.rotation.x = 0.06 * Math.sin(t * 1.1 + p.phase) + 0.04;
        } else {
          p.head.rotation.y = 0.15 * Math.sin(t * 1.1 + p.phase);
          p.head.rotation.x = 0.06 * Math.sin(t * 7.5 + p.phase * 2);
        }
      }
    }
    // 鼓掌（老人与孩童）
    for (let i = 0; i < clappers.length; i++) {
      const g = clappers[i];
      const arms = g.userData.arms;
      const ph = t * 8.5 + i * 1.3;
      const spread = 0.26 + 0.24 * Math.sin(ph);
      arms[0].rotation.z = spread;
      arms[1].rotation.z = -spread;
      arms[0].rotation.x = -1.2 + 0.08 * Math.sin(ph + 0.6);
      arms[1].rotation.x = -1.2 + 0.08 * Math.sin(ph + 0.6);
    }
    // 金鱼绕圈游
    for (let i = 0; i < fishes.length; i++) {
      const f = fishes[i];
      const a = t * f.speed * f.sign + f.phase;
      const fx = Math.cos(a) * f.r, fz = Math.sin(a) * f.r;
      // 金鱼组是屋台局部坐标（local），位于 y=1.14
      f.g.position.set(fx, 1.14 + 0.012 * Math.sin(t * 2 + i), fz + 0.02);
      f.g.rotation.y = -a - (f.sign > 0 ? Math.PI / 2 : -Math.PI / 2);
    }
    // 细雪
    const sp = snowGeo.attributes.position.array;
    for (let i = 0; i < SNOW_N; i++) {
      const d = snowData[i];
      sp[i * 3 + 1] -= d.vy * dt;
      sp[i * 3] += (Math.sin(t * 0.7 + d.ph) * d.sw + 0.06) * dt;
      sp[i * 3 + 2] += d.vz * dt;
      if (sp[i * 3 + 1] < 0.03) {
        sp[i * 3] = rnd(-13, 13); sp[i * 3 + 1] = rnd(13.5, 15.5); sp[i * 3 + 2] = rnd(-17, 19);
      }
    }
    snowGeo.attributes.position.needsUpdate = true;
    // 炊烟
    for (let s = 0; s < steamGroups.length; s++) {
      const sg = steamGroups[s];
      const arr = sg.arr;
      for (let i = 0; i < STEAM_PER; i++) {
        const d = sg.data[i];
        d.life += d.spd * dt * 0.42;
        if (d.life > 1) { d.life = 0; d.ox = rnd(-0.2, 0.2); d.oz = rnd(-0.16, 0.16); d.drift = rnd(0, 6.28); }
        const L = d.life;
        arr[i * 3] = sg.em.x + d.ox + Math.sin(t * 0.9 + d.drift) * d.sway * L * 2.2;
        arr[i * 3 + 1] = sg.em.y + L * 2.1;
        arr[i * 3 + 2] = sg.em.z + d.oz + Math.cos(t * 0.7 + d.drift) * d.sway * L * 1.2;
      }
      sg.geo.attributes.position.needsUpdate = true;
    }
    // 暖色微尘
    const mp = moteGeo.attributes.position.array;
    for (let i = 0; i < MOTE_N; i++) {
      const d = moteData[i];
      mp[i * 3] += (Math.sin(t * 0.6 + d.ph) * d.sp + 0.08) * dt;
      mp[i * 3 + 1] += d.vy * dt;
      mp[i * 3 + 2] += Math.cos(t * 0.45 + d.ph * 1.3) * d.sp * 0.5 * dt;
      if (mp[i * 3 + 1] > 4.8) mp[i * 3 + 1] = 1.2;
      if (mp[i * 3] > 4.9) mp[i * 3] = -4.9;
      if (mp[i * 3] < -4.9) mp[i * 3] = 4.9;
    }
    moteGeo.attributes.position.needsUpdate = true;

    if (composer) composer.render(); else renderer.render(scene, camera);
    if (window.__onFrame3d) { try { window.__onFrame3d(clock.elapsedTime); } catch (e) {} }
  }
  function start() { if (running) return; running = true; clock.getDelta(); requestAnimationFrame(animate); }
  function stop() { running = false; }

  applyMode();
  try {
    let meshes = 0, lights = 0;
    scene.traverse(o => { if (o.isMesh) meshes++; if (o.isLight) lights++; });
    window.__stats = { meshes: meshes, lights: lights, warmLights: warmLights.length, sway: swayList.length, people: people.length, buildMs: Math.round(performance.now()) };
  } catch (e) {}
  // 暴露 API（供宿主页面整合：台词卡 / 启停 / 夜景 / 漫游）
  window.__town3d = {
    THREE: THREE, scene: scene, camera: camera, renderer: renderer, controls: controls,
    VIEWS: VIEWS,
    flyTo: flyTo,
    setNight: setNight, toggleNight: toggleNight, isNight: function () { return night; },
    setRoam: setRoam, resetView: resetView,
    start: start, stop: stop
  };
  animate();
  // 隐藏加载遮罩
  if (loader) {
    loader.style.opacity = '0';
    setTimeout(() => { loader.style.display = 'none'; }, 520);
  }
})();
