import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Water } from 'three/addons/objects/Water.js';
import {
  LocalSimulationAdapter,
  computeLinkMetrics,
  sampleSpatialTds,
  sampleWaterTemp,
} from '../adapters/SimulationAdapter';
import { useSimStore } from '../state/useSimStore';
import { WORLD_CONFIG } from '../types';
import { preloadAllAssets, type LoadedAssets } from './AssetLoader';
import { BoatController, type BoatInput } from './BoatController';
import { LitterSpawner, type ActiveTrashItem } from './LitterSpawner';
import { createBlueSkyDome } from './SkyDome';
import { VisionSim } from './VisionSim';

interface RippleRing {
  mesh: THREE.Mesh;
  mat: THREE.MeshBasicMaterial;
  age: number;
  maxAge: number;
  startScale: number;
  endScale: number;
}

const RIPPLE_GEO = new THREE.RingGeometry(0.06, 0.095, 28);
RIPPLE_GEO.rotateX(-Math.PI / 2);

const TDS_DISC_GEO = new THREE.PlaneGeometry(1.75, 1.75);
TDS_DISC_GEO.rotateX(-Math.PI / 2);

function createSoftRadialTexture(): THREE.CanvasTexture {
  const size = 128;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d')!;
  const grad = ctx.createRadialGradient(size / 2, size / 2, 2, size / 2, size / 2, size / 2);
  grad.addColorStop(0, 'rgba(255,255,255,1)');
  grad.addColorStop(0.45, 'rgba(255,255,255,0.45)');
  grad.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, size, size);
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

export class SimWorld {
  private readonly container: HTMLElement;
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene: THREE.Scene;
  private readonly camera: THREE.PerspectiveCamera;
  private readonly controls: OrbitControls;
  private readonly adapter = new LocalSimulationAdapter();

  private water!: Water;
  private skyDome!: ReturnType<typeof createBlueSkyDome>;
  private blueEnvTexture: THREE.Texture | null = null;
  private dawnEnvTexture: THREE.Texture | null = null;
  private sunLight!: THREE.DirectionalLight;
  private boat!: BoatController;
  private spawner!: LitterSpawner;
  private vision!: VisionSim;
  private assets!: LoadedAssets;

  // Dynamic overlays
  private readonly ripples: RippleRing[] = [];
  private readonly tdsDiscs: THREE.Mesh[] = [];
  private readonly trailPoints: THREE.Vector3[] = [];
  private trailLine!: THREE.Line;
  private rthLine!: THREE.Line;
  private homeBeaconRing!: THREE.Mesh;
  private collectZoneArc!: THREE.Mesh;
  private readonly pilingColliders: Array<{ x: number; z: number; radius: number }> = [];

  // Input tracking (keyboard + mobile touch D-pad)
  private readonly keys = new Set<string>();
  private readonly touchInput: BoatInput = {
    forward: false,
    backward: false,
    left: false,
    right: false,
  };
  private readonly keydownHandler: (e: KeyboardEvent) => void;
  private readonly keyupHandler: (e: KeyboardEvent) => void;
  private readonly resizeHandler: () => void;

  // Loop & timing
  private rafId = 0;
  private disposed = false;
  private lastTime = 0;
  private elapsedSec = 0;
  private hudSyncAccum = 0;
  private tdsStampAccum = 0;
  private trailAccum = 0;
  private currentTds = 194;
  private currentTemp = 24.8;
  private readonly waterColorClean = new THREE.Color(0x0a5d8a);
  private readonly waterColorTurbid = new THREE.Color(0x1f6e59);
  private readonly workingColor = new THREE.Color();
  private readonly tdsSoftTex = createSoftRadialTexture();

  // Chase camera smoothing
  private readonly desiredCamPos = new THREE.Vector3();
  private readonly desiredLookAt = new THREE.Vector3();
  private readonly smoothLookAt = new THREE.Vector3();

  // Track active scan log ids to transition spinner -> checkmark
  private readonly yoloLogIds = new Map<string, string>();
  private isCollecting = false;
  private basketFullNotified = false;

  constructor(container: HTMLElement) {
    this.container = container;

    // Strict WebGLRenderer + ACESFilmicToneMapping + SRGBColorSpace
    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: 'high-performance',
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(container.clientWidth, container.clientHeight);
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.autoClear = true;
    container.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.fog = new THREE.FogExp2(0xa8d2f5, 0.011);

    this.camera = new THREE.PerspectiveCamera(
      52,
      container.clientWidth / Math.max(1, container.clientHeight),
      0.08,
      200
    );
    this.camera.position.set(0, 2.2, 2.4);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.07;
    this.controls.maxPolarAngle = Math.PI * 0.485;
    this.controls.minDistance = 0.7;
    this.controls.maxDistance = 18;
    this.controls.enabled = false; // Chase mode is default

    this.keydownHandler = (e) => this.handleKeyDown(e);
    this.keyupHandler = (e) => this.handleKeyUp(e);
    this.resizeHandler = () => this.handleResize();

    window.addEventListener('keydown', this.keydownHandler);
    window.addEventListener('keyup', this.keyupHandler);
    window.addEventListener('resize', this.resizeHandler);
  }

