import * as THREE from 'three';

/** Minimal Three.js viewer: meters, Y-up, floor at y=0. Tuned for weak tablet GPUs. */
export function createViewer(container: HTMLElement) {
  const renderer = new THREE.WebGLRenderer({ antialias: false, powerPreference: 'low-power' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x1e1f22);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 2));
  scene.add(new THREE.GridHelper(10, 10, 0x666666, 0x333333));

  const camera = new THREE.PerspectiveCamera(50, 1, 0.05, 100);
  camera.position.set(2.5, 2, 3);
  camera.lookAt(0, 0.5, 0);

  function resize() {
    const w = container.clientWidth;
    const h = container.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / Math.max(h, 1);
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(container);
  resize();

  return { renderer, scene, camera };
}
