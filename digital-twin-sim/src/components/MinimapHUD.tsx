import React, { useEffect, useRef, useState } from 'react';
import { Compass, Minus, Maximize2 } from 'lucide-react';
import { useSimStore } from '../state/useSimStore';
import { WORLD_CONFIG } from '../types';

const BASE_W = 192;
const BASE_H = 122;

function worldToMap(x: number, z: number): { mx: number; my: number } {
  const mx = ((x + 12.2) / 24.4) * BASE_W;
  const my = ((z + 7.4) / 14.8) * BASE_H;
  return { mx, my };
}

export const MinimapHUD: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [collapsed, setCollapsed] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < 640 : false
  );

  const boat = useSimStore((s) => s.boat);
  const trash = useSimStore((s) => s.trash);
  const trail = useSimStore((s) => s.trail);
  const detectActive = useSimStore((s) => s.detectActive);
  const rthActive = useSimStore((s) => s.rthActive);
  const homePos = useSimStore((s) => s.homePos);
  const tdsSamples = useSimStore((s) => s.tdsSamples);

  useEffect(() => {
    if (collapsed) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== BASE_W * dpr || canvas.height !== BASE_H * dpr) {
      canvas.width = BASE_W * dpr;
      canvas.height = BASE_H * dpr;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // Background (shore earthen banks)
    ctx.fillStyle = '#1b241d';
    ctx.fillRect(0, 0, BASE_W, BASE_H);

    // Canal water body
    const nEdge = worldToMap(-12, WORLD_CONFIG.shoreNorthZ + 0.55);
    const sEdge = worldToMap(12, WORLD_CONFIG.shoreSouthZ - 0.55);
    const waterGrad = ctx.createLinearGradient(0, nEdge.my, 0, sEdge.my);
    waterGrad.addColorStop(0, '#0a2b3d');
    waterGrad.addColorStop(0.5, '#0e3c52');
    waterGrad.addColorStop(1, '#092536');
    ctx.fillStyle = waterGrad;
    ctx.fillRect(3, nEdge.my, BASE_W - 6, sEdge.my - nEdge.my);

    // Concrete footing strips
    ctx.fillStyle = '#525b63';
    ctx.fillRect(3, nEdge.my - 3.5, BASE_W - 6, 3.5);
    ctx.fillRect(3, sEdge.my, BASE_W - 6, 3.5);

    // Subtle radar grid lines
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.08)';
    ctx.lineWidth = 1;
    for (let x = 24; x < BASE_W; x += 24) {
      ctx.beginPath();
      ctx.moveTo(x, nEdge.my);
      ctx.lineTo(x, sEdge.my);
      ctx.stroke();
    }

    // TDS heatmap dots
    for (const s of tdsSamples) {
      const p = worldToMap(s.x, s.z);
      const t = Math.max(0, Math.min(1, (s.ppm - 170) / 180));
      const hue = 175 - t * 145;
      ctx.fillStyle = `hsla(${hue}, 82%, 52%, 0.19)`;
      ctx.beginPath();
      ctx.arc(p.mx, p.my, 7.5, 0, Math.PI * 2);
      ctx.fill();
    }

    // Dashed Geofence rectangle
    const gfTL = worldToMap(-WORLD_CONFIG.geofenceHalfX, -WORLD_CONFIG.geofenceHalfZ);
    const gfBR = worldToMap(WORLD_CONFIG.geofenceHalfX, WORLD_CONFIG.geofenceHalfZ);
    ctx.save();
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.55)';
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 2.5]);
    ctx.strokeRect(gfTL.mx, gfTL.my, gfBR.mx - gfTL.mx, gfBR.my - gfTL.my);
    ctx.restore();

    // GPS Trail
    if (trail.length >= 2) {
      ctx.save();
      ctx.strokeStyle = 'rgba(34, 211, 238, 0.58)';
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      trail.forEach((pt, idx) => {
        const p = worldToMap(pt.x, pt.z);
        if (idx === 0) ctx.moveTo(p.mx, p.my);
        else ctx.lineTo(p.mx, p.my);
      });
      ctx.stroke();
      ctx.restore();
    }

    // RTH Vector Line
    const home = worldToMap(homePos.x, homePos.z);
    const bp = worldToMap(boat.x, boat.z);
    if (rthActive) {
      ctx.save();
      ctx.strokeStyle = 'rgba(245, 158, 11, 0.9)';
      ctx.lineWidth = 1.4;
      ctx.setLineDash([3.5, 2.5]);
      ctx.beginPath();
      ctx.moveTo(bp.mx, bp.my);
      ctx.lineTo(home.mx, home.my);
      ctx.stroke();
      ctx.restore();
    }

    // Home Dock Marker
    ctx.save();
    ctx.fillStyle = 'rgba(249, 115, 22, 0.25)';
    ctx.beginPath();
    ctx.arc(home.mx, home.my, 6.2, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#f97316';
    ctx.strokeStyle = '#fff7ed';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(home.mx, home.my - 3.8);
    ctx.lineTo(home.mx + 3.8, home.my);
    ctx.lineTo(home.mx, home.my + 3.8);
    ctx.lineTo(home.mx - 3.8, home.my);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    ctx.restore();

    // Trash blips
    for (const item of trash) {
      const tp = worldToMap(item.position.x, item.position.z);
      let color = '#fbbf24';
      if (item.vlmDecision === 'collect') color = '#10b981';
      else if (item.vlmDecision === 'ignore') color = '#ef4444';

      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(tp.mx, tp.my, item.inFrustum ? 3.2 : 2.5, 0, Math.PI * 2);
      ctx.fill();
    }

    // Camera FOV wedge
    const fwdX = -Math.sin(boat.yawRad + (boat.cameraPanDeg * Math.PI) / 180);
    const fwdZ = -Math.cos(boat.yawRad + (boat.cameraPanDeg * Math.PI) / 180);
    const camAngle = Math.atan2(fwdZ, fwdX);
    const halfFov = (29 * Math.PI) / 180;
    const wedgeLen = detectActive ? 34 : 21;

    ctx.save();
    ctx.fillStyle = detectActive ? 'rgba(56, 189, 248, 0.25)' : 'rgba(148, 163, 184, 0.14)';
    ctx.beginPath();
    ctx.moveTo(bp.mx, bp.my);
    ctx.arc(bp.mx, bp.my, wedgeLen, camAngle - halfFov, camAngle + halfFov);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    // Boat arrow
    const boatAngle = Math.atan2(-Math.cos(boat.yawRad), -Math.sin(boat.yawRad));
    ctx.save();
    ctx.translate(bp.mx, bp.my);
    ctx.rotate(boatAngle);
    ctx.fillStyle = '#38bdf8';
    ctx.strokeStyle = '#f8fafc';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(6, 0);
    ctx.lineTo(-3.8, -3.5);
    ctx.lineTo(-2, 0);
    ctx.lineTo(-3.8, 3.5);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    ctx.restore();
  }, [boat, trash, trail, detectActive, rthActive, homePos, tdsSamples, collapsed]);

  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        className="hud-glass rounded-xl px-2.5 py-1.5 flex items-center gap-1.5 text-[10px] font-mono-tech text-slate-200 hover:border-sky-400/50 transition-colors cursor-pointer"
        title="Expand Tactical Radar"
      >
        <Compass className="w-3.5 h-3.5 text-sky-400" />
        <span>Radar</span>
        <span className="text-slate-400">{boat.distanceFromHome.toFixed(1)}m</span>
        <Maximize2 className="w-2.5 h-2.5 text-slate-400 ml-0.5" />
      </button>
    );
  }

  return (
    <div
      className="hud-glass rounded-xl p-1.5 flex flex-col gap-1"
      style={{ width: 'clamp(146px, 14vw, 192px)' }}
    >
      <div className="flex items-center justify-between px-0.5">
        <div className="flex items-center gap-1 min-w-0">
          <Compass className="w-3 h-3 text-sky-400 shrink-0" />
          <span className="text-[9.5px] font-semibold uppercase tracking-wider text-slate-200 truncate">
            Radar
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="font-mono-tech text-[9px] text-slate-400">
            {boat.distanceFromHome.toFixed(1)}m
          </span>
          <button
            onClick={() => setCollapsed(true)}
            title="Minimize Radar"
            className="text-slate-400 hover:text-slate-100 cursor-pointer"
          >
            <Minus className="w-3 h-3" />
          </button>
        </div>
      </div>

      <div className="relative rounded-lg overflow-hidden border border-slate-700/60 w-full aspect-[192/122]">
        <canvas ref={canvasRef} className="w-full h-full block" />
        <span className="absolute top-0.5 right-1 font-mono-tech text-[8px] font-bold text-amber-300/90">
          N
        </span>
      </div>

      <div className="hidden sm:flex items-center justify-between px-0.5 text-[8.5px] text-slate-400 font-mono-tech">
        <span className="flex items-center gap-0.5">
          <span className="w-1.5 h-1.5 rounded-full bg-amber-400 inline-block" />Scan
        </span>
        <span className="flex items-center gap-0.5">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 inline-block" />OK
        </span>
        <span className="flex items-center gap-0.5">
          <span className="w-1.5 h-1.5 rounded-full bg-rose-400 inline-block" />Land
        </span>
        <span className="flex items-center gap-0.5">
          <span className="w-1.5 h-1.5 rotate-45 bg-orange-500 inline-block" />Home
        </span>
      </div>
    </div>
  );
};
