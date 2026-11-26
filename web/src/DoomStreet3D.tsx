import { useEffect, useRef } from "react";
import * as THREE from "three";
import { sign } from "./Scene";

export interface PodBlip { uid: string; gone: boolean }

/** Soft round sprite texture for mist, glows and rain splashes. */
function blob(color: string) {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, color); grd.addColorStop(1, "rgba(0,0,0,0)");
  g.fillStyle = grd; g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

/** Facade texture: dark wall with scattered lit windows. */
function facade() {
  const c = document.createElement("canvas");
  c.width = 128; c.height = 256;
  const g = c.getContext("2d")!;
  g.fillStyle = "#07100d"; g.fillRect(0, 0, 128, 256);
  for (let y = 8; y < 256; y += 14) for (let x = 8; x < 128; x += 16) {
    const r = Math.random();
    g.fillStyle = r < 0.12 ? "#ffcf7a" : r < 0.2 ? "#5fffb0" : r < 0.26 ? "#7fb8ff" : "#0d1a16";
    g.fillRect(x, y, 9, 8);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

/** Original armoured sorcerer-king: full armoured body, open hood, sculpted iron mask with
 *  grille, gold clasps and chain, flowing cape and a raised hand holding green energy. */
function figure() {
  const g = new THREE.Group();
  const cloth = new THREE.MeshStandardMaterial({ color: 0x0e3b22, roughness: 0.75, metalness: 0.05, side: THREE.DoubleSide });
  const tunic = new THREE.MeshStandardMaterial({ color: 0x0b2a18, roughness: 0.9 });
  const iron = new THREE.MeshStandardMaterial({ color: 0x9aa4ac, roughness: 0.28, metalness: 0.95 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x3a4046, roughness: 0.4, metalness: 0.9 });
  const gold = new THREE.MeshStandardMaterial({ color: 0xc9a227, roughness: 0.25, metalness: 1 });
  const glow = new THREE.MeshBasicMaterial({ color: 0x5dff9f });
  const add = (m: THREE.Mesh, x: number, y: number, z: number, rx = 0, ry = 0, rz = 0) => { m.position.set(x, y, z); m.rotation.set(rx, ry, rz); g.add(m); return m; };

  // legs: greaves + boots
  for (const x of [-0.22, 0.22]) {
    add(new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.13, 1.1, 14), iron), x, 0.75, 0);
    add(new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.2, 0.42), dark), x, 0.1, 0.06);
    add(new THREE.Mesh(new THREE.SphereGeometry(0.15, 12, 10), dark), x, 1.32, 0.02);
  }
  // tunic skirt and belt
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.55, 0.9, 20, 1, true), tunic), 0, 1.35, 0);
  add(new THREE.Mesh(new THREE.TorusGeometry(0.43, 0.05, 8, 32), gold), 0, 1.78, 0, Math.PI / 2);
  // torso: armoured chest (lathe) + green tabard
  const chestPts = [[0.36, 0], [0.42, 0.3], [0.5, 0.65], [0.52, 0.85], [0.36, 1.0], [0.18, 1.05]].map(([x, y]) => new THREE.Vector2(x, y));
  add(new THREE.Mesh(new THREE.LatheGeometry(chestPts, 24), iron), 0, 1.78, 0);
  add(new THREE.Mesh(new THREE.PlaneGeometry(0.42, 1.1), tunic), 0, 2.2, 0.47);
  // pauldrons, arms, gauntlets
  for (const s of [-1, 1]) {
    add(new THREE.Mesh(new THREE.SphereGeometry(0.26, 16, 12, 0, Math.PI * 2, 0, Math.PI / 2), iron), s * 0.6, 2.62, 0, 0, 0, -s * 0.35);
    add(new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.1, 0.62, 12), dark), s * 0.66, 2.22, 0, 0, 0, s * 0.12);
  }
  // left arm hangs; right forearm raised with energy
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.13, 0.58, 12), iron), -0.72, 1.7, 0.05);
  add(new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.22, 0.18), iron), -0.74, 1.35, 0.06);
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.13, 0.6, 12), iron), 0.78, 2.0, 0.28, -1.1, 0, -0.2);
  add(new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.22, 0.2), iron), 0.82, 2.28, 0.58);
  const orb = add(new THREE.Mesh(new THREE.SphereGeometry(0.11, 16, 12), new THREE.MeshBasicMaterial({ color: 0x18f27a })), 0.84, 2.5, 0.66);
  // gold clasps + chain
  for (const x of [-0.3, 0.3]) add(new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.13, 0.05, 20), gold), x, 2.7, 0.44, Math.PI / 2);
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.018, 0.56, 6), gold), 0, 2.64, 0.47, 0, 0, Math.PI / 2);
  // head: sculpted iron mask with grille and glowing eye slits
  const maskPts = [[0.0, 0], [0.16, 0.02], [0.22, 0.14], [0.24, 0.32], [0.22, 0.48], [0.14, 0.58], [0, 0.6]].map(([x, y]) => new THREE.Vector2(x, y));
  const mask = add(new THREE.Mesh(new THREE.LatheGeometry(maskPts, 20), iron), 0, 2.84, 0.06);
  mask.scale.set(1, 1, 0.9);
  for (const x of [-0.09, 0.09]) add(new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.03, 0.02), glow), x, 3.24, 0.29);
  for (let i = 0; i < 4; i++) add(new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.1, 0.02), dark), -0.06 + i * 0.04, 2.98, 0.27);
  add(new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.16, 0.02), dark), 0, 3.12, 0.28);
  // open hood: back shell + side drapes framing the mask
  add(new THREE.Mesh(new THREE.SphereGeometry(0.4, 24, 16, Math.PI * 0.72, Math.PI * 1.56, 0, Math.PI * 0.75), cloth), 0, 3.14, -0.04);
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.62, 0.7, 24, 1, true, Math.PI * 0.22, Math.PI * 1.56), cloth), 0, 2.72, -0.04);
  // cape: segmented plane behind, animated in the frame loop
  const capeGeo = new THREE.PlaneGeometry(1.7, 2.9, 12, 16);
  const cape = add(new THREE.Mesh(capeGeo, cloth), 0, 1.3, -0.36);
  g.userData = { cape, capeBase: (capeGeo.attributes.position as THREE.BufferAttribute).array.slice(), eyeMat: glow, orb };
  return g;
}

