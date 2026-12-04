// Loads robot URDFs (served from /robots/<model>/robot.urdf, meshes as GLB) into three.js.
// Each model loads once; every robot on screen gets its own clone so joints move independently.

import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import URDFLoader, { type URDFRobot } from "urdf-loader";

/** Rest pose applied on load. For walking robots it is the standing pose, measured so the feet rest on z = 0. */
const STAND: Record<string, Record<string, number>> = {
  unitree_go2: Object.fromEntries(
    ["FL", "FR", "RL", "RR"].flatMap((l) => [[`${l}_hip_joint`, 0], [`${l}_thigh_joint`, 0.8], [`${l}_calf_joint`, -1.5]]),
  ),
  unitree_g1: {
    left_hip_pitch_joint: -0.12, right_hip_pitch_joint: -0.12, left_knee_joint: 0.3, right_knee_joint: 0.3,
    left_ankle_pitch_joint: -0.18, right_ankle_pitch_joint: -0.18, left_shoulder_pitch_joint: 0.2,
    right_shoulder_pitch_joint: 0.2, left_shoulder_roll_joint: 0.22, right_shoulder_roll_joint: -0.22,
    left_elbow_joint: 0.9, right_elbow_joint: 0.9,
  },
  // D1-T arm folded flat over the Go2's back.
  unitree_d1: { Joint1: 0, Joint2: -1.2, Joint3: 1.3, Joint4: 0, Joint5: 0.9, Joint6: 0, Joint_L: 0.012, Joint_R: 0.012 },
};

export const KNOWN_MODELS = new Set(Object.keys(STAND));

export interface LoadedModel {
  robot: URDFRobot;
  /** Height of the base link above the floor in the standing pose, metres. */
  baseHeight: number;
}

const cache = new Map<string, Promise<LoadedModel>>();

/**
 * Re-skin a mesh for the dark console: keep the robot's own colour, but lift very dark parts
 * so they still read against the floor, and use a satin PBR finish.
 */
function restyle(mesh: THREE.Mesh): void {
  if (!mesh.geometry.getAttribute("normal")) mesh.geometry.computeVertexNormals();
  const src = mesh.material as THREE.MeshStandardMaterial;
  const color = (src?.color ?? new THREE.Color("#b0b4bb")).clone();
  const hsl = { h: 0, s: 0, l: 0 };
  color.getHSL(hsl);
  color.setHSL(hsl.h, hsl.s * 0.6, Math.max(hsl.l, 0.16));
  // Double-sided: some exported shells have mixed triangle winding.
  mesh.material = new THREE.MeshStandardMaterial({ color, metalness: 0.35, roughness: 0.42, side: THREE.DoubleSide });
  mesh.raycast = () => {}; // clicks go to the robot's hit box, not the 50k-triangle mesh
}

export function loadRobotModel(model: string): Promise<LoadedModel> {
  let p = cache.get(model);
  if (p) return p;
  p = new Promise<LoadedModel>((resolve, reject) => {
    const manager = new THREE.LoadingManager();
    const gltf = new GLTFLoader(manager);
    const loader = new URDFLoader(manager);
    loader.loadMeshCb = (path, _manager, _material, done) =>
      gltf.load(path, (g) => done(g.scene), undefined, (e) => done(null as never, e as Error));
    let robot: URDFRobot | null = null;
    manager.onLoad = () => {
      if (!robot) return;
      robot.traverse((o) => { if ((o as THREE.Mesh).isMesh) restyle(o as THREE.Mesh); });
      for (const [j, v] of Object.entries(STAND[model] ?? {})) robot.setJointValue(j, v);
      robot.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(robot);
      resolve({ robot, baseHeight: -box.min.z });
    };
    manager.onError = (url) => reject(new Error(`cannot load ${url}`));
    loader.load(`/robots/${model}/robot.urdf`, (r) => { robot = r; }, undefined, reject);
  });
  cache.set(model, p);
  return p;
}

/** A new, independently posable copy of a loaded model. */
export function cloneRobot(m: LoadedModel): URDFRobot {
  return m.robot.clone(true) as URDFRobot;
}
