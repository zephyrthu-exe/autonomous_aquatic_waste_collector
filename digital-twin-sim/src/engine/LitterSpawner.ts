import * as THREE from 'three';
import {
  TRASH_CATALOG,
  WORLD_CONFIG,
  type TrashSnapshot,
  type TrashSurface,
  type TrashType,
  type VlmDecision,
} from '../types';

export interface ActiveTrashItem {
  id: string;
  type: TrashType;
  label: string;
  surface: TrashSurface;
  mesh: THREE.Group;
  reticle: THREE.Mesh;
  reticleMat: THREE.MeshBasicMaterial;
  yOffset: number;
  vy: number;
  /** Horizontal water physics velocity (m/s) for hull bumps, wakes & current */
  vx: number;
  vz: number;
  angVel: number;
  radius: number;
  falling: boolean;
  driftVx: number;
  driftVz: number;
  bobPhase: number;
  bobAmp: number;
  baseYaw: number;
  bumpCooldown: number;
  confidence: number;
  vlmDecision: VlmDecision;
  vlmTimer: number; // Counts up when scanning
  inFrustum: boolean;
  collected: boolean;
  capturing: boolean;
  captureProgress: number;
  captureStartPos: THREE.Vector3;
  basketSlotIndex: number;
  boundingBoxLocal: THREE.Box3;
}

const RETICLE_GEO = new THREE.RingGeometry(0.14, 0.175, 36);
RETICLE_GEO.rotateX(-Math.PI / 2);

