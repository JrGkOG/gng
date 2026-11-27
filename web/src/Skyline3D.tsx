import { useEffect, useRef } from "react";
import * as THREE from "three";
import { mountScene, sign } from "./Scene";
import { excludedTotal, type EnvironmentResult } from "./api";

const HUE: Record<string, number> = { none: 0xff4d3d, prestop_sleep: 0x7fd8ff, sleep_then_drain: 0x39ff88, drain_then_exit: 0xd4af37 };

/**
 * Drain Heights: one tower per shutdown strategy. Height = valid runs,
 * red top = valid runs that dropped requests, searchlight crown = the selected mode (if any).
 * The tower under the cursor lights up.
 */
export default function Skyline3D({ env }: { env: EnvironmentResult }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => mountScene(host.current!, (scene, camera) => {
    scene.fog = new THREE.Fog(0x050a08, 20, 80);
    const grid = new THREE.GridHelper(120, 60, 0xd4af37, 0x1d2b24);
    (grid.material as THREE.Material).transparent = true; (grid.material as THREE.Material).opacity = 0.5;
    scene.add(grid);
    const most = Math.max(1, ...env.arms.map((a) => a.valid_runs));
    const towers: THREE.Mesh[] = [];
    const n = env.arms.length;
    env.arms.forEach((a, i) => {
      const h = 2 + (a.valid_runs / most) * 12;
      const lossy = a.valid_runs - a.conversions;
      const x = (i - (n - 1) / 2) * 6;
      const mat = new THREE.MeshBasicMaterial({ color: HUE[a.mode] ?? 0xffffff, transparent: true, opacity: 0.55 });
      const t = new THREE.Mesh(new THREE.BoxGeometry(3.2, h, 3.2), mat);
      t.position.set(x, h / 2, 0);
      t.add(new THREE.LineSegments(new THREE.EdgesGeometry(t.geometry), new THREE.LineBasicMaterial({ color: 0xfff4ec })));
      t.userData = { base: 0.55 };
      // windows
      for (let y = 1; y < h - 0.5; y += 1.2) {
        const w = new THREE.Mesh(new THREE.PlaneGeometry(2.4, 0.25), new THREE.MeshBasicMaterial({ color: 0x39ff88, transparent: true, opacity: Math.random() * 0.6 + 0.2 }));
        w.position.set(0, y - h / 2, 1.61); t.add(w);
      }
      if (lossy > 0) {
        const dmg = Math.min(h * 0.6, (lossy / most) * 12);
        const red = new THREE.Mesh(new THREE.BoxGeometry(3.25, dmg, 3.25), new THREE.MeshBasicMaterial({ color: 0xff3b3b }));
        red.position.y = h / 2 - dmg / 2; t.add(red);
      }
      scene.add(t); towers.push(t);
      const s = sign(a.mode.toUpperCase(), `${a.conversions}/${a.valid_runs} zero-drop · ${excludedTotal(a)} excluded`, "#" + (HUE[a.mode] ?? 0xffffff).toString(16).padStart(6, "0"));
      s.position.set(x, h + 1.6, 0); s.scale.set(5.4, 1.7, 1); scene.add(s);
      if (env.decision.selected_mode === a.mode) {
        const beam = new THREE.Mesh(new THREE.ConeGeometry(2.5, 30, 24, 1, true), new THREE.MeshBasicMaterial({ color: 0xffe14d, transparent: true, opacity: 0.18, side: THREE.DoubleSide, depthWrite: false }));
        beam.position.set(x, h + 15, 0); beam.userData.spin = true; scene.add(beam);
      }
    });
    const picked = env.decision.selected_mode;
    const title = sign(picked ? "SELECTED" : "NO PICK", picked ? `${picked} · ${env.decision.label}` : env.decision.reason.replaceAll("_", " "), picked ? "#9dffb0" : "#ffb03b");
    title.position.set(0, 18, -6); title.scale.set(8, 2.5, 1); scene.add(title);

    const ray = new THREE.Raycaster();
    return (t, p) => {
      const a = t * 0.15;
      camera.position.set(Math.sin(a) * 15, 9, Math.cos(a) * 15);
      camera.lookAt(0, 7, 0);
      ray.setFromCamera(p, camera);
      const hit = ray.intersectObjects(towers, false)[0]?.object;
      towers.forEach((tw) => {
        const m = tw.material as THREE.MeshBasicMaterial;
        m.opacity += ((tw === hit ? 0.95 : tw.userData.base) - m.opacity) * 0.15;
      });
      scene.children.forEach((o) => { if (o.userData.spin) o.rotation.z = Math.sin(t) * 0.25; });
    };
  }), [env]);
  return <div ref={host} className="scene3d skyline3d" aria-hidden />;
}
