import { useEffect, useRef } from "react";
import { Application } from "pixi.js";
import { BOUNDS, buildOfficeScene } from "./officeScene";

export type { DepartmentId } from "./officeScene";

export type WorldInsets = {
  top: number;
  right: number;
  bottom: number;
  left: number;
};
export type WorldCamera = { scale: number; x: number; y: number };

type IsometricWorldProps = {
  activeDepartment: string;
  onSelect: (id: string) => void;
  onEmployeeSelect: (id: string) => void;
  /** Pixels at the edges the office should stay clear of (toolbars, HUD). */
  insets?: WorldInsets;
  /** Reports the camera after every fit so HTML overlays can follow the scene. */
  onCamera?: (camera: WorldCamera) => void;
};

const NO_INSETS: WorldInsets = { top: 0, right: 0, bottom: 0, left: 0 };
const MAX_SCALE = 3.5;

/**
 * TaskMate Studio's isometric OFFICE: one room, five workstations (one per
 * department), each with its employee seated at the desk. The scene itself is
 * built in `officeScene.ts`; this component only owns the PixiJS application,
 * the camera fit and the animation ticker.
 */
export default function IsometricWorld({
  activeDepartment,
  onSelect,
  onEmployeeSelect,
  insets = NO_INSETS,
  onCamera,
}: IsometricWorldProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const onSelectRef = useRef(onSelect);
  const onEmployeeSelectRef = useRef(onEmployeeSelect);
  const activeRef = useRef(activeDepartment);
  const applyStateRef = useRef<() => void>(() => {});
  const insetsRef = useRef(insets);
  const onCameraRef = useRef(onCamera);
  const layoutRef = useRef<() => void>(() => {});

  useEffect(() => {
    onSelectRef.current = onSelect;
    onEmployeeSelectRef.current = onEmployeeSelect;
    onCameraRef.current = onCamera;
  }, [onSelect, onEmployeeSelect, onCamera]);

  // HUD shown/hidden -> refit the office without rebuilding the scene.
  const { top, right, bottom, left } = insets;
  useEffect(() => {
    insetsRef.current = { top, right, bottom, left };
    layoutRef.current();
  }, [top, right, bottom, left]);

  // Selection changes only touch a few display objects; the scene is never rebuilt.
  useEffect(() => {
    activeRef.current = activeDepartment;
    applyStateRef.current();
  }, [activeDepartment]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const el: HTMLDivElement = host;

    let disposed = false;
    let app: Application | undefined;
    let observer: ResizeObserver | undefined;
    const reduceMotion = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;

    async function initialize() {
      // Make sure the pixel font is ready before Pixi rasterises the nameplates.
      try {
        await Promise.race([
          document.fonts.load('8px "Press Start 2P"'),
          new Promise((resolve) => setTimeout(resolve, 1500)),
        ]);
      } catch {
        /* falls back to monospace */
      }
      if (disposed) return;

      const pixi = new Application();
      await pixi.init({
        width: el.clientWidth || 640,
        height: el.clientHeight || 420,
        background: "#14121f",
        antialias: false,
        roundPixels: true,
        resolution: Math.min(window.devicePixelRatio || 1, 2),
        autoDensity: true,
        powerPreference: "low-power",
      });

      if (disposed) {
        pixi.destroy({ removeView: true }, { children: true });
        return;
      }

      app = pixi;
      // Idle animation does not need 60fps: halves GPU/CPU use and feels more "pixel game".
      pixi.ticker.maxFPS = 30;

      el.replaceChildren(pixi.canvas);
      pixi.canvas.style.display = "block";
      pixi.canvas.style.imageRendering = "pixelated";
      pixi.canvas.setAttribute("role", "img");
      pixi.canvas.setAttribute(
        "aria-label",
        "Isometric view of the TaskMate Studio office with five employees at their desks: Headquarters, Bug Lab, Idea Lab, Launch and Community. Use the sidebar to navigate.",
      );

      const scene = buildOfficeScene({
        onSelect: (id) => onSelectRef.current(id),
        onEmployeeSelect: (id) => onEmployeeSelectRef.current(id),
        getActive: () => activeRef.current,
      });
      pixi.stage.addChild(scene.world);
      applyStateRef.current = scene.applyState;
      scene.applyState();

      // ---- animation loop: zero allocations per frame ----
      let seconds = 0;
      pixi.ticker.add((ticker) => {
        if (reduceMotion) return;
        seconds += ticker.deltaMS / 1000;
        scene.update(seconds);
      });

      // ---- responsive fit (0.25 steps keep the pixels tidy) ----
      const layout = () => {
        const w = el.clientWidth;
        const h = el.clientHeight;
        if (!w || !h) return;
        pixi.renderer.resize(w, h);
        const inset = insetsRef.current;
        const availW = Math.max(120, w - inset.left - inset.right);
        const availH = Math.max(120, h - inset.top - inset.bottom);
        const raw = Math.min(availW / BOUNDS.w, availH / BOUNDS.h);
        const scale = Math.max(
          0.5,
          Math.min(MAX_SCALE, Math.floor(raw * 4) / 4),
        );
        const x = Math.round(inset.left + availW / 2 - BOUNDS.cx * scale);
        const y = Math.round(inset.top + availH / 2 - BOUNDS.cy * scale);
        scene.world.scale.set(scale);
        scene.world.position.set(x, y);
        onCameraRef.current?.({ scale, x, y });
      };
      layoutRef.current = layout;
      observer = new ResizeObserver(layout);
      observer.observe(el);
      layout();
    }

    initialize().catch((error) =>
      console.error("PixiJS initialization failed:", error),
    );

    return () => {
      disposed = true;
      observer?.disconnect();
      applyStateRef.current = () => {};
      layoutRef.current = () => {};
      app?.destroy({ removeView: true }, { children: true });
      app = undefined;
    };
  }, []);

  return <div ref={hostRef} className="isometric-world-canvas" />;
}
