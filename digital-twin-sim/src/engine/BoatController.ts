import * as THREE from 'three';
import { WORLD_CONFIG } from '../types';

export interface BoatParts {
  root: THREE.Group;
  hull: THREE.Object3D | null;
  lockBoxLid: THREE.Object3D | null;
  paddleL: THREE.Object3D | null;
  paddleR: THREE.Object3D | null;
  cameraPan: THREE.Object3D | null;
  rakeArm: THREE.Object3D | null;
  /** 4 discrete non-clipping slots inside the front mesh basket */
  basketSlots: THREE.Vector3[];
  /** Front mouth target point where trash glides into before rake scoop */
  intakeMouthLocal: THREE.Vector3;
  /** Left/Right world-space wake spawn offsets */
  wakeLeftLocal: THREE.Vector3;
  wakeRightLocal: THREE.Vector3;
}

export interface BoatInput {
  forward: boolean;
  backward: boolean;
  left: boolean;
  right: boolean;
}

/**
 * Handles differential-drive boat physics, paddle/rake/camera animations,
 * water bobbing/roll, soft bank collision clamping, and autonomous Return-to-Home.
 *
 * Coordinate convention: Three.js +Y Up, boat bow faces local -Z, +X = starboard.
 */
export class BoatController {
  readonly group: THREE.Group;
  readonly parts: BoatParts;

  // Pose & kinematics
  x = WORLD_CONFIG.homePos.x;
  y = 0;
  z = WORLD_CONFIG.homePos.z + 0.85;
  /** Yaw in radians (0 faces -Z North, -PI/2 faces +X East, PI faces +Z South, PI/2 faces -X West) */
  yaw = Math.PI * 0.72; // Start near Home buoy looking across the canal
  vx = 0;
  vz = 0;
  angularVel = 0;
  speed = 0;

  pwmLeft = 0;
  pwmRight = 0;

  // Camera pan servo (-55°..+55° around local Y)
  cameraPanDeg = 0;
  private targetPanDeg = 0;

  // Rake animation state
  private rakeAnimState: 'idle' | 'lift' | 'scoop' | 'hold' | 'return' = 'idle';
  private rakeAnimTimer = 0;
  private rakeBaseRotX = 0;

  // RTH autopilot state
  rthActive = false;
  rthPhase: 'idle' | 'navigating' | 'docking' | 'unloading' = 'idle';
  private unloadTimer = 0;

  // Wake emission accumulator
  private wakeAccum = 0;
  onSpawnWake?: (worldX: number, worldZ: number, strength: number) => void;
  onCollisionBump?: (worldX: number, worldZ: number, strength: number) => void;
  onRthArrived?: () => void;
  onRthUnloaded?: () => void;

  // Solid cylindrical obstacle colliders (e.g. mooring pilings)
  private obstacles: Array<{ x: number; z: number; radius: number }> = [];
  private readonly boatCollisionRadius = 0.39;
  private bumpRippleCooldown = 0;

  // Bank collision soft limits (keep pontoons & bow strictly clear of concrete footings at z=±5.35 & end walls at x=±11.6)
  private readonly maxAbsX = WORLD_CONFIG.geofenceHalfX + 0.12;
  private readonly maxAbsZ = WORLD_CONFIG.geofenceHalfZ + 0.10;

  setObstacles(obstacles: Array<{ x: number; z: number; radius: number }>): void {
    this.obstacles = obstacles;
  }

  constructor(boatAsset: THREE.Group) {
    this.group = new THREE.Group();
    this.group.name = 'Boat_Actor';

    // Clone/wrap asset preserving Blender node names and local shaft pivots
    this.group.add(boatAsset);

    const find = (name: string) => boatAsset.getObjectByName(name) ?? null;

    const paddleL = find('Paddle_L');
    const paddleR = find('Paddle_R');
    const cameraPan = find('Camera_Pan');
    const rakeArm = find('Rake_Arm');

    if (rakeArm) {
      this.rakeBaseRotX = rakeArm.rotation.x;
    }

    // 6 discrete non-clipping slots strictly ABOVE the opaque Water.js plane (y = 0.0),
    // strictly BEHIND the extended Rake_Arm gate (crossbar z ≈ -0.196),
    // and split Port (-X) / Starboard (+X) to keep the center orange arm (x = 0) completely clear!
    // Basket inner walls: x ∈ [-0.126, +0.126], rear wall: z = +0.0389, top rim: y = +0.057.
    const basketSlots = [
      new THREE.Vector3(-0.064, 0.016, -0.014), // Slot 1: Rear-Port
      new THREE.Vector3(0.064, 0.016, -0.014),  // Slot 2: Rear-Starboard
      new THREE.Vector3(-0.066, 0.015, -0.078), // Slot 3: Mid-Port
      new THREE.Vector3(0.066, 0.015, -0.078),  // Slot 4: Mid-Starboard
      new THREE.Vector3(-0.066, 0.013, -0.136), // Slot 5: Front-Port (strictly behind rake head!)
      new THREE.Vector3(0.066, 0.013, -0.136),  // Slot 6: Front-Starboard (strictly behind rake head!)
    ];

    this.parts = {
      root: this.group,
      hull: find('Boat_Hull_Frame'),
      lockBoxLid: find('Boat_LockBox_Lid'),
      paddleL,
      paddleR,
      cameraPan,
      rakeArm,
      basketSlots,
      intakeMouthLocal: new THREE.Vector3(0, 0.015, -0.34),
      wakeLeftLocal: new THREE.Vector3(-0.265, 0.006, 0.22),
      wakeRightLocal: new THREE.Vector3(0.265, 0.006, 0.22),
    };

    // Place initially
    this.syncTransform(0);
  }

