import type { TrashSnapshot, WorkflowLogEntry } from '../types';

export interface DriveCommand {
  throttle: number; // -1..1
  turn: number; // -1..1
  source: 'manual' | 'rth';
}

export interface TelemetryFrame {
  x: number;
  y: number;
  z: number;
  yawRad: number;
  speed: number;
  pwmLeft: number;
  pwmRight: number;
  cameraPanDeg: number;
  tdsPpm: number;
  tempC: number;
  distanceFromHome: number;
}

/**
 * Hardware-ready boundary between the 3D UI/HUD and the underlying boat source.
 * Currently backed by LocalSimulationAdapter; can be replaced with a FastAPI/ESP32
 * WebSocketAdapter without modifying React HUD components or Three.js render loops.
 */
export interface SimulationAdapter {
  readonly mode: 'simulation' | 'hardware';
  connect(): Promise<void>;
  disconnect(): void;
  sendDriveCommand(cmd: DriveCommand): void;
  setCameraPan(angleDeg: number): void;
  setDetectEnabled(enabled: boolean): void;
  requestCollect(trashId: string): void;
  requestReturnHome(): void;
  cancelReturnHome(): void;
  requestDropLitter(): void;
  onLog?: (entry: WorkflowLogEntry) => void;
}

/** Spatial TDS field modeling realistic canal pollution variation (ppm) */
export function sampleSpatialTds(x: number, z: number, timeSec: number): number {
  const drain1 = Math.exp(-((x + 6) ** 2 + (z + 4.8) ** 2) / 14) * 145;
  const drain2 = Math.exp(-((x - 5.2) ** 2 + (z - 4.7) ** 2) / 16) * 120;
  const midPlume = Math.exp(-((x - 1.2) ** 2 + z ** 2) / 22) * 58;
  const ambientWave = Math.sin(x * 0.25 + timeSec * 0.12) * 12 + Math.cos(z * 0.42 - timeSec * 0.08) * 9;
  const jitter = Math.sin(timeSec * 1.7 + x * 3.1) * 3;
  return Math.round(Math.max(120, Math.min(520, 178 + drain1 + drain2 + midPlume + ambientWave + jitter)));
}

/** Spatial DS18B20 water temperature field (°C) */
export function sampleWaterTemp(x: number, z: number, timeSec: number): number {
  const sunWarmth = Math.sin(x * 0.18) * 0.45 + Math.cos(z * 0.3) * 0.35;
  const ripple = Math.sin(timeSec * 0.25) * 0.08;
  return +(24.6 + sunWarmth + ripple).toFixed(1);
}

/** Simulated Wi-Fi RSSI (-46 to -84 dBm) and Ping (22 to 110 ms) degrading with distance */
export function computeLinkMetrics(distanceFromHome: number, timeSec: number): {
  rssiDbm: number;
  pingMs: number;
  signalBars: 1 | 2 | 3 | 4;
} {
  const normDist = Math.min(1, distanceFromHome / 13.5);
  const fade = Math.sin(timeSec * 1.9) * 2.1 + Math.cos(timeSec * 0.8) * 1.4;
  const rssiDbm = Math.round(Math.max(-84, Math.min(-46, -46 - normDist * 34 + fade)));
  const pingJitter = Math.abs(Math.sin(timeSec * 2.3)) * 8 + Math.cos(timeSec * 0.7) * 3;
  const pingMs = Math.round(Math.max(22, Math.min(110, 22 + normDist * 74 + pingJitter)));

  let signalBars: 1 | 2 | 3 | 4 = 4;
  if (rssiDbm <= -76) signalBars = 1;
  else if (rssiDbm <= -67) signalBars = 2;
  else if (rssiDbm <= -57) signalBars = 3;

  return { rssiDbm, pingMs, signalBars };
}

export class LocalSimulationAdapter implements SimulationAdapter {
  readonly mode = 'simulation' as const;
  private handlers: {
    onCollect?: (trashId: string) => void;
    onReturnHome?: () => void;
    onCancelRth?: () => void;
    onDropLitter?: () => void;
    onDetectChange?: (enabled: boolean) => void;
    onPanChange?: (angleDeg: number) => void;
    onDrive?: (cmd: DriveCommand) => void;
  } = {};

  bind(handlers: typeof this.handlers): void {
    this.handlers = handlers;
  }

  async connect(): Promise<void> {
    return Promise.resolve();
  }

  disconnect(): void {
    this.handlers = {};
  }

  sendDriveCommand(cmd: DriveCommand): void {
    this.handlers.onDrive?.(cmd);
  }

  setCameraPan(angleDeg: number): void {
    this.handlers.onPanChange?.(angleDeg);
  }

  setDetectEnabled(enabled: boolean): void {
    this.handlers.onDetectChange?.(enabled);
  }

  requestCollect(trashId: string): void {
    this.handlers.onCollect?.(trashId);
  }

  requestReturnHome(): void {
    this.handlers.onReturnHome?.();
  }

  cancelReturnHome(): void {
    this.handlers.onCancelRth?.();
  }

  requestDropLitter(): void {
    this.handlers.onDropLitter?.();
  }
}

export type { TrashSnapshot };