  async init(): Promise<void> {
    const store = useSimStore.getState();

    this.assets = await preloadAllAssets((percent, label) => {
      if (!this.disposed) {
        useSimStore.getState().setLoadProgress(percent, label);
      }
    });

    if (this.disposed) return;

    this.setupLightingAndSky();
    this.setupWater();
    this.setupCanalBanksAndProps();
    this.setupOverlays();
    this.setupBoatAndSystems();
    this.bindAdapter();

    // Seed initial canal trash right in front of the boat for immediate engagement
    this.spawner.seedInitialLitter(this.boat.x, this.boat.z, this.boat.yaw);
    this.pushTrailPoint(this.boat.x, this.boat.z);

    // Stamp an initial TDS sample circle near Home
    const initTds = sampleSpatialTds(this.boat.x, this.boat.z, 0);
    this.currentTds = initTds;
    this.stampTdsHeatmap(this.boat.x, this.boat.z, initTds);

    // Position chase camera nicely right behind the boat for frame 1
    this.snapChaseCamera();

    // Sync initial store snapshot
    this.syncHudState();
    store.setLoaded(this.assets.warnings);

    // Kick off 60 FPS animation loop
    this.lastTime = performance.now();
    this.loop(this.lastTime);
  }

  private setupLightingAndSky(): void {
    // 1. Procedural Blue Sky + Soft Cumulus Clouds Dome (eliminates murky brown/grey mercury reflections!)
    this.skyDome = createBlueSkyDome();
    this.scene.add(this.skyDome.mesh);
    this.blueEnvTexture = this.skyDome.bakeEnvironment(this.renderer);

    // 2. Also prepare user's Lakeside Dawn HDRI so they can toggle Blue / Dawn live
    if (this.assets.envTexture) {
      const pmrem = new THREE.PMREMGenerator(this.renderer);
      pmrem.compileEquirectangularShader();
      const envRT = pmrem.fromEquirectangular(this.assets.envTexture);
      this.dawnEnvTexture = envRT.texture;
      pmrem.dispose();
    }

    // Default: crisp daylight blue sky + clouds
    this.scene.environment = this.blueEnvTexture;
    this.scene.background = new THREE.Color(0x7cbcf5);

    // Bright clear morning/midday directional sunlight matching sky dome sun
    this.sunLight = new THREE.DirectionalLight(0xfff5e4, 2.5);
    this.sunLight.position.set(14, 18, -16);
    this.sunLight.castShadow = true;
    this.sunLight.shadow.mapSize.set(2048, 2048);
    this.sunLight.shadow.camera.near = 2;
    this.sunLight.shadow.camera.far = 52;
    this.sunLight.shadow.camera.left = -14;
    this.sunLight.shadow.camera.right = 14;
    this.sunLight.shadow.camera.top = 10;
    this.sunLight.shadow.camera.bottom = -10;
    this.sunLight.shadow.bias = -0.0005;
    this.sunLight.shadow.normalBias = 0.025;
    this.scene.add(this.sunLight);

    // Soft sky-blue hemisphere fill so PVC hull, clear lock-box & wet trash look crisp
    const hemi = new THREE.HemisphereLight(0xbbe0ff, 0x3b5240, 1.05);
    this.scene.add(hemi);

    // Subtle cool rim light from opposite side for crisp silhouette separation
    const rim = new THREE.DirectionalLight(0x9bd0ff, 0.5);
    rim.position.set(-10, 8, 12);
    this.scene.add(rim);
  }

  setSkyMode(mode: 'blue' | 'dawn'): void {
    const store = useSimStore.getState();
    store.setSkyMode(mode);

    const waterMat = this.water.material as THREE.ShaderMaterial;

    if (mode === 'blue') {
      this.skyDome.mesh.visible = true;
      this.scene.background = new THREE.Color(0x7cbcf5);
      this.scene.environment = this.blueEnvTexture;
      this.scene.backgroundBlurriness = 0;
      (this.scene.fog as THREE.FogExp2).color.setHex(0xa8d2f5);
      (this.scene.fog as THREE.FogExp2).density = 0.011;
      this.sunLight.color.setHex(0xfff5e4);
      this.sunLight.intensity = 2.5;
      this.sunLight.position.set(14, 18, -16);
      waterMat.uniforms.sunDirection.value.set(14, 18, -16).normalize();
      waterMat.uniforms.sunColor.value.setHex(0xfff7e8);
    } else if (this.assets.envTexture) {
      this.skyDome.mesh.visible = false;
      this.scene.background = this.assets.envTexture;
      this.scene.environment = this.dawnEnvTexture ?? this.blueEnvTexture;
      this.scene.backgroundBlurriness = 0.03;
      (this.scene.fog as THREE.FogExp2).color.setHex(0x9cb0c4);
      (this.scene.fog as THREE.FogExp2).density = 0.012;
      this.sunLight.color.setHex(0xffdfb2);
      this.sunLight.intensity = 2.35;
      this.sunLight.position.set(16, 8.5, -14);
      waterMat.uniforms.sunDirection.value.set(16, 8.5, -14).normalize();
      waterMat.uniforms.sunColor.value.setHex(0xffd7a3);
    }
  }

