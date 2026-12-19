import React, { useEffect, useState } from 'react';
import { Wifi } from 'lucide-react';
import { useSimStore } from '../state/useSimStore';

const CARDINALS: Record<number, string> = {
  0: 'N',
  45: 'NE',
  90: 'E',
  135: 'SE',
  180: 'S',
  225: 'SW',
  270: 'W',
  315: 'NW',
};

function computeRibbonWidth(vw: number): number {
  if (vw < 480) return 118;
  if (vw < 768) return 160;
  if (vw < 1024) return 200;
  if (vw < 1440) return 236;
  return 264;
}

export const TopCompassBar: React.FC = () => {
  const boat = useSimStore((s) => s.boat);
  const [ribbonW, setRibbonW] = useState<number>(() =>
    typeof window !== 'undefined' ? computeRibbonWidth(window.innerWidth) : 236
  );

  useEffect(() => {
    const onResize = () => setRibbonW(computeRibbonWidth(window.innerWidth));
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const visibleFovDeg = ribbonW < 150 ? 110 : 136;
  const pxPerDeg = ribbonW / visibleFovDeg;
  const heading = boat.headingDeg;
  const headingInt = Math.round(heading) % 360;
  const headingStr = String(headingInt).padStart(3, '0');

  const halfRange = Math.ceil(visibleFovDeg * 0.56);
  const startDeg = Math.floor((heading - halfRange) / 5) * 5;
  const endDeg = Math.ceil((heading + halfRange) / 5) * 5;

  const ticks: Array<{ key: string; deg: number; x: number; label: string | null; major: boolean }> = [];
  for (let d = startDeg; d <= endDeg; d += 5) {
    const norm = ((d % 360) + 360) % 360;
    const x = ribbonW / 2 + (d - heading) * pxPerDeg;
    const cardinal = CARDINALS[norm] ?? null;
    const major = norm % 15 === 0;
    ticks.push({
      key: `${d}`,
      deg: norm,
      x,
      label: cardinal ?? (norm % 30 === 0 && ribbonW >= 180 ? String(norm) : null),
      major,
    });
  }

  const barColors =
    boat.signalBars >= 3
      ? 'bg-emerald-400'
      : boat.signalBars === 2
        ? 'bg-amber-400'
        : 'bg-rose-400';

  const pingColor =
    boat.pingMs < 48 ? 'text-emerald-300' : boat.pingMs < 78 ? 'text-amber-300' : 'text-rose-300';

  return (
    <div className="fixed top-2 sm:top-2.5 left-1/2 -translate-x-1/2 z-20 flex items-center gap-1.5 sm:gap-2 pointer-events-none max-w-[calc(100vw-180px)]">
      {/* Compact scrolling compass ribbon */}
      <div className="hud-glass relative flex flex-col items-center rounded-xl px-1.5 sm:px-2 pt-1 pb-0.5 overflow-hidden">
        <div className="flex items-center gap-1 mb-0.5">
          <span className="w-0 h-0 border-l-[3px] border-r-[3px] border-t-[4px] border-l-transparent border-r-transparent border-t-sky-400" />
          <span className="font-mono-tech text-[10px] sm:text-[11px] font-bold tracking-wider text-sky-300 leading-none">
            {headingStr}°
          </span>
          <span className="w-0 h-0 border-l-[3px] border-r-[3px] border-t-[4px] border-l-transparent border-r-transparent border-t-sky-400" />
        </div>

        <div
          className="relative h-5 sm:h-6 overflow-hidden"
          style={{
            width: `${ribbonW}px`,
            maskImage: 'linear-gradient(to right, transparent 0%, black 15%, black 85%, transparent 100%)',
            WebkitMaskImage: 'linear-gradient(to right, transparent 0%, black 15%, black 85%, transparent 100%)',
          }}
        >
          <div className="absolute left-1/2 -translate-x-1/2 top-0 bottom-0 w-px bg-sky-400/70" />

          {ticks.map((t) => {
            const isCardinal = CARDINALS[t.deg] !== undefined;
            const isNorth = t.deg === 0;
            return (
              <div
                key={t.key}
                className="absolute top-0 flex flex-col items-center -translate-x-1/2"
                style={{ left: `${t.x}px` }}
              >
                <div
                  className={
                    isNorth
                      ? 'w-[2px] h-2 bg-amber-400 rounded-full'
                      : isCardinal
                        ? 'w-[1.5px] h-1.5 bg-slate-200/90'
                        : t.major
                          ? 'w-px h-1.5 bg-slate-400/65'
                          : 'w-px h-1 bg-slate-500/40'
                  }
                />
                {t.label && (
                  <span
                    className={`font-mono-tech leading-none mt-0.5 ${
                      isNorth
                        ? 'text-[9.5px] sm:text-[10px] font-bold text-amber-300'
                        : isCardinal
                          ? 'text-[9px] sm:text-[9.5px] font-semibold text-slate-100'
                          : 'text-[8px] text-slate-400'
                    }`}
                  >
                    {t.label}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Compact Signal & Ping Pill */}
      <div className="hud-glass rounded-xl px-2 py-1 sm:px-2.5 sm:py-1.5 flex items-center gap-1.5 sm:gap-2 shrink-0 whitespace-nowrap">
        <div className="flex items-end gap-[2px] h-3 shrink-0" aria-label={`Signal ${boat.signalBars} of 4`}>
          {[1, 2, 3, 4].map((lvl) => (
            <div
              key={lvl}
              className={`w-[2.5px] rounded-sm transition-colors ${
                lvl <= boat.signalBars ? barColors : 'bg-slate-600/50'
              }`}
              style={{ height: `${lvl * 25}%` }}
            />
          ))}
        </div>
        <div className="flex flex-col leading-tight font-mono-tech">
          <div className="flex items-center gap-1 whitespace-nowrap">
            <Wifi className="w-2.5 h-2.5 text-slate-400 shrink-0 hidden sm:inline" />
            <span className={`text-[10px] font-semibold ${pingColor}`}>{boat.pingMs} ms</span>
          </div>
          <span className="text-[8.5px] text-slate-400 whitespace-nowrap hidden sm:inline">
            {boat.rssiDbm} dBm
          </span>
        </div>
      </div>
    </div>
  );
};
