import * as THREE from 'three';
import { WORLD_CONFIG, type DetectionBox } from '../types';
import type { ActiveTrashItem } from './LitterSpawner';

/**
 * Simulated ESP32-CAM (OV2640) mounted on the real Camera_Pan node.
 * Renders at 15 FPS into a 320x240 WebGLRenderTarget (preserving 60 FPS main view),
 * projects real 3D bounding boxes into normalized 2D screen coordinates,
 * and simulates ~450 ms Vision LLM verification (COLLECT vs IGNORE — LAND).
 */
export class VisionSim {
  readonly cam: THREE.PerspectiveCamera;
  readonly frustumHelper: THREE.Group;
  private readonly renderTarget: THREE.WebGLRenderTarget;
  private readonly pixelBuf: Uint8Array;
  private readonly canvas: HTMLCanvasElement;
  private readonly ctx: CanvasRenderingContext2D;
  private readonly imgData: ImageData;

  private readonly width = 320;
  private readonly height = 240;
  private readonly frameInterval = 1 / 15; // 15 FPS throttle
  private frameAccum = 0;

  private active = false;
  private readonly frustum = new THREE.Frustum();
  private readonly projScreenMatrix = new THREE.Matrix4();
  private readonly corner = new THREE.Vector3();

  onYoloDetected?: (item: ActiveTrashItem) => void;
  onVlmVerified?: (item: ActiveTrashItem) => void;
  onFrameRendered?: (dataUrl: string, boxes: DetectionBox[]) => void;

  constructor(cameraPanParent: THREE.Object3D) {
    // 4:3 OV2640 lens looking strictly forward (-Z); far=140 so procedural sky dome renders cleanly!
    this.cam = new THREE.PerspectiveCamera(58, this.width / this.height, 0.08, 140);
    this.cam.position.set(0, 0.056, -0.015);
    this.cam.rotation.set(-0.11, 0, 0); // Slight downward tilt toward waterline
    cameraPanParent.add(this.cam);

    this.renderTarget = new THREE.WebGLRenderTarget(this.width, this.height, {
      minFilter: THREE.LinearFilter,
      magFilter: THREE.LinearFilter,
      format: THREE.RGBAFormat,
    });
    this.pixelBuf = new Uint8Array(this.width * this.height * 4);

    this.canvas = document.createElement('canvas');
    this.canvas.width = this.width;
    this.canvas.height = this.height;
    this.ctx = this.canvas.getContext('2d')!;
    this.imgData = this.ctx.createImageData(this.width, this.height);

    // Translucent 3D camera FOV frustum pyramid parented to Camera_Pan
    this.frustumHelper = this.buildFrustumPyramid();
    this.frustumHelper.visible = false;
    cameraPanParent.add(this.frustumHelper);
  }

