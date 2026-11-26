import { useEffect, useRef } from "react";
import * as THREE from "three";

export interface PodBlip { uid: string; gone: boolean }

/** A canvas-texture sign that always faces the camera. */
export function sign(text: string, sub: string, color: string) {
  const c = document.createElement("canvas");
  c.width = 512; c.height = 160;
  const g = c.getContext("2d")!;
  g.fillStyle = "rgba(20,6,30,.82)"; g.fillRect(0, 0, 512, 160);
  g.strokeStyle = color; g.lineWidth = 6; g.strokeRect(3, 3, 506, 154);
  g.textAlign = "center";
  const fit = (t: string, px: number, family: string) => { let s = px; do { g.font = `${family.startsWith("italic") ? "italic " : ""}${s}px ${family.replace("italic ", "")}`; s -= 2; } while (g.measureText(t).width > 480 && s > 10); };
  g.fillStyle = color; fit(text, 64, "Cinzel, Georgia, serif"); g.fillText(text, 256, 78);
  g.fillStyle = "#fff4ec"; fit(sub, 26, "'JetBrains Mono', monospace"); g.fillText(sub, 256, 126);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), transparent: true, depthWrite: false }));
  s.scale.set(6.4, 2, 1);
  return s;
}

/** Vice-style palm silhouette, original. */
function palmTree() {
  const g = new THREE.Group();
  const dark = new THREE.MeshBasicMaterial({ color: 0x1a0626 });
  const glow = new THREE.LineBasicMaterial({ color: 0xff4fa3, transparent: true, opacity: 0.8 });
  const pts: THREE.Vector3[] = [];
  for (let i = 0; i <= 8; i++) pts.push(new THREE.Vector3(Math.sin(i / 8) * 1.6, i * 1.1, 0));
  const trunk = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 16, 0.22, 5), dark);
  g.add(trunk);
  const top = pts[pts.length - 1];
  for (let k = 0; k < 7; k++) {
    const a = (k / 7) * Math.PI * 2;
    const f: THREE.Vector3[] = [];
    for (let j = 0; j <= 6; j++) {
      const r = j * 0.75;
      f.push(new THREE.Vector3(top.x + Math.cos(a) * r, top.y + 0.6 * j - 0.12 * j * j, Math.sin(a) * r));
    }
    const curve = new THREE.CatmullRomCurve3(f);
    g.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 10, 0.12, 3), dark));
    g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(14)), glow));
  }
  return g;
}


/** Original gothic spire: iron tower, pointed roof, glowing emerald slit windows and gold edges. */
function spire() {
  const g = new THREE.Group();
  const h = 7 + Math.random() * 7;
  const body = new THREE.Mesh(new THREE.BoxGeometry(1.6, h, 1.6), new THREE.MeshBasicMaterial({ color: 0x0b140f }));
  body.position.y = h / 2;
  body.add(new THREE.LineSegments(new THREE.EdgesGeometry(body.geometry), new THREE.LineBasicMaterial({ color: 0xd4af37, transparent: true, opacity: 0.55 })));
  for (let y = 1.5; y < h - 1; y += 2.2) {
    const w = new THREE.Mesh(new THREE.PlaneGeometry(0.25, 0.9), new THREE.MeshBasicMaterial({ color: 0x39ff88 }));
    w.position.set(0, y - h / 2, 0.81); body.add(w);
  }
  const roof = new THREE.Mesh(new THREE.ConeGeometry(1.3, 3.2, 4), new THREE.MeshBasicMaterial({ color: 0x0b140f }));
  roof.position.y = h + 1.6; roof.rotation.y = Math.PI / 4;
  roof.add(new THREE.LineSegments(new THREE.EdgesGeometry(roof.geometry), new THREE.LineBasicMaterial({ color: 0xd4af37 })));
  g.add(body, roof);
  return g;
}

/**
 * San Draincisco: an OLD POD and a NEW POD at the end of a neon road, Flagsmith above.
 * Palms line the road; a cursor spotlight lights up the road and nearby requests.
 */
