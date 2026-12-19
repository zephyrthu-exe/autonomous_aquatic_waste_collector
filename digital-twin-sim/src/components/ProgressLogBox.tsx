import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Maximize2,
  Minus,
  Terminal,
  Trash2,
} from 'lucide-react';
import { useSimStore } from '../state/useSimStore';
import type { LogStage } from '../types';

const STAGE_STYLE: Record<LogStage, { badge: string; label: string }> = {
  cam: { badge: 'bg-sky-500/20 text-sky-300 border-sky-400/30', label: 'CAM' },
  yolo: { badge: 'bg-amber-500/20 text-amber-300 border-amber-400/30', label: 'YOLO' },
  vlm: { badge: 'bg-violet-500/20 text-violet-300 border-violet-400/30', label: 'VLM' },
  rake: { badge: 'bg-emerald-500/20 text-emerald-300 border-emerald-400/30', label: 'RAKE' },
  sensor: { badge: 'bg-cyan-500/20 text-cyan-300 border-cyan-400/30', label: 'TDS' },
  telegram: { badge: 'bg-blue-500/20 text-blue-300 border-blue-400/30', label: 'BOT' },
  rth: { badge: 'bg-orange-500/20 text-orange-300 border-orange-400/30', label: 'RTH' },
  system: { badge: 'bg-slate-600/30 text-slate-300 border-slate-500/30', label: 'SYS' },
};

export const ProgressLogBox: React.FC = () => {
  const logs = useSimStore((s) => s.logs);
  const clearLogs = useSimStore((s) => s.clearLogs);
  const totalCollected = useSimStore((s) => s.totalCollected);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [collapsed, setCollapsed] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < 768 : false
  );

  useEffect(() => {
    const el = scrollRef.current;
    if (el && !collapsed) {
      el.scrollTop = el.scrollHeight;
    }
  }, [logs.length, collapsed]);

  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        className="fixed bottom-16 lg:bottom-3 right-2.5 sm:right-3 z-20 hud-glass rounded-xl px-2.5 py-1.5 flex items-center gap-1.5 text-[10px] font-mono-tech text-slate-200 hover:border-sky-400/50 transition-colors cursor-pointer"
        title="Expand Workflow Feed"
      >
        <Terminal className="w-3 h-3 text-sky-400" />
        <span>Log</span>
        <span className="text-emerald-300">{totalCollected}</span>
        <Maximize2 className="w-2.5 h-2.5 text-slate-400 ml-0.5" />
      </button>
    );
  }

  return (
    <div
      className="fixed bottom-16 lg:bottom-3 right-2.5 sm:right-3 z-20 hud-glass rounded-xl overflow-hidden flex flex-col"
      style={{ width: 'clamp(196px, 18.5vw, 256px)' }}
    >
      <div className="flex items-center justify-between px-2 py-1 bg-slate-950/55 border-b border-slate-700/60">
        <div className="flex items-center gap-1 min-w-0">
          <Terminal className="w-3 h-3 text-sky-400 shrink-0" />
          <span className="text-[9.5px] font-semibold uppercase tracking-wider text-slate-200 truncate">
            Feed
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="font-mono-tech text-[9px] text-emerald-300">{totalCollected}</span>
          <button
            onClick={clearLogs}
            title="Clear logs"
            className="text-slate-500 hover:text-slate-200 cursor-pointer"
          >
            <Trash2 className="w-2.5 h-2.5" />
          </button>
          <button
            onClick={() => setCollapsed(true)}
            title="Minimize Workflow Feed"
            className="text-slate-400 hover:text-slate-100 cursor-pointer"
          >
            <Minus className="w-3 h-3" />
          </button>
        </div>
      </div>

      <div
        ref={scrollRef}
        className="hud-scroll h-[78px] sm:h-[96px] xl:h-[112px] overflow-y-auto px-1.5 py-1.5 flex flex-col gap-1"
      >
        {logs.length === 0 ? (
          <div className="text-[10px] text-slate-500 italic py-4 text-center">No events yet.</div>
        ) : (
          logs.map((entry) => {
            const style = STAGE_STYLE[entry.stage];
            return (
              <div
                key={entry.id}
                className={`flex items-start gap-1.5 rounded-md px-1.5 py-0.5 text-[9.5px] border ${
                  entry.status === 'alert'
                    ? 'bg-amber-500/15 border-amber-400/45'
                    : entry.status === 'warn'
                      ? 'bg-rose-500/10 border-rose-500/25'
                      : 'bg-slate-900/45 border-slate-800/60'
                }`}
              >
                <span
                  className={`mt-0.5 shrink-0 px-1 rounded border font-mono-tech text-[7.5px] font-bold leading-tight ${style.badge}`}
                >
                  {style.label}
                </span>

                <div className="flex-1 min-w-0 leading-tight">
                  <div className="flex items-center gap-1">
                    {entry.status === 'running' ? (
                      <Loader2 className="w-2.5 h-2.5 text-sky-400 animate-spin shrink-0" />
                    ) : entry.status === 'done' ? (
                      <CheckCircle2 className="w-2.5 h-2.5 text-emerald-400 shrink-0" />
                    ) : (
                      <AlertTriangle
                        className={`w-2.5 h-2.5 shrink-0 ${
                          entry.status === 'alert' ? 'text-amber-400' : 'text-rose-400'
                        }`}
                      />
                    )}
                    <span className="text-slate-100 font-medium truncate">{entry.title}</span>
                  </div>
                  {entry.detail && (
                    <div className="text-[8.5px] text-slate-400 truncate pl-3.5 font-mono-tech hidden sm:block">
                      {entry.detail}
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
