import React from 'react';
import {
  Camera,
  Droplets,
  Home,
  Orbit,
  PackageCheck,
  Plus,
  Sparkles,
  Thermometer,
  Video,
} from 'lucide-react';
import { useSimStore } from '../state/useSimStore';

interface ActionBarProps {
  onToggleDetect: () => void;
  onCollect: () => void;
  onReturnHome: () => void;
  onDropLitter: () => void;
  onToggleCameraMode: () => void;
}

export const ActionBar: React.FC<ActionBarProps> = ({
  onToggleDetect,
  onCollect,
  onReturnHome,
  onDropLitter,
  onToggleCameraMode,
}) => {
  const detectActive = useSimStore((s) => s.detectActive);
  const candidateId = useSimStore((s) => s.collectCandidateId);
  const candidateLabel = useSimStore((s) => s.collectCandidateLabel);
  const isCollecting = useSimStore((s) => s.isCollecting);
  const basketCount = useSimStore((s) => s.basketCount);
  const basketCapacity = useSimStore((s) => s.basketCapacity);
  const rthActive = useSimStore((s) => s.rthActive);
  const cameraMode = useSimStore((s) => s.cameraMode);
  const boat = useSimStore((s) => s.boat);

  const basketFull = basketCount >= basketCapacity;
  const showCollect = Boolean(candidateId) && !isCollecting && !basketFull;

  return (
    <div className="fixed bottom-2.5 sm:bottom-3 left-1/2 -translate-x-1/2 z-30 flex flex-col items-center gap-1.5 max-w-[calc(100vw-16px)]">
      {showCollect && (
        <button
          onClick={onCollect}
          className="animate-pop-in animate-collect-glow flex items-center gap-1.5 px-4 py-2 rounded-full bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs sm:text-sm tracking-wide transition-colors cursor-pointer border border-emerald-200/70 whitespace-nowrap"
        >
          <Sparkles className="w-3.5 h-3.5 shrink-0" />
          <span>Collect {candidateLabel}</span>
          <kbd className="hidden sm:inline ml-1 px-1 py-0.5 text-[9px] font-mono-tech rounded bg-slate-950/20 text-slate-950">
            SPACE
          </kbd>
        </button>
      )}

      <div className="hud-glass rounded-xl sm:rounded-2xl px-1.5 sm:px-2 py-1.5 flex items-center gap-1 whitespace-nowrap">
        <button
          onClick={onToggleDetect}
          title="Toggle ESP32-CAM Detect (V)"
          className={`flex items-center gap-1 px-2 sm:px-2.5 py-1.5 rounded-lg sm:rounded-xl text-[11px] font-medium transition-all cursor-pointer border whitespace-nowrap ${
            detectActive
              ? 'bg-sky-500/25 text-sky-200 border-sky-400/60 shadow-[0_0_12px_rgba(14,165,233,0.3)]'
              : 'bg-slate-800/60 text-slate-200 border-slate-700/60 hover:bg-slate-700/70'
          }`}
        >
          <Camera className="w-3.5 h-3.5 shrink-0" />
          <span className="hidden sm:inline">Detect</span>
          <kbd className="text-[8.5px] font-mono-tech text-slate-400 hidden lg:inline">V</kbd>
        </button>

        <button
          onClick={onReturnHome}
          title="Return to Home (R)"
          className={`flex items-center gap-1 px-2 sm:px-2.5 py-1.5 rounded-lg sm:rounded-xl text-[11px] font-medium transition-all cursor-pointer border whitespace-nowrap ${
            rthActive
              ? 'bg-amber-500/30 text-amber-100 border-amber-400/80 animate-return-glow'
              : basketFull
                ? 'bg-amber-500 text-slate-950 border-amber-200 font-semibold animate-return-glow'
                : 'bg-slate-800/60 text-slate-200 border-slate-700/60 hover:bg-slate-700/70'
          }`}
        >
          <Home className="w-3.5 h-3.5 shrink-0" />
          <span className="hidden sm:inline">{rthActive ? 'RTH…' : 'Return'}</span>
          <kbd className={`text-[8.5px] font-mono-tech hidden lg:inline ${basketFull ? 'text-slate-900' : 'text-slate-400'}`}>
            R
          </kbd>
        </button>

        <button
          onClick={onDropLitter}
          title="Drop Litter (L)"
          className="flex items-center gap-1 px-2 sm:px-2.5 py-1.5 rounded-lg sm:rounded-xl text-[11px] font-medium bg-slate-800/60 text-slate-200 border border-slate-700/60 hover:bg-slate-700/70 transition-all cursor-pointer whitespace-nowrap"
        >
          <Plus className="w-3.5 h-3.5 text-amber-400 shrink-0" />
          <span className="hidden sm:inline">Drop</span>
          <kbd className="text-[8.5px] font-mono-tech text-slate-400 hidden lg:inline">L</kbd>
        </button>

        <button
          onClick={onToggleCameraMode}
          title="Toggle Chase / Orbit Camera (C)"
          className={`flex items-center gap-1 px-2 sm:px-2.5 py-1.5 rounded-lg sm:rounded-xl text-[11px] font-medium transition-all cursor-pointer border whitespace-nowrap ${
            cameraMode === 'orbit'
              ? 'bg-violet-500/25 text-violet-200 border-violet-400/50'
              : 'bg-slate-800/60 text-slate-200 border-slate-700/60 hover:bg-slate-700/70'
          }`}
        >
          {cameraMode === 'orbit' ? <Orbit className="w-3.5 h-3.5 shrink-0" /> : <Video className="w-3.5 h-3.5 shrink-0" />}
          <span className="hidden sm:inline">{cameraMode === 'orbit' ? 'Orbit' : 'Chase'}</span>
          <kbd className="text-[8.5px] font-mono-tech text-slate-400 hidden lg:inline">C</kbd>
        </button>

        <div className="w-px h-5 bg-slate-700/70 mx-0.5 shrink-0" />

        <div
          className={`flex items-center gap-1 px-2 py-1 rounded-lg font-mono-tech text-[10.5px] border whitespace-nowrap shrink-0 ${
            basketFull
              ? 'bg-amber-500/20 border-amber-400/60 text-amber-200'
              : 'bg-slate-900/60 border-slate-700/50 text-slate-200'
          }`}
        >
          <PackageCheck className={`w-3 h-3 shrink-0 ${basketFull ? 'text-amber-300' : 'text-emerald-400'}`} />
          <strong>
            {basketCount}/{basketCapacity}
          </strong>
        </div>

        <div className="hidden xl:flex items-center gap-1.5 px-2 py-1 rounded-lg bg-slate-900/60 border border-slate-700/50 font-mono-tech text-[10px] whitespace-nowrap shrink-0">
          <span className="flex items-center gap-0.5 text-cyan-300">
            <Droplets className="w-2.5 h-2.5 shrink-0" />
            {boat.tdsPpm}
          </span>
          <span className="text-slate-600">|</span>
          <span className="flex items-center gap-0.5 text-amber-200">
            <Thermometer className="w-2.5 h-2.5 shrink-0" />
            {boat.tempC.toFixed(1)}°
          </span>
        </div>
      </div>
    </div>
  );
};