export default function City3D({ pods }: { pods: PodBlip[] }) {
  const host = useRef<HTMLDivElement>(null);
  const live = useRef({ pods });
  live.current = { pods };

  useEffect(() => {
    const el = host.current!;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.fog = new THREE.Fog(0x3a0f4a, 35, 130);
    const camera = new THREE.PerspectiveCamera(58, 1, 0.1, 300);
    camera.position.set(0, 5, 16);

    // striped sun
    const sun = new THREE.Mesh(new THREE.CircleGeometry(24, 64), new THREE.ShaderMaterial({
      transparent: true, fog: false, uniforms: { t: { value: 0 } },
      vertexShader: "varying vec2 v; void main(){ v=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }",
      fragmentShader: `uniform float t; varying vec2 v; void main(){
        vec3 c=mix(vec3(1.,.25,.55),vec3(1.,.82,.3),v.y);
        float band=step(.5,fract((v.y+t*.03)*14.)); gl_FragColor=vec4(c, v.y<.48? band:1.); }`,
    }));
    sun.position.set(0, 10, -100);
    scene.add(sun);

    // road grid
    const grid = new THREE.GridHelper(400, 160, 0xff4fa3, 0x39ff88);
    (grid.material as THREE.Material).transparent = true;
    (grid.material as THREE.Material).opacity = 0.45;
    scene.add(grid);

    // cursor spotlight on the road
    const spot = new THREE.Mesh(new THREE.CircleGeometry(4, 48), new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: "varying vec2 v; void main(){ v=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }",
      fragmentShader: "varying vec2 v; void main(){ float d=distance(v,vec2(.5)); gl_FragColor=vec4(.22,1.,.53, smoothstep(.5,0.,d)*.7); }",
    }));
    spot.rotation.x = -Math.PI / 2;
    spot.position.y = 0.02;
    scene.add(spot);

    // palms along both sides
    const palms = new THREE.Group();
    for (let i = 0; i < 16; i++) {
      const p = i % 3 === 0 ? spire() : palmTree();
      const side = i % 2 ? 1 : -1;
      p.position.set(side * (11 + (i % 3) * 2), 0, -8 * Math.floor(i / 2) + 6);
      p.rotation.y = side > 0 ? Math.PI : 0;
      p.scale.setScalar(0.9 + (i % 4) * 0.12);
      palms.add(p);
    }
    scene.add(palms);

    // pods: buildings at the end of the road
    const POD_Z = -24;
    const podMat = (c: number) => new THREE.MeshBasicMaterial({ color: c, transparent: true, opacity: 0.9 });
    const oldPod = new THREE.Mesh(new THREE.BoxGeometry(5, 7, 4), podMat(0x8a6d1d));
    const newPod = new THREE.Mesh(new THREE.BoxGeometry(5, 7, 4), podMat(0x1d8a50));
    [oldPod, newPod].forEach((m) => m.add(new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry), new THREE.LineBasicMaterial({ color: 0xffffff }))));
    oldPod.position.set(-4.5, 3.5, POD_Z);
    newPod.position.set(4.5, 3.5, POD_Z);
    scene.add(oldPod, newPod);
    const oldSign = sign("DOOMED POD", "old version · draining at preStop", "#d4af37");
    const newSign = sign("RISING POD", "new version · ready, takes the traffic", "#39ff88");
    oldSign.position.set(-4.5, 9.2, POD_Z); newSign.position.set(4.5, 9.2, POD_Z);
    const flagSign = sign("FLAGSMITH", "decrees how the doomed pod falls", "#7fd8ff");
    flagSign.position.set(0, 13.4, POD_Z - 2); flagSign.scale.set(6, 1.9, 1);
    scene.add(oldSign, newSign, flagSign);
    // beam from Flagsmith sign to the old pod
    const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 3.2, 6), new THREE.MeshBasicMaterial({ color: 0x7fd8ff, transparent: true, opacity: 0.7 }));
    beam.position.set(-2.2, 11.2, POD_Z - 1); beam.rotation.z = -0.9;
    scene.add(beam);

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      renderer.setSize(w, h, false);
      camera.aspect = w / Math.max(1, h);
      camera.updateProjectionMatrix();
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(el);

    const ndc = new THREE.Vector2(), ray = new THREE.Raycaster(), ground = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), hit = new THREE.Vector3(0, 0, 4);
    let mx = 0, my = 0;
    const move = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      mx = (e.clientX - r.left) / r.width - 0.5; my = (e.clientY - r.top) / r.height - 0.5;
      ndc.set(mx * 2, -my * 2);
      ray.setFromCamera(ndc, camera);
      ray.ray.intersectPlane(ground, hit);
    };
    addEventListener("pointermove", move);

    let visible = true, raf = 0;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(tick); });
    io.observe(el);

    const clock = new THREE.Clock();
    function tick() {
      raf = 0;
      if (!visible) return;
      const t = clock.getElapsedTime();
      const { pods: ps } = live.current;
      const oldGone = ps.length > 0 && ps.some((p) => p.gone);

      if (!reduced) {
        grid.position.z = (t * 6) % 2.5;
        palms.children.forEach((p) => { p.position.z += 0.12; if (p.position.z > 18) p.position.z -= 64; });
        camera.position.x += (mx * 7 - camera.position.x) * 0.05;
        camera.position.y += (5 - my * 3 - camera.position.y) * 0.05;
      }
      spot.position.x += (hit.x - spot.position.x) * 0.2;
      spot.position.z += (hit.z - spot.position.z) * 0.2;

      // old pod sinks once it's deleted in the selected run
      oldPod.position.y += ((oldGone ? -4 : 3.5) - oldPod.position.y) * 0.03;
      (oldPod.material as THREE.MeshBasicMaterial).opacity = oldGone ? 0.35 : 0.9;
      oldSign.material.opacity = oldGone ? 0.4 : 1;

      (sun.material as THREE.ShaderMaterial).uniforms.t.value = t;
      beam.visible = Math.sin(t * 3) > -0.6;
      camera.lookAt(0, 4, -20);
      renderer.render(scene, camera);
      raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf); io.disconnect(); ro.disconnect(); removeEventListener("pointermove", move);
      renderer.dispose(); el.removeChild(renderer.domElement);
    };
  }, []);

  return <div ref={host} className="city3d" aria-hidden />;
}