/**
 * Doomsday street: rainy neon night. The figure stands where Flagsmith's decision is made;
 * green mist flows from it to the DOOMED POD (the decision reaching the old pod); police
 * light bars mark the incident; the DOOMED POD sign dies when the selected run deleted it.
 */
export default function DoomStreet3D({ pods }: { pods: PodBlip[] }) {
  const host = useRef<HTMLDivElement>(null);
  const live = useRef({ pods });
  live.current = { pods };

  useEffect(() => {
    const el = host.current!;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.setClearColor(0x050a09);
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0x0a1613, 0.035);
    const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 200);

    scene.add(new THREE.HemisphereLight(0x2a5a48, 0x050505, 0.5));
    const green = new THREE.PointLight(0x3dff8a, 18, 14, 2); green.position.set(4.5, 3, 1.4);
    const rim = new THREE.DirectionalLight(0x9fd8ff, 1.4); rim.position.set(-3, 6, -6); scene.add(rim);
    const key = new THREE.SpotLight(0xc8d8e0, 60, 20, 0.35, 0.6, 1.5); key.position.set(0, 5, 9); key.target.position.set(3.6, 2.6, 0); scene.add(key, key.target); scene.add(green);
    const red = new THREE.PointLight(0xff2030, 0, 22, 2); red.position.set(-5, 1.6, 4); scene.add(red);
    const blue = new THREE.PointLight(0x2a6bff, 0, 22, 2); blue.position.set(5, 1.6, 3); scene.add(blue);
    const lampL = new THREE.PointLight(0xffb060, 10, 16, 2); lampL.position.set(-6, 6, -6); scene.add(lampL);
    const lampR = new THREE.PointLight(0xffb060, 10, 16, 2); lampR.position.set(6, 6, -14); scene.add(lampR);

    // wet road: dark, glossy, with streaky reflections of the lights painted as additive glows
    const road = new THREE.Mesh(new THREE.PlaneGeometry(60, 140), new THREE.MeshStandardMaterial({ color: 0x0b1210, roughness: 0.12, metalness: 0.8 }));
    road.rotation.x = -Math.PI / 2; road.position.z = -40; scene.add(road);
    const refl = (color: string, x: number, z: number, w: number, l: number) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(w, l), new THREE.MeshBasicMaterial({ map: blob(color), transparent: true, blending: THREE.AdditiveBlending, depthWrite: false }));
      m.rotation.x = -Math.PI / 2; m.position.set(x, 0.02, z); scene.add(m); return m;
    };
    const rRed = refl("rgba(255,40,60,1)", -5, 5, 3, 9), rBlue = refl("rgba(60,110,255,1)", 5, 4, 3, 9);
    refl("rgba(80,255,150,.9)", 3.6, 1.5, 4, 10);
    refl("rgba(255,180,90,.7)", -6, -4, 2.5, 12); refl("rgba(255,180,90,.7)", 6, -12, 2.5, 12);

    // buildings
    const tex = facade();
    for (let i = 0; i < 18; i++) {
      const side = i % 2 ? 1 : -1, h = 10 + Math.random() * 22, w = 5 + Math.random() * 4;
      const geo = new THREE.BoxGeometry(w, h, 7);
      const t = tex.clone(); t.needsUpdate = true; t.repeat.set(w / 5, h / 10);
      const b = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ map: t, emissiveMap: t, emissive: 0xffffff, emissiveIntensity: 0.55, roughness: 0.9 }));
      b.position.set(side * (11 + w / 2 + Math.random() * 2), h / 2, -6 - Math.floor(i / 2) * 9);
      scene.add(b);
    }

    // signs that carry meaning
    const oldSign = sign("DOOMED POD", "old version · draining at preStop", "#ffcf7a"); oldSign.position.set(-8.5, 7, -10); oldSign.scale.set(7, 2.2, 1);
    const newSign = sign("RISING POD", "new version · takes the traffic", "#5dff9f"); newSign.position.set(8.5, 7, -18); newSign.scale.set(7, 2.2, 1);
    const flagSign = sign("FLAGSMITH", "decrees how the old pod falls", "#7fb8ff"); flagSign.position.set(0, 13, -34); flagSign.scale.set(10, 3.1, 1);
    scene.add(oldSign, newSign, flagSign);

    // police cars with light bars (the incident: a rollout in progress)
    const carMat = new THREE.MeshStandardMaterial({ color: 0x0c0f12, roughness: 0.3, metalness: 0.7 });
    const whiteMat = new THREE.MeshStandardMaterial({ color: 0xd8dde2, roughness: 0.4, metalness: 0.4 });
    const bars: { r: THREE.Mesh; b: THREE.Mesh }[] = [];
    for (const [x, z, ry] of [[-5.5, 4, 0.5], [5.8, 2.5, -0.6], [-7, -3, 0.2]] as const) {
      const car = new THREE.Group();
      const body = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.7, 4.2), carMat); body.position.y = 0.55; car.add(body);
      const door = new THREE.Mesh(new THREE.BoxGeometry(1.92, 0.4, 1.6), whiteMat); door.position.y = 0.6; car.add(door);
      const cab = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.55, 2), carMat); cab.position.set(0, 1.15, -0.2); car.add(cab);
      const r = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.14, 0.3), new THREE.MeshBasicMaterial({ color: 0xff2030 }));
      const b = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.14, 0.3), new THREE.MeshBasicMaterial({ color: 0x2a6bff }));
      r.position.set(-0.32, 1.5, -0.2); b.position.set(0.32, 1.5, -0.2); car.add(r, b);
      car.position.set(x, 0, z); car.rotation.y = ry; scene.add(car); bars.push({ r, b });
    }

    // the figure
    const FX = 3.6;
    const fig = figure(); fig.position.set(FX, 0, 0); fig.scale.setScalar(1.25); fig.rotation.y = -0.35; scene.add(fig);

    // green mist: swirls at the feet, some of it flows to the doomed pod
    const mistTex = blob("rgba(70,255,140,.55)");
    const mist: { s: THREE.Sprite; a: number; r: number; y: number; flow: number }[] = [];
    for (let i = 0; i < 140; i++) {
      const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: mistTex, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.5 }));
      const flow = i % 4 === 0 ? Math.random() : -1;
      s.scale.setScalar(0.5 + Math.random() * 1.1); scene.add(s);
      mist.push({ s, a: Math.random() * Math.PI * 2, r: 0.6 + Math.random() * 1.8, y: Math.random() * 2.5, flow });
    }

    // rain
    const N = 2200, rp = new Float32Array(N * 6);
    for (let i = 0; i < N; i++) {
      const x = (Math.random() - 0.5) * 40, y = Math.random() * 20, z = 8 - Math.random() * 50;
      rp.set([x, y, z, x + 0.04, y - 0.5, z], i * 6);
    }
    const rainGeo = new THREE.BufferGeometry(); rainGeo.setAttribute("position", new THREE.BufferAttribute(rp, 3));
    const rain = new THREE.LineSegments(rainGeo, new THREE.LineBasicMaterial({ color: 0x9fc8bf, transparent: true, opacity: 0.35 }));
    scene.add(rain);

    const resize = () => { const w = el.clientWidth, h = el.clientHeight; renderer.setSize(w, h, false); camera.aspect = w / Math.max(1, h); camera.updateProjectionMatrix(); };
    resize();
    const ro = new ResizeObserver(resize); ro.observe(el);
    let mx = 0, my = 0;
    const move = (e: PointerEvent) => { const r = el.getBoundingClientRect(); mx = (e.clientX - r.left) / r.width - 0.5; my = (e.clientY - r.top) / r.height - 0.5; };
    addEventListener("pointermove", move);

    let visible = true, raf = 0, flash = 0;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(tick); });
    io.observe(el);
    const clock = new THREE.Clock();
    const doomed = new THREE.Vector3(-8.5, 5, -10);

    function tick() {
      raf = 0;
      if (!visible) return;
      const t = reduced ? 2 : clock.getElapsedTime();
      const oldGone = live.current.pods.some((p) => p.gone);

      // camera: slow push-in and orbit, nudged by the mouse
      const k = (t % 20) / 20;
      camera.position.set(0.6 + Math.sin(t * 0.12) * 0.8 + mx * 1.2, 2.3 - my * 0.6 + Math.sin(t * 0.3) * 0.08, 8.6 - k * 1.2);
      camera.lookAt(2.3, 2.3, -1);

      // police bars alternate
      const ph = Math.floor(t * 6) % 2 === 0;
      bars.forEach(({ r, b }, i) => { r.visible = ph !== (i % 2 === 1); b.visible = !r.visible; });
      red.intensity = ph ? 30 : 4; blue.intensity = ph ? 4 : 30;
      (rRed.material as THREE.MeshBasicMaterial).opacity = ph ? 0.9 : 0.25;
      (rBlue.material as THREE.MeshBasicMaterial).opacity = ph ? 0.25 : 0.9;

      // the figure breathes; eyes and green light pulse; cape sways
      fig.rotation.y = -0.35 + Math.sin(t * 0.4) * 0.1;
      {
        const cape = fig.userData.cape as THREE.Mesh, base = fig.userData.capeBase as Float32Array;
        const pa = cape.geometry.attributes.position as THREE.BufferAttribute;
        for (let i = 0; i < pa.count; i++) {
          const x = base[i * 3], y = base[i * 3 + 1];
          const drop = (1.45 - y) / 2.9; // 0 at top, 1 at hem
          pa.setZ(i, Math.sin(t * 2 + x * 2.5 + y * 1.5) * 0.18 * drop - drop * 0.25);
        }
        pa.needsUpdate = true;
        (fig.userData.orb as THREE.Mesh).scale.setScalar(1 + Math.sin(t * 4) * 0.25);
      }
      green.intensity = 8 + Math.sin(t * 2.2) * 3;
      (fig.userData.eyeMat as THREE.MeshBasicMaterial).color.setHSL(0.4, 1, 0.55 + Math.sin(t * 3) * 0.15);

      // mist: swirl, and a stream to the doomed pod while it still exists
      mist.forEach((m, i) => {
        if (m.flow >= 0 && !oldGone) {
          m.flow = (m.flow + 0.004) % 1;
          const p = new THREE.Vector3(FX, 2.6, 0).lerp(doomed, m.flow);
          m.s.position.set(p.x, p.y + Math.sin(m.flow * 9 + i) * 0.4, p.z);
          (m.s.material as THREE.SpriteMaterial).opacity = 0.6 * Math.sin(m.flow * Math.PI);
        } else {
          m.a += 0.004 + (i % 5) * 0.0015;
          m.s.position.set(FX + Math.cos(m.a) * m.r, 0.05 + ((m.y + t * 0.25) % 1.2), Math.sin(m.a) * m.r);
          (m.s.material as THREE.SpriteMaterial).opacity = 0.16;
        }
      });

      // old pod sign dies when the selected run deleted it
      oldSign.material.opacity = oldGone ? (Math.random() < 0.06 ? 0.8 : 0.12) : 1;

      // rain
      if (!reduced) {
        const a = rainGeo.attributes.position as THREE.BufferAttribute;
        for (let i = 0; i < N; i++) {
          let y = a.getY(i * 2) - 0.45;
          if (y < 0) y += 20;
          a.setY(i * 2, y); a.setY(i * 2 + 1, y - 0.5);
        }
        a.needsUpdate = true;
      }

      // distant lightning
      if (!reduced && Math.random() < 0.004) flash = 1;
      flash *= 0.85;
      renderer.setClearColor(new THREE.Color(0x050a09).lerp(new THREE.Color(0x3a5a52), flash));
      scene.fog!.color.set(new THREE.Color(0x0a1613).lerp(new THREE.Color(0x4a6a62), flash));

      renderer.render(scene, camera);
      if (!reduced) raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf); io.disconnect(); ro.disconnect(); removeEventListener("pointermove", move);
      renderer.dispose(); el.removeChild(renderer.domElement);
    };
  }, []);

  return <div ref={host} className="city3d doom-street" aria-hidden />;
}
