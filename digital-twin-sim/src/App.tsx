import React, { useEffect, useRef } from 'react';
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  CloudSun,
  Sunrise,
} from 'lucide-react';
import { ActionBar } from './components/ActionBar';
import { EspCamWindow } from './components/EspCamWindow';
import { LoadingScreen } from './components/LoadingScreen';
import { MinimapHUD } from './components/MinimapHUD';
import { ProgressLogBox } from './components/ProgressLogBox';
import { TopCompassBar } from './components/TopCompassBar';
import { SimWorld } from './engine/SimWorld';
import { useSimStore } from './state/useSimStore';

interface BoatStatusChipProps {
  onToggleSky: () => void;
}

const BoatStatusChip: React.FC<BoatStatusChipProps> = ({ onToggleSky }) => {
  const speed = useSimStore((s) => s.boat.speed);
  const pwmLeft = useSimStore((s) => s.boat.pwmLeft);
  const pwmRight = useSimStore((s) => s.boat.pwmRight);
  const rthActive = useSimStore((s) => s.rthActive);
  const skyMode = useSimStore((s) => s.skyMode);

  return (
    <div className="fixed top-2 sm:top-2.5 left-2 sm:left-3 z-20 flex flex-col gap-1">
      <div className="hud-glass rounded-xl px-2 py-1 sm:px-2.5 sm:py-1.5 flex flex-col gap-0.5 pointer-events-none">
        <div className="flex items-center gap-1.5 whitespace-nowrap">
          <span
            className={`w-1.5 h-1.5 rounded-full shrink-0 ${
              rthActive ? 'bg-amber-400 animate-pulse' : 'bg-emerald-400'
            }`}
          />
          <span className="text-[11px] font-semibold tracking-wide text-slate-100">
            AquaTwin
          </span>
          <span className="text-[9px] font-mono-tech text-slate-400 hidden sm:inline">
            {rthActive ? 'AUTO' : 'MAN'}
          </span>
        </div>
        <div className="flex items-center gap-1.5 text-[9.5px] font-mono-tech text-slate-300 whitespace-nowrap">
          <span>{speed.toFixed(1)} m/s</span>
          <span className="text-slate-600 hidden md:inline">|</span>
          <span className="hidden md:inline">
            L:{Math.round(pwmLeft * 100)}% R:{Math.round(pwmRight * 100)}%
          </span>
        </div>
      </div>

      <button
        onClick={onToggleSky}
        title="Switch sky environment & water reflection"
        className="hud-glass rounded-lg px-2 py-0.5 flex items-center gap-1 text-[9.5px] font-mono-tech text-slate-200 hover:text-sky-200 hover:border-sky-400/50 transition-colors cursor-pointer w-fit"
      >
        {skyMode === 'blue' ? (
          <>
            <CloudSun className="w-2.5 h-2.5 text-sky-300 shrink-0" />
            <span>Blue</span>
          </>
        ) : (
          <>
            <Sunrise className="w-2.5 h-2.5 text-amber-300 shrink-0" />
            <span>Dawn</span>
          </>
        )}
      </button>
    </div>
  );
};

interface TouchControlsProps {
  worldRef: React.RefObject<SimWorld | null>;
}

const TouchDrivePad: React.FC<TouchControlsProps> = ({ worldRef }) => {
  const bind = (dir: 'forward' | 'backward' | 'left' | 'right') => ({
    onPointerDown: (e: React.PointerEvent) => {
      e.currentTarget.setPointerCapture(e.pointerId);
      worldRef.current?.setTouchDrive(dir, true);
    },
    onPointerUp: () => worldRef.current?.setTouchDrive(dir, false),
    onPointerCancel: () => worldRef.current?.setTouchDrive(dir, false),
  });

  const btnCls =
    'w-9 h-9 rounded-lg hud-glass flex items-center justify-center text-slate-200 active:bg-sky-500/35 active:border-sky-400/70 touch-none select-none';

  return (
    <div className="flex flex-col items-center gap-1 md:hidden pl-1">
      <button {...bind('forward')} className={btnCls} aria-label="Forward">
        <ChevronUp className="w-4 h-4" />
      </button>
      <div className="flex items-center gap-1">
        <button {...bind('left')} className={btnCls} aria-label="Turn Left">
          <ChevronLeft className="w-4 h-4" />
        </button>
        <button {...bind('backward')} className={btnCls} aria-label="Reverse">
          <ChevronDown className="w-4 h-4" />
        </button>
        <button {...bind('right')} className={btnCls} aria-label="Turn Right">
          <ChevronRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
};

export const App: React.FC = () => {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const worldRef = useRef<SimWorld | null>(null);

  useEffect(() => {
    const el = mountRef.current;
    if (!el) return;

    const world = new SimWorld(el);
    worldRef.current = world;
    void world.init();

    return () => {
      world.dispose();
      worldRef.current = null;
    };
  }, []);

  return (
    <div className="relative w-dvw h-dvh overflow-hidden bg-slate-950">
      {/* Full-viewport 3D WebGL Canvas */}
      <div ref={mountRef} className="w-full h-full" />

      {/* Compact Responsive MOBA / Desktop-Game HUD */}
      <BoatStatusChip
        onToggleSky={() => {
          const cur = useSimStore.getState().skyMode;
          worldRef.current?.setSkyMode(cur === 'blue' ? 'dawn' : 'blue');
        }}
      />
      <TopCompassBar />
      <EspCamWindow
        onClose={() => worldRef.current?.setDetectActive(false)}
        onPanChange={(deg) => worldRef.current?.setCameraPanDeg(deg)}
      />
      {/* Bottom-left stack: touch D-pad sits cleanly above Radar with ZERO overlap */}
      <div className="fixed bottom-16 lg:bottom-3 left-2.5 sm:left-3 z-20 flex flex-col items-start gap-2">
        <TouchDrivePad worldRef={worldRef} />
        <MinimapHUD />
      </div>
      <ActionBar
        onToggleDetect={() => worldRef.current?.toggleDetect()}
        onCollect={() => worldRef.current?.triggerCollectCandidate()}
        onReturnHome={() => worldRef.current?.engageRth()}
        onDropLitter={() => worldRef.current?.dropManualLitter()}
        onToggleCameraMode={() => worldRef.current?.toggleCameraMode()}
      />
      <ProgressLogBox />

      <LoadingScreen />
    </div>
  );
};

export default App;