  /** Heading in compass degrees: 0° = North (-Z), 90° = East (+X), 180° = South (+Z), 270° = West (-X) */
  getHeadingDeg(): number {
    // Forward vector is (-sin(yaw), 0, -cos(yaw))
    // atan2(fx, -fz) = atan2(-sin(yaw), cos(yaw)) = -yaw
    let deg = (-this.yaw * 180) / Math.PI;
    deg = ((deg % 360) + 360) % 360;
    return deg;
  }

  getForwardWorld(out = new THREE.Vector3()): THREE.Vector3 {
    return out.set(-Math.sin(this.yaw), 0, -Math.cos(this.yaw)).normalize();
  }

  getDistanceFromHome(): number {
    return Math.hypot(this.x - WORLD_CONFIG.homePos.x, this.z - WORLD_CONFIG.homePos.z);
  }

  setTargetCameraPan(deg: number): void {
    this.targetPanDeg = Math.max(-WORLD_CONFIG.cameraPanLimitDeg, Math.min(WORLD_CONFIG.cameraPanLimitDeg, deg));
  }

  nudgeCameraPan(deltaDeg: number): void {
    this.setTargetCameraPan(this.targetPanDeg + deltaDeg);
  }

  triggerRakeScoop(): void {
    this.rakeAnimState = 'lift';
    this.rakeAnimTimer = 0;
  }

  engageRth(): void {
    this.rthActive = true;
    this.rthPhase = 'navigating';
    this.unloadTimer = 0;
  }

  cancelRth(): void {
    if (this.rthActive) {
      this.rthActive = false;
      this.rthPhase = 'idle';
    }
  }

