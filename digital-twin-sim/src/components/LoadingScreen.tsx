import React, { useEffect } from 'react';
import { Waves } from 'lucide-react';
import { useSimStore } from '../state/useSimStore';

export const LoadingScreen: React.FC = () => {
  const progress = useSimStore((s) => s.loadProgress);
  const label = useSimStore((s) => s.loadLabel);
  const isLoaded = useSimStore((s) => s.isLoaded);
  const fadeComplete = useSimStore((s) => s.fadeComplete);
  const setFadeComplete = useSimStore((s) => s.setFadeComplete);

  useEffect(() => {
    if (!isLoaded) return;
    const t = window.setTimeout(() => setFadeComplete(), 650);
    return () => window.clearTimeout(t);
  }, [isLoaded, setFadeComplete]);

  if (fadeComplete) return null;

  return (
    <div
      className={`fixed inset-0 z-50 flex flex-col items-center justify-center bg-slate-950 transition-opacity duration-600 ${
        isLoaded ? 'opacity-0 pointer-events-none' : 'opacity-100'
      }`}
    >
      {/* Subtle radial glow */}
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background:
            'radial-gradient(circle at 50% 42%, rgba(14,165,233,0.16) 0%, rgba(15,23,42,0.4) 45%, rgba(2,6,23,1) 100%)',
        }}
      />

      <div className="relative z-10 flex flex-col items-center w-full max-w-md px-6">
        <div className="flex items-center justify-center w-14 h-14 rounded-2xl bg-sky-500/15 border border-sky-400/35 shadow-[0_0_32px_rgba(14,165,233,0.3)] mb-5">
          <Waves className="w-7 h-7 text-sky-400" />
        </div>

        <h1 className="text-2xl font-semibold tracking-tight text-slate-50 mb-1">
          AquaTwin <span className="text-sky-400 font-normal">Sim</span>
        </h1>
        <p className="text-xs uppercase tracking-[0.22em] text-slate-400 mb-8">
          Autonomous PVC Catamaran · 3D Digital Twin
        </p>

        {/* Progress Bar */}
        <div className="w-full h-2 rounded-full bg-slate-800/90 border border-slate-700/60 overflow-hidden shadow-inner">
          <div
            className="h-full rounded-full bg-gradient-to-r from-sky-500 via-cyan-400 to-emerald-400 transition-all duration-200 ease-out"
            style={{ width: `${Math.max(4, progress)}%` }}
          />
        </div>

        <div className="w-full flex items-center justify-between mt-3 text-xs font-mono-tech">
          <span className="text-slate-400 truncate max-w-[78%]">{label}</span>
          <span className="text-sky-300 font-semibold">{Math.round(progress)}%</span>
        </div>

        <div className="mt-8 flex items-center gap-4 text-[11px] text-slate-500">
          <span><kbd className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">WASD</kbd> Drive</span>
          <span><kbd className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">V</kbd> Detect</span>
          <span><kbd className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">Space</kbd> Collect</span>
          <span><kbd className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">R</kbd> Return</span>
        </div>
      </div>
    </div>
  );
};
