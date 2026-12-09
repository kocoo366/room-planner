import * as THREE from 'three';
import { createViewer } from './shared/viewer';

const view = document.getElementById('view')!;
const info = document.getElementById('info')!;
const { renderer, scene, camera } = createViewer(view);

// T01 smoke test: 1 m cube sitting on the floor (bottom at y=0)
const cube = new THREE.Mesh(
  new THREE.BoxGeometry(1, 1, 1),
  new THREE.MeshStandardMaterial({ color: 0x4f8cff }),
);
cube.position.y = 0.5;
scene.add(cube);

info.textContent = `v${__APP_VERSION__} · three r${THREE.REVISION}`;

renderer.setAnimationLoop((t) => {
  cube.rotation.y = t / 1000;
  renderer.render(scene, camera);
});
