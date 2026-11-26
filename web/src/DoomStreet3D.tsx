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

/** Original armoured sorcerer-king: hooded green cloak, iron faceplate, gold clasps, glowing eyes. */
function figure() {
  const g = new THREE.Group();
  const cloth = new THREE.MeshStandardMaterial({ color: 0x0f3a22, roughness: 0.8, metalness: 0.05, side: THREE.DoubleSide });
  const iron = new THREE.MeshStandardMaterial({ color: 0x8a949c, roughness: 0.35, metalness: 0.9 });
  const gold = new THREE.MeshStandardMaterial({ color: 0xc9a227, roughness: 0.3, metalness: 1 });
  const cape = new THREE.Mesh(new THREE.ConeGeometry(1.35, 3.4, 28, 8, true), cloth);
  cape.position.y = 1.7; g.add(cape);
  const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.55, 1.5, 16), iron);
  torso.position.y = 2.2; g.add(torso);
  const hood = new THREE.Mesh(new THREE.SphereGeometry(0.55, 24, 16, Math.PI * 0.25, Math.PI * 1.5, 0, Math.PI * 0.7), cloth); hood.rotation.y = Math.PI;
  hood.position.y = 3.15; g.add(hood);
  const face = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.5, 0.12), iron);
  face.position.set(0, 3.0, 0.5); g.add(face);
  const eyeMat = new THREE.MeshBasicMaterial({ color: 0x5dff9f });
  for (const x of [-0.1, 0.1]) {
    const e = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.035, 0.02), eyeMat);
    e.position.set(x, 3.08, 0.57); g.add(e);
  }
  for (const x of [-0.42, 0.42]) {
    const clasp = new THREE.Mesh(new THREE.TorusGeometry(0.14, 0.05, 10, 24), gold);
    clasp.position.set(x, 2.75, 0.42); g.add(clasp);
  }
  const chain = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, 0.7, 6), gold);
  chain.rotation.z = Math.PI / 2; chain.position.set(0, 2.68, 0.46); g.add(chain);
  g.userData = { cape, eyeMat };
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
    const green = new THREE.PointLight(0x3dff8a, 18, 14, 2); green.position.set(3.6, 2.5, 1.6); scene.add(green);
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
    const fig = figure(); fig.position.set(FX, 0, 0); fig.scale.setScalar(1.1); fig.rotation.y = -0.35; scene.add(fig);

    // green mist: swirls at the feet, some of it flows to the doomed pod
    const mistTex = blob("rgba(70,255,140,.55)");
    const mist: { s: THREE.Sprite; a: number; r: number; y: number; flow: number }[] = [];
    for (let i = 0; i < 140; i++) {
      const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: mistTex, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.5 }));
      const flow = i % 4 === 0 ? Math.random() : -1;
      s.scale.setScalar(0.8 + Math.random() * 1.8); scene.add(s);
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
      camera.position.set(-0.5 + Math.sin(t * 0.12) * 1.2 + mx * 1.6, 2.1 - my * 0.8 + Math.sin(t * 0.3) * 0.1, 12 - k * 2);
      camera.lookAt(1.2, 3, -2);

      // police bars alternate
      const ph = Math.floor(t * 6) % 2 === 0;
      bars.forEach(({ r, b }, i) => { r.visible = ph !== (i % 2 === 1); b.visible = !r.visible; });
      red.intensity = ph ? 30 : 4; blue.intensity = ph ? 4 : 30;
      (rRed.material as THREE.MeshBasicMaterial).opacity = ph ? 0.9 : 0.25;
      (rBlue.material as THREE.MeshBasicMaterial).opacity = ph ? 0.25 : 0.9;

      // the figure breathes; eyes and green light pulse; cape sways
      fig.rotation.y = -0.35 + Math.sin(t * 0.4) * 0.1;
      fig.userData.cape.rotation.z = Math.sin(t * 1.3) * 0.03;
      green.intensity = 16 + Math.sin(t * 2.2) * 6;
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
          m.s.position.set(FX + Math.cos(m.a) * m.r, 0.2 + ((m.y + t * 0.25) % 2.6), Math.sin(m.a) * m.r);
          (m.s.material as THREE.SpriteMaterial).opacity = 0.35;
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
