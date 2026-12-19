import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { HDRLoader } from 'three/addons/loaders/HDRLoader.js';
import { TRASH_CATALOG, type TrashType } from '../types';

export interface LoadedAssets {
  boat: THREE.Group;
  shoreBank: THREE.Group;
  homeMarker: THREE.Group;
  branchProp: THREE.Group | null;
  pilingProp: THREE.Group | null;
  trashModels: Record<TrashType, THREE.Group>;
  envTexture: THREE.Texture | null;
  waterNormals: THREE.Texture;
  warnings: string[];
}

/**
 * Generates an organic seamless tileable water normal map using periodic
 * multi-octave value-noise FBM (NO sparse cosine ovals or concentric rings!).
 */
export function generateProceduralWaterNormals(size = 512): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d')!;
  const img = ctx.createImageData(size, size);
  const data = img.data;

  // Deterministic hash returning 0..1 on a periodic integer lattice
  const hash = (ix: number, iy: number, period: number, seed: number): number => {
    const x = ((ix % period) + period) % period;
    const y = ((iy % period) + period) % period;
    let n = x * 374761393 + y * 668265263 + seed * 1442695041;
    n = (n ^ (n >> 13)) * 1274126177;
    n = n ^ (n >> 16);
    return (n >>> 0) / 4294967295;
  };

  // Smooth periodic 2D value noise
  const tileNoise = (u: number, v: number, period: number, seed: number): number => {
    const fx = u * period;
    const fy = v * period;
    const ix = Math.floor(fx);
    const iy = Math.floor(fy);
    const tx = fx - ix;
    const ty = fy - iy;
    const sx = tx * tx * (3 - 2 * tx);
    const sy = ty * ty * (3 - 2 * ty);

    const a = hash(ix, iy, period, seed);
    const b = hash(ix + 1, iy, period, seed);
    const c = hash(ix, iy + 1, period, seed);
    const d = hash(ix + 1, iy + 1, period, seed);

    return a + (b - a) * sx + (c - a) * sy + (a - b - c + d) * sx * sy;
  };

  // Precompute seamless multi-octave FBM heightfield
  const height = new Float32Array(size * size);
  const octaves = [
    { period: 6, amp: 0.44, seed: 1 },
    { period: 12, amp: 0.28, seed: 2 },
    { period: 24, amp: 0.16, seed: 3 },
    { period: 48, amp: 0.085, seed: 4 },
    { period: 96, amp: 0.04, seed: 5 },
  ];

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const row = y * size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      let h = 0;
      for (let o = 0; o < octaves.length; o++) {
        const oct = octaves[o];
        // Slight directional stretch for natural wind-driven canal ripples
        h += tileNoise(u, v, oct.period, oct.seed) * oct.amp;
      }
      height[row + x] = h;
    }
  }

  // Central-difference normal map with crisp, natural lake slope amplitude
  const strength = 2.8;
  for (let y = 0; y < size; y++) {
    const yPrev = ((y - 1 + size) % size) * size;
    const yNext = ((y + 1) % size) * size;
    const row = y * size;
    for (let x = 0; x < size; x++) {
      const xPrev = (x - 1 + size) % size;
      const xNext = (x + 1) % size;

      const dX = (height[row + xNext] - height[row + xPrev]) * strength;
      const dY = (height[yNext + x] - height[yPrev + x]) * strength;
      const nx = -dX;
      const ny = -dY;
      const nz = 1.0;
      const invLen = 1 / Math.sqrt(nx * nx + ny * ny + nz * nz);

      const idx = (row + x) * 4;
      data[idx] = Math.round(((nx * invLen) * 0.5 + 0.5) * 255);
      data[idx + 1] = Math.round(((ny * invLen) * 0.5 + 0.5) * 255);
      data[idx + 2] = Math.round(((nz * invLen) * 0.5 + 0.5) * 255);
      data[idx + 3] = 255;
    }
  }

  ctx.putImageData(img, 0, 0);
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