  private buildFrustumPyramid(): THREE.Group {
    const group = new THREE.Group();
    group.name = 'Camera_FOV_Frustum';
    const range = 3.6;
    const vFov = THREE.MathUtils.degToRad(58);
    const halfH = Math.tan(vFov / 2) * range * 0.55;
    const halfW = halfH * (this.width / this.height);

    const origin = new THREE.Vector3(0, 0.056, -0.015);
    const tl = new THREE.Vector3(-halfW, origin.y + halfH * 0.35, -range);
    const tr = new THREE.Vector3(halfW, origin.y + halfH * 0.35, -range);
    const br = new THREE.Vector3(halfW, -0.02, -range);
    const bl = new THREE.Vector3(-halfW, -0.02, -range);

    const linePts = [
      origin, tl, origin, tr, origin, br, origin, bl,
      tl, tr, tr, br, br, bl, bl, tl,
    ];
    const lineGeo = new THREE.BufferGeometry().setFromPoints(linePts);
    const lineMat = new THREE.LineBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.45,
      depthWrite: false,
    });
    group.add(new THREE.LineSegments(lineGeo, lineMat));

    // Subtle shaded side fan along waterline
    const fanGeo = new THREE.BufferGeometry().setFromPoints([
      origin, bl, br,
      origin, tr, tl,
    ]);
    const fanMat = new THREE.MeshBasicMaterial({
      color: 0x0ea5e9,
      transparent: true,
      opacity: 0.06,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    group.add(new THREE.Mesh(fanGeo, fanMat));

    return group;
  }

  setActive(active: boolean): void {
    this.active = active;
    this.frustumHelper.visible = active;
    if (!active) {
      this.onFrameRendered?.('', []);
    }
  }

  isActive(): boolean {
    return this.active;
  }

  update(
    dt: number,
    renderer: THREE.WebGLRenderer,
    scene: THREE.Scene,
    trashItems: ActiveTrashItem[]
  ): void {
    // Always evaluate frustum visibility cleanly when active
    if (!this.active) {
      for (const item of trashItems) {
        item.inFrustum = false;
      }
      return;
    }

    this.cam.updateMatrixWorld(true);
    this.projScreenMatrix.multiplyMatrices(this.cam.projectionMatrix, this.cam.matrixWorldInverse);
    this.frustum.setFromProjectionMatrix(this.projScreenMatrix);

    const camWorldPos = new THREE.Vector3();
    this.cam.getWorldPosition(camWorldPos);

    // Update YOLO detection + ~450 ms simulated Vision LLM delay per visible item
    const activeBoxes: DetectionBox[] = [];
    for (const item of trashItems) {
      if (item.falling || item.capturing || item.collected) {
        item.inFrustum = false;
        continue;
      }

      const dist = item.mesh.position.distanceTo(camWorldPos);
      const inRange = dist <= WORLD_CONFIG.visionMaxRangeM && dist >= 0.14;
      const inView = inRange && this.frustum.containsPoint(item.mesh.position);
      item.inFrustum = inView;

      if (!inView) continue;

      // Transition pending -> scanning (YOLO box appears immediately!)
      if (item.vlmDecision === 'pending') {
        item.vlmDecision = 'scanning';
        item.vlmTimer = 0;
        this.onYoloDetected?.(item);
      } else if (item.vlmDecision === 'scanning') {
        item.vlmTimer += dt;
        if (item.vlmTimer >= 0.45) {
          item.vlmDecision = item.surface === 'water' ? 'collect' : 'ignore';
          this.onVlmVerified?.(item);
        }
      }

      // Project 8 corners of the item's world bounding box to normalized 2D [0..1]
      const box = this.projectItemBox(item);
      if (box) {
        box.distance = dist;
        activeBoxes.push(box);
      }
    }

    // Throttle ESP32-CAM frame readback to 15 FPS
    this.frameAccum += dt;
    if (this.frameAccum < this.frameInterval) return;
    this.frameAccum = 0;

    // Hide frustum cone during camera's own render pass
    const prevFrustumVis = this.frustumHelper.visible;
    this.frustumHelper.visible = false;

    const prevTarget = renderer.getRenderTarget();
    renderer.setRenderTarget(this.renderTarget);
    renderer.clear();
    renderer.render(scene, this.cam);
    renderer.readRenderTargetPixels(this.renderTarget, 0, 0, this.width, this.height, this.pixelBuf);
    renderer.setRenderTarget(prevTarget);

    this.frustumHelper.visible = prevFrustumVis;

    // Flip vertically from WebGL bottom-left origin to 2D canvas top-left origin
    const dest = this.imgData.data;
    const rowBytes = this.width * 4;
    for (let y = 0; y < this.height; y++) {
      const srcRow = (this.height - 1 - y) * rowBytes;
      const dstRow = y * rowBytes;
      dest.set(this.pixelBuf.subarray(srcRow, srcRow + rowBytes), dstRow);
    }
    this.ctx.putImageData(this.imgData, 0, 0);

    const dataUrl = this.canvas.toDataURL('image/jpeg', 0.72);
    this.onFrameRendered?.(dataUrl, activeBoxes);
  }

  private projectItemBox(item: ActiveTrashItem): DetectionBox | null {
    const pos = item.mesh.position;
    const bb = item.boundingBoxLocal;
    const mins = [bb.min.x, bb.min.y, bb.min.z];
    const maxs = [bb.max.x, bb.max.y, bb.max.z];

    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    let anyVisible = false;

    for (let ix = 0; ix < 2; ix++) {
      for (let iy = 0; iy < 2; iy++) {
        for (let iz = 0; iz < 2; iz++) {
          this.corner.set(
            pos.x + (ix === 0 ? mins[0] : maxs[0]),
            pos.y + (iy === 0 ? mins[1] : maxs[1]),
            pos.z + (iz === 0 ? mins[2] : maxs[2])
          );
          this.corner.project(this.cam);
          if (this.corner.z >= -1 && this.corner.z <= 1) {
            anyVisible = true;
            const nx = (this.corner.x + 1) * 0.5;
            const ny = (1 - this.corner.y) * 0.5;
            if (nx < minX) minX = nx;
            if (nx > maxX) maxX = nx;
            if (ny < minY) minY = ny;
            if (ny > maxY) maxY = ny;
          }
        }
      }
    }

    if (!anyVisible) return null;

    // Clamp & pad slightly so boxes frame items crisply
    const padX = 0.018;
    const padY = 0.022;
    const x = Math.max(0.01, minX - padX);
    const y = Math.max(0.01, minY - padY);
    const x2 = Math.min(0.99, maxX + padX);
    const y2 = Math.min(0.99, maxY + padY);
    const w = Math.max(0.06, x2 - x);
    const h = Math.max(0.07, y2 - y);

    if (x > 0.96 || y > 0.96 || x + w < 0.04 || y + h < 0.04) return null;

    return {
      trashId: item.id,
      label: item.label,
      confidence: item.confidence,
      vlmDecision: item.vlmDecision,
      surface: item.surface,
      x,
      y,
      w,
      h,
      distance: 0,
    };
  }

  dispose(): void {
    this.renderTarget.dispose();
  }
}