function makeReticleMesh(): { mesh: THREE.Mesh; mat: THREE.MeshBasicMaterial } {
  const mat = new THREE.MeshBasicMaterial({
    color: 0xf59e0b, // Amber = scanning / undetected
    transparent: true,
    opacity: 0.0,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const mesh = new THREE.Mesh(RETICLE_GEO, mat);
  mesh.position.y = 0.018;
  return { mesh, mat };
}

export class LitterSpawner {
  private readonly scene: THREE.Scene;
  private readonly templates: Record<TrashType, THREE.Group>;
  readonly items: ActiveTrashItem[] = [];
  readonly collectedItems: ActiveTrashItem[] = [];

  private nextDropIn = 6.5;
  private seq = 1;
  private readonly autoMaxActive = 12;
  private readonly manualMaxActive = 20;

  onSplash?: (x: number, z: number) => void;
  onItemLanded?: (item: ActiveTrashItem) => void;
  onBumpRipple?: (x: number, z: number, strength: number) => void;

  constructor(scene: THREE.Scene, templates: Record<TrashType, THREE.Group>) {
    this.scene = scene;
    this.templates = templates;
  }

  seedInitialLitter(boatX: number, boatZ: number, boatYaw: number): void {
    const fwdX = -Math.sin(boatYaw);
    const fwdZ = -Math.cos(boatYaw);
    const rightX = Math.cos(boatYaw);
    const rightZ = -Math.sin(boatYaw);

    // Guaranteed immediate gameplay targets right in front of the boat + around canal
    const presets: Array<{ x: number; z: number; surface: TrashSurface; type?: TrashType }> = [
      { x: boatX + fwdX * 2.1 + rightX * 0.25, z: boatZ + fwdZ * 2.1 + rightZ * 0.25, surface: 'water', type: 'plastic_bottle' },
      { x: boatX + fwdX * 3.4 - rightX * 0.85, z: boatZ + fwdZ * 3.4 - rightZ * 0.85, surface: 'water', type: 'snack_wrapper' },
      { x: boatX + fwdX * 4.5 + rightX * 1.15, z: boatZ + fwdZ * 4.5 + rightZ * 1.15, surface: 'water', type: 'can' },
      { x: -3.2, z: 0.6, surface: 'water', type: 'plastic_bag' },
      { x: 2.8, z: -1.1, surface: 'water', type: 'cup_container' },
      { x: 4.9, z: 1.5, surface: 'water', type: 'styrofoam_chunk' },
      { x: -5.1, z: -1.8, surface: 'water', type: 'leaf' },
      // Shore-bank trash for immediate Vision LLM IGNORE (LAND) testing!
      { x: -1.6, z: WORLD_CONFIG.shoreSouthZ - 0.12, surface: 'shore', type: 'generic_debris' },
      { x: 3.1, z: WORLD_CONFIG.shoreNorthZ + 0.12, surface: 'shore', type: 'plastic_bottle' },
    ];

    for (const p of presets) {
      this.spawnItem({
        x: p.x,
        z: p.z,
        surface: p.surface,
        type: p.type,
        dropHeight: 0, // Start resting cleanly so first frame already looks rich!
      });
    }
  }

  private pickRandomCatalogEntry() {
    const total = TRASH_CATALOG.reduce((sum, e) => sum + e.weight, 0);
    let r = Math.random() * total;
    for (const e of TRASH_CATALOG) {
      r -= e.weight;
      if (r <= 0) return e;
    }
    return TRASH_CATALOG[0];
  }

  spawnRandomDrop(manual = false): ActiveTrashItem | null {
    const cap = manual ? this.manualMaxActive : this.autoMaxActive;
    if (this.items.length >= cap) return null;

    // ~85% water, ~15% on top of shore_bank.glb
    const isShore = Math.random() < 0.15;
    const x = (Math.random() * 2 - 1) * (WORLD_CONFIG.geofenceHalfX - 1.0);
    let z: number;
    if (isShore) {
      const north = Math.random() < 0.5;
      z = north ? WORLD_CONFIG.shoreNorthZ + 0.08 + Math.random() * 0.2 : WORLD_CONFIG.shoreSouthZ - 0.08 - Math.random() * 0.2;
    } else {
      z = (Math.random() * 2 - 1) * (WORLD_CONFIG.geofenceHalfZ - 0.45);
    }

    return this.spawnItem({
      x,
      z,
      surface: isShore ? 'shore' : 'water',
      dropHeight: 1.85 + Math.random() * 0.35,
    });
  }

  spawnItem(opts: {
    x: number;
    z: number;
    surface: TrashSurface;
    type?: TrashType;
    dropHeight?: number;
  }): ActiveTrashItem {
    const entry = opts.type
      ? TRASH_CATALOG.find((e) => e.type === opts.type) ?? TRASH_CATALOG[0]
      : this.pickRandomCatalogEntry();

    const mesh = this.templates[entry.type].clone(true);
    mesh.name = `Trash_${entry.type}_${this.seq}`;
    const baseYaw = Math.random() * Math.PI * 2;
    mesh.rotation.y = baseYaw;

    // Compute local bounding box for accurate 2D YOLO projection
    mesh.updateMatrixWorld(true);
    const boundingBoxLocal = new THREE.Box3().setFromObject(mesh);
    // Shift so mesh bounds are stored relative to origin
    const size = new THREE.Vector3();
    boundingBoxLocal.getSize(size);
    const center = new THREE.Vector3();
    boundingBoxLocal.getCenter(center);
    boundingBoxLocal.setFromCenterAndSize(center, size.multiplyScalar(1.08));

    const targetY = opts.surface === 'shore' ? 0.39 : entry.buoyancyOffsetY;
    const dropHeight = opts.dropHeight ?? 1.85;
    const falling = dropHeight > 0.01;
    const startY = targetY + dropHeight;

    mesh.position.set(opts.x, startY, opts.z);
    this.scene.add(mesh);

    const { mesh: reticle, mat: reticleMat } = makeReticleMesh();
    reticle.position.set(opts.x, opts.surface === 'shore' ? 0.43 : 0.018, opts.z);
    reticle.scale.setScalar(opts.surface === 'shore' ? 1.05 : 1.0);
    this.scene.add(reticle);

    const approxRadius = Math.max(0.08, Math.min(0.16, Math.max(size.x, size.z) * 0.48));

    const item: ActiveTrashItem = {
      id: `trash-${this.seq++}`,
      type: entry.type,
      label: entry.label,
      surface: opts.surface,
      mesh,
      reticle,
      reticleMat,
      yOffset: targetY,
      vy: 0,
      vx: 0,
      vz: 0,
      angVel: 0,
      radius: approxRadius,
      falling,
      driftVx: opts.surface === 'water' ? (Math.random() - 0.5) * 0.032 + 0.018 : 0, // Subtle east canal current
      driftVz: opts.surface === 'water' ? (Math.random() - 0.5) * 0.022 : 0,
      bobPhase: Math.random() * Math.PI * 2,
      bobAmp: opts.surface === 'water' ? 0.006 + Math.random() * 0.004 : 0,
      baseYaw,
      bumpCooldown: 0,
      confidence: 0.84 + Math.random() * 0.13,
      vlmDecision: 'pending',
      vlmTimer: 0,
      inFrustum: false,
      collected: false,
      capturing: false,
      captureProgress: 0,
      captureStartPos: new THREE.Vector3(),
      basketSlotIndex: -1,
      boundingBoxLocal,
    };

    this.items.push(item);
    return item;
  }

  startCapture(item: ActiveTrashItem, basketSlotIndex: number): void {
    item.capturing = true;
    item.captureProgress = 0;
    item.captureStartPos.copy(item.mesh.position);
    item.basketSlotIndex = basketSlotIndex;
    item.reticleMat.opacity = 0;
    item.reticle.visible = false;
  }

  unloadAllCollected(): number {
    const count = this.collectedItems.length;
    for (const item of this.collectedItems) {
      item.mesh.parent?.remove(item.mesh);
      item.reticle.parent?.remove(item.reticle);
      item.reticleMat.dispose();
    }
    this.collectedItems.length = 0;
    return count;
  }

  update(
    dt: number,
    elapsedSec: number,
    boatGroup: THREE.Group,
    boatPhysics: {
      x: number;
      z: number;
      yaw: number;
      vx: number;
      vz: number;
      speed: number;
      pwmLeft: number;
      pwmRight: number;
    },
    basketSlots: THREE.Vector3[],
    onCaptureComplete: (item: ActiveTrashItem) => void
  ): void {
    const clampedDt = Math.min(dt, 0.05);

    // Periodic random aerial drop every 6–10 s
    this.nextDropIn -= clampedDt;
    if (this.nextDropIn <= 0) {
      this.spawnRandomDrop(false);
      this.nextDropIn = 6.0 + Math.random() * 4.0;
    }

    // Boat local coordinate basis (-Z forward, +X starboard)
    const cosY = Math.cos(boatPhysics.yaw);
    const sinY = Math.sin(boatPhysics.yaw);
    const fwdX = -sinY;
    const fwdZ = -cosY;
    const rightX = cosY;
    const rightZ = -sinY;
    const motorEnergy = Math.max(Math.abs(boatPhysics.pwmLeft), Math.abs(boatPhysics.pwmRight));

    for (let i = this.items.length - 1; i >= 0; i--) {
      const item = this.items[i];

      if (item.capturing) {
        item.captureProgress += clampedDt * 1.45;
        const slotLocal = basketSlots[Math.min(item.basketSlotIndex, basketSlots.length - 1)];
        const slotWorld = slotLocal.clone().applyMatrix4(boatGroup.matrixWorld);

        const t = Math.min(1, item.captureProgress);
        const ease = t * t * (3 - 2 * t);
        item.mesh.position.lerpVectors(item.captureStartPos, slotWorld, ease);
        // Low glide right beneath the raised Rake_Arm gate, clearing the side walls & center stick
        item.mesh.position.y += Math.sin(t * Math.PI) * 0.032;
        item.mesh.scale.setScalar(1 - ease * 0.44);

        if (t >= 1) {
          item.capturing = false;
          item.collected = true;
          this.scene.remove(item.mesh);
          boatGroup.add(item.mesh);
          item.mesh.position.copy(slotLocal);

          // Fit cleanly ABOVE y=0 (visible above opaque Water.js!) inside each port/starboard bay
          // strictly behind the curved rake tines (z ≈ -0.196) and clear of the x=0 arm & side walls!
          item.mesh.rotation.set(0.04 * (item.basketSlotIndex % 2 === 0 ? 1 : -1), item.baseYaw, 0.05);
          item.mesh.scale.setScalar(1.0);
          item.mesh.updateMatrixWorld(true);
          const rawSize = new THREE.Vector3();
          item.boundingBoxLocal.getSize(rawSize);
          const maxDim = Math.max(0.001, rawSize.x, rawSize.z);
          const targetMaxSpan = 0.086; // Satisfyingly visible yet fits strictly inside each 0.095 m bay!
          const fitScale = Math.min(0.72, targetMaxSpan / maxDim);
          item.mesh.scale.setScalar(fitScale);

          // Sit mesh bottom strictly ABOVE y = 0.004 so Water.js never clips/hides any collected trash!
          const scaledMinY = item.boundingBoxLocal.min.y * fitScale;
          item.mesh.position.x = Math.sign(slotLocal.x) * Math.min(0.072, Math.max(0.052, Math.abs(slotLocal.x)));
          item.mesh.position.z = Math.max(-0.142, Math.min(-0.008, slotLocal.z));
          item.mesh.position.y = Math.max(slotLocal.y, 0.012 - scaledMinY);

          this.scene.remove(item.reticle);

          this.items.splice(i, 1);
          this.collectedItems.push(item);
          onCaptureComplete(item);
        }
        continue;
      }

      if (item.falling) {
        item.vy -= 9.8 * clampedDt;
        item.mesh.position.y += item.vy * clampedDt;
        item.mesh.rotation.x += clampedDt * 1.8;
        item.mesh.rotation.z += clampedDt * 1.1;

        if (item.mesh.position.y <= item.yOffset) {
          item.mesh.position.y = item.yOffset;
          item.mesh.rotation.x = 0;
          item.mesh.rotation.z = 0;
          item.vy = 0;
          item.falling = false;
          if (item.surface === 'water') {
            this.onSplash?.(item.mesh.position.x, item.mesh.position.z);
          }
          this.onItemLanded?.(item);
        }
      } else if (item.surface === 'water') {
        if (item.bumpCooldown > 0) item.bumpCooldown -= clampedDt;

        // === Real boat-to-trash collision, bow wake & paddlewash physics ===
        const rx = item.mesh.position.x - boatPhysics.x;
        const rz = item.mesh.position.z - boatPhysics.z;
        // Transform item position into boat local frame (+lx = starboard, -lz = bow)
        const lx = rx * rightX + rz * rightZ;
        const lz = -rx * fwdX - rz * fwdZ; // -0.36 is bow tip, +0.31 is stern

        const hullHalfW = 0.29 + item.radius * 0.72;
        const bowZ = -0.35 - item.radius * 0.5;
        const sternZ = 0.30 + item.radius * 0.5;

        const isInsideHull = Math.abs(lx) < hullHalfW && lz > bowZ && lz < sternZ;
        const isInFrontBasketMouth =
          lz <= bowZ + 0.16 && lz >= bowZ - 0.2 && Math.abs(lx) < 0.15;

        if (isInsideHull) {
          if (isInFrontBasketMouth && boatPhysics.speed < 1.25) {
            // Soft funneling right at open bow mouth makes Space collection feel snappy!
            const gentlePush = Math.max(0.28, boatPhysics.speed * 0.88);
            item.vx += (fwdX * gentlePush - rightX * lx * 0.8 - item.vx) * Math.min(1, clampedDt * 8);
            item.vz += (fwdZ * gentlePush - rightZ * lx * 0.8 - item.vz) * Math.min(1, clampedDt * 8);
            item.mesh.position.x = boatPhysics.x + fwdX * (0.40 + item.radius * 0.4) + rightX * lx * 0.85;
            item.mesh.position.z = boatPhysics.z + fwdZ * (0.40 + item.radius * 0.4) + rightZ * lx * 0.85;
          } else {
            // Hard hull / pontoon deflection — pushes trash cleanly out of the catamaran!
            const penLeft = lx + hullHalfW;
            const penRight = hullHalfW - lx;
            const penBow = lz - bowZ;
            const penStern = sternZ - lz;
            const minPen = Math.min(penLeft, penRight, penBow, penStern);

            let nx = 0;
            let nz = 0;
            if (minPen === penLeft) {
              nx = -rightX;
              nz = -rightZ;
            } else if (minPen === penRight) {
              nx = rightX;
              nz = rightZ;
            } else if (minPen === penBow) {
              nx = fwdX;
              nz = fwdZ;
            } else {
              nx = -fwdX;
              nz = -fwdZ;
            }

            // Separate cleanly so trash never clips through hull
            const sep = minPen + 0.025;
            item.mesh.position.x += nx * sep;
            item.mesh.position.z += nz * sep;

            // Impulse transfer proportional to boat speed + glancing scatter
            const pushMag = Math.max(0.55, boatPhysics.speed * 1.15);
            const slipSign = lx >= 0 ? 1 : -1;
            item.vx += nx * pushMag + boatPhysics.vx * 0.35 + rightX * slipSign * 0.25;
            item.vz += nz * pushMag + boatPhysics.vz * 0.35 + rightZ * slipSign * 0.25;
            item.angVel += slipSign * (2.2 + boatPhysics.speed * 2.1);

            if (item.bumpCooldown <= 0) {
              item.bumpCooldown = 0.28;
              this.onBumpRipple?.(item.mesh.position.x, item.mesh.position.z, Math.min(1, 0.35 + boatPhysics.speed * 0.4));
            }
          }
        } else {
          // Near-pass hydrodynamic bow wake & paddlewash turbulence
          const distToBoat = Math.hypot(rx, rz);
          if (distToBoat < 1.18 && (boatPhysics.speed > 0.14 || motorEnergy > 0.15)) {
            const falloff = (1 - distToBoat / 1.18) ** 2;

            // Bow wave pushes nearby trash slightly outward to the sides
            const sideSign = lx >= 0 ? 1 : -1;
            const wakePush = (boatPhysics.speed * 0.65 + motorEnergy * 0.35) * falloff * clampedDt;
            item.vx += rightX * sideSign * wakePush * 1.8;
            item.vz += rightZ * sideSign * wakePush * 1.8;

            // Paddlewash behind stern pushes trash backward + adds subtle swirl spin
            if (lz > 0.05 && Math.abs(lx) < 0.65) {
              const wash = (Math.abs(boatPhysics.pwmLeft) + Math.abs(boatPhysics.pwmRight)) * 0.55 * falloff * clampedDt;
              item.vx -= fwdX * wash * 2.2;
              item.vz -= fwdZ * wash * 2.2;
              item.angVel += sideSign * wash * 3.8;
            }
          }
        }

        // Apply water drag damping & integrate velocity + gentle current drift
        const drag = Math.exp(-clampedDt * 2.15);
        item.vx *= drag;
        item.vz *= drag;
        item.angVel *= Math.exp(-clampedDt * 1.85);

        item.mesh.position.x += (item.driftVx + item.vx) * clampedDt;
        item.mesh.position.z += (item.driftVz + item.vz) * clampedDt;
        item.baseYaw += item.angVel * clampedDt;
        item.mesh.rotation.y = item.baseYaw;

        const limX = WORLD_CONFIG.geofenceHalfX - 0.55;
        const limZ = WORLD_CONFIG.geofenceHalfZ - 0.35;
        if (Math.abs(item.mesh.position.x) > limX) {
          item.driftVx *= -1;
          item.vx *= -0.45;
          item.mesh.position.x = Math.sign(item.mesh.position.x) * limX;
        }
        if (Math.abs(item.mesh.position.z) > limZ) {
          item.driftVz *= -1;
          item.vz *= -0.45;
          item.mesh.position.z = Math.sign(item.mesh.position.z) * limZ;
        }

        // Gentle sine-wave buoyancy bobbing (never clips below y=0)
        const bob = Math.sin(elapsedSec * 2.1 + item.bobPhase) * item.bobAmp;
        item.mesh.position.y = Math.max(0.004, item.yOffset + bob);
        item.mesh.rotation.x = Math.sin(elapsedSec * 1.3 + item.bobPhase) * 0.04;
        item.mesh.rotation.z = Math.cos(elapsedSec * 1.5 + item.bobPhase) * 0.05;
      }

      // Sync target lock-on reticle (rotate around Y since RingGeometry is baked flat in XZ)
      item.reticle.position.x = item.mesh.position.x;
      item.reticle.position.z = item.mesh.position.z;
      item.reticle.rotation.y = elapsedSec * 1.25;

      let targetOpacity = 0;
      if (item.vlmDecision === 'collect') {
        item.reticleMat.color.setHex(0x10b981); // Green COLLECT
        targetOpacity = item.inFrustum ? 0.92 : 0.52;
      } else if (item.vlmDecision === 'ignore') {
        item.reticleMat.color.setHex(0xef4444); // Red IGNORE (LAND)
        targetOpacity = item.inFrustum ? 0.88 : 0.45;
      } else if (item.vlmDecision === 'scanning' || item.inFrustum) {
        item.reticleMat.color.setHex(0xf59e0b); // Amber scanning
        targetOpacity = 0.72 + Math.sin(elapsedSec * 9) * 0.16;
      }
      item.reticleMat.opacity += (targetOpacity - item.reticleMat.opacity) * Math.min(1, clampedDt * 8);
    }

    // Soft trash-to-trash collisions so floating debris bumps naturally
    for (let i = 0; i < this.items.length; i++) {
      const a = this.items[i];
      if (a.falling || a.capturing || a.surface !== 'water') continue;
      for (let j = i + 1; j < this.items.length; j++) {
        const b = this.items[j];
        if (b.falling || b.capturing || b.surface !== 'water') continue;
        const dx = b.mesh.position.x - a.mesh.position.x;
        const dz = b.mesh.position.z - a.mesh.position.z;
        const minDist = a.radius + b.radius + 0.03;
        const dSq = dx * dx + dz * dz;
        if (dSq > 0.0001 && dSq < minDist * minDist) {
          const d = Math.sqrt(dSq);
          const nx = dx / d;
          const nz = dz / d;
          const overlap = (minDist - d) * 0.5;
          a.mesh.position.x -= nx * overlap;
          a.mesh.position.z -= nz * overlap;
          b.mesh.position.x += nx * overlap;
          b.mesh.position.z += nz * overlap;

          const imp = overlap * 3.2;
          a.vx -= nx * imp;
          a.vz -= nz * imp;
          b.vx += nx * imp;
          b.vz += nz * imp;
        }
      }
    }
  }

  getSnapshots(boatX: number, boatZ: number): TrashSnapshot[] {
    return this.items.map((item) => ({
      id: item.id,
      type: item.type,
      label: item.label,
      surface: item.surface,
      position: {
        x: item.mesh.position.x,
        y: item.mesh.position.y,
        z: item.mesh.position.z,
      },
      confidence: item.confidence,
      vlmDecision: item.vlmDecision,
      inFrustum: item.inFrustum,
      collected: item.collected,
      falling: item.falling,
      distanceFromBoat: Math.hypot(item.mesh.position.x - boatX, item.mesh.position.z - boatZ),
    }));
  }

  /** Finds closest COLLECT-verified water item inside the bow intake cone */
  findCollectCandidate(boatX: number, boatZ: number, boatYaw: number): ActiveTrashItem | null {
    const fwdX = -Math.sin(boatYaw);
    const fwdZ = -Math.cos(boatYaw);
    const cosLimit = Math.cos(THREE.MathUtils.degToRad(WORLD_CONFIG.collectHalfAngleDeg));

    let best: ActiveTrashItem | null = null;
    let bestDist = Infinity;

    for (const item of this.items) {
      if (item.falling || item.capturing || item.surface !== 'water') continue;
      if (item.vlmDecision !== 'collect') continue;

      const dx = item.mesh.position.x - boatX;
      const dz = item.mesh.position.z - boatZ;
      const dist = Math.hypot(dx, dz);
      if (dist > WORLD_CONFIG.collectRangeM || dist < 0.05) continue;

      const dot = (dx * fwdX + dz * fwdZ) / dist;
      if (dot >= cosLimit && dist < bestDist) {
        best = item;
        bestDist = dist;
      }
    }

    return best;
  }

  dispose(): void {
    for (const item of [...this.items, ...this.collectedItems]) {
      item.mesh.parent?.remove(item.mesh);
      item.reticle.parent?.remove(item.reticle);
      item.reticleMat.dispose();
    }
    this.items.length = 0;
    this.collectedItems.length = 0;
  }
}
