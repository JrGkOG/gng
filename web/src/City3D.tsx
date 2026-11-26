import { useEffect, useRef } from "react";
import * as THREE from "three";

export interface PodBlip { uid: string; gone: boolean }

/**
 * Neon synthwave city: endless grid road, striped sun, wireframe mountains,
 * towers on both sides, and one glowing cube per pod (removed pods fall).
 * Renders only while visible; pixel ratio capped for speed.
 */
export default function City3D({ pods }: { pods: PodBlip[] }) {
  const host = useRef<HTMLDivElement>(null);
  const podsRef = useRef(pods);
  podsRef.current = pods;

  useEffect(() => {
    const el = host.current!;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.fog = new THREE.Fog(0x2a0a45, 30, 120);
    const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 300);
    camera.position.set(0, 4, 14);

    // sky gradient + stripes on the sun via a tiny shader
    const sun = new THREE.Mesh(
      new THREE.CircleGeometry(22, 64),
      new THREE.ShaderMaterial({
        transparent: true, fog: false,
        uniforms: { t: { value: 0 } },
        vertexShader: "varying vec2 v; void main(){ v=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }",
        fragmentShader: `uniform float t; varying vec2 v;
          void main(){
            vec3 top=vec3(1.,.88,.3), bot=vec3(1.,.18,.53);
            vec3 c=mix(bot,top,v.y);
            float y=v.y; float band=step(.5,fract((y+t*.04)*14.)); float cut=y<.48? band:1.;
            gl_FragColor=vec4(c, cut);
          }`,
      }),
    );
    sun.position.set(0, 9, -90);
    scene.add(sun);

    // grid road
    const grid = new THREE.GridHelper(400, 160, 0xff2e88, 0xb14cff);
    (grid.material as THREE.Material).transparent = true;
    (grid.material as THREE.Material).opacity = 0.55;
    scene.add(grid);

    // wireframe mountains
    const mtnGeo = new THREE.PlaneGeometry(200, 40, 50, 10);
    const pos = mtnGeo.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), y = pos.getY(i);
      const edge = Math.min(1, Math.abs(x) / 30);
      pos.setZ(i, (Math.sin(x * 0.3) * 3 + Math.random() * 4) * edge * (y > -10 ? 1 : 0));
    }
    const mtn = new THREE.Mesh(mtnGeo, new THREE.MeshBasicMaterial({ color: 0x2de2e6, wireframe: true, transparent: true, opacity: 0.35 }));
    mtn.rotation.x = -Math.PI / 2.3;
    mtn.position.set(0, 0, -70);
    scene.add(mtn);

    // towers
    const towers = new THREE.Group();
    const towerMat = new THREE.MeshBasicMaterial({ color: 0x12041f });
    const edgeMat = new THREE.LineBasicMaterial({ color: 0xff2e88, transparent: true, opacity: 0.8 });
    for (let i = 0; i < 26; i++) {
      const h = 4 + Math.random() * 16, w = 1.5 + Math.random() * 2;
      const g = new THREE.BoxGeometry(w, h, w);
      const m = new THREE.Mesh(g, towerMat);
      const side = i % 2 ? 1 : -1;
      m.position.set(side * (12 + Math.random() * 20), h / 2, -10 - Math.random() * 80);
      const e = new THREE.LineSegments(new THREE.EdgesGeometry(g), edgeMat);
      m.add(e);
      towers.add(m);
    }
    scene.add(towers);

    // pods
    const podGroup = new THREE.Group();
    scene.add(podGroup);
    const podMeshes = new Map<string, THREE.Mesh>();
    const syncPods = () => {
      const want = podsRef.current;
      want.forEach((p, i) => {
        let m = podMeshes.get(p.uid);
        if (!m) {
          m = new THREE.Mesh(new THREE.BoxGeometry(1.4, 1.4, 1.4), new THREE.MeshBasicMaterial({ color: 0xffe14d, transparent: true }));
          m.add(new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry), new THREE.LineBasicMaterial({ color: 0xffffff })));
          m.position.set((i - (want.length - 1) / 2) * 3.2, 3.5, 2);
          podMeshes.set(p.uid, m);
          podGroup.add(m);
        }
        m.userData.gone = p.gone;
        (m.material as THREE.MeshBasicMaterial).color.set(p.gone ? 0xff3b3b : 0xffe14d);
      });
    };

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      renderer.setSize(w, h, false);
      camera.aspect = w / Math.max(1, h);
      camera.updateProjectionMatrix();
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(el);

    let mx = 0, my = 0;
    const move = (e: PointerEvent) => { mx = e.clientX / innerWidth - 0.5; my = e.clientY / innerHeight - 0.5; };
    addEventListener("pointermove", move);

    let visible = true, raf = 0;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(tick); });
    io.observe(el);

    const clock = new THREE.Clock();
    function tick() {
      raf = 0;
      if (!visible) return;
      const t = clock.getElapsedTime();
      syncPods();
      if (!reduced) {
        grid.position.z = (t * 6) % 2.5;
        towers.children.forEach((m) => { m.position.z += 0.25; if (m.position.z > 15) m.position.z -= 95; });
        camera.position.x += (mx * 6 - camera.position.x) * 0.05;
        camera.position.y += (4 - my * 3 - camera.position.y) * 0.05;
        podGroup.children.forEach((m, i) => {
          if (m.userData.gone) { m.position.y = Math.max(-2, m.position.y - 0.05); m.rotation.z += 0.03; }
          else { m.position.y = 3.5 + Math.sin(t * 2 + i) * 0.4; m.rotation.y = t + i; m.rotation.x = t * 0.6; }
        });
      }
      (sun.material as THREE.ShaderMaterial).uniforms.t.value = t;
      camera.lookAt(0, 3, -20);
      renderer.render(scene, camera);
      if (!reduced) raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf); io.disconnect(); ro.disconnect(); removeEventListener("pointermove", move);
      renderer.dispose(); el.removeChild(renderer.domElement);
    };
  }, []);

  return <div ref={host} className="city3d" aria-hidden />;
}