  private setupWater(): void {
    // 24 m along X x 11.8 m along Z so edges tuck cleanly underneath shore_bank concrete footings
    const waterGeo = new THREE.PlaneGeometry(WORLD_CONFIG.canalLengthX, WORLD_CONFIG.canalWidthZ);
    this.water = new Water(waterGeo, {
      textureWidth: 512,
      textureHeight: 512,
      waterNormals: this.assets.waterNormals,
      sunDirection: new THREE.Vector3(14, 18, -16).normalize(),
      sunColor: 0xfff7e8,
      waterColor: this.waterColorClean.getHex(),
      distortionScale: 0.34,
      fog: true,
    });
    this.water.rotation.x = -Math.PI / 2;
    this.water.position.y = 0; // Strictly flat at y = 0 to eliminate leaf/trash Z-fighting
    this.water.receiveShadow = true;

    const waterMat = this.water.material as THREE.ShaderMaterial;

    // PATCH Three.js Water.js fragment shader:
    // 1. Ocean divisors (103, 107, 1091, 8907) -> canal-scale divisors (2.6, 3.8, 7.2, 1.9) for crisp realistic ripples!
    // 2. Cap grazing Fresnel (was rf0=0.3 -> 0.85+ mercury mirror!) down to natural translucent canal water (0.04..0.52).
    // 3. Keep vibrant subsurface cerulean-teal canal scatter even at low camera angles + crisp subtle sun sparkles.
    let fs = waterMat.fragmentShader;
    fs = fs
      .replace(
        /vec4 getNoise\(\s*vec2 uv\s*\)\s*\{[\s\S]*?\n\t\t\t\t\}/,
        `vec4 getNoise( vec2 uv ) {
					vec2 uv0 = ( uv / 2.6 ) + vec2( time / 24.0, time / 37.0 );
					vec2 uv1 = ( uv / 3.9 ) - vec2( time / -29.0, time / 43.0 );
					vec2 uv2 = ( uv / 6.7 ) + vec2( time / 31.0, time / -27.0 );
					vec2 uv3 = ( uv / 1.85 ) - vec2( time / 19.0, time / -23.0 );
					vec4 noise = texture2D( normalSampler, uv0 ) * 0.34 +
						texture2D( normalSampler, uv1 ) * 0.28 +
						texture2D( normalSampler, uv2 ) * 0.22 +
						texture2D( normalSampler, uv3 ) * 0.16;
					return noise * 2.0 - 1.0;
				}`
      )
      .replace(
        'vec3 surfaceNormal = normalize( noise.xzy * vec3( 1.5, 1.0, 1.5 ) );',
        'vec3 surfaceNormal = normalize( vec3( noise.x * 0.72, 1.0, noise.y * 0.72 ) );'
      )
      .replace(
        'sunLight( surfaceNormal, eyeDirection, 100.0, 2.0, 0.5, diffuseLight, specularLight );',
        'sunLight( surfaceNormal, eyeDirection, 210.0, 0.95, 0.32, diffuseLight, specularLight );'
      )
      .replace(
        /float rf0 = 0\.3;[\s\S]*?vec3 outgoingLight = albedo;/,
        `float rf0 = 0.05;
					float reflectance = clamp( rf0 + ( 0.56 - rf0 ) * pow( 1.0 - theta, 3.0 ), 0.06, 0.52 );
					// Rich translucent canal water scatter that stays blue-teal at low angles (never black/mercury)
					vec3 deepColor = waterColor * 0.62;
					vec3 shallowColor = waterColor * 1.18 + vec3( 0.04, 0.12, 0.18 );
					vec3 scatter = mix( shallowColor, deepColor, smoothstep( 0.15, 0.85, theta ) );
					// Blend mirror reflection smoothly with soft sky blue tint for clean daylight realism
					vec3 softSkyRefl = mix( reflectionSample, vec3( 0.46, 0.72, 0.96 ), 0.22 );
					vec3 baseWater = ( scatter + sunColor * diffuseLight * 0.24 ) * getShadowMask();
					vec3 outgoingLight = mix( baseWater, softSkyRefl, reflectance ) + specularLight * 0.65;`
      );
    waterMat.fragmentShader = fs;
    waterMat.uniforms.size.value = 1.0;
    waterMat.needsUpdate = true;

    this.scene.add(this.water);

    // Deep canal floor below water to avoid any transparency seam
    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(WORLD_CONFIG.canalLengthX + 4, WORLD_CONFIG.canalWidthZ + 4),
      new THREE.MeshStandardMaterial({ color: 0x0b3545, roughness: 1.0 })
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.32;
    this.scene.add(floor);
  }

