import { useEffect, useRef } from "react";

type Point = readonly [number, number, number];
type Path = readonly Point[];
export type Scene = "core" | "terrain" | "network" | "pages" | "wave" | "shield" | "layers" | "horizon" | "radar" | "orbit" | "tunnel";

const range = (length: number) => Array.from({ length }, (_, index) => index);
const angle = (index: number, count: number) => index * 2 * Math.PI / count;
const clamp = (value: number, limit = 1) => Math.max(-limit, Math.min(limit, value));

function loop(radius: number, height: number, incline = 0): Path {
  return range(49).map((index): Point => {
    const a = angle(index, 48);
    return [radius * Math.cos(a), height + incline * Math.sin(a), radius * Math.sin(a)];
  });
}

function grid(height: (x: number, z: number) => number): Path[] {
  const axis = range(19).map((index) => (index - 9) / 5);
  return [
    ...axis.map((x) => axis.map((z): Point => [x, height(x, z), z])),
    ...axis.map((z) => axis.map((x): Point => [x, height(x, z), z])),
  ];
}

const crystalRing = range(6).map((index): Point => [Math.cos(angle(index, 6)) * .86, 0, Math.sin(angle(index, 6)) * .86]);
const crystalFaces = crystalRing.flatMap((point, index): Path[] => {
  const next = crystalRing[(index + 1) % crystalRing.length]!;
  return [[[0, 1.24, 0], point, next], [[0, -1.24, 0], next, point]];
});

const geometry: Record<Scene, Path[]> = {
  core: [
    loop(1.45, 0, .7),
    loop(1.64, 0, -.54),
    loop(1.84, 0, .24),
    ...range(24).map((index): Path => {
      const a = angle(index, 24);
      return [[1.84 * Math.cos(a), .24 * Math.sin(a), 1.84 * Math.sin(a)]];
    }),
  ],
  radar: [
    ...range(7).map((index) => loop(0.34 + index * 0.245, 0)),
    ...range(12).map((index): Path => [
      [0, 0, 0],
      [1.82 * Math.cos(angle(index, 12)), 0, 1.82 * Math.sin(angle(index, 12))],
    ]),
    [[-1.35, 0, -0.47], [-0.78, 0, -0.4], [-0.36, 0, 0.28], [0.3, 0, 0.2], [0.86, 0, -0.65], [1.42, 0, -0.53]],
  ],
  orbit: [
    ...range(5).map((index) => loop(0.62 + index * 0.25, 0, (index - 2) * .55)),
    ...range(8).map((index): Path => {
      const a = angle(index, 8);
      return [[0, 0, 0], [Math.cos(a) * 1.62, Math.sin(a) * .6, Math.sin(a) * 1.62]];
    }),
  ],
  tunnel: range(12).map((index): Path => {
    const size = 0.45 + index * 0.072;
    const z = (index - 5.5) * 0.24;
    return [[-size, -size, z], [size, -size, z], [size, size, z], [-size, size, z], [-size, -size, z]];
  }),
  terrain: grid((x, z) => 0.8 * Math.sin(x * 2.7 + z * 2) * Math.cos(z * 2.2)),
  horizon: grid((x, z) => -0.25 + 0.56 * Math.cos(x * 2.8 - z * 1.3)),
  wave: range(12).map((row) => range(55).map((column): Point => {
    const x = (column - 27) / 12;
    return [x, Math.sin(x * 5 + row / 3) * Math.exp(-x * x * 0.35) * 0.48, (row - 5.5) / 4];
  })),
  network: range(9).flatMap((row) => {
    const radius = 0.22 + row * 0.17;
    const points = range(7).map((index): Point => {
      const a = angle(index, 6);
      return [Math.cos(a) * radius, (row - 4) / 6, Math.sin(a) * radius];
    });
    return [points, ...points.slice(0, 6).map((point): Path => [[0, (row - 4) / 6, 0], point])];
  }),
  pages: range(5).flatMap((index) => {
    const z = (index - 2) / 3.5;
    const offset = (index - 2) * 0.14;
    return [
      [[-0.87 + offset, -1.08, z], [0.87 + offset, -1.08, z], [0.87 + offset, 0.74, z], [0.55 + offset, 1.08, z], [-0.87 + offset, 1.08, z], [-0.87 + offset, -1.08, z]],
      ...range(5).map((line): Path => [[-0.59 + offset, 0.55 - line * 0.26, z], [0.54 + offset - (line % 2) * 0.28, 0.55 - line * 0.26, z]]),
    ] as Path[];
  }),
  shield: range(9).map((index) => {
    const size = 0.7 + index * 0.065;
    const z = (index - 4) / 4;
    return [[0, 1.05 * size, z], [0.95 * size, 0.7 * size, z], [0.77 * size, -0.43 * size, z],
      [0, -1.12 * size, z], [-0.77 * size, -0.43 * size, z], [-0.95 * size, 0.7 * size, z], [0, 1.05 * size, z]];
  }),
  layers: range(11).map((index) => {
    const y = (index - 5) / 5;
    const size = 1.43 - Math.abs(y) * 0.34;
    return [[-size, y, -size], [size, y, -size], [size, y, size], [-size, y, size], [-size, y, -size]];
  }),
};