function enableShadowsAndPbr(root: THREE.Object3D): void {
  root.traverse((obj) => {
    if ((obj as THREE.Mesh).isMesh) {
      const mesh = obj as THREE.Mesh;
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const mat of mats) {
        if (mat && 'envMapIntensity' in mat) {
          (mat as THREE.MeshStandardMaterial).envMapIntensity = 1.05;
        }
      }
    }
  });
}

function createFallbackBoat(): THREE.Group {
  const root = new THREE.Group();
  root.name = 'Boat_Root';

  const hull = new THREE.Group();
  hull.name = 'Boat_Hull_Frame';
  const pvcMat = new THREE.MeshStandardMaterial({ color: 0xe8edf2, roughness: 0.35, metalness: 0.08 });
  const frameMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.5, metalness: 0.6 });
  const meshMat = new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.85, wireframe: true });

  const pontoons = [-0.18, 0.18];
  for (const x of pontoons) {
    const p = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.055, 0.64, 16), pvcMat);
    p.rotation.x = Math.PI / 2;
    p.position.set(x, -0.015, -0.02);
    hull.add(p);
  }
  const deck = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.02, 0.42), frameMat);
  deck.position.set(0, 0.045, 0.08);
  hull.add(deck);
  const basket = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.09, 0.24), meshMat);
  basket.position.set(0, 0.015, -0.18);
  hull.add(basket);
  root.add(hull);

  const boxLid = new THREE.Mesh(
    new THREE.BoxGeometry(0.22, 0.07, 0.16),
    new THREE.MeshStandardMaterial({ color: 0xbae6fd, transparent: true, opacity: 0.45, roughness: 0.12 })
  );
  boxLid.name = 'Boat_LockBox_Lid';
  boxLid.position.set(0, 0.095, 0.14);
  root.add(boxLid);

  const cam = new THREE.Group();
  cam.name = 'Camera_Pan';
  cam.position.set(0, 0.064, 0.055);
  const camBody = new THREE.Mesh(
    new THREE.BoxGeometry(0.032, 0.04, 0.024),
    new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.4, metalness: 0.5 })
  );
  camBody.position.set(0, 0.04, 0);
  cam.add(camBody);
  root.add(cam);

  const paddleMat = new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.4 });
  const makePaddle = (name: string, x: number) => {
    const p = new THREE.Group();
    p.name = name;
    p.position.set(x, 0.067, 0.175);
    for (let i = 0; i < 6; i++) {
      const blade = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.012, 0.065), paddleMat);
      const a = (i / 6) * Math.PI * 2;
      blade.rotation.x = a;
      blade.position.set(0, Math.sin(a) * 0.055, Math.cos(a) * 0.055);
      p.add(blade);
    }
    return p;
  };
  root.add(makePaddle('Paddle_L', -0.265));
  root.add(makePaddle('Paddle_R', 0.265));

  const rake = new THREE.Group();
  rake.name = 'Rake_Arm';
  rake.position.set(0, 0.04, 0.04);
  const arm = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.015, 0.14), frameMat);
  arm.position.set(0, 0, -0.07);
  rake.add(arm);
  root.add(rake);

  enableShadowsAndPbr(root);
  return root;
}

function createFallbackShoreBank(): THREE.Group {
  const g = new THREE.Group();
  g.name = 'ShoreBank';
  const base = new THREE.Group();
  base.name = 'ShoreBank_Base';

  const concrete = new THREE.Mesh(
    new THREE.BoxGeometry(3.0, 0.52, 0.48),
    new THREE.MeshStandardMaterial({ color: 0x7b8085, roughness: 0.92 })
  );
  concrete.position.set(0, 0.04, 0.42);
  base.add(concrete);

  const grass = new THREE.Mesh(
    new THREE.BoxGeometry(3.0, 0.48, 0.9),
    new THREE.MeshStandardMaterial({ color: 0x4b6b3c, roughness: 0.95 })
  );
  grass.position.set(0, 0.24, -0.18);
  base.add(grass);
  g.add(base);

  const pipe = new THREE.Mesh(
    new THREE.CylinderGeometry(0.09, 0.09, 0.36, 12),
    new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.7, metalness: 0.25 })
  );
  pipe.name = 'DrainPipe_Optional';
  pipe.rotation.x = Math.PI / 2;
  pipe.position.set(0.35, 0.18, 0.6);
  g.add(pipe);

  enableShadowsAndPbr(g);
  return g;
}