  private setupCanalBanksAndProps(): void {
    const bankTemplate = this.assets.shoreBank;
    const tileSpacing = 3.0; // Exact 3.000 m straight-tiling canal bank
    const halfCount = 4; // 8 tiles = 24 m span (-10.5 .. +10.5)

    for (let i = -halfCount; i < halfCount; i++) {
      const x = (i + 0.5) * tileSpacing;

      // North bank (z = -6.0 m): +Z concrete footing dips into water
      const northTile = bankTemplate.clone(true);
      northTile.position.set(x, 0, WORLD_CONFIG.shoreNorthZ);
      northTile.rotation.y = 0;
      const northPipe = northTile.getObjectByName('DrainPipe_Optional');
      if (northPipe) {
        northPipe.visible = (i + halfCount) % 4 === 1; // ~25% of tiles
      }
      this.scene.add(northTile);

      // South bank (z = +6.0 m): rotate PI so concrete footing faces -Z into water
      const southTile = bankTemplate.clone(true);
      southTile.position.set(x, 0, WORLD_CONFIG.shoreSouthZ);
      southTile.rotation.y = Math.PI;
      const southPipe = southTile.getObjectByName('DrainPipe_Optional');
      if (southPipe) {
        southPipe.visible = (i + halfCount) % 4 === 3; // ~25% of tiles
      }
      this.scene.add(southTile);
    }

    // Tight grass embankments flush behind shore_bank.glb (zero protruding triangle clipping!)
    const apronMat = new THREE.MeshStandardMaterial({ color: 0x455c39, roughness: 0.96, metalness: 0.0 });
    const apronGeo = new THREE.PlaneGeometry(WORLD_CONFIG.canalLengthX + 0.4, 2.2);
    apronGeo.rotateX(-Math.PI / 2);

    const northApron = new THREE.Mesh(apronGeo, apronMat);
    northApron.position.set(0, 0.345, WORLD_CONFIG.shoreNorthZ - 1.55);
    northApron.receiveShadow = true;
    this.scene.add(northApron);

    const southApron = new THREE.Mesh(apronGeo, apronMat);
    southApron.position.set(0, 0.345, WORLD_CONFIG.shoreSouthZ + 1.55);
    southApron.receiveShadow = true;
    this.scene.add(southApron);

    // Concrete lock gates with capstones sealing both canal ends cleanly
    const endWallGeo = new THREE.BoxGeometry(0.45, 0.72, WORLD_CONFIG.canalWidthZ + 1.6);
    const endWallMat = new THREE.MeshStandardMaterial({ color: 0x7c848c, roughness: 0.88 });
    const capGeo = new THREE.BoxGeometry(0.58, 0.1, WORLD_CONFIG.canalWidthZ + 1.7);
    const capMat = new THREE.MeshStandardMaterial({ color: 0x9aa1a8, roughness: 0.82 });
    for (const side of [-1, 1]) {
      const wall = new THREE.Mesh(endWallGeo, endWallMat);
      wall.position.set(side * (WORLD_CONFIG.canalLengthX * 0.5 - 0.18), 0.08, 0);
      wall.receiveShadow = true;
      wall.castShadow = true;
      this.scene.add(wall);

      const cap = new THREE.Mesh(capGeo, capMat);
      cap.position.set(side * (WORLD_CONFIG.canalLengthX * 0.5 - 0.18), 0.45, 0);
      cap.receiveShadow = true;
      this.scene.add(cap);
    }

    // RTH Home Marker Buoy at launch dock
    const home = this.assets.homeMarker.clone(true);
    home.position.set(WORLD_CONFIG.homePos.x, 0, WORLD_CONFIG.homePos.z);
    this.scene.add(home);

    // Glowing dock ring under Home Marker
    const ringGeo = new THREE.RingGeometry(0.28, 0.35, 36);
    ringGeo.rotateX(-Math.PI / 2);
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0xf97316,
      transparent: true,
      opacity: 0.72,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.homeBeaconRing = new THREE.Mesh(ringGeo, ringMat);
    this.homeBeaconRing.position.set(WORLD_CONFIG.homePos.x, 0.012, WORLD_CONFIG.homePos.z);
    this.scene.add(this.homeBeaconRing);

    // Optional environmental pilings at far canal corners for spatial landmarks
    if (this.assets.pilingProp) {
      const corners = [
        { x: -10.8, z: -4.95, ry: 0.15 },
        { x: 10.8, z: -4.95, ry: -0.2 },
        { x: -10.8, z: 4.95, ry: Math.PI + 0.1 },
        { x: 10.8, z: 4.95, ry: Math.PI - 0.18 },
      ];
      for (const c of corners) {
        const p = this.assets.pilingProp.clone(true);
        p.position.set(c.x, 0, c.z);
        p.rotation.y = c.ry;
        this.scene.add(p);
        // Solid collider so the boat never clips into the wooden mooring logs
        this.pilingColliders.push({ x: c.x, z: c.z, radius: 0.25 });
      }
    }
  }

