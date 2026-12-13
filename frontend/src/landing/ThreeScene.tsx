import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import {
  PARTICLE_COUNT,
  generateStarColors,
  generateStars,
  generateWave,
  generateWaveColors,
} from "./particles";

const STAR_COUNT = 3000;

/** A soft round dot, so points are not drawn as squares. */
function dotTexture(size: number, stops: [number, number][]): THREE.Texture {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = canvas.getContext("2d");
  if (context) {
    const r = size / 2;
    const gradient = context.createRadialGradient(r, r, 0, r, r, r);
    for (const [at, alpha] of stops) gradient.addColorStop(at, `rgba(255,255,255,${alpha})`);
    context.fillStyle = gradient;
    context.fillRect(0, 0, size, size);
  }
  return new THREE.CanvasTexture(canvas);
}

function pointsGeometry(positions: Float32Array, colors: Float32Array): THREE.BufferGeometry {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  return geometry;
}

function pointsMaterial(size: number, opacity: number, map: THREE.Texture): THREE.PointsMaterial {
  return new THREE.PointsMaterial({
    size,
    map,
    opacity,
    vertexColors: true,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
}

function Particles() {
  const ref = useRef<THREE.Points>(null);
  const elapsed = useRef(0);
  const positions = useMemo(() => generateWave(PARTICLE_COUNT), []);
  const geometry = useMemo(
    () => pointsGeometry(positions, generateWaveColors(PARTICLE_COUNT)),
    [positions],
  );
  const material = useMemo(
    () =>
      pointsMaterial(
        0.042,
        0.92,
        dotTexture(64, [
          [0, 1],
          [0.3, 0.9],
          [0.6, 0.4],
          [1, 0],
        ]),
      ),
    [],
  );

  useFrame((_, delta) => {
    if (!ref.current) return;
    elapsed.current += delta;
    const time = elapsed.current * 0.8;
    for (let i = 0; i < positions.length; i += 3) {
      const x = positions[i] ?? 0;
      const z = positions[i + 2] ?? 0;
      const wave =
        Math.sin(x * 0.6 + time) * Math.cos(z * 0.5 + time * 0.5) +
        Math.sin(x * 0.3 - time * 0.2) * 0.5 +
        Math.cos(z * 0.8 + x * 0.2 + time * 0.4) * 0.4;
      // A fixed offset per particle keeps the surface grainy without flickering.
      positions[i + 1] = wave + Math.sin((i / 3) * 133.7) * 0.04 - 1.2;
    }
    geometry.getAttribute("position").needsUpdate = true;
    ref.current.rotation.set(-0.2, elapsed.current * 0.04, 0);
  });

  return <points ref={ref} geometry={geometry} material={material} />;
}

function Stars() {
  const ref = useRef<THREE.Points>(null);
  const geometry = useMemo(
    () => pointsGeometry(generateStars(STAR_COUNT), generateStarColors(STAR_COUNT)),
    [],
  );
  const material = useMemo(
    () =>
      pointsMaterial(
        0.04,
        0.85,
        dotTexture(32, [
          [0, 1],
          [0.4, 0.5],
          [1, 0],
        ]),
      ),
    [],
  );
  useFrame((_, delta) => {
    if (ref.current) ref.current.rotation.y += delta * 0.005;
  });
  return <points ref={ref} geometry={geometry} material={material} />;
}

/** Light mode shows the page behind the particles; dark mode paints a night sky. */
function Background({ theme }: { theme: "dark" | "light" }) {
  const { gl, invalidate } = useThree();
  useEffect(() => {
    gl.setClearColor("#000008", theme === "light" ? 0 : 1);
    invalidate();
  }, [theme, gl, invalidate]);
  return null;
}

function webGLAvailable(): boolean {
  try {
    return !!document.createElement("canvas").getContext("webgl2");
  } catch {
    return false;
  }
}

// Checked once: each check takes one of the few WebGL contexts a page may have, and when those run out the
// browser stops the oldest, which is the scene itself.
const hasWebGL = webGLAvailable();

interface Props {
  theme: "dark" | "light";
  /** Draws a single frame instead of animating. */
  still: boolean;
}

export default function ThreeScene({ theme, still }: Props) {
  if (!hasWebGL) return null;
  return (
    <Canvas
      frameloop={still ? "demand" : "always"}
      dpr={[1, 2]}
      camera={{ position: [0, -1.1, 9], fov: 55 }}
      gl={{ antialias: true, alpha: true }}
    >
      <Background theme={theme} />
      <Stars />
      <Particles />
    </Canvas>
  );
}