function createFallbackHomeMarker(): THREE.Group {
  const g = new THREE.Group();
  g.name = 'HomeMarker';
  const base = new THREE.Mesh(
    new THREE.CylinderGeometry(0.16, 0.16, 0.12, 18),
    new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.35 })
  );
  base.position.y = 0.02;
  g.add(base);
  const mast = new THREE.Mesh(
    new THREE.CylinderGeometry(0.018, 0.022, 0.32, 10),
    new THREE.MeshStandardMaterial({ color: 0xe2e8f0, metalness: 0.6, roughness: 0.3 })
  );
  mast.position.y = 0.2;
  g.add(mast);
  const beacon = new THREE.Mesh(
    new THREE.SphereGeometry(0.042, 14, 14),
    new THREE.MeshStandardMaterial({ color: 0xfbbf24, emissive: 0xf59e0b, emissiveIntensity: 1.4 })
  );
  beacon.position.y = 0.36;
  g.add(beacon);
  enableShadowsAndPbr(g);
  return g;
}

function createFallbackTrash(type: TrashType): THREE.Group {
  const g = new THREE.Group();
  g.name = `Fallback_${type}`;
  const palette: Record<TrashType, { color: number; geo: THREE.BufferGeometry; rough: number }> = {
    plastic_bottle: { color: 0x67e8f9, geo: new THREE.CylinderGeometry(0.028, 0.03, 0.18, 12), rough: 0.18 },
    plastic_bag: { color: 0xf1f5f9, geo: new THREE.DodecahedronGeometry(0.07, 1), rough: 0.45 },
    leaf: { color: 0x65a30d, geo: new THREE.BoxGeometry(0.12, 0.01, 0.06), rough: 0.72 },
    cup_container: { color: 0xfef3c7, geo: new THREE.CylinderGeometry(0.045, 0.032, 0.1, 14), rough: 0.42 },
    can: { color: 0xef4444, geo: new THREE.CylinderGeometry(0.032, 0.032, 0.11, 14), rough: 0.22 },
    styrofoam_chunk: { color: 0xf8fafc, geo: new THREE.BoxGeometry(0.11, 0.04, 0.08), rough: 0.92 },
    snack_wrapper: { color: 0xfacc15, geo: new THREE.BoxGeometry(0.13, 0.025, 0.085), rough: 0.32 },
    generic_debris: { color: 0x94a3b8, geo: new THREE.IcosahedronGeometry(0.06, 0), rough: 0.78 },
  };
  const cfg = palette[type];
  const mesh = new THREE.Mesh(
    cfg.geo,
    new THREE.MeshStandardMaterial({
      color: cfg.color,
      roughness: cfg.rough,
      metalness: type === 'can' ? 0.7 : 0.05,
    })
  );
  if (type === 'plastic_bottle' || type === 'can') mesh.rotation.z = Math.PI / 2;
  mesh.position.y = 0.025;
  g.add(mesh);
  enableShadowsAndPbr(g);
  return g;
}

