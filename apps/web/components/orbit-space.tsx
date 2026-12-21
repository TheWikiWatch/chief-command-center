"use client";

import { GodRays } from "@paper-design/shaders-react";

import { CANVAS, raysPalette } from "@/lib/color";
import { useDecorPaused } from "@/lib/motion";

/**
 * Desktop orbit backdrop: a single GodRays shader (VISUAL-OVERHAUL §4.4, §7 budget of one WebGL
 * context). The canvas starfield layers on top; reduced motion gets a static starry gradient.
 * The rays are in the chief's own color. They hold still while the window is in the background (speed 0 stops the
 * shader's frame loop; lib/motion.ts): a full-pane shader drawing 60 times a second was most of a covered window's
 * GPU time.
 */
export function OrbitSpace({ reduced, color }: { reduced: boolean; color?: string }) {
  const paused = useDecorPaused();
  const layer = { width: "100%", height: "100%", pointerEvents: "none" } as const;

  if (reduced) {
    return (
      <div className="pointer-events-none absolute inset-0 **:pointer-events-none" aria-hidden>
        <div className="orbit-stars-static absolute inset-0 opacity-70" />
      </div>
    );
  }

  const rays = raysPalette(color || "");
  return (
    <div className="pointer-events-none absolute inset-0 **:pointer-events-none" aria-hidden>
      <div className="absolute inset-0 opacity-90">
        <GodRays
          colorBack={CANVAS}
          colorBloom={rays.bloom}
          colors={rays.colors}
          speed={paused ? 0 : 0.1}
          intensity={0.38}
          density={0.55}
          spotty={0.32}
          midSize={0.36}
          midIntensity={0.2}
          bloom={0.16}
          // Soft light has no detail to lose: the library's defaults draw it at twice the screen's pixels or more.
          minPixelRatio={1}
          maxPixelCount={1_000_000}
          style={layer}
        />
      </div>
    </div>
  );
}
