export type TrashType =
  | 'plastic_bottle'
  | 'plastic_bag'
  | 'leaf'
  | 'cup_container'
  | 'can'
  | 'styrofoam_chunk'
  | 'snack_wrapper'
  | 'generic_debris';

export type TrashSurface = 'water' | 'shore';

export type VlmDecision = 'pending' | 'scanning' | 'collect' | 'ignore';

export type CameraMode = 'chase' | 'orbit';

export type LogStage = 'cam' | 'yolo' | 'vlm' | 'rake' | 'sensor' | 'telegram' | 'rth' | 'system';

export type LogStatus = 'running' | 'done' | 'warn' | 'alert';

export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export interface TrashSnapshot {
  id: string;
  type: TrashType;
  label: string;
  surface: TrashSurface;
  position: Vec3;
  confidence: number;
  vlmDecision: VlmDecision;
  inFrustum: boolean;
  collected: boolean;
  falling: boolean;
  distanceFromBoat: number;
}

export interface DetectionBox {
  trashId: string;
  label: string;
  confidence: number;
  vlmDecision: VlmDecision;
  surface: TrashSurface;
  /** Normalized 0..1 coordinates inside the 4:3 ESP32-CAM frame */
  x: number;
  y: number;
  w: number;
  h: number;
  distance: number;
}

export interface BoatTelemetry {
  x: number;
  y: number;
  z: number;
  /** Heading in degrees, 0° = North (-Z), 90° = East (+X), 180° = South (+Z), 270° = West (-X) */
  headingDeg: number;
  /** Raw Three.js yaw in radians (0 faces -Z) */
  yawRad: number;
  speed: number;
  /** Normalized -1..1 motor PWM values */
  pwmLeft: number;
  pwmRight: number;
  cameraPanDeg: number;
  distanceFromHome: number;
  rssiDbm: number;
  pingMs: number;
  signalBars: 1 | 2 | 3 | 4;
  tdsPpm: number;
  tempC: number;
}

export interface WorkflowLogEntry {
  id: string;
  timestamp: string;
  stage: LogStage;
  status: LogStatus;
  title: string;
  detail?: string;
}

export interface TdsSample {
  x: number;
  z: number;
  ppm: number;
}

export interface WorldConfig {
  canalLengthX: number; // 24 m
  canalWidthZ: number; // 11.8 m (tucks under shore_bank footing)
  shoreNorthZ: number; // -6.0 m
  shoreSouthZ: number; // +6.0 m
  geofenceHalfX: number; // 10.6 m
  geofenceHalfZ: number; // 4.75 m
  homePos: { x: number; z: number };
  basketCapacity: number; // 4
  collectRangeM: number; // 0.80 m
  collectHalfAngleDeg: number; // 30°
  visionMaxRangeM: number; // 6.5 m
  cameraPanLimitDeg: number; // ±55°
}

export const WORLD_CONFIG: WorldConfig = {
  canalLengthX: 24,
  canalWidthZ: 11.8,
  shoreNorthZ: -6.0,
  shoreSouthZ: 6.0,
  geofenceHalfX: 10.4,
  geofenceHalfZ: 4.55,
  homePos: { x: 0, z: -3.95 },
  basketCapacity: 6,
  collectRangeM: 1.18,
  collectHalfAngleDeg: 44,
  visionMaxRangeM: 6.8,
  cameraPanLimitDeg: 55,
};

export const TRASH_CATALOG: ReadonlyArray<{
  type: TrashType;
  modelFile: string;
  fallbackFile?: string;
  label: string;
  weight: number;
  buoyancyOffsetY: number;
}> = [
  { type: 'plastic_bottle', modelFile: 'plastic_bottle.glb', label: 'plastic_bottle', weight: 1.4, buoyancyOffsetY: 0.008 },
  { type: 'plastic_bag', modelFile: 'plastic_bag.glb', label: 'plastic_bag', weight: 1.1, buoyancyOffsetY: 0.006 },
  { type: 'leaf', modelFile: 'leaf.glb', label: 'leaf', weight: 1.0, buoyancyOffsetY: 0.009 },
  { type: 'cup_container', modelFile: 'cup_container.glb', label: 'cup_container', weight: 1.1, buoyancyOffsetY: 0.01 },
  { type: 'can', modelFile: 'can.glb', label: 'can', weight: 1.1, buoyancyOffsetY: 0.009 },
  { type: 'styrofoam_chunk', modelFile: 'styrofoam_chunk.glb', fallbackFile: 'styrofoam.glb', label: 'styrofoam', weight: 1.0, buoyancyOffsetY: 0.01 },
  { type: 'snack_wrapper', modelFile: 'snack_wrapper.glb', fallbackFile: 'chips_bag.glb', label: 'chips_bag', weight: 1.1, buoyancyOffsetY: 0.009 },
  { type: 'generic_debris', modelFile: 'generic_debris.glb', label: 'generic_debris', weight: 0.9, buoyancyOffsetY: 0.008 },
];
