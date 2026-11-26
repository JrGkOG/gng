import { useEffect, useRef } from "react";
import * as THREE from "three";
import { sign } from "./City3D";
import { mountScene } from "./Scene";

export interface Gate { offset_ms: number; label: string; kind: "request" | "pod" }

const COLOR = { request: "#ffe14d", pod: "#ff2e88", fail: "#ff3b3b" };

/**
 * "The rollout run": the camera drives down a neon highway; each real event of the
 * selected run is a gate placed at its time, with a sign saying what happened.
 */
export default function ReplayRun3D({ gates, runId }: { gates: Gate[]; runId: string }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const max = Math.max(1, ...gates.map((g) => g.offset_ms));
    const LEN = 90; // world units for the whole run
    return mountScene(host.current!, (scene, camera) => {
      scene.fog = new THREE.Fog(0x12041f, 10, 70);
      const grid = new THREE.GridHelper(300, 120, 0x2de2e6, 0x6b2bd9);
      (grid.material as THREE.Material).transparent = true; (grid.material as THREE.Material).opacity = 0.4;
      scene.add(grid);
      // road edges
      for (const x of [-3, 3]) {
        const edge = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.06, LEN + 20), new THREE.MeshBasicMaterial({ color: 0xff2e88 }));
        edge.position.set(x, 0.03, -LEN / 2); scene.add(edge);
      }
      const start = sign("ROLLOUT START", `${runId} · 0 ms`, "#2de2e6");
      start.position.set(0, 4.2, -2); scene.add(start);
      const end = sign("ROLLOUT DONE", `${max} ms`, "#9dffb0");
      end.position.set(0, 4.2, -LEN - 4); scene.add(end);

      gates.forEach((g, i) => {
        const z = -(g.offset_ms / max) * LEN - 4;
        const col = /failed|unobserved|not observed/.test(g.label) ? COLOR.fail : COLOR[g.kind];
        const arch = new THREE.Mesh(new THREE.TorusGeometry(3.2, 0.09, 8, 40, Math.PI), new THREE.MeshBasicMaterial({ color: col }));
        arch.position.set(0, 0, z); scene.add(arch);
        const [head, ...rest] = g.label.split(": ");
        const s = sign(`${g.offset_ms} ms`, (rest.join(": ") || head).slice(0, 30), col);
        s.position.set(i % 2 ? 4.6 : -4.6, 2.6, z); s.scale.set(4.8, 1.5, 1);
        scene.add(s);
      });

      const car = new THREE.Group();
      const body = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.45, 2.4), new THREE.MeshBasicMaterial({ color: 0x12041f }));
      body.add(new THREE.LineSegments(new THREE.EdgesGeometry(body.geometry), new THREE.LineBasicMaterial({ color: 0xffe14d })));
      body.position.y = 0.35; car.add(body);
      const lights = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.12, 0.05), new THREE.MeshBasicMaterial({ color: 0xff2e88 }));
      lights.position.set(0, 0.45, 1.22); car.add(lights);
      scene.add(car);

      return (t, p) => {
        const k = (t % 12) / 12; // one drive every 12 s
        const z = -k * (LEN + 6);
        car.position.z = z - 6;
        car.position.x = Math.sin(t * 1.3) * 0.6;
        camera.position.set(p.x < 2 ? p.x * 2 : 0, 2.6 + (p.y < 2 ? p.y : 0), z + 2);
        camera.lookAt(0, 1.4, z - 12);
        grid.position.z = Math.floor(z / 2.5) * 2.5;
        lights.visible = Math.sin(t * 8) > 0;
      };
    });
  }, [gates, runId]);
  return <div ref={host} className="scene3d replay3d" aria-hidden />;
}