  update(dt: number, elapsedSec: number, input: BoatInput): void {
    const clampedDt = Math.min(dt, 0.05);

    const anyManualKey = input.forward || input.backward || input.left || input.right;
    if (anyManualKey && this.rthActive) {
      this.cancelRth();
    }

    let throttle = 0;
    let turn = 0;

    if (this.rthActive) {
      if (this.rthPhase === 'unloading') {
        this.unloadTimer += clampedDt;
        throttle = 0;
        turn = 0;
        if (this.unloadTimer >= 1.15) {
          this.rthActive = false;
          this.rthPhase = 'idle';
          this.onRthUnloaded?.();
        }
      } else {
        const dx = WORLD_CONFIG.homePos.x - this.x;
        const dz = WORLD_CONFIG.homePos.z + 0.35 - this.z;
        const dist = Math.hypot(dx, dz);

        if (dist < 0.42) {
          this.rthPhase = 'unloading';
          this.unloadTimer = 0;
          this.vx *= 0.2;
          this.vz *= 0.2;
          this.angularVel *= 0.2;
          this.onRthArrived?.();
        } else {
          // Desired yaw where (-sin(yaw), -cos(yaw)) points toward (dx, dz)
          const desiredYaw = Math.atan2(-dx, -dz);
          let err = desiredYaw - this.yaw;
          while (err > Math.PI) err -= Math.PI * 2;
          while (err < -Math.PI) err += Math.PI * 2;

          turn = Math.max(-1, Math.min(1, err * 2.1));
          const alignFactor = Math.max(0.18, Math.cos(err));
          const distFactor = Math.min(1, dist / 2.2);
          throttle = alignFactor * Math.max(0.28, distFactor) * 0.92;
          this.rthPhase = dist < 1.5 ? 'docking' : 'navigating';
        }
      }
    } else {
      if (input.forward) throttle += 1;
      if (input.backward) throttle -= 0.72;
      if (input.left) turn += 1;
      if (input.right) turn -= 1;
    }

    // Differential drive virtual PWM mixing (left vs right paddle)
    // Turn left (+turn => CCW from above => +yaw): right paddle pushes harder forward, left paddle slower/back
    const rawL = throttle - turn * 0.65;
    const rawR = throttle + turn * 0.65;
    const maxMag = Math.max(1, Math.abs(rawL), Math.abs(rawR));
    const targetPwmL = rawL / maxMag;
    const targetPwmR = rawR / maxMag;

    const pwmSmooth = 1 - Math.exp(-clampedDt * 9.5);
    this.pwmLeft += (targetPwmL - this.pwmLeft) * pwmSmooth;
    this.pwmRight += (targetPwmR - this.pwmRight) * pwmSmooth;

    if (Math.abs(this.pwmLeft) < 0.01) this.pwmLeft = 0;
    if (Math.abs(this.pwmRight) < 0.01) this.pwmRight = 0;

    // Arcade boat physics with water drag & inertia
    const fwdX = -Math.sin(this.yaw);
    const fwdZ = -Math.cos(this.yaw);

    const netThrust = (this.pwmLeft + this.pwmRight) * 0.5;
    const netYaw = (this.pwmRight - this.pwmLeft) * 0.85;

    const accel = 4.4;
    this.vx += fwdX * netThrust * accel * clampedDt;
    this.vz += fwdZ * netThrust * accel * clampedDt;

    // Damp lateral drift more than forward velocity for realistic catamaran tracking
    const rightX = Math.cos(this.yaw);
    const rightZ = -Math.sin(this.yaw);
    const vFwd = this.vx * fwdX + this.vz * fwdZ;
    const vLat = this.vx * rightX + this.vz * rightZ;

    const fwdDamp = Math.exp(-clampedDt * 1.9);
    const latDamp = Math.exp(-clampedDt * 5.8);
    const newFwd = vFwd * fwdDamp;
    const newLat = vLat * latDamp;
    this.vx = fwdX * newFwd + rightX * newLat;
    this.vz = fwdZ * newFwd + rightZ * newLat;

    // Angular inertia
    this.angularVel += netYaw * 3.8 * clampedDt;
    this.angularVel *= Math.exp(-clampedDt * 3.6);
    this.yaw += this.angularVel * clampedDt;

    // Integrate position
    this.x += this.vx * clampedDt;
    this.z += this.vz * clampedDt;

    if (this.bumpRippleCooldown > 0) this.bumpRippleCooldown -= clampedDt;

    // Solid obstacle collisions (corner wooden mooring pilings — zero clipping!)
    for (const obs of this.obstacles) {
      const dx = this.x - obs.x;
      const dz = this.z - obs.z;
      const minDist = obs.radius + this.boatCollisionRadius;
      const distSq = dx * dx + dz * dz;
      if (distSq < minDist * minDist) {
        const dist = Math.sqrt(Math.max(0.00001, distSq));
        const nx = dx / dist;
        const nz = dz / dist;
        this.x = obs.x + nx * minDist;
        this.z = obs.z + nz * minDist;

        const vDotN = this.vx * nx + this.vz * nz;
        if (vDotN < 0) {
          this.vx -= nx * vDotN * 1.28;
          this.vz -= nz * vDotN * 1.28;
          this.angularVel *= 0.65;
          if (this.bumpRippleCooldown <= 0 && Math.abs(vDotN) > 0.12) {
            this.bumpRippleCooldown = 0.25;
            this.onCollisionBump?.(obs.x + nx * obs.radius, obs.z + nz * obs.radius, Math.min(1, Math.abs(vDotN) * 0.6));
          }
        }
      }
    }

    // Soft canal wall collision clamping
    if (this.x > this.maxAbsX) {
      this.x = this.maxAbsX;
      this.vx = Math.min(0, this.vx * -0.2);
    } else if (this.x < -this.maxAbsX) {
      this.x = -this.maxAbsX;
      this.vx = Math.max(0, this.vx * -0.2);
    }
    if (this.z > this.maxAbsZ) {
      this.z = this.maxAbsZ;
      this.vz = Math.min(0, this.vz * -0.2);
    } else if (this.z < -this.maxAbsZ) {
      this.z = -this.maxAbsZ;
      this.vz = Math.max(0, this.vz * -0.2);
    }

    this.speed = Math.hypot(this.vx, this.vz);

    // Paddle spin around local X axis:
    // Forward (-Z) requires paddle bottom (-Y) to sweep backward (+Z) -> negative rotation.x!
    const paddleMaxRadPerSec = 9.2;
    if (this.parts.paddleL) {
      this.parts.paddleL.rotation.x -= this.pwmLeft * paddleMaxRadPerSec * clampedDt;
    }
    if (this.parts.paddleR) {
      this.parts.paddleR.rotation.x -= this.pwmRight * paddleMaxRadPerSec * clampedDt;
    }

    // Wake ripples whenever motor PWM > 0
    const motorEnergy = Math.max(Math.abs(this.pwmLeft), Math.abs(this.pwmRight));
    if (motorEnergy > 0.08 && this.onSpawnWake) {
      this.wakeAccum += clampedDt * (2.5 + motorEnergy * 5.0);
      if (this.wakeAccum >= 1) {
        this.wakeAccum -= 1;
        this.group.updateMatrixWorld(true);
        const wl = this.parts.wakeLeftLocal.clone().applyMatrix4(this.group.matrixWorld);
        const wr = this.parts.wakeRightLocal.clone().applyMatrix4(this.group.matrixWorld);
        if (Math.abs(this.pwmLeft) > 0.08) this.onSpawnWake(wl.x, wl.z, Math.abs(this.pwmLeft));
        if (Math.abs(this.pwmRight) > 0.08) this.onSpawnWake(wr.x, wr.z, Math.abs(this.pwmRight));
      }
    }

    // Camera_Pan servo smooth interpolation around local Y
    const panSmooth = 1 - Math.exp(-clampedDt * 12);
    this.cameraPanDeg += (this.targetPanDeg - this.cameraPanDeg) * panSmooth;
    if (this.parts.cameraPan) {
      this.parts.cameraPan.rotation.y = THREE.MathUtils.degToRad(this.cameraPanDeg);
    }

    // Rake_Arm scoop animation around local X hinge
    this.updateRakeAnimation(clampedDt);

    // Sync transform with realistic subtle water bobbing/roll
    this.syncTransform(elapsedSec);
  }

