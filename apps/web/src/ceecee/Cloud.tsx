import { observeResize } from "~/lib/observeResize";
import { useEffect, useRef } from "react";
import { level } from "./call";

export function Cloud() {
  const ref = useRef<HTMLCanvasElement>(null);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- canvas rendering is driven by size and WebRTC audio levels
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const colors = ["#15485e", "#166379", "#20899b", "#38b8b4", "#66e9d1", "#c9fff5", "#f0fffe"];
    const { sin, cos, sqrt, abs } = Math;
    let seed = 169;
    const rnd = () => {
      seed = (seed * 16807) % 2147483647;
      return seed / 2147483647;
    };
    const dots = Array.from({ length: 21000 }, (_, i) => {
      const v = (2 * (i + 0.5)) / 21000 - 1,
        r = sqrt(1 - v * v),
        a = i * 2.399963;
      return { u: cos(a) * r, v, w: sin(a) * r, p: rnd() ** 3, b: rnd() ** 6, j: cos(a * 3) * r };
    });
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let phase = 0,
      energy = 0;
    function paint() {
      if (!canvas || !ctx) return;
      const width = canvas.clientWidth,
        height = canvas.clientHeight;
      if (!width || !height || document.hidden) return;
      const dpr = Math.min(2, window.devicePixelRatio);
      if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        ctx.scale(dpr, dpr);
      }
      ctx.clearRect(0, 0, width, height);
      const small = height < 190,
        t = phase;
      const radius = Math.min(width * 0.42, height * 0.405) * (1 + energy * 0.11);
      const ct = cos(t * 0.28),
        st = sin(t * 0.28);
      for (let i = 0; i < dots.length; i += small ? 5 : 1) {
        const dot = dots[i];
        if (!dot) continue;
        const { u, v, w, p, b, j } = dot;
        const a = u * ct - w * st,
          z = u * st + w * ct;
        const fold =
          sin(6 * u + 3 * v + t + sin(5 * w - t * 0.32)) +
          cos(8 * v - 4 * w + t * 0.76) * 0.57 +
          sin(5 * j + t * 1.15) * 0.33;
        const speck = i % 12 === 0;
        const rad =
          radius *
          (1 +
            0.084 * fold +
            0.044 * cos(3 * v + u * 5 + t * 0.9) +
            (speck ? 0.4 * p : 0.018 * p)) *
          (1 + 0.14 * z);
        const x = width * 0.5 + rad * (a * 0.92 - v * 0.39),
          y = height * 0.51 + rad * (v * 0.92 + a * 0.39);
        const stripe = ((1 + sin(v * 17 + 4 * fold + u * 3 + t * 1.7)) * 0.5) ** 3;
        const lum = 0.24 + 0.35 * stripe + 0.16 * z + 0.35 * b + 0.24 * (1 - abs(z)) - 0.19 * p;
        const size = (small ? 0.8 : 1.22) * (0.57 + 0.74 * lum + 0.97 * b);
        ctx.globalAlpha = speck ? 0.6 - p * 0.54 : 0.51 + 0.36 * z + 0.08 * b;
        ctx.fillStyle = colors[Math.min(6, Math.max(0, Math.floor(lum * 6)))] ?? "#66e9d1";
        ctx.fillRect(x, y, size, size);
      }
    }
    const unobserve = observeResize(canvas, paint);
    const timer = window.setInterval(() => {
      if (reduced.matches || document.hidden) return;
      const current = Math.min(level() * 3, 1);
      if (current < 0.012 && energy < 0.012) return;
      energy = 0.65 * energy + 0.35 * current;
      phase += 0.06 + 0.12 * energy;
      paint();
    }, 66);
    document.addEventListener("visibilitychange", paint);
    return () => {
      window.clearInterval(timer);
      unobserve();
      document.removeEventListener("visibilitychange", paint);
    };
  }, []);
  return <canvas aria-hidden ref={ref} className="block size-full" />;
}
