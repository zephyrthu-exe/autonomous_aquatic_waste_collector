import * as THREE from 'three';

/**
 * Creates a crisp procedural sky-blue dome with soft drifting cumulus clouds
 * so both the horizon AND Three.js Water.js planar reflections show clear sky blue
 * with fluffy clouds — zero muddy brown hills or silvery mercury glare!
 */
export function createBlueSkyDome(): {
  mesh: THREE.Mesh;
  uniforms: {
    uTime: { value: number };
    uSunDir: { value: THREE.Vector3 };
  };
  bakeEnvironment: (renderer: THREE.WebGLRenderer) => THREE.Texture;
} {
  const uniforms = {
    uTime: { value: 0 },
    uSunDir: { value: new THREE.Vector3(14, 18, -16).normalize() },
  };

  const skyGeo = new THREE.SphereGeometry(95, 48, 32);
  const skyMat = new THREE.ShaderMaterial({
    name: 'SkyBlueCloudDome',
    side: THREE.BackSide,
    depthWrite: false,
    fog: false,
    uniforms,
    vertexShader: /* glsl */ `
      varying vec3 vWorldDir;
      void main() {
        vec4 wp = modelMatrix * vec4(position, 1.0);
        vWorldDir = normalize(position);
        gl_Position = projectionMatrix * viewMatrix * wp;
      }
    `,
    fragmentShader: /* glsl */ `
      uniform float uTime;
      uniform vec3 uSunDir;
      varying vec3 vWorldDir;

      float hash(vec2 p) {
        return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
      }

      float noise(vec2 p) {
        vec2 i = floor(p);
        vec2 f = fract(p);
        // Quintic Perlin interpolation eliminates faint square/diamond cell seams
        vec2 u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
        return mix(
          mix(hash(i + vec2(0.0, 0.0)), hash(i + vec2(1.0, 0.0)), u.x),
          mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),
          u.y
        );
      }

      float fbm(vec2 p) {
        float v = 0.0;
        float a = 0.5;
        mat2 rot = mat2(0.80, 0.60, -0.60, 0.80);
        for (int i = 0; i < 6; i++) {
          v += a * noise(p);
          p = rot * p * 2.08 + vec2(17.1, 31.7);
          a *= 0.49;
        }
        return v;
      }

      void main() {
        vec3 dir = normalize(vWorldDir);
        float h = clamp(dir.y, 0.0, 1.0);

        // Rich clear daylight sky-blue gradient (never grey/white mist!)
        vec3 horizonColor = vec3(0.66, 0.84, 0.99);
        vec3 midSkyColor  = vec3(0.24, 0.58, 0.94);
        vec3 zenithColor  = vec3(0.09, 0.34, 0.78);

        vec3 sky = mix(horizonColor, midSkyColor, pow(h, 0.48));
        sky = mix(sky, zenithColor, pow(h, 1.35));

        // Subtle warm-soft solar halo
        float sunDot = max(dot(dir, normalize(uSunDir)), 0.0);
        sky += vec3(1.0, 0.96, 0.86) * pow(sunDot, 10.0) * 0.14;
        sky += vec3(1.0, 0.98, 0.92) * smoothstep(0.9982, 0.9994, sunDot) * 0.65;

        // Soft drifting cumulus clouds projected onto upper sky hemisphere
        if (dir.y > 0.01) {
          vec2 cloudUv = dir.xz / (dir.y + 0.22) * 1.15;
          vec2 drift = vec2(uTime * 0.014, uTime * 0.005);
          float cBase = fbm(cloudUv + drift);
          float cDetail = fbm(cloudUv * 2.3 - drift * 0.7);
          float cloudDensity = smoothstep(0.49, 0.79, cBase * 0.82 + cDetail * 0.22);

          // Fade clouds smoothly near horizon to avoid hard seam
          float horizonFade = smoothstep(0.01, 0.18, dir.y);
          cloudDensity *= horizonFade * 0.86;

          // Bright white sunlit tops, cool soft sky-blue undersides
          float shade = smoothstep(0.35, 0.78, fbm(cloudUv + drift + uSunDir.xz * 0.18));
          vec3 cloudShadow = vec3(0.70, 0.82, 0.94);
          vec3 cloudBright = vec3(0.98, 0.99, 1.00);
          vec3 cloudCol = mix(cloudShadow, cloudBright, 0.42 + 0.58 * shade);

          sky = mix(sky, cloudCol, cloudDensity);
        }

        // Below horizon mirrors clean bright blue-teal for smooth PMREM/reflection bottom
        if (dir.y < 0.0) {
          sky = mix(horizonColor * 0.88, vec3(0.08, 0.30, 0.42), clamp(-dir.y * 2.2, 0.0, 1.0));
        }

        gl_FragColor = vec4(sky, 1.0);
      }
    `,
  });

  const mesh = new THREE.Mesh(skyGeo, skyMat);
  mesh.name = 'Procedural_BlueSky_Dome';
  mesh.frustumCulled = false;

  const bakeEnvironment = (renderer: THREE.WebGLRenderer): THREE.Texture => {
    const pmrem = new THREE.PMREMGenerator(renderer);
    pmrem.compileEquirectangularShader();
    const bakeScene = new THREE.Scene();
    const clone = new THREE.Mesh(skyGeo, skyMat);
    bakeScene.add(clone);
    const rt = pmrem.fromScene(bakeScene, 0.02);
    pmrem.dispose();
    return rt.texture;
  };

  return { mesh, uniforms, bakeEnvironment };
}