const bases: Partial<Record<Scene, [yaw: number, pitch: number]>> = {
  core: [-0.5, .29],
  network: [0.54, 0.44],
  pages: [-0.36, -0.13],
  shield: [-0.36, -0.13],
  radar: [-0.38, 0.68],
  tunnel: [-0.54, 0.14],
  orbit: [-0.22, 0.35],
};

type Pose = { x: number; y: number; scroll: number; rotation: number };

type Palette = { base: string; accent: string; light: string; deep: string };

function draw(ctx: CanvasRenderingContext2D, scene: Scene, width: number, height: number, pose: Pose, highlight: number, palette: Palette) {
  const { x, y, scroll, rotation } = pose;
  const [baseYaw, basePitch] = bases[scene] ?? [-0.36, 0.44];
  const yaw = baseYaw + x * 0.31 + scroll * 0.33 + rotation;
  const pitch = basePitch + y * 0.21;
  const sinYaw = Math.sin(yaw);
  const cosYaw = Math.cos(yaw);
  const sinPitch = Math.sin(pitch);
  const cosPitch = Math.cos(pitch);
  const heightScale = scene === "core" ? .41 : basePitch < .2 ? .35 : .51;
  const scale = Math.min(width * .27, height * heightScale);
  const lines = geometry[scene];
  const active = Math.round(highlight * (lines.length - 1));
  const surface = ctx.createLinearGradient(width * .23, height * .12, width * .73, height * .87);
  surface.addColorStop(0, palette.light);
  surface.addColorStop(.48, palette.base);
  surface.addColorStop(1, palette.deep);
  function project([px, py, pz]: Point): [number, number, number] {
    const depth = -px * sinYaw + pz * cosYaw;
    const cameraDepth = py * sinPitch + depth * cosPitch;
    const perspective = 5 / (5 + cameraDepth);
    return [
      width * .5 + (px * cosYaw + pz * sinYaw) * scale * perspective + x * 14,
      height * .5 - (py * cosPitch - depth * sinPitch) * scale * perspective + y * 10 + scroll * 22,
      cameraDepth,
    ];
  }

  ctx.clearRect(0, 0, width, height);
  lines.forEach((path, index) => {
    const featured = index === active || (scene === "radar" && index === lines.length - 1);
    const marker = featured || path.length === 1 || (scene === "orbit" && path.length === 2);
    const plane = (scene === "pages" && index % 6 === 0) || scene === "shield" || scene === "layers";
    let tipX = 0;
    let tipY = 0;
    ctx.strokeStyle = featured ? palette.accent : palette.base;
    ctx.lineWidth = featured ? 1.9 : 1;
    ctx.globalAlpha = featured ? 1 : index % 5 === 0 ? 0.9 : 0.35 + (index % 4) * 0.12;
    ctx.beginPath();
    path.forEach((point, vertex) => {
      const [sx, sy] = project(point);
      if (vertex === 0) ctx.moveTo(sx, sy);
      else ctx.lineTo(sx, sy);
      tipX = sx;
      tipY = sy;
    });
    if (plane) {
      ctx.save();
      ctx.fillStyle = surface;
      ctx.globalAlpha = featured ? .22 : .08;
      ctx.fill();
      ctx.restore();
    }
    ctx.stroke();
    if (marker) {
      ctx.fillStyle = palette.accent;
      ctx.beginPath();
      ctx.arc(tipX, tipY, featured ? 3 : 2, 0, Math.PI * 2);
      ctx.fill();
    }
  });
  if (scene === "core") {
    const faces = crystalFaces.map((face, index) => {
      const points = face.map(project);
      return { points, depth: points.reduce((sum, point) => sum + point[2], 0) / points.length, index };
    }).sort((a, b) => b.depth - a.depth);
    for (const { points, depth, index } of faces) {
      ctx.globalAlpha = 1;
      ctx.beginPath();
      points.forEach(([sx, sy], vertex) => {
        if (vertex === 0) ctx.moveTo(sx, sy);
        else ctx.lineTo(sx, sy);
      });
      ctx.closePath();
      ctx.fillStyle = palette.deep;
      ctx.fill();
      ctx.fillStyle = surface;
      ctx.globalAlpha = .32 + (index % 4) * .11 - depth * .14;
      ctx.fill();
      ctx.globalAlpha = .70;
      ctx.strokeStyle = palette.light;
      ctx.lineWidth = 1.1;
      ctx.stroke();
    }
  }
}

