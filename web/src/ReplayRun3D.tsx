import { useEffect, useRef } from "react";
import * as THREE from "three";
import { sign } from "./City3D";
import { mountScene } from "./Scene";

export interface Gate { offset_ms: number; label: string; kind: "request" | "pod" }

const COLOR = { request: "#39ff88", pod: "#d4af37", fail: "#ff4d3d" };

/**
 * "The time loop": the camera follows a time orb down an emerald road; each real event of the
 * selected run is a gate placed at its time, with a sign saying what happened.
 */
export default function ReplayRun3D({ gates, runId }: { gates: Gate[]; runId: string }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const max = Math.max(1, ...gates.map((g) => g.offset_ms));
    const LEN = 90; // world units for the whole run
    return mountScene(host.current!, (scene, camera) => {
      scene.fog = new THREE.Fog(0x050a08, 10, 70);
      const grid = new THREE.GridHelper(300, 120, 0x39ff88, 0x1d5a38);
      (grid.material as THREE.Material).transparent = true; (grid.material as THREE.Material).opacity = 0.4;
      scene.add(grid);
      // road edges
      for (const x of [-3, 3]) {
        const edge = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.06, LEN + 20), new THREE.MeshBasicMaterial({ color: 0xd4af37 }));
        edge.position.set(x, 0.03, -LEN / 2); scene.add(edge);
      }
      const start = sign("THE LOOP BEGINS", `${runId} · 0 ms`, "#39ff88");
      start.position.set(0, 4.2, -2); scene.add(start);
      const end = sign("THE LOOP CLOSES", `${max} ms`, "#d4af37");
      end.position.set(0, 4.2, -LEN - 4); scene.add(end);

      gates.forEach((g, i) => {
        const z = -(g.offset_ms / max) * LEN - 4;
        const col = /failed|unobserved|not observed/.test(g.label) ? COLOR.fail : COLOR[g.kind];
        const arch = new THREE.Mesh(new THREE.TorusGeometry(3.2, 0.09, 8, 64), new THREE.MeshBasicMaterial({ color: col }));
        arch.position.set(0, 0, z); scene.add(arch);
        const [head, ...rest] = g.label.split(": ");
        const s = sign(`${g.offset_ms} ms`, (rest.join(": ") || head).slice(0, 30), col);
        s.position.set(i % 2 ? 4.6 : -4.6, 2.6, z); s.scale.set(4.8, 1.5, 1);
        scene.add(s);
      });

      const car = new THREE.Group(); // the "time orb" that travels the loop
      const orb = new THREE.Mesh(new THREE.SphereGeometry(0.55, 24, 16), new THREE.MeshBasicMaterial({ color: 0x39ff88 }));
      orb.position.y = 1.2; car.add(orb);
      const lights = new THREE.Mesh(new THREE.TorusGeometry(1, 0.05, 8, 48), new THREE.MeshBasicMaterial({ color: 0xd4af37 }));
      lights.position.y = 1.2; car.add(lights);
      scene.add(car);

      return (t, p) => {
        const k = (t % 12) / 12; // one drive every 12 s
        const z = -k * (LEN + 6);
        car.position.z = z - 6;
        car.position.x = Math.sin(t * 1.3) * 0.6;
        camera.position.set(p.x < 2 ? p.x * 2 : 0, 2.6 + (p.y < 2 ? p.y : 0), z + 2);
        camera.lookAt(0, 1.4, z - 12);
        grid.position.z = Math.floor(z / 2.5) * 2.5;
        lights.rotation.x = t * 2; lights.rotation.y = t * 3;
      };
    });
  }, [gates, runId]);
  return <div ref={host} className="scene3d replay3d" aria-hidden />;
}