  private setupOverlays(): void {
    // 1. Dashed glowing Geofence LineLoop at y = 0.015
    const gx = WORLD_CONFIG.geofenceHalfX;
    const gz = WORLD_CONFIG.geofenceHalfZ;
    const fencePts = [
      new THREE.Vector3(-gx, 0.015, -gz),
      new THREE.Vector3(gx, 0.015, -gz),
      new THREE.Vector3(gx, 0.015, gz),
      new THREE.Vector3(-gx, 0.015, gz),
    ];
    const fenceGeo = new THREE.BufferGeometry().setFromPoints(fencePts);
    const fenceMat = new THREE.LineDashedMaterial({
      color: 0x38bdf8,
      dashSize: 0.45,
      gapSize: 0.25,
      transparent: true,
      opacity: 0.65,
    });
    const fenceLoop = new THREE.LineLoop(fenceGeo, fenceMat);
    fenceLoop.computeLineDistances();
    this.scene.add(fenceLoop);

    // 2. GPS Breadcrumb Trail glowing ribbon/line at y = 0.012
    const trailGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0.012, 0),
      new THREE.Vector3(0, 0.012, 0.01),
    ]);
    const trailMat = new THREE.LineBasicMaterial({
      color: 0x22d3ee,
      transparent: true,
      opacity: 0.58,
    });
    this.trailLine = new THREE.Line(trailGeo, trailMat);
    this.trailLine.frustumCulled = false;
    this.scene.add(this.trailLine);

    // 3. RTH vector dashed line pointing straight to home_marker.glb
    const rthGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0.025, 0),
      new THREE.Vector3(WORLD_CONFIG.homePos.x, 0.025, WORLD_CONFIG.homePos.z),
    ]);
    const rthMat = new THREE.LineDashedMaterial({
      color: 0xf59e0b,
      dashSize: 0.35,
      gapSize: 0.2,
      transparent: true,
      opacity: 0.9,
    });
    this.rthLine = new THREE.Line(rthGeo, rthMat);
    this.rthLine.visible = false;
    this.rthLine.frustumCulled = false;
    this.scene.add(this.rthLine);

    // 4. Subtle front intake cone indicator when Collect is ready
    const coneAngle = THREE.MathUtils.degToRad(WORLD_CONFIG.collectHalfAngleDeg * 2);
    const arcGeo = new THREE.RingGeometry(0.32, WORLD_CONFIG.collectRangeM, 24, 1, -Math.PI / 2 - coneAngle / 2, coneAngle);
    arcGeo.rotateX(-Math.PI / 2);
    const arcMat = new THREE.MeshBasicMaterial({
      color: 0x10b981,
      transparent: true,
      opacity: 0.0,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.collectZoneArc = new THREE.Mesh(arcGeo, arcMat);
    this.collectZoneArc.position.y = 0.011;
    this.scene.add(this.collectZoneArc);
  }

  private setupBoatAndSystems(): void {
    this.boat = new BoatController(this.assets.boat);
    this.boat.setObstacles(this.pilingColliders);
    this.scene.add(this.boat.group);

    this.boat.onSpawnWake = (wx, wz, strength) => {
      this.spawnRipple(wx, wz, 0.006, 0.7 + strength * 0.4, 0.55, 1.85 + strength * 0.8);
    };

    this.boat.onCollisionBump = (wx, wz, strength) => {
      this.spawnRipple(wx, wz, 0.008, 0.75, 0.75, 2.2 + strength * 1.4);
    };

    this.boat.onRthArrived = () => {
      useSimStore.getState().pushLog(
        'rth',
        'running',
        'Docked at Home Marker',
        'Unloading collected debris from basket...'
      );
    };

    this.boat.onRthUnloaded = () => {
      const removed = this.spawner.unloadAllCollected();
      this.basketFullNotified = false;
      const s = useSimStore.getState();
      s.setBasketCount(0);
      s.setRthState(false, 'idle');
      s.pushLog(
        'telegram',
        'done',
        'Docked at Home — Basket Emptied',
        `Unloaded ${removed} item(s) · RTH Summary Sent to Telegram ✓`
      );
    };

    this.spawner = new LitterSpawner(this.scene, this.assets.trashModels);
    this.spawner.onSplash = (x, z) => {
      this.spawnRipple(x, z, 0.006, 0.9, 0.7, 3.2);
      this.spawnRipple(x, z, 0.006, 1.2, 0.4, 4.4);
    };
    this.spawner.onBumpRipple = (x, z, strength) => {
      this.spawnRipple(x, z, 0.008, 0.65, 0.65, 1.8 + strength * 1.4);
    };

    const camParent = this.boat.parts.cameraPan ?? this.boat.group;
    this.vision = new VisionSim(camParent);

    this.vision.onYoloDetected = (item) => {
      const pct = Math.round(item.confidence * 100);
      const logId = useSimStore.getState().pushLog(
        'yolo',
        'running',
        `YOLO: ${item.label} (${pct}%)`,
        'Dispatching crop to Vision LLM...'
      );
      this.yoloLogIds.set(item.id, logId);
    };

    this.vision.onVlmVerified = (item) => {
      const store = useSimStore.getState();
      const prevId = this.yoloLogIds.get(item.id);
      if (prevId) {
        store.updateLog(prevId, 'done');
        this.yoloLogIds.delete(item.id);
      }

      if (item.vlmDecision === 'collect') {
        store.pushLog(
          'vlm',
          'done',
          `VLM: COLLECT — ${item.label}`,
          'Confirmed floating on open water'
        );
      } else {
        store.incrementIgnored();
        store.pushLog(
          'vlm',
          'warn',
          `VLM: IGNORE (LAND) — ${item.label}`,
          'Rejected: resting on shore bank'
        );
      }
    };

    this.vision.onFrameRendered = (dataUrl, boxes) => {
      useSimStore.getState().setEspCamFrame(dataUrl || null, boxes);
    };
  }

  private bindAdapter(): void {
    this.adapter.bind({
      onDetectChange: (enabled) => this.setDetectActive(enabled),
      onPanChange: (deg) => this.boat.setTargetCameraPan(deg),
      onCollect: (trashId) => this.executeCollect(trashId),
      onReturnHome: () => this.engageRth(),
      onCancelRth: () => this.boat.cancelRth(),
      onDropLitter: () => this.dropManualLitter(),
    });
  }

  // ===== Public UI-triggered commands =====

  setDetectActive(enabled: boolean): void {
    this.vision.setActive(enabled);
    const store = useSimStore.getState();
    store.setDetectActive(enabled);
    if (enabled) {
      store.pushLog('cam', 'done', 'ESP32-CAM Stream Live', 'OV2640 320×240 @ 15 FPS active');
    } else {
      store.setEspCamFrame(null, []);
    }
  }

  toggleDetect(): void {
    this.setDetectActive(!this.vision.isActive());
  }

  setCameraPanDeg(deg: number): void {
    const clamped = Math.max(-WORLD_CONFIG.cameraPanLimitDeg, Math.min(WORLD_CONFIG.cameraPanLimitDeg, deg));
    this.boat.setTargetCameraPan(clamped);
    useSimStore.getState().setCameraPanDeg(clamped);
  }

  setTouchDrive(dir: keyof BoatInput, pressed: boolean): void {
    this.touchInput[dir] = pressed;
  }

  toggleCameraMode(): void {
    const store = useSimStore.getState();
    const next = store.cameraMode === 'chase' ? 'orbit' : 'chase';
    store.setCameraMode(next);
    this.controls.enabled = next === 'orbit';
    if (next === 'orbit') {
      this.controls.target.set(this.boat.x, 0.08, this.boat.z);
      this.controls.update();
    }
  }

  dropManualLitter(): void {
    const item = this.spawner.spawnRandomDrop(true);
    const store = useSimStore.getState();
    if (item) {
      store.pushLog(
        'system',
        'done',
        `Litter Dropped: ${item.label}`,
        item.surface === 'shore' ? 'Target zone: shore bank (land test)' : 'Target zone: open canal water'
      );
    } else {
      store.pushLog('system', 'warn', 'Canal litter cap reached (20/20)', 'Collect items to spawn more');
    }
  }

  triggerCollectCandidate(): void {
    const candidate = this.spawner.findCollectCandidate(this.boat.x, this.boat.z, this.boat.yaw);
    if (candidate) {
      this.executeCollect(candidate.id);
    }
  }

  private executeCollect(trashId: string): void {
    if (this.isCollecting) return;
    const store = useSimStore.getState();
    if (this.spawner.collectedItems.length >= WORLD_CONFIG.basketCapacity) {
      store.pushLog(
        'system',
        'alert',
        `Basket Full (${WORLD_CONFIG.basketCapacity}/${WORLD_CONFIG.basketCapacity}) — Return to Home`,
        'Press Return (R) to unload'
      );
      return;
    }

    const item = this.spawner.items.find((i) => i.id === trashId);
    if (!item || item.falling || item.capturing) return;

    this.isCollecting = true;
    store.setIsCollecting(true);

    const slotIdx = this.spawner.collectedItems.length;
    this.boat.triggerRakeScoop();
    this.spawner.startCapture(item, slotIdx);

    const rakeLogId = store.pushLog('rake', 'running', `Rake Scooping: ${item.label}`, `Guiding into basket slot #${slotIdx + 1}`);
    this.yoloLogIds.set(`rake-${item.id}`, rakeLogId);
  }

  private onCaptureComplete(item: ActiveTrashItem): void {
    const store = useSimStore.getState();
    this.isCollecting = false;
    store.setIsCollecting(false);

    const rakeLogId = this.yoloLogIds.get(`rake-${item.id}`);
    if (rakeLogId) {
      store.updateLog(rakeLogId, 'done', `Rake Stored: ${item.label}`, `Basket slot #${item.basketSlotIndex + 1} secured`);
      this.yoloLogIds.delete(`rake-${item.id}`);
    }

    const newCount = this.spawner.collectedItems.length;
    store.setBasketCount(newCount);
    store.incrementCollected();

    // Sample water telemetry and simulate Telegram dispatch
    const tds = sampleSpatialTds(this.boat.x, this.boat.z, this.elapsedSec);
    const temp = sampleWaterTemp(this.boat.x, this.boat.z, this.elapsedSec);
    this.stampTdsHeatmap(this.boat.x, this.boat.z, tds);
    store.addTdsSample({ x: this.boat.x, z: this.boat.z, ppm: tds });

    store.pushLog('sensor', 'done', `TDS ${tds} ppm · DS18B20 ${temp.toFixed(1)} °C`, 'Water quality sample logged');

    const tgLogId = store.pushLog(
      'telegram',
      'running',
      'Sending collection report + crop to Telegram Bot...',
      `Item: ${item.label} (${newCount}/${WORLD_CONFIG.basketCapacity})`
    );
    window.setTimeout(() => {
      if (!this.disposed) {
        useSimStore.getState().updateLog(
          tgLogId,
          'done',
          'Telegram Bot Report Sent ✓',
          `${item.label} · TDS ${tds} ppm · ${temp.toFixed(1)} °C`
        );
      }
    }, 650);

    if (newCount >= WORLD_CONFIG.basketCapacity && !this.basketFullNotified) {
      this.basketFullNotified = true;
      store.pushLog(
        'system',
        'alert',
        `Basket Full (${WORLD_CONFIG.basketCapacity}/${WORLD_CONFIG.basketCapacity}) — Return to Home`,
        'Highlight active on [Return] button'
      );
    }
  }

  engageRth(): void {
    this.boat.engageRth();
    const store = useSimStore.getState();
    store.setRthState(true, 'navigating');
    store.pushLog(
      'rth',
      'running',
      'Return-to-Home Engaged',
      `Autopilot heading to dock (${WORLD_CONFIG.homePos.x.toFixed(1)}, ${WORLD_CONFIG.homePos.z.toFixed(1)})`
    );
  }

  // ===== Visual effect helpers =====

  private spawnRipple(x: number, z: number, y: number, maxAge: number, startScale: number, endScale: number): void {
    if (this.ripples.length > 48) {
      const oldest = this.ripples.shift()!;
      this.scene.remove(oldest.mesh);
      oldest.mat.dispose();
    }
    const mat = new THREE.MeshBasicMaterial({
      color: 0xe0f2fe,
      transparent: true,
      opacity: 0.42,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const mesh = new THREE.Mesh(RIPPLE_GEO, mat);
    mesh.position.set(x, y, z);
    mesh.scale.setScalar(startScale);
    this.scene.add(mesh);

    this.ripples.push({ mesh, mat, age: 0, maxAge, startScale, endScale });
  }

  private stampTdsHeatmap(x: number, z: number, ppm: number): void {
    // Color maps clean cyan (<220) -> amber (~290) -> murky red-orange (>340)
    const t = Math.max(0, Math.min(1, (ppm - 170) / 180));
    const color = new THREE.Color().setHSL(0.48 - t * 0.42, 0.85, 0.52);

    const mat = new THREE.MeshBasicMaterial({
      color,
      map: this.tdsSoftTex,
      transparent: true,
      opacity: 0.14,
      depthWrite: false,
    });
    const disc = new THREE.Mesh(TDS_DISC_GEO, mat);
    disc.position.set(x, 0.004, z);
    this.scene.add(disc);
    this.tdsDiscs.push(disc);

    if (this.tdsDiscs.length > 26) {
      const oldest = this.tdsDiscs.shift()!;
      this.scene.remove(oldest);
      (oldest.material as THREE.Material).dispose();
    }
  }

  private pushTrailPoint(x: number, z: number): void {
    const last = this.trailPoints[this.trailPoints.length - 1];
    if (last && Math.hypot(last.x - x, last.z - z) < 0.22) return;

    this.trailPoints.push(new THREE.Vector3(x, 0.012, z));
    if (this.trailPoints.length > 140) {
      this.trailPoints.shift();
    }
    if (this.trailPoints.length >= 2) {
      this.trailLine.geometry.dispose();
      this.trailLine.geometry = new THREE.BufferGeometry().setFromPoints(this.trailPoints);
    }
  }

  // ===== Camera & Input =====

  private snapChaseCamera(): void {
    const fwdX = -Math.sin(this.boat.yaw);
    const fwdZ = -Math.cos(this.boat.yaw);
    this.camera.position.set(this.boat.x - fwdX * 2.45, 1.55, this.boat.z - fwdZ * 2.45);
    this.smoothLookAt.set(this.boat.x + fwdX * 0.75, 0.08, this.boat.z + fwdZ * 0.75);
    this.camera.lookAt(this.smoothLookAt);
  }

  private updateCamera(dt: number): void {
    const mode = useSimStore.getState().cameraMode;
    if (mode === 'orbit') {
      this.controls.update();
      return;
    }

    const fwdX = -Math.sin(this.boat.yaw);
    const fwdZ = -Math.cos(this.boat.yaw);
    const camDist = 2.45;
    const camHeight = 1.48;

    this.desiredCamPos.set(
      this.boat.x - fwdX * camDist,
      camHeight,
      this.boat.z - fwdZ * camDist
    );
    this.desiredLookAt.set(
      this.boat.x + fwdX * 0.95,
      0.06,
      this.boat.z + fwdZ * 0.95
    );

    const smooth = 1 - Math.exp(-dt * 5.2);
    this.camera.position.lerp(this.desiredCamPos, smooth);
    this.smoothLookAt.lerp(this.desiredLookAt, smooth * 1.25);
    this.camera.lookAt(this.smoothLookAt);
  }

  private handleKeyDown(e: KeyboardEvent): void {
    const target = e.target as HTMLElement | null;
    if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA')) return;

    const code = e.code;
    this.keys.add(code);

    if (e.repeat) return;
    if (code === 'KeyV') {
      this.toggleDetect();
    } else if (code === 'KeyC') {
      this.toggleCameraMode();
    } else if (code === 'KeyL') {
      this.dropManualLitter();
    } else if (code === 'KeyR') {
      this.engageRth();
    } else if (code === 'Space' || code === 'KeyF') {
      e.preventDefault();
      this.triggerCollectCandidate();
    } else if (code === 'KeyE' && !this.vision.isActive()) {
      // Pressing E opens ESP-CAM when closed; when open, Q/E smoothly pans camera
      this.setDetectActive(true);
    }
  }

  private handleKeyUp(e: KeyboardEvent): void {
    this.keys.delete(e.code);
  }

  private handleResize(): void {
    const w = this.container.clientWidth;
    const h = Math.max(1, this.container.clientHeight);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }

  // ===== Main loop =====

  private loop = (now: number): void => {
    if (this.disposed) return;
    this.rafId = requestAnimationFrame(this.loop);

    const dt = Math.min((now - this.lastTime) / 1000, 0.05);
    this.lastTime = now;
    this.elapsedSec += dt;

    // Keyboard + mobile touch input -> Boat differential drive
    const input: BoatInput = {
      forward: this.keys.has('KeyW') || this.keys.has('ArrowUp') || this.touchInput.forward,
      backward: this.keys.has('KeyS') || this.keys.has('ArrowDown') || this.touchInput.backward,
      left: this.keys.has('KeyA') || this.keys.has('ArrowLeft') || this.touchInput.left,
      right: this.keys.has('KeyD') || this.keys.has('ArrowRight') || this.touchInput.right,
    };

    // Q / E pan servo when ESP32-CAM is active
    if (this.vision.isActive()) {
      const panRate = 68; // deg/s
      if (this.keys.has('KeyQ')) {
        this.boat.nudgeCameraPan(panRate * dt);
        useSimStore.getState().setCameraPanDeg(Math.round(this.boat.cameraPanDeg));
      } else if (this.keys.has('KeyE')) {
        this.boat.nudgeCameraPan(-panRate * dt);
        useSimStore.getState().setCameraPanDeg(Math.round(this.boat.cameraPanDeg));
      }
    }

    const prevRth = this.boat.rthActive;
    this.boat.update(dt, this.elapsedSec, input);
    if (prevRth && !this.boat.rthActive && this.boat.rthPhase === 'idle') {
      // User cancelled RTH via WASD
      const store = useSimStore.getState();
      if (store.rthActive) {
        store.setRthState(false, 'idle');
        store.pushLog('rth', 'warn', 'RTH Cancelled — Manual Control', 'WASD override engaged');
      }
    }

    // Animate drifting clouds on procedural blue sky dome
    if (this.skyDome) {
      this.skyDome.uniforms.uTime.value = this.elapsedSec;
    }

    // Update Water shader scrolling & dynamic TDS color tinting
    const waterUniforms = (this.water.material as THREE.ShaderMaterial).uniforms;
    if (waterUniforms.time) {
      waterUniforms.time.value += dt * 0.55;
    }
    this.currentTds = sampleSpatialTds(this.boat.x, this.boat.z, this.elapsedSec);
    this.currentTemp = sampleWaterTemp(this.boat.x, this.boat.z, this.elapsedSec);
    if (waterUniforms.waterColor) {
      const tdsT = Math.max(0, Math.min(1, (this.currentTds - 175) / 185));
      this.workingColor.copy(this.waterColorClean).lerp(this.waterColorTurbid, tdsT);
      waterUniforms.waterColor.value.copy(this.workingColor);
    }

    // Periodic TDS heatmap disc stamp as boat explores
    this.tdsStampAccum += dt;
    if (this.tdsStampAccum >= 2.6 && this.boat.speed > 0.15) {
      this.tdsStampAccum = 0;
      this.stampTdsHeatmap(this.boat.x, this.boat.z, this.currentTds);
      useSimStore.getState().addTdsSample({ x: this.boat.x, z: this.boat.z, ppm: this.currentTds });
    }

    // GPS trail breadcrumb
    this.trailAccum += dt;
    if (this.trailAccum >= 0.25) {
      this.trailAccum = 0;
      this.pushTrailPoint(this.boat.x, this.boat.z);
    }

    // Home marker gentle pulse
    const pulse = 1 + Math.sin(this.elapsedSec * 3.2) * 0.12;
    this.homeBeaconRing.scale.setScalar(pulse);

    // RTH dashed guide vector
    this.rthLine.visible = this.boat.rthActive;
    if (this.boat.rthActive) {
      const posAttr = this.rthLine.geometry.getAttribute('position') as THREE.BufferAttribute;
      posAttr.setXYZ(0, this.boat.x, 0.025, this.boat.z);
      posAttr.setXYZ(1, WORLD_CONFIG.homePos.x, 0.025, WORLD_CONFIG.homePos.z);
      posAttr.needsUpdate = true;
      this.rthLine.computeLineDistances();
    }

    // Update ripples
    for (let i = this.ripples.length - 1; i >= 0; i--) {
      const r = this.ripples[i];
      r.age += dt;
      const t = r.age / r.maxAge;
      if (t >= 1) {
        this.scene.remove(r.mesh);
        r.mat.dispose();
        this.ripples.splice(i, 1);
      } else {
        const s = r.startScale + (r.endScale - r.startScale) * (1 - (1 - t) * (1 - t));
        r.mesh.scale.setScalar(s);
        r.mat.opacity = 0.42 * (1 - t);
      }
    }

    // Update litter physics, boat-trash collisions, wake displacement, reticles, and basket capture
    this.spawner.update(
      dt,
      this.elapsedSec,
      this.boat.group,
      {
        x: this.boat.x,
        z: this.boat.z,
        yaw: this.boat.yaw,
        vx: this.boat.vx,
        vz: this.boat.vz,
        speed: this.boat.speed,
        pwmLeft: this.boat.pwmLeft,
        pwmRight: this.boat.pwmRight,
      },
      this.boat.parts.basketSlots,
      (captured) => {
        this.onCaptureComplete(captured);
      }
    );

    // Update intake cone glow when a COLLECT target is in range
    const candidate = this.spawner.findCollectCandidate(this.boat.x, this.boat.z, this.boat.yaw);
    const arcMat = this.collectZoneArc.material as THREE.MeshBasicMaterial;
    this.collectZoneArc.position.set(this.boat.x, 0.011, this.boat.z);
    this.collectZoneArc.rotation.y = this.boat.yaw;
    const targetArcOp = candidate && !this.isCollecting ? 0.24 + Math.sin(this.elapsedSec * 7) * 0.08 : 0.0;
    arcMat.opacity += (targetArcOp - arcMat.opacity) * Math.min(1, dt * 8);

    // Update VisionSim (15 FPS WebGLRenderTarget + YOLO/VLM)
    this.vision.update(dt, this.renderer, this.scene, this.spawner.items);

    // Camera follow / orbit
    this.updateCamera(dt);

    // Render main 60 FPS scene
    this.renderer.render(this.scene, this.camera);

    // Throttled Zustand HUD sync (~12 Hz keeps React crisp and featherlight)
    this.hudSyncAccum += dt;
    if (this.hudSyncAccum >= 0.08) {
      this.hudSyncAccum = 0;
      this.syncHudState(candidate);
    }
  };

  private syncHudState(candidate?: ActiveTrashItem | null): void {
    const store = useSimStore.getState();
    const distHome = this.boat.getDistanceFromHome();
    const link = computeLinkMetrics(distHome, this.elapsedSec);

    store.updateBoat({
      x: this.boat.x,
      y: this.boat.y,
      z: this.boat.z,
      headingDeg: this.boat.getHeadingDeg(),
      yawRad: this.boat.yaw,
      speed: this.boat.speed,
      pwmLeft: this.boat.pwmLeft,
      pwmRight: this.boat.pwmRight,
      cameraPanDeg: this.boat.cameraPanDeg,
      distanceFromHome: distHome,
      rssiDbm: link.rssiDbm,
      pingMs: link.pingMs,
      signalBars: link.signalBars,
      tdsPpm: this.currentTds,
      tempC: this.currentTemp,
    });

    store.setTrash(this.spawner.getSnapshots(this.boat.x, this.boat.z));
    store.setTrail(this.trailPoints.map((p) => ({ x: p.x, z: p.z })));

    const c =
      candidate !== undefined
        ? candidate
        : this.spawner.findCollectCandidate(this.boat.x, this.boat.z, this.boat.yaw);
    store.setCollectCandidate(c ? c.id : null, c ? c.label : null);

    if (this.boat.rthActive) {
      store.setRthState(true, this.boat.rthPhase);
    }
  }

  dispose(): void {
    this.disposed = true;
    cancelAnimationFrame(this.rafId);
    window.removeEventListener('keydown', this.keydownHandler);
    window.removeEventListener('keyup', this.keyupHandler);
    window.removeEventListener('resize', this.resizeHandler);
    this.adapter.disconnect();
    this.vision?.dispose();
    this.spawner?.dispose();
    this.tdsSoftTex.dispose();
    this.blueEnvTexture?.dispose();
    this.dawnEnvTexture?.dispose();
    this.controls.dispose();
    this.renderer.dispose();
    if (this.renderer.domElement.parentNode === this.container) {
      this.container.removeChild(this.renderer.domElement);
    }
  }
}