export function MotionScene({ scene, viewAngle = 0, highlight = -1 }: { scene: Scene; viewAngle?: number; highlight?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const input = useRef({ viewAngle, highlight });
  const invalidate = useRef<(() => void) | undefined>(undefined);

  useEffect(() => {
    input.current = { viewAngle, highlight };
    invalidate.current?.();
  }, [viewAngle, highlight]);

  useEffect(() => {
    const canvas = ref.current;
    const region = canvas?.parentElement?.parentElement;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !region || !ctx) return;

    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let visible = false;
    let frame = 0;
    let x = 0;
    let y = 0;
    let innerScroll = 0;
    let lastTime = 0;
    let palette: Palette | undefined;
    const pose: Pose = { x: 0, y: 0, scroll: 0, rotation: input.current.viewAngle * Math.PI / 180 };

    function paint(time: number) {
      frame = 0;
      if (!canvas || !ctx || !visible || document.hidden) return;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (!width || !height) return;
      const resolution = Math.min(devicePixelRatio, 1.5);
      const pixelWidth = Math.round(width * resolution);
      const pixelHeight = Math.round(height * resolution);
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      ctx.setTransform(resolution, 0, 0, resolution, 0, 0);
      if (!palette) {
        const style = getComputedStyle(canvas);
        palette = {
          base: style.color,
          accent: style.getPropertyValue("--desk-accent").trim() || style.color,
          light: style.getPropertyValue("--scene-light").trim() || "#d8ffae",
          deep: style.getPropertyValue("--scene-deep").trim() || "#173829",
        };
      }
      const box = canvas.getBoundingClientRect();
      const progress = (innerHeight / 2 - box.top - box.height / 2 + innerScroll) / Math.max(innerHeight / 2, 1);
      const target: Pose = {
        x: reduced.matches ? 0 : x,
        y: reduced.matches ? 0 : y,
        scroll: reduced.matches ? 0 : clamp(progress, 1.5),
        rotation: input.current.viewAngle * Math.PI / 180,
      };
      const blend = !lastTime || reduced.matches ? 1 : 1 - Math.exp(-Math.min(40, time - lastTime) / 65);
      let moving = false;
      for (const key of ["x", "y", "scroll", "rotation"] as const) {
        const delta = target[key] - pose[key];
        pose[key] = Math.abs(delta) < 0.002 ? target[key] : pose[key] + delta * blend;
        moving ||= pose[key] !== target[key];
      }
      lastTime = time;
      draw(ctx, scene, width, height, pose, input.current.highlight, palette);
      if (moving) requestPaint();
    }

    function requestPaint() {
      if (visible && !document.hidden && !frame) frame = requestAnimationFrame(paint);
    }

    function onScroll(event: Event) {
      if (!visible || reduced.matches) return;
      if (event.target instanceof HTMLElement && region?.contains(event.target)) {
        innerScroll = Math.min(event.target.scrollTop * 0.45, 300);
      }
      requestPaint();
    }

    function onMove(event: PointerEvent) {
      if (!canvas || !visible || reduced.matches || event.pointerType !== "mouse") return;
      const box = canvas.getBoundingClientRect();
      if (box.width === 0 || box.height === 0) return;
      x = clamp((event.clientX - box.left) * 2 / box.width - 1);
      y = clamp((event.clientY - box.top) * 2 / box.height - 1);
      requestPaint();
    }

    function onLeave() {
      x = 0;
      y = 0;
      requestPaint();
    }

    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (!visible) lastTime = 0;
      requestPaint();
    });
    const resize = new ResizeObserver(requestPaint);
    const theme = new MutationObserver(() => {
      palette = undefined;
      requestPaint();
    });
    invalidate.current = requestPaint;
    observer.observe(canvas);
    resize.observe(canvas);
    theme.observe(document.documentElement, { attributeFilter: ["class"] });
    region.addEventListener("pointermove", onMove, { passive: true });
    region.addEventListener("pointerleave", onLeave);
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    document.addEventListener("visibilitychange", requestPaint);
    reduced.addEventListener("change", requestPaint);
    return () => {
      observer.disconnect();
      resize.disconnect();
      theme.disconnect();
      invalidate.current = undefined;
      cancelAnimationFrame(frame);
      region.removeEventListener("pointermove", onMove);
      region.removeEventListener("pointerleave", onLeave);
      window.removeEventListener("scroll", onScroll, true);
      document.removeEventListener("visibilitychange", requestPaint);
      reduced.removeEventListener("change", requestPaint);
    };
  }, [scene]);

  return (
    <div className={`signal-scene signal-scene--${scene}`} aria-hidden="true">
      <canvas ref={ref} data-scene={scene} />
    </div>
  );
}
