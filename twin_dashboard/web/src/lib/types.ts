// Shapes served by the twin server. Positions are in the manifest's map frame: metres, z up.

export type Vec2 = [number, number];
export type Vec3 = [number, number, number];

export interface Wall { id: string; start: Vec2; end: Vec2; height: number }
export interface Aisle { id: string; category: string; polygon: Vec2[] }
export interface Shelf {
  id: string;
  aisle_id: string;
  pose: { position: Vec3; yaw: number }; // yaw: the direction the shelf front faces
  size: Vec3; // length along the shelf, depth, height
  levels: number;
  level_heights?: number[]; // board-top heights, level 1 first
  slots_per_level: number | number[]; // one count for every level, or one per level
}
export interface CameraSpec {
  id: string;
  name: string;
  // quat_xyzw uses the "world" convention: the camera looks along its body +x axis, z up.
  pose: { position: Vec3; quat_xyzw: [number, number, number, number] };
  hfov_deg: number;
  width: number;
  height: number;
  image_topic?: string;
  camera_info_topic?: string;
}
export interface SpawnPoint { id: string; position: Vec3; yaw: number }

export interface Manifest {
  scene_id: string;
  units: string;
  frame_id: string;
  bounds: { min: number[]; max: number[] };
  walls: Wall[];
  aisles: Aisle[];
  endcaps?: Aisle[];
  shelves: Shelf[];
  cameras: CameraSpec[];
  spawn_points: SpawnPoint[];
}

export interface InventoryItem {
  sku: string;
  name: string;
  category: string;
  aisle_id: string;
  shelf_id: string;
  level: number; // 1 = base deck
  slot: number; // 1-based facing number on the level
  position: Vec3; // base centre of the front unit, on the board
  empty: boolean;
  quantity?: number;
  capacity?: number;
}

export interface StockCount { total: number; empty: number; fill: number }
export interface Summary {
  aisles: (StockCount & { id: string; category: string })[];
  shelves: Record<string, StockCount>;
  totals: StockCount;
  version: number;
}

export type RobotKind = "quadruped" | "humanoid" | "mobile_manipulator" | "mobile";
export interface Robot {
  id: string;
  name: string;
  model: string; // model id, e.g. unitree_go2; picks the 3D model
  model_label?: string; // display name of the model
  kind: RobotKind;
  role?: string; // scout | manipulator | carrier | humanoid
  payload?: string; // scout_360 | d1_arm | tote | none
  payload_label?: string;
  sensors?: { id?: string; type?: string; [k: string]: unknown }[];
  namespace: string;
  software_version: string;
  color: string;
  status: string; // idle | navigating | patrolling | docking | charging | online | offline
  battery: number | null;
  mission: string;
  pose: { x: number; y: number; yaw: number } | null;
  path?: Vec2[];
  goal?: Vec2 | null;
  odometer?: number;
  joints?: Record<string, number>; // URDF joint name -> angle, radians
  updated?: number;
}

export interface TwinEvent {
  id: number;
  t: number; // unix seconds
  level: "info" | "warning" | "critical";
  source: string;
  message: string;
  robot_id?: string;
  camera_id?: string;
  shelf_id?: string;
}

export interface ServerConfig {
  source: string;
  scene_id: string;
  frame_id: string;
  cameras: { id: string; name: string }[];
  camera_max_fps: number;
}

export type RobotCommand =
  | { type: "go_to"; x: number; y: number; yaw?: number }
  | { type: "patrol"; waypoints?: Vec2[] }
  | { type: "stop" }
  | { type: "dock" };
