import * as THREE from "three";

/** A canvas-texture sign that always faces the camera. */
export function sign(text: string, sub: string, color: string) {
  const c = document.createElement("canvas");
  c.width = 512; c.height = 160;
  const g = c.getContext("2d")!;
  g.fillStyle = "rgba(5,10,8,.82)"; g.fillRect(0, 0, 512, 160);
  g.strokeStyle = color; g.lineWidth = 6; g.strokeRect(3, 3, 506, 154);
  g.textAlign = "center";
  const fit = (t: string, px: number, family: string) => { let s = px; do { g.font = `${family.startsWith("italic") ? "italic " : ""}${s}px ${family.replace("italic ", "")}`; s -= 2; } while (g.measureText(t).width > 480 && s > 10); };
  g.fillStyle = color; fit(text, 64, "Cinzel, Georgia, serif"); g.fillText(text, 256, 78);
  g.fillStyle = "#fff4ec"; fit(sub, 26, "'JetBrains Mono', monospace"); g.fillText(sub, 256, 126);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), transparent: true, depthWrite: false }));
  s.scale.set(6.4, 2, 1);
  return s;
}


/**
 * Shared setup for the smaller 3D scenes: renderer sized to its host, renders only
 * while visible, cleans up on dispose. `frame(t, pointer)` is called each frame.
 */
export function mountScene(
  el: HTMLElement,
  build: (scene: THREE.Scene, camera: THREE.PerspectiveCamera) => (t: number, p: THREE.Vector2) => void,
) {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  el.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(55, 1, 0.1, 400);
  const frame = build(scene, camera);

  const resize = () => {
    const w = el.clientWidth, h = el.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / Math.max(1, h);
    camera.updateProjectionMatrix();
  };
  resize();
  const ro = new ResizeObserver(resize);
  ro.observe(el);

  const pointer = new THREE.Vector2(9, 9);
  const move = (e: PointerEvent) => {
    const r = el.getBoundingClientRect();
    pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  };
  const leave = () => pointer.set(9, 9);
  el.addEventListener("pointermove", move);
  el.addEventListener("pointerleave", leave);

  let visible = false, raf = 0;
  const clock = new THREE.Clock();
  const tick = () => {
    raf = 0;
    if (!visible) return;
    frame(reduced ? 0 : clock.getElapsedTime(), pointer);
    renderer.render(scene, camera);
    if (!reduced) raf = requestAnimationFrame(tick);
  };
  const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(tick); });
  io.observe(el);

  return () => {
    cancelAnimationFrame(raf); io.disconnect(); ro.disconnect();
    el.removeEventListener("pointermove", move); el.removeEventListener("pointerleave", leave);
    scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose?.();
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((x) => x.dispose());
    });
    renderer.dispose(); el.removeChild(renderer.domElement);
  };
}