export async function preloadAllAssets(
  onProgress: (percent: number, label: string) => void
): Promise<LoadedAssets> {
  const gltfLoader = new GLTFLoader();
  const hdrLoader = new HDRLoader();
  const texLoader = new THREE.TextureLoader();
  const warnings: string[] = [];

  const totalSteps = 14; // HDRI + waternormals + boat + shore + home + 2 props + 8 trash (15, scaled neatly)
  let done = 0;
  const tick = (label: string) => {
    done++;
    onProgress(Math.min(99, Math.round((done / (totalSteps + 1)) * 100)), label);
  };

  const tryLoadGLB = async (path: string, altPath?: string): Promise<THREE.Group | null> => {
    try {
      const gltf = await gltfLoader.loadAsync(path);
      enableShadowsAndPbr(gltf.scene);
      return gltf.scene;
    } catch {
      if (altPath) {
        try {
          const gltf = await gltfLoader.loadAsync(altPath);
          enableShadowsAndPbr(gltf.scene);
          return gltf.scene;
        } catch {
          return null;
        }
      }
      return null;
    }
  };

  const base = import.meta.env.BASE_URL;
  const assetUrl = (rel: string) => `${base}${rel.replace(/^\/+/, '')}`;

  // 1. HDRI (Lakeside Dawn 2k -> 1k fallback)
  onProgress(3, 'Loading Lakeside Dawn HDRI...');
  let envTexture: THREE.Texture | null = null;
  try {
    envTexture = await hdrLoader.loadAsync(assetUrl('textures/lakeside_dawn_2k.hdr'));
  } catch {
    try {
      envTexture = await hdrLoader.loadAsync(assetUrl('textures/lakeside_dawn_1k.hdr'));
    } catch {
      const msg = 'HDRI missing (textures/lakeside_dawn_2k.hdr) — using procedural sky gradient fallback.';
      console.warn('[AssetLoader]', msg);
      warnings.push(msg);
    }
  }
  tick('Lakeside Dawn environment');

  // 2. Water normal map (fallback to seamless procedural canvas normal map)
  let waterNormals: THREE.Texture;
  try {
    const tex = await texLoader.loadAsync(assetUrl('textures/waternormals.jpg'));
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    waterNormals = tex;
  } catch {
    waterNormals = generateProceduralWaterNormals(512);
    console.info('[AssetLoader] Using seamless procedural water normal map.');
  }
  tick('Water surface normals');

  // 3. Boat
  const boatLoaded = await tryLoadGLB(assetUrl('models/boat.glb'));
  let boat: THREE.Group;
  if (boatLoaded) {
    boat = boatLoaded;
  } else {
    const msg = 'Missing models/boat.glb — using procedural catamaran fallback.';
    console.warn('[AssetLoader]', msg);
    warnings.push(msg);
    boat = createFallbackBoat();
  }
  tick('PVC Catamaran (boat.glb)');

  // 4. Shore bank
  const shoreLoaded = await tryLoadGLB(assetUrl('models/shore_bank.glb'));
  let shoreBank: THREE.Group;
  if (shoreLoaded) {
    shoreBank = shoreLoaded;
  } else {
    const msg = 'Missing models/shore_bank.glb — using procedural canal bank fallback.';
    console.warn('[AssetLoader]', msg);
    warnings.push(msg);
    shoreBank = createFallbackShoreBank();
  }
  tick('Canal shoreline (shore_bank.glb)');

  // 5. Home marker
  const homeLoaded = await tryLoadGLB(assetUrl('models/home_marker.glb'));
  let homeMarker: THREE.Group;
  if (homeLoaded) {
    homeMarker = homeLoaded;
  } else {
    const msg = 'Missing models/home_marker.glb — using procedural buoy fallback.';
    console.warn('[AssetLoader]', msg);
    warnings.push(msg);
    homeMarker = createFallbackHomeMarker();
  }
  tick('RTH Home Buoy (home_marker.glb)');

  // 6. Optional environmental props (branch + piling)
  const [branchProp, pilingProp] = await Promise.all([
    tryLoadGLB(assetUrl('models/branch.glb')),
    tryLoadGLB(assetUrl('models/obstacle_piling.glb')),
  ]);
  tick('Canal props');

  // 7. Trash catalog (parallel)
  const trashModels = {} as Record<TrashType, THREE.Group>;
  await Promise.all(
    TRASH_CATALOG.map(async (item) => {
      const loaded = await tryLoadGLB(
        assetUrl(`models/${item.modelFile}`),
        item.fallbackFile ? assetUrl(`models/${item.fallbackFile}`) : undefined
      );
      if (loaded) {
        trashModels[item.type] = loaded;
      } else {
        const msg = `Missing models/${item.modelFile} — using procedural fallback.`;
        console.warn('[AssetLoader]', msg);
        warnings.push(msg);
        trashModels[item.type] = createFallbackTrash(item.type);
      }
      tick(`Trash: ${item.label}`);
    })
  );

  onProgress(100, 'Launching simulation world...');
  return {
    boat,
    shoreBank,
    homeMarker,
    branchProp,
    pilingProp,
    trashModels,
    envTexture,
    waterNormals,
    warnings,
  };
}
