import { create } from 'zustand';
import {
  WORLD_CONFIG,
  type BoatTelemetry,
  type CameraMode,
  type DetectionBox,
  type LogStage,
  type LogStatus,
  type TdsSample,
  type TrashSnapshot,
  type Vec3,
  type WorkflowLogEntry,
} from '../types';

function formatTime(): string {
  const now = new Date();
  return now.toTimeString().slice(0, 8);
}

let logSeq = 1;

export interface SimStoreState {
  // Loading lifecycle
  loadProgress: number;
  loadLabel: string;
  isLoaded: boolean;
  fadeComplete: boolean;
  assetWarnings: string[];

  // Boat & telemetry
  boat: BoatTelemetry;
  trail: Array<{ x: number; z: number }>;
  tdsSamples: TdsSample[];

  // Camera & detection modes
  cameraMode: CameraMode;
  skyMode: 'blue' | 'dawn';
  detectActive: boolean;
  cameraPanDeg: number;
  espCamFrameDataUrl: string | null;
  espCamFps: number;
  detections: DetectionBox[];

  // World trash & basket
  trash: TrashSnapshot[];
  collectCandidateId: string | null;
  collectCandidateLabel: string | null;
  isCollecting: boolean;
  basketCount: number;
  basketCapacity: number;
  totalCollected: number;
  totalIgnored: number;

  // RTH state
  rthActive: boolean;
  rthPhase: 'idle' | 'navigating' | 'docking' | 'unloading';
  homePos: { x: number; z: number };

  // Running progress logs
  logs: WorkflowLogEntry[];

  // Command counter signals (read/invoked by engine)
  adapterMode: 'simulation' | 'hardware';

  // Setters / actions
  setLoadProgress: (progress: number, label: string) => void;
  setLoaded: (warnings: string[]) => void;
  setFadeComplete: () => void;
  updateBoat: (boat: BoatTelemetry) => void;
  setTrail: (trail: Array<{ x: number; z: number }>) => void;
  addTdsSample: (sample: TdsSample) => void;
  setCameraMode: (mode: CameraMode) => void;
  toggleCameraMode: () => void;
  setSkyMode: (mode: 'blue' | 'dawn') => void;
  setDetectActive: (active: boolean) => void;
  toggleDetect: () => void;
  setCameraPanDeg: (deg: number) => void;
  setEspCamFrame: (dataUrl: string | null, detections: DetectionBox[]) => void;
  setTrash: (trash: TrashSnapshot[]) => void;
  setCollectCandidate: (id: string | null, label: string | null) => void;
  setIsCollecting: (collecting: boolean) => void;
  setBasketCount: (count: number) => void;
  incrementCollected: () => void;
  incrementIgnored: () => void;
  setRthState: (active: boolean, phase?: 'idle' | 'navigating' | 'docking' | 'unloading') => void;
  pushLog: (stage: LogStage, status: LogStatus, title: string, detail?: string) => string;
  updateLog: (id: string, status: LogStatus, title?: string, detail?: string) => void;
  clearLogs: () => void;
}

