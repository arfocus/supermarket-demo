// Payloads mounted on a Go2's back, built from three.js primitives (scout kit, tote) or loaded
// from a URDF (D1-T arm). All positions are metres in the Go2 base frame, whose top deck is at
// z = 0.057.

import * as THREE from "three";
import type { URDFRobot } from "urdf-loader";
import { cloneRobot, loadRobotModel } from "./robotModels";

export type PayloadId = "scout_360" | "d1_arm" | "tote" | "none";

const DECK_Z = 0.057;
const dark = () => new THREE.MeshStandardMaterial({ color: "#1d222b", metalness: 0.55, roughness: 0.38 });
const satin = () => new THREE.MeshStandardMaterial({ color: "#aeb4bf", metalness: 0.35, roughness: 0.42 });

function box(sx: number, sy: number, sz: number, mat: THREE.Material, x: number, y: number, z: number): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), mat);
  m.position.set(x, y, z);
  return m;
}

/** Cylinder standing along z (three.js cylinders run along y, so they are turned upright). */
function cyl(r: number, h: number, mat: THREE.Material, x: number, y: number, z: number, seg = 24): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), mat);
  m.rotation.x = Math.PI / 2;
  m.position.set(x, y, z);
  return m;
}

/**
 * 360° perception kit: a compute box on the deck, a cross-shaped top plate (225 x 225 mm) on four
 * standoffs, one camera at the end of each arm looking outward, and a 16-channel spinning lidar on
 * a short mast. The lidar's rotating head is named "lidar_spin" so the caller can turn it.
 */
export function buildScoutKit(): THREE.Group {
  const g = new THREE.Group();
  const plateZ = DECK_Z + 0.048;
  g.add(box(0.13, 0.095, 0.034, dark(), -0.01, 0, DECK_Z + 0.017)); // compute box
  for (const [x, y] of [[0.05, 0.05], [0.05, -0.05], [-0.05, 0.05], [-0.05, -0.05]]) {
    g.add(cyl(0.004, 0.045, satin(), x, y, DECK_Z + 0.0225, 8)); // standoffs
  }
  g.add(box(0.225, 0.07, 0.006, dark(), 0, 0, plateZ));
  g.add(box(0.07, 0.225, 0.006, dark(), 0, 0, plateZ));
  const lensMat = new THREE.MeshStandardMaterial({ color: "#0b1320", metalness: 0.9, roughness: 0.15 });
  const ringMat = new THREE.MeshStandardMaterial({ color: "#38bdf8", emissive: "#38bdf8", emissiveIntensity: 1.2 });
  for (let i = 0; i < 4; i++) {
    const a = (i * Math.PI) / 2;
    const cam = new THREE.Group();
    cam.add(box(0.03, 0.05, 0.028, satin(), 0, 0, 0));
    const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.009, 0.009, 0.01, 16), lensMat);
    lens.rotation.z = Math.PI / 2; // lens axis along +x, the camera's view direction
    lens.position.x = 0.018;
    cam.add(lens);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.011, 0.0015, 6, 20), ringMat);
    ring.rotation.y = Math.PI / 2;
    ring.position.x = 0.0235;
    cam.add(ring);
    cam.position.set(Math.cos(a) * 0.1, Math.sin(a) * 0.1, plateZ + 0.017);
    cam.rotation.z = a;
    g.add(cam);
  }
  g.add(cyl(0.012, 0.05, satin(), 0, 0, plateZ + 0.028, 12)); // mast
  const lidarZ = plateZ + 0.053 + 0.036;
  g.add(cyl(0.0515, 0.072, dark(), 0, 0, lidarZ, 32)); // lidar housing
  const head = new THREE.Group();
  head.name = "lidar_spin";
  head.position.set(0, 0, lidarZ);
  const band = new THREE.Mesh(new THREE.CylinderGeometry(0.0525, 0.0525, 0.026, 32, 1, true),
    new THREE.MeshStandardMaterial({ color: "#0f172a", metalness: 0.2, roughness: 0.1, side: THREE.DoubleSide }));
  band.rotation.x = Math.PI / 2;
  head.add(band);
  head.add(box(0.008, 0.012, 0.022, ringMat, 0.051, 0, 0)); // a lit window that shows the spin
  g.add(head);
  return g;
}

/** Open plastic tote: inner 0.30 x 0.22 x 0.11 m, floor at (-0.02, 0, 0.059), with a few products inside. */
export function buildTote(): THREE.Group {
  const g = new THREE.Group();
  const t = 0.006, L = 0.3, W = 0.22, H = 0.11, x0 = -0.02, floor = 0.059;
  const plastic = new THREE.MeshStandardMaterial({ color: "#2f6fb5", metalness: 0.05, roughness: 0.6 });
  g.add(box(L + 2 * t, W + 2 * t, t, plastic, x0, 0, floor - t / 2));
  g.add(box(t, W + 2 * t, H, plastic, x0 + L / 2 + t / 2, 0, floor + H / 2));
  g.add(box(t, W + 2 * t, H, plastic, x0 - L / 2 - t / 2, 0, floor + H / 2));
  g.add(box(L, t, H, plastic, x0, W / 2 + t / 2, floor + H / 2));
  g.add(box(L, t, H, plastic, x0, -W / 2 - t / 2, floor + H / 2));
  const items: [number, number, number, number, number, string][] = [
    [0.09, 0.07, 0.12, -0.08, 0.05, "#e11d48"], [0.08, 0.06, 0.09, 0.02, -0.05, "#f59e0b"], [0.06, 0.06, 0.07, 0.09, 0.05, "#10b981"],
  ];
  for (const [sx, sy, sz, x, y, c] of items) {
    g.add(box(sx, sy, sz, new THREE.MeshStandardMaterial({ color: c, roughness: 0.5 }), x0 + x, y, floor + sz / 2));
  }
  return g;
}

/** The D1-T arm, mounted with its base_link at (-0.02, 0, 0.057) in the Go2 base frame. */
export async function buildD1Arm(): Promise<URDFRobot> {
  const arm = cloneRobot(await loadRobotModel("unitree_d1"));
  arm.position.set(-0.02, 0, DECK_Z);
  return arm;
}
