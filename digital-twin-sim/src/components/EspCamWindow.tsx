import React, { useState } from 'react';
import { Camera, Maximize2, Minus, RotateCcw, X } from 'lucide-react';
import { useSimStore } from '../state/useSimStore';
import { WORLD_CONFIG } from '../types';

interface EspCamWindowProps {
  onClose: () => void;
  onPanChange: (deg: number) => void;
}

export const EspCamWindow: React.FC<EspCamWindowProps> = ({ onClose, onPanChange }) => {
  const detectActive = useSimStore((s) => s.detectActive);
  const frameUrl = useSimStore((s) => s.espCamFrameDataUrl);
  const detections = useSimStore((s) => s.detections);
  const panDeg = useSimStore((s) => s.cameraPanDeg);
  const [minimized, setMinimized] = useState(false);

  if (!detectActive) return null;

  if (minimized) {
    return (
      <div className="fixed top-12 sm:top-14 right-2.5 sm:right-3 z-20 hud-glass-bright rounded-xl px-2.5 py-1.5 flex items-center gap-2 animate-pop-in">
        <span className="relative flex h-2 w-2">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
          <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
        </span>
        <span className="font-mono-tech text-[10px] font-semibold text-slate-100">
          CAM · DET:{detections.length}
        </span>
        <button
          onClick={() => setMinimized(false)}
          title="Expand ESP32-CAM feed"
          className="text-slate-300 hover:text-white cursor-pointer"
        >
          <Maximize2 className="w-3 h-3" />
        </button>
        <button
          onClick={onClose}
          title="Close ESP32-CAM (V)"
          className="text-slate-400 hover:text-white cursor-pointer"
        >
          <X className="w-3 h-3" />
        </button>
      </div>
    );
  }

  return (
    <div
      className="fixed top-12 sm:top-14 right-2.5 sm:right-3 z-20 hud-glass-bright rounded-xl overflow-hidden animate-pop-in"
      style={{ width: 'clamp(178px, 19.5vw, 260px)' }}
    >
      {/* Compact Header */}
      <div className="flex items-center justify-between px-2 py-1.5 bg-slate-950/65 border-b border-slate-700/60">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="relative flex h-1.5 w-1.5 shrink-0">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
            <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-emerald-500" />
          </span>
          <Camera className="w-3 h-3 text-sky-400 shrink-0 hidden sm:inline" />
          <span className="font-mono-tech text-[9.5px] font-semibold tracking-wider text-slate-100 truncate">
            LIVE · 15 FPS
          </span>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={() => setMinimized(true)}
            title="Minimize CAM"
            className="text-slate-400 hover:text-slate-100 p-0.5 rounded cursor-pointer"
          >
            <Minus className="w-3 h-3" />
          </button>
          <button
            onClick={onClose}
            title="Close ESP32-CAM (V)"
            className="text-slate-400 hover:text-slate-100 p-0.5 rounded cursor-pointer"
          >
            <X className="w-3 h-3" />
          </button>
        </div>
      </div>

      {/* 4:3 Live Video Viewport + 2D YOLO/VLM Boxes */}
      <div className="relative w-full aspect-[4/3] bg-slate-950 overflow-hidden">
        {frameUrl ? (
          <img
            src={frameUrl}
            alt="ESP32-CAM feed"
            className="w-full h-full object-cover block"
            draggable={false}
          />
        ) : (
          <div className="w-full h-full flex items-center justify-center text-[10px] font-mono-tech text-slate-500">
            Connecting stream...
          </div>
        )}

        <div
          className="absolute inset-0 pointer-events-none opacity-15"
          style={{
            backgroundImage: 'repeating-linear-gradient(0deg, rgba(255,255,255,0.12) 0px, transparent 1px, transparent 3px)',
          }}
        />
        <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 pointer-events-none opacity-45">
          <div className="w-3 h-px bg-sky-300" />
          <div className="h-3 w-px bg-sky-300 absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2" />
        </div>

        {/* 2D Projected Bounding Boxes with vertical label de-overlap */}
        {(() => {
          const placedLabels: Array<{ x1: number; x2: number; y: number }> = [];
          const sorted = [...detections].sort((a, b) => a.distance - b.distance);
          return sorted.map((box) => {
            const isCollect = box.vlmDecision === 'collect';
            const isIgnore = box.vlmDecision === 'ignore';

            const borderColor = isCollect
              ? 'border-emerald-400'
              : isIgnore
                ? 'border-rose-500'
                : 'border-amber-400';

            const badgeBg = isCollect
              ? 'bg-emerald-500/90 text-slate-950'
              : isIgnore
                ? 'bg-rose-500/90 text-white'
                : 'bg-amber-400/90 text-slate-950';

            const vlmText = isCollect ? 'OK' : isIgnore ? 'LAND' : '…';
            const pct = Math.round(box.confidence * 100);
            const shortLabel = box.label
              .replace('cup_container', 'cup')
              .replace('plastic_bottle', 'btl')
              .replace('plastic_bag', 'bag')
              .replace('generic_debris', 'deb')
              .replace('chips_bag', 'chip')
              .replace('styrofoam', 'foam');

            const estWidth = 0.34;
            const lx1 = Math.max(0.01, Math.min(0.64, box.x));
            const lx2 = lx1 + estWidth;
            let labelTopPx = -13;
            for (const prev of placedLabels) {
              const overlapX = lx1 < prev.x2 && lx2 > prev.x1;
              const overlapY = Math.abs(box.y * 190 + labelTopPx - prev.y) < 13;
              if (overlapX && overlapY) {
                labelTopPx -= 13;
              }
            }
            placedLabels.push({ x1: lx1, x2: lx2, y: box.y * 190 + labelTopPx });

            return (
              <div
                key={box.trashId}
                className={`absolute border-[1.5px] ${borderColor} pointer-events-none`}
                style={{
                  left: `${box.x * 100}%`,
                  top: `${box.y * 100}%`,
                  width: `${box.w * 100}%`,
                  height: `${box.h * 100}%`,
                }}
              >
                <div
                  className={`absolute whitespace-nowrap px-1 text-[7.5px] font-mono-tech font-bold rounded-sm leading-tight ${badgeBg} ${
                    box.x > 0.6 ? 'right-0' : 'left-0'
                  }`}
                  style={{ top: `${labelTopPx}px` }}
                >
                  {shortLabel} {pct}% {vlmText}
                </div>
              </div>
            );
          });
        })()}

        <div className="absolute bottom-1 left-1.5 font-mono-tech text-[8px] text-slate-200/85 bg-slate-950/60 px-1 py-0.5 rounded">
          DET:{detections.length}
        </div>
      </div>

      {/* Compact Pan Servo Slider */}
      <div
        className="px-2 py-1.5 bg-slate-950/65 border-t border-slate-700/50 flex items-center gap-1.5"
        title="Use Q / E keys or slider to pan camera"
      >
        <span className="text-[9px] font-mono-tech text-slate-400 uppercase shrink-0">
          <span className="text-sky-300 font-semibold">
            {panDeg > 0 ? `+${Math.round(panDeg)}` : Math.round(panDeg)}°
          </span>
        </span>
        <input
          type="range"
          min={-WORLD_CONFIG.cameraPanLimitDeg}
          max={WORLD_CONFIG.cameraPanLimitDeg}
          step={1}
          value={panDeg}
          onChange={(e) => onPanChange(Number(e.target.value))}
          className="flex-1 h-1 accent-sky-400 bg-slate-700 rounded-lg cursor-pointer min-w-0"
          aria-label="Camera pan angle"
        />
        <button
          onClick={() => onPanChange(0)}
          title="Center camera pan"
          className="text-slate-400 hover:text-sky-300 transition-colors cursor-pointer shrink-0"
        >
          <RotateCcw className="w-2.5 h-2.5" />
        </button>
      </div>
    </div>
  );
};