  private updateRakeAnimation(dt: number): void {
    const rake = this.parts.rakeArm;
    if (!rake || this.rakeAnimState === 'idle') return;

    this.rakeAnimTimer += dt;
    // Remember: Rake extends along -Z. Positive rotX raises UP (+Y); negative rotX dips DOWN (-Y).
    // Resting 0° pose already holds tines nicely at y=-0.0437 (25.2 mm above basket floor),
    // so lift UP to +0.96 rad (~55°), sweep cleanly down to -0.08 rad, then settle back at 0°.
    if (this.rakeAnimState === 'lift') {
      const t = Math.min(1, this.rakeAnimTimer / 0.28);
      const ease = 1 - (1 - t) * (1 - t);
      rake.rotation.x = this.rakeBaseRotX + ease * 0.96;
      if (t >= 1) {
        this.rakeAnimState = 'scoop';
        this.rakeAnimTimer = 0;
      }
    } else if (this.rakeAnimState === 'scoop') {
      const t = Math.min(1, this.rakeAnimTimer / 0.34);
      const ease = t * t * (3 - 2 * t);
      rake.rotation.x = this.rakeBaseRotX + 0.96 - ease * 1.04; // sweeps cleanly down to -0.08 rad
      if (t >= 1) {
        this.rakeAnimState = 'hold';
        this.rakeAnimTimer = 0;
      }
    } else if (this.rakeAnimState === 'hold') {
      if (this.rakeAnimTimer >= 0.26) {
        this.rakeAnimState = 'return';
        this.rakeAnimTimer = 0;
      }
    } else if (this.rakeAnimState === 'return') {
      const t = Math.min(1, this.rakeAnimTimer / 0.30);
      const ease = 1 - (1 - t) * (1 - t);
      rake.rotation.x = this.rakeBaseRotX - 0.08 * (1 - ease);
      if (t >= 1) {
        rake.rotation.x = this.rakeBaseRotX;
        this.rakeAnimState = 'idle';
        this.rakeAnimTimer = 0;
      }
    }
  }

  private syncTransform(elapsedSec: number): void {
    const bob = Math.sin(elapsedSec * 1.85 + this.x * 0.4) * 0.008;
    const roll = Math.sin(elapsedSec * 1.45 + this.z * 0.5) * 0.022 - this.angularVel * 0.04;
    const pitch = Math.sin(elapsedSec * 1.15) * 0.012 + Math.max(-0.04, Math.min(0.04, this.speed * 0.016));

    this.y = bob;
    this.group.position.set(this.x, this.y, this.z);
    this.group.rotation.order = 'YXZ';
    this.group.rotation.y = this.yaw;
    this.group.rotation.x = pitch;
    this.group.rotation.z = roll;
  }
}