export const useSimStore = create<SimStoreState>((set) => ({
  loadProgress: 0,
  loadLabel: 'Initializing WebGLRenderer...',
  isLoaded: false,
  fadeComplete: false,
  assetWarnings: [],

  boat: {
    x: WORLD_CONFIG.homePos.x,
    y: 0,
    z: WORLD_CONFIG.homePos.z + 0.65,
    headingDeg: 180,
    yawRad: Math.PI,
    speed: 0,
    pwmLeft: 0,
    pwmRight: 0,
    cameraPanDeg: 0,
    distanceFromHome: 0.65,
    rssiDbm: -47,
    pingMs: 24,
    signalBars: 4,
    tdsPpm: 194,
    tempC: 24.8,
  },
  trail: [],
  tdsSamples: [],

  cameraMode: 'chase',
  skyMode: 'blue',
  detectActive: false,
  cameraPanDeg: 0,
  espCamFrameDataUrl: null,
  espCamFps: 15,
  detections: [],

  trash: [],
  collectCandidateId: null,
  collectCandidateLabel: null,
  isCollecting: false,
  basketCount: 0,
  basketCapacity: WORLD_CONFIG.basketCapacity,
  totalCollected: 0,
  totalIgnored: 0,

  rthActive: false,
  rthPhase: 'idle',
  homePos: { ...WORLD_CONFIG.homePos },

  logs: [
    {
      id: 'boot-0',
      timestamp: formatTime(),
      stage: 'system',
      status: 'done',
      title: 'Digital Twin Ready',
      detail: 'ESP32 simulator bound — WASD drive · V Detect · Q/E Pan',
    },
  ],

  adapterMode: 'simulation',

  setLoadProgress: (loadProgress, loadLabel) => set({ loadProgress, loadLabel }),
  setLoaded: (assetWarnings) => set({ isLoaded: true, loadProgress: 100, loadLabel: 'Ready', assetWarnings }),
  setFadeComplete: () => set({ fadeComplete: true }),
  updateBoat: (boat) => set({ boat }),
  setTrail: (trail) => set({ trail }),
  addTdsSample: (sample) =>
    set((state) => {
      const last = state.tdsSamples[state.tdsSamples.length - 1];
      if (last && Math.hypot(last.x - sample.x, last.z - sample.z) < 1.35) {
        return state;
      }
      const next = [...state.tdsSamples, sample];
      if (next.length > 36) next.shift();
      return { tdsSamples: next };
    }),
  setCameraMode: (cameraMode) => set({ cameraMode }),
  toggleCameraMode: () => set((s) => ({ cameraMode: s.cameraMode === 'chase' ? 'orbit' : 'chase' })),
  setSkyMode: (skyMode) => set({ skyMode }),
  setDetectActive: (detectActive) => set({ detectActive }),
  toggleDetect: () => set((s) => ({ detectActive: !s.detectActive })),
  setCameraPanDeg: (cameraPanDeg) =>
    set({
      cameraPanDeg: Math.max(-WORLD_CONFIG.cameraPanLimitDeg, Math.min(WORLD_CONFIG.cameraPanLimitDeg, cameraPanDeg)),
    }),
  setEspCamFrame: (espCamFrameDataUrl, detections) => set({ espCamFrameDataUrl, detections }),
  setTrash: (trash) => set({ trash }),
  setCollectCandidate: (collectCandidateId, collectCandidateLabel) => set({ collectCandidateId, collectCandidateLabel }),
  setIsCollecting: (isCollecting) => set({ isCollecting }),
  setBasketCount: (basketCount) => set({ basketCount }),
  incrementCollected: () => set((s) => ({ totalCollected: s.totalCollected + 1 })),
  incrementIgnored: () => set((s) => ({ totalIgnored: s.totalIgnored + 1 })),
  setRthState: (rthActive, rthPhase) =>
    set({ rthActive, rthPhase: rthPhase ?? (rthActive ? 'navigating' : 'idle') }),
  pushLog: (stage, status, title, detail) => {
    const id = `log-${logSeq++}`;
    const entry: WorkflowLogEntry = {
      id,
      timestamp: formatTime(),
      stage,
      status,
      title,
      detail,
    };
    set((s) => {
      const next = [...s.logs, entry];
      if (next.length > 42) next.shift();
      return { logs: next };
    });
    return id;
  },
  updateLog: (id, status, title, detail) =>
    set((s) => ({
      logs: s.logs.map((entry) =>
        entry.id === id
          ? {
              ...entry,
              status,
              title: title ?? entry.title,
              detail: detail !== undefined ? detail : entry.detail,
            }
          : entry
      ),
    })),
  clearLogs: () => set({ logs: [] }),
}));
