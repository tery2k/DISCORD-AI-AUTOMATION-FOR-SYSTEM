import { Container, Graphics, Polygon, Text } from "pixi.js";
import {
  createPixelEmployee,
  EMPLOYEE_BODY_REST_Y,
  type PixelEmployeeCharacter,
} from "./characters/PixelEmployee";

export type DepartmentId =
  | "command"
  | "bugs"
  | "ideas"
  | "launch"
  | "community";

/* ------------------------------------------------------------------ */
/* One isometric OFFICE (a single room), not a city of buildings.      */
/* Grid (gx, gy) -> screen. gx grows to the lower-right, gy to the      */
/* lower-left. The two back walls sit on the gy = 0 and gx = 0 edges.   */
/* ------------------------------------------------------------------ */
export const HW = 24; // half tile width
export const HH = 12; // half tile height
export const GRID = 14; // floor is GRID x GRID tiles
export const WALL_H = 96;
const SLAB_DEPTH = 14;
const SEAT_LIFT = 8; // employees sit slightly above the floor (on the chair)
export const INK = 0x171a30;
const FONT = '"Press Start 2P", monospace';

/** Area of the scene that must always be visible (used to fit + centre the camera). */
export const BOUNDS = { w: 696, h: 468, cx: 0, cy: 126 };

type Pt = { x: number; y: number };

/** Grid point + height above the floor -> screen point. */
const P = (gx: number, gy: number, z = 0): Pt => ({
  x: (gx - gy) * HW,
  y: (gx + gy) * HH - z,
});

/** Public projection so the dashboard can pin HTML badges to desks. */
export const gridToScreen = P;

const flat = (pts: Pt[]) => pts.flatMap((p) => [p.x, p.y]);

function shade(color: number, factor: number) {
  const r = Math.min(255, Math.round(((color >> 16) & 255) * factor));
  const g = Math.min(255, Math.round(((color >> 8) & 255) * factor));
  const b = Math.min(255, Math.round((color & 255) * factor));
  return (r << 16) | (g << 8) | b;
}

type Faces = { top: number; left: number; right: number };
const faces = (c: number): Faces => ({
  top: shade(c, 1.12),
  left: shade(c, 0.88),
  right: shade(c, 0.66),
});

function quad(
  g: Graphics,
  pts: Pt[],
  color: number,
  outline = true,
  alpha = 1,
) {
  g.poly(flat(pts)).fill(alpha < 1 ? { color, alpha } : color);
  if (outline) g.stroke({ color: INK, width: 2 });
}

/** Rectangle drawn on the plane gy = y (faces the viewer; walls, left faces of boxes). */
function rectY(
  g: Graphics,
  y: number,
  xa: number,
  xb: number,
  za: number,
  zb: number,
  color: number,
  outline = false,
  alpha = 1,
) {
  quad(
    g,
    [P(xa, y, zb), P(xb, y, zb), P(xb, y, za), P(xa, y, za)],
    color,
    outline,
    alpha,
  );
}

/** Rectangle drawn on the plane gx = x (left wall, right faces of boxes). */
function rectX(
  g: Graphics,
  x: number,
  ya: number,
  yb: number,
  za: number,
  zb: number,
  color: number,
  outline = false,
  alpha = 1,
) {
  quad(
    g,
    [P(x, ya, zb), P(x, yb, zb), P(x, yb, za), P(x, ya, za)],
    color,
    outline,
    alpha,
  );
}

/** Axis-aligned isometric box. (x0, y0) is its back corner on the grid, wx/wy its size in tiles. */
function box(
  g: Graphics,
  x0: number,
  y0: number,
  wx: number,
  wy: number,
  z0: number,
  h: number,
  f: Faces,
  outline = true,
) {
  const x1 = x0 + wx;
  const y1 = y0 + wy;
  const zt = z0 + h;
  quad(
    g,
    [P(x0, y1, zt), P(x1, y1, zt), P(x1, y1, z0), P(x0, y1, z0)],
    f.left,
    outline,
  );
  quad(
    g,
    [P(x1, y1, zt), P(x1, y0, zt), P(x1, y0, z0), P(x1, y1, z0)],
    f.right,
    outline,
  );
  quad(
    g,
    [P(x0, y0, zt), P(x1, y0, zt), P(x1, y1, zt), P(x0, y1, zt)],
    f.top,
    outline,
  );
}

const px = (
  g: Graphics,
  x: number,
  y: number,
  w: number,
  h: number,
  color: number,
) => {
  g.rect(x, y, w, h).fill(color);
};

/* ------------------------------------------------------------------ */
/* Palette (deep indigo room, warm wood desks, mint windows)           */
/* ------------------------------------------------------------------ */
const FLOOR_A = 0x2d3463;
const FLOOR_B = 0x283060;
const RUG_A = 0x3a4784;
const RUG_B = 0x35427e;
const RUG_EDGE = 0x5461a0;
const WALL_RIGHT = 0x535d8c;
const WALL_LEFT = 0x444d79;
const WALL_TRIM = 0x6b77aa;
const BASEBOARD = 0x2c3358;
const WOOD = 0xdca25c;
const WOOD_DARK = 0xa86f3a;
const WALNUT = 0x9a6340;
const CABINET = 0x6f7899;
const SCREEN_DARK = 0x1d2240;
const SKY_TOP = 0xa6e8df;
const SKY_BOTTOM = 0x74bfcb;

/* ------------------------------------------------------------------ */
/* Room shell: floor slab, floor tiles, rug, walls, wall decorations   */
/* ------------------------------------------------------------------ */
function drawFloor(g: Graphics) {
  const top = P(0, 0);
  const right = P(GRID, 0);
  const bottom = P(GRID, GRID);
  const left = P(0, GRID);

  // Slab thickness so the office looks like a cut-away diorama
  g.poly([
    left.x,
    left.y,
    bottom.x,
    bottom.y,
    bottom.x,
    bottom.y + SLAB_DEPTH,
    left.x,
    left.y + SLAB_DEPTH,
  ])
    .fill(0x1b2036)
    .stroke({ color: INK, width: 2 });
  g.poly([
    bottom.x,
    bottom.y,
    right.x,
    right.y,
    right.x,
    right.y + SLAB_DEPTH,
    bottom.x,
    bottom.y + SLAB_DEPTH,
  ])
    .fill(0x12162a)
    .stroke({ color: INK, width: 2 });

  for (let i = 0; i < GRID; i += 1) {
    for (let j = 0; j < GRID; j += 1) {
      const c = P(i + 0.5, j + 0.5);
      const inRug = i >= 3 && i <= 8 && j >= 3 && j <= 8;
      const rugEdge = inRug && (i === 3 || i === 8 || j === 3 || j === 8);
      const color = rugEdge
        ? RUG_EDGE
        : inRug
          ? (i + j) % 2 === 0
            ? RUG_A
            : RUG_B
          : (i + j) % 2 === 0
            ? FLOOR_A
            : FLOOR_B;
      g.poly([c.x, c.y - HH, c.x + HW, c.y, c.x, c.y + HH, c.x - HW, c.y]).fill(
        color,
      );
    }
  }

  g.poly([
    top.x,
    top.y,
    right.x,
    right.y,
    bottom.x,
    bottom.y,
    left.x,
    left.y,
  ]).stroke({
    color: 0x626d8e,
    width: 3,
  });
}

/** Soft contact shadow on the floor. Light comes from the windows (upper-left), so it falls to the lower-right. */
function groundShadow(
  g: Graphics,
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  reach = 0.55,
  alpha = 0.3,
) {
  const ex = Math.min(x1 + reach, GRID);
  const ey = Math.min(y1 + 0.2, GRID);
  g.poly(
    flat([
      P(x0 + 0.05, y0 + 0.05),
      P(ex, y0 + 0.05),
      P(ex, ey),
      P(x0 + 0.05, ey),
    ]),
  ).fill({
    color: 0x0a0d1c,
    alpha,
  });
}

/** Everything that lies ON the floor: window light, department mats, and shadows under furniture. */
function drawFloorDecor(g: Graphics) {
  // Window light falling across the floor (same spans as the windows on the walls)
  const shaft = (pts: Pt[]) =>
    g.poly(flat(pts)).fill({ color: 0xcdf3ee, alpha: 0.055 });
  for (const [a, b] of [
    [1.0, 4.2],
    [9.6, 12.8],
  ]) {
    const d = Math.min(1.5, GRID - 0.1 - b);
    shaft([P(a, 0), P(b, 0), P(b + d, 3.6), P(a + d, 3.6)]);
  }
  shaft([P(0, 5.4), P(0, 8.4), P(3.6, 10.0), P(3.6, 7.0)]);

  // Lounge rug in the front corner
  const rug = [P(10.6, 11.1), P(13.85, 11.1), P(13.85, 13.85), P(10.6, 13.85)];
  g.poly(flat(rug))
    .fill({ color: 0x4a3f7a, alpha: 0.55 })
    .stroke({ color: 0x7a6cc0, width: 2, alpha: 0.7 });
  g.poly(
    flat([P(10.85, 11.35), P(13.6, 11.35), P(13.6, 13.6), P(10.85, 13.6)]),
  ).stroke({ color: 0x7a6cc0, width: 1, alpha: 0.4 });

  // One mat per department: ties each desk to its colour and gives the floor some structure
  for (const d of STATIONS) {
    const x1 = d.x0 + d.wx;
    const y1 = d.y0 + d.wy;
    const mx0 = Math.max(0.05, d.x0 - 0.35);
    const mx1 = Math.min(GRID - 0.05, x1 + 0.35);
    const my0 = Math.max(0.05, d.y0 - 1.15);
    const my1 = Math.min(GRID - 0.05, y1 + 0.55);
    const mat = [P(mx0, my0), P(mx1, my0), P(mx1, my1), P(mx0, my1)];
    g.poly(flat(mat))
      .fill({ color: d.color, alpha: 0.1 })
      .stroke({ color: d.color, width: 1, alpha: 0.35 });
  }

  // Shadows under furniture
  for (const d of STATIONS) {
    groundShadow(g, d.x0, d.y0, d.x0 + d.wx, d.y0 + d.wy, 0.6, 0.32);
    const seat = seatOf(d);
    g.ellipse(P(seat.gx, seat.gy).x + 4, P(seat.gx, seat.gy).y + 2, 15, 6).fill(
      { color: 0x0a0d1c, alpha: 0.28 },
    );
  }
  for (const b of PROP_BOXES) groundShadow(g, b.x0, b.y0, b.x1, b.y1, 0.5);
}

/** A window with sky, mullions and a sill, on either back wall. */
function wallWindow(
  g: Graphics,
  plane: "R" | "L",
  a: number,
  b: number,
  za: number,
  zb: number,
) {
  const rect =
    plane === "R"
      ? (
          u0: number,
          u1: number,
          z0: number,
          z1: number,
          c: number,
          o = false,
          al = 1,
        ) => rectY(g, 0, u0, u1, z0, z1, c, o, al)
      : (
          u0: number,
          u1: number,
          z0: number,
          z1: number,
          c: number,
          o = false,
          al = 1,
        ) => rectX(g, 0, u0, u1, z0, z1, c, o, al);
  const mid = (za + zb) / 2;
  rect(a - 0.12, b + 0.12, za - 3, zb + 3, 0xdfe6f5, true); // frame
  rect(a, b, mid, zb, SKY_TOP);
  rect(a, b, za, mid, SKY_BOTTOM);
  // distant roofs
  const w = b - a;
  rect(a + w * 0.08, a + w * 0.3, za, za + 9, 0x4c8fae);
  rect(a + w * 0.42, a + w * 0.62, za, za + 14, 0x4c8fae);
  rect(a + w * 0.7, a + w * 0.92, za, za + 7, 0x4c8fae);
  // a pixel cloud
  rect(a + w * 0.15, a + w * 0.4, zb - 12, zb - 8, 0xffffff, false, 0.8);
  // mullions
  rect((a + b) / 2 - 0.05, (a + b) / 2 + 0.05, za, zb, 0xdfe6f5);
  rect(a, b, mid - 1.5, mid + 1.5, 0xdfe6f5);
  // sill
  rect(a - 0.2, b + 0.2, za - 6, za - 2, 0xc2cae0, true);
}

function drawKanbanBoard(
  g: Graphics,
  a: number,
  b: number,
  za: number,
  zb: number,
) {
  rectY(g, 0, a - 0.1, b + 0.1, za - 2, zb + 2, 0xaab3cf, true); // frame
  rectY(g, 0, a, b, za, zb, 0xf2f4fa);
  const cols = 3;
  const gap = 0.12;
  const colW = (b - a - gap * (cols + 1)) / cols;
  const headers = [0xf07878, 0xf6c85f, 0x62d6a5];
  const notes = [0xffe08a, 0xff9fb8, 0x9ed0ff, 0xa6f0c6, 0xd2b8ff];
  for (let c = 0; c < cols; c += 1) {
    const u0 = a + gap + c * (colW + gap);
    rectY(g, 0, u0, u0 + colW, zb - 7, zb - 2, headers[c]);
    const count = [3, 2, 3][c];
    for (let r = 0; r < count; r += 1) {
      const z1 = zb - 11 - r * 11;
      rectY(
        g,
        0,
        u0 + 0.05,
        u0 + colW - 0.05,
        z1 - 8,
        z1,
        notes[(c * 2 + r) % notes.length],
        true,
      );
    }
  }
}

function drawWallMonitor(g: Graphics) {
  // big wall screen on the left wall (gx = 0) with a happy mascot blob
  rectX(g, 0, 1.0, 4.4, 40, 88, SCREEN_DARK, true);
  rectX(g, 0, 1.12, 4.28, 43, 85, 0x5aa0e6);
  rectX(g, 0, 1.12, 4.28, 43, 56, 0x4a8dd6);
  // blob
  rectX(g, 0, 1.9, 3.5, 48, 70, 0xcde6ff);
  rectX(g, 0, 2.05, 3.35, 70, 74, 0xcde6ff);
  rectX(g, 0, 1.75, 1.95, 52, 60, 0xcde6ff); // ear
  rectX(g, 0, 3.45, 3.65, 52, 60, 0xcde6ff); // ear
  rectX(g, 0, 2.2, 2.45, 58, 63, INK); // eye
  rectX(g, 0, 2.95, 3.2, 58, 63, INK); // eye
  rectX(g, 0, 2.5, 2.9, 53, 55, 0xf07878); // smile
}

function drawBackWalls(g: Graphics) {
  // Right wall (plane gy = 0)
  quad(
    g,
    [P(0, 0, WALL_H), P(GRID, 0, WALL_H), P(GRID, 0, 0), P(0, 0, 0)],
    WALL_RIGHT,
  );
  // Left wall (plane gx = 0)
  quad(
    g,
    [P(0, 0, WALL_H), P(0, GRID, WALL_H), P(0, GRID, 0), P(0, 0, 0)],
    WALL_LEFT,
  );

  // Top trim + baseboard
  rectY(g, 0, 0, GRID, WALL_H - 6, WALL_H, WALL_TRIM);
  rectX(g, 0, 0, GRID, WALL_H - 6, WALL_H, shade(WALL_TRIM, 0.88));
  rectY(g, 0, 0, GRID, 0, 6, BASEBOARD);
  rectX(g, 0, 0, GRID, 0, 6, shade(BASEBOARD, 0.9));

  // Right wall: window | kanban board | window
  wallWindow(g, "R", 1.0, 4.2, 34, 82);
  drawKanbanBoard(g, 5.2, 8.6, 32, 80);
  wallWindow(g, "R", 9.6, 12.8, 34, 82);

  // Left wall: wall screen + window
  drawWallMonitor(g);
  wallWindow(g, "L", 5.4, 8.4, 34, 82);
}

/* ------------------------------------------------------------------ */
/* Furniture + props                                                   */
/* ------------------------------------------------------------------ */
function makePlant(berries: boolean): Graphics {
  const g = new Graphics();
  g.ellipse(0, 2, 13, 5).fill({ color: 0x0b0e1c, alpha: 0.35 });
  // pot
  g.poly([-9, -14, 9, -14, 7, 0, -7, 0])
    .fill(0xe8e2d4)
    .stroke({ color: INK, width: 2 });
  px(g, -8, -14, 16, 3, 0xcfc8b6);
  // leaves
  const leaf = 0x3f9a74;
  const light = 0x62d6a5;
  px(g, -4, -34, 8, 10, leaf);
  px(g, -14, -28, 28, 10, leaf);
  px(g, -18, -22, 36, 9, shade(leaf, 0.9));
  px(g, -10, -42, 20, 10, leaf);
  px(g, -6, -46, 12, 6, light);
  px(g, -14, -30, 6, 3, light);
  px(g, 8, -26, 6, 3, light);
  px(g, -2, -20, 3, 7, 0x2a6a53);
  if (berries) {
    px(g, -8, -26, 4, 4, 0xe85a5a);
    px(g, 6, -34, 4, 4, 0xe85a5a);
    px(g, -1, -38, 4, 4, 0xe85a5a);
    px(g, 11, -20, 4, 4, 0xe85a5a);
  }
  return g;
}

function drawBookshelf(g: Graphics, gx: number, gy: number) {
  const wx = 0.7;
  const wy = 2.4;
  const h = 62;
  // against the left wall: shelf spans gy, depth along gx
  box(g, gx, gy, wx, wy, 0, h, faces(0x8a6a4a));
  const fx = gx + wx; // front plane (right face of the box)
  rectX(g, fx, gy + 0.1, gy + wy - 0.1, 4, h - 3, 0x2a2440);
  const bookColors = [
    0xf07878, 0x62d6a5, 0xf6c85f, 0x75a9e8, 0xa58be7, 0xf2f0e8, 0xe4a93e,
  ];
  for (let s = 0; s < 4; s += 1) {
    const z = 5 + s * 14;
    rectX(g, fx, gy + 0.1, gy + wy - 0.1, z, z + 2, 0xc89a62);
    let y = gy + 0.16;
    let k = s * 3;
    while (y < gy + wy - 0.28) {
      const bw = 0.1 + ((k * 7) % 3) * 0.04;
      const bh = 8 + ((k * 5) % 4) * 1.5;
      rectX(
        g,
        fx,
        y,
        y + bw,
        z + 2,
        z + 2 + bh,
        bookColors[k % bookColors.length],
      );
      y += bw + 0.02;
      k += 1;
      if (k % 6 === 0) y += 0.2; // gap
    }
  }
}

function drawServerRack(g: Graphics, gx: number, gy: number) {
  box(g, gx, gy, 0.8, 0.8, 0, 50, faces(0x3a4166));
  const y1 = gy + 0.8;
  for (let i = 0; i < 4; i += 1) {
    const z = 5 + i * 11;
    rectY(g, y1, gx + 0.08, gx + 0.72, z, z + 8, 0x242a48);
    rectY(
      g,
      y1,
      gx + 0.14,
      gx + 0.2,
      z + 3,
      z + 5,
      i % 2 ? 0x62d6a5 : 0xf07878,
    );
    rectY(g, y1, gx + 0.26, gx + 0.32, z + 3, z + 5, 0xf6c85f);
    rectY(g, y1, gx + 0.42, gx + 0.68, z + 3, z + 5, 0x4a5580);
  }
}

function drawFilingCabinet(g: Graphics, gx: number, gy: number) {
  box(g, gx, gy, 0.7, 0.7, 0, 34, faces(CABINET));
  const y1 = gy + 0.7;
  for (let i = 0; i < 2; i += 1) {
    const z = 3 + i * 15;
    rectY(g, y1, gx + 0.05, gx + 0.65, z, z + 13, shade(CABINET, 1.15), true);
    rectY(g, y1, gx + 0.28, gx + 0.42, z + 8, z + 10, 0xdfe6f5);
  }
}

function drawChair(g: Graphics, gx: number, gy: number) {
  // gas lift + star base
  const base = P(gx, gy, 0);
  px(g, base.x - 1, base.y - 10, 3, 10, 0x1f2440);
  px(g, base.x - 9, base.y - 1, 18, 3, 0x1f2440);
  // seat + back (back sits behind the employee)
  box(g, gx - 0.32, gy - 0.32, 0.64, 0.64, 9, 4, faces(0x3f4a7c));
  box(g, gx - 0.34, gy - 0.4, 0.68, 0.1, 13, 26, faces(0x3f4a7c));
}

function drawCooler(g: Graphics, gx: number, gy: number) {
  box(g, gx, gy, 0.7, 0.7, 0, 30, faces(0xd7deee));
  const y1 = gy + 0.7;
  rectY(g, y1, gx + 0.15, gx + 0.55, 10, 15, 0x6c7596); // tap panel
  rectY(g, y1, gx + 0.22, gx + 0.3, 12, 14, 0x75a9e8);
  rectY(g, y1, gx + 0.38, gx + 0.46, 12, 14, 0xf07878);
  // water jug
  const c = P(gx + 0.35, gy + 0.35, 30);
  g.rect(c.x - 7, c.y - 22, 14, 22)
    .fill({ color: 0x9ed0ff, alpha: 0.85 })
    .stroke({ color: INK, width: 2 });
  px(g, c.x - 4, c.y - 19, 3, 10, 0xe8f4ff);
  px(g, c.x - 4, c.y - 25, 8, 3, 0x9ed0ff);
}

function drawSofa(g: Graphics, b: Box) {
  const wx = b.x1 - b.x0;
  const wy = b.y1 - b.y0;
  const base = 0x5c6fc0;
  box(g, b.x0, b.y0, wx, 0.32, 0, 34, faces(shade(base, 0.9))); // back rest
  box(g, b.x0, b.y0 + 0.32, 0.34, wy - 0.32, 0, 22, faces(shade(base, 0.95))); // left arm
  box(
    g,
    b.x1 - 0.34,
    b.y0 + 0.32,
    0.34,
    wy - 0.32,
    0,
    22,
    faces(shade(base, 0.95)),
  ); // right arm
  box(g, b.x0 + 0.34, b.y0 + 0.32, wx - 0.68, wy - 0.32, 0, 13, faces(base)); // seat base
  // two seat cushions + two back cushions
  const cw = (wx - 0.68) / 2;
  for (let i = 0; i < 2; i += 1) {
    const cx = b.x0 + 0.34 + i * cw;
    box(
      g,
      cx + 0.02,
      b.y0 + 0.36,
      cw - 0.04,
      wy - 0.4,
      13,
      5,
      faces(shade(base, 1.12)),
    );
    box(
      g,
      cx + 0.04,
      b.y0 + 0.32,
      cw - 0.08,
      0.16,
      18,
      14,
      faces(shade(base, 1.05)),
      false,
    );
  }
}

function drawCoffeeTable(g: Graphics, b: Box) {
  const wx = b.x1 - b.x0;
  const wy = b.y1 - b.y0;
  for (const [lx, ly] of [
    [b.x0 + 0.06, b.y0 + 0.06],
    [b.x1 - 0.14, b.y0 + 0.06],
    [b.x0 + 0.06, b.y1 - 0.14],
    [b.x1 - 0.14, b.y1 - 0.14],
  ]) {
    box(g, lx, ly, 0.08, 0.08, 0, 9, faces(WOOD_DARK), false);
  }
  box(g, b.x0, b.y0, wx, wy, 9, 3, {
    top: WOOD,
    left: shade(WOOD, 0.82),
    right: WOOD_DARK,
  });
  drawMugAt(g, b.x0 + wx * 0.3, b.y0 + wy * 0.5, 12, 0xf6c85f);
  drawMugAt(g, b.x0 + wx * 0.7, b.y0 + wy * 0.4, 12, 0xf07878);
}

function drawMugAt(
  g: Graphics,
  gx: number,
  gy: number,
  z: number,
  color: number,
) {
  const p = P(gx, gy, z);
  g.rect(p.x - 3, p.y - 6, 6, 6)
    .fill(color)
    .stroke({ color: INK, width: 1 });
  px(g, p.x + 3, p.y - 5, 2, 3, color);
}

function makeFloorLamp(): Graphics {
  const g = new Graphics();
  g.ellipse(0, 2, 8, 3).fill({ color: 0x0b0e1c, alpha: 0.35 });
  g.circle(0, -52, 22).fill({ color: 0xf6d878, alpha: 0.1 });
  px(g, -5, -2, 10, 3, 0x2a3050);
  px(g, -1, -44, 3, 42, 0x9298b5);
  px(g, -9, -56, 18, 12, INK);
  px(g, -8, -55, 16, 10, 0xf6d878);
  px(g, -8, -55, 5, 10, 0xfff0b0);
  return g;
}

type Screen = { x: number; y: number };

/** A desk monitor. Returns the screen point where a blinking text cursor should go. */
function drawMonitor(
  g: Graphics,
  gx: number,
  gy: number,
  screen: number,
  accent: number,
): Screen {
  // screen glow spilling onto the desk
  quad(
    g,
    [
      P(gx - 0.3, gy + 0.1, 25.2),
      P(gx + 0.3, gy + 0.1, 25.2),
      P(gx + 0.4, gy + 0.72, 25.2),
      P(gx - 0.4, gy + 0.72, 25.2),
    ],
    accent,
    false,
    0.13,
  );
  box(g, gx - 0.08, gy - 0.05, 0.16, 0.1, 24, 3, faces(0x2a3050), false);
  const x0 = gx - 0.32;
  const y0 = gy - 0.05;
  box(g, x0, y0, 0.64, 0.1, 27, 14, faces(0x262c4c));
  const y1 = y0 + 0.1;
  rectY(g, y1, x0 + 0.05, x0 + 0.59, 29, 39, screen);
  rectY(g, y1, x0 + 0.1, x0 + 0.42, 35, 37, accent);
  rectY(g, y1, x0 + 0.1, x0 + 0.5, 32, 34, shade(accent, 0.7));
  rectY(g, y1, x0 + 0.1, x0 + 0.3, 29.8, 31.5, shade(accent, 0.5));
  const c = P(x0 + 0.34, y1, 30);
  return { x: c.x, y: c.y };
}

function drawKeyboard(g: Graphics, gx: number, gy: number) {
  box(g, gx - 0.3, gy, 0.6, 0.22, 24, 1.5, faces(0x2a3050), false);
  const p = P(gx, gy + 0.11, 25.5);
  px(g, p.x - 6, p.y - 1, 12, 1, 0x6e78a8);
}

function drawMug(g: Graphics, gx: number, gy: number, color: number) {
  const p = P(gx, gy, 24);
  g.rect(p.x - 3, p.y - 6, 6, 6)
    .fill(color)
    .stroke({ color: INK, width: 1 });
  px(g, p.x + 3, p.y - 5, 2, 3, color);
}

function drawPapers(g: Graphics, gx: number, gy: number) {
  quad(
    g,
    [
      P(gx, gy, 24.2),
      P(gx + 0.4, gy, 24.2),
      P(gx + 0.4, gy + 0.3, 24.2),
      P(gx, gy + 0.3, 24.2),
    ],
    0xf2f0e8,
    false,
  );
  quad(
    g,
    [
      P(gx + 0.1, gy + 0.1, 24.5),
      P(gx + 0.5, gy + 0.1, 24.5),
      P(gx + 0.5, gy + 0.4, 24.5),
      P(gx + 0.1, gy + 0.4, 24.5),
    ],
    0xdfe6f5,
    false,
  );
}

type StationDef = {
  id: DepartmentId;
  label: string;
  number: string;
  color: number;
  /** back corner of the desk on the grid */
  x0: number;
  y0: number;
  wx: number;
  wy: number;
};

/**
 * Desk placement is designed in SCREEN space (the "five on a dice" pattern), then converted to
 * grid units: HQ in the middle of the rug, the four departments one column left/right of it,
 * a row above and a row below. Columns are 110px from the centre line, rows 56px from HQ, so no
 * employee's head ever lands on a neighbour's desk. Positions are the desks' back corners.
 */
export const STATIONS: StationDef[] = [
  {
    id: "command",
    label: "HEADQUARTERS",
    number: "TM",
    color: 0xf6c85f,
    x0: 5.3,
    y0: 6.4,
    wx: 3.4,
    wy: 1.3,
  },
  {
    id: "bugs",
    label: "BUG LAB",
    number: "01",
    color: 0xf07878,
    x0: 1.1,
    y0: 6.4,
    wx: 2.6,
    wy: 1.2,
  },
  {
    id: "ideas",
    label: "IDEA LAB",
    number: "02",
    color: 0xa58be7,
    x0: 5.7,
    y0: 1.8,
    wx: 2.6,
    wy: 1.2,
  },
  {
    id: "launch",
    label: "LAUNCH",
    number: "03",
    color: 0x75a9e8,
    x0: 5.8,
    y0: 11.1,
    wx: 2.6,
    wy: 1.2,
  },
  {
    id: "community",
    label: "COMMUNITY",
    number: "04",
    color: 0x62d6a5,
    x0: 10.4,
    y0: 6.5,
    wx: 2.6,
    wy: 1.2,
  },
];

const seatOf = (d: StationDef) => ({ gx: d.x0 + d.wx / 2, gy: d.y0 - 0.5 });

/** Wooden desk with cabinets at both ends. */
function drawDeskBody(g: Graphics, d: StationDef) {
  const { x0, y0, wx, wy } = d;
  // dark gap under the desk
  box(
    g,
    x0 + 0.05,
    y0 + 0.05,
    wx - 0.1,
    wy - 0.1,
    0,
    21,
    faces(0x2f2946),
    false,
  );
  // cabinets at each end
  for (const cx of [x0 + 0.05, x0 + wx - 0.75]) {
    box(g, cx, y0 + 0.05, 0.7, wy - 0.1, 0, 21, faces(CABINET));
    const y1 = y0 + wy - 0.05;
    for (let i = 0; i < 2; i += 1) {
      const z = 2 + i * 9.5;
      rectY(g, y1, cx + 0.06, cx + 0.64, z, z + 8, shade(CABINET, 1.18), true);
      rectY(g, y1, cx + 0.28, cx + 0.42, z + 3.5, z + 5, 0xdfe6f5);
    }
  }
  // top slab (the HQ desk is dark walnut with a gold trim; the rest are light oak)
  const hq = d.id === "command";
  const wood = hq ? WALNUT : WOOD;
  const woodDark = hq ? shade(WALNUT, 0.72) : WOOD_DARK;
  box(g, x0, y0, wx, wy, 21, 4, {
    top: wood,
    left: shade(wood, 0.82),
    right: woodDark,
  });
  // lit lip on the front edge + a few grain lines so the top is not one flat colour
  rectY(g, y1(d), x0 + 0.03, x0 + wx - 0.03, 24, 25, shade(wood, 1.22));
  rectX(g, x0 + wx, y0 + 0.03, y1(d) - 0.03, 24, 25, shade(woodDark, 1.18));
  for (const k of [0.3, 0.62]) {
    const gy = y0 + wy * k;
    quad(
      g,
      [
        P(x0 + 0.2, gy, 25),
        P(x0 + wx - 0.2, gy, 25),
        P(x0 + wx - 0.2, gy + 0.045, 25),
        P(x0 + 0.2, gy + 0.045, 25),
      ],
      shade(wood, 0.93),
      false,
    );
  }
  if (hq) rectY(g, y1(d), x0 + 0.03, x0 + wx - 0.03, 21.5, 22.7, 0xf6c85f);
}

const y1 = (d: StationDef) => d.y0 + d.wy;

/** Department-specific desk dressing. Returns screen points for blinking cursors. */
function drawDeskProps(g: Graphics, d: StationDef): Screen[] {
  const { x0, y0, wx, wy } = d;
  const cursors: Screen[] = [];
  const mx = y0 + 0.4; // monitors stand toward the back of the desk
  const left = x0 + 0.95;
  const right = x0 + wx - 0.95;
  const mid = x0 + wx / 2;
  const front = y0 + wy * 0.75;

  switch (d.id) {
    case "command": {
      cursors.push(drawMonitor(g, left, mx, 0x24315f, 0xf6c85f));
      cursors.push(drawMonitor(g, right, mx, 0x24315f, 0x62d6a5));
      drawKeyboard(g, mid, front);
      // trophy
      const p = P(mid + 0.95, front - 0.1, 24);
      px(g, p.x - 4, p.y - 3, 8, 3, 0xaa7a24);
      px(g, p.x - 1, p.y - 8, 3, 5, 0xe4a93e);
      px(g, p.x - 5, p.y - 15, 10, 7, 0xf6c85f);
      px(g, p.x - 3, p.y - 14, 2, 4, 0xfff0b0);
      drawPapers(g, left - 0.5, front - 0.15);
      break;
    }
    case "bugs": {
      cursors.push(drawMonitor(g, left, mx, 0x3a2038, 0xf07878));
      cursors.push(drawMonitor(g, right, mx, 0x2a2540, 0x62d6a5));
      drawKeyboard(g, mid, front);
      drawMug(g, left - 0.5, front, 0xf07878);
      // pixel bug figurine
      const p = P(mid + 0.95, front - 0.1, 24);
      px(g, p.x - 5, p.y - 7, 10, 6, 0x2a2036);
      px(g, p.x - 8, p.y - 6, 3, 2, 0x2a2036);
      px(g, p.x + 5, p.y - 6, 3, 2, 0x2a2036);
      px(g, p.x - 8, p.y - 3, 3, 2, 0x2a2036);
      px(g, p.x + 5, p.y - 3, 3, 2, 0x2a2036);
      px(g, p.x - 3, p.y - 5, 2, 2, 0xf07878);
      px(g, p.x + 1, p.y - 5, 2, 2, 0xf07878);
      break;
    }
    case "ideas": {
      cursors.push(drawMonitor(g, left, mx, 0x2f2a58, 0xa58be7));
      cursors.push(drawMonitor(g, right, mx, 0x2f2a58, 0xf6d878));
      drawKeyboard(g, mid, front);
      // desk lamp with glow
      const p = P(mid + 0.95, front - 0.1, 24);
      g.circle(p.x, p.y - 18, 14).fill({ color: 0xf6d878, alpha: 0.18 });
      px(g, p.x - 4, p.y - 2, 8, 2, 0x3a4166);
      px(g, p.x - 1, p.y - 14, 2, 12, 0x9298b5);
      px(g, p.x - 6, p.y - 20, 12, 7, 0xf6d878);
      px(g, p.x - 4, p.y - 19, 3, 2, 0xffffff);
      // sticky notes
      const n = P(left - 0.55, front - 0.1, 24);
      px(g, n.x - 5, n.y - 5, 6, 6, 0xffe08a);
      px(g, n.x + 2, n.y - 7, 6, 6, 0xff9fb8);
      break;
    }
    case "launch": {
      cursors.push(drawMonitor(g, left, mx, 0x1f3a66, 0x75a9e8));
      cursors.push(drawMonitor(g, right, mx, 0x1f3a66, 0xf6c85f));
      drawKeyboard(g, mid, front);
      // tiny rocket model
      const p = P(mid + 0.95, front - 0.1, 24);
      px(g, p.x - 5, p.y - 4, 10, 3, 0xaab0c8);
      px(g, p.x - 2, p.y - 18, 4, 14, 0xf2f0e8);
      px(g, p.x - 1, p.y - 22, 2, 4, 0xf07878);
      px(g, p.x - 5, p.y - 8, 3, 5, 0xf07878);
      px(g, p.x + 2, p.y - 8, 3, 5, 0xf07878);
      px(g, p.x - 1, p.y - 14, 2, 2, 0x75a9e8);
      drawMug(g, left - 0.5, front, 0x75a9e8);
      break;
    }
    default: {
      cursors.push(drawMonitor(g, left, mx, 0x1f4a48, 0x62d6a5));
      cursors.push(drawMonitor(g, right, mx, 0x1f4a48, 0xf2f0e8));
      drawKeyboard(g, mid, front);
      // headset
      const p = P(mid + 0.95, front - 0.1, 24);
      px(g, p.x - 7, p.y - 10, 2, 8, 0x2a3050);
      px(g, p.x + 5, p.y - 10, 2, 8, 0x2a3050);
      px(g, p.x - 6, p.y - 13, 12, 3, 0x2a3050);
      px(g, p.x - 8, p.y - 8, 4, 6, 0x62d6a5);
      px(g, p.x + 4, p.y - 8, 4, 6, 0x62d6a5);
      // chat bubble sticker
      const b = P(left - 0.55, front - 0.1, 24);
      px(g, b.x - 6, b.y - 10, 12, 8, 0xf2f0e8);
      px(g, b.x - 5, b.y - 2, 3, 3, 0xf2f0e8);
      px(g, b.x - 4, b.y - 7, 2, 2, INK);
      px(g, b.x - 1, b.y - 7, 2, 2, INK);
      px(g, b.x + 2, b.y - 7, 2, 2, INK);
      break;
    }
  }
  // department nameplate (tent card): every desk reads at a glance
  const np = P(mid + 0.66, y0 + wy - 0.12, 25);
  px(g, np.x - 7, np.y - 8, 14, 7, INK);
  px(g, np.x - 6, np.y - 7, 12, 5, d.color);
  px(g, np.x - 6, np.y - 4, 12, 2, shade(d.color, 0.72));
  px(g, np.x - 4, np.y - 6, 5, 1, 0xffffff);
  return cursors;
}

/* ------------------------------------------------------------------ */
/* Walkable floor (grid of nodes every half tile, BFS routing)         */
/* ------------------------------------------------------------------ */
type GridPt = { gx: number; gy: number };
type Rect = [number, number, number, number]; // x0, y0, x1, y1 in grid units (inclusive)

const NAV_STEP = 0.5;
const NAV_MIN = 0.5;
const NAV_COUNT = Math.round((GRID - 1) / NAV_STEP) + 1;

const OBSTACLES: Rect[] = [
  // desks (with a margin so people do not clip the corners) + the chair strip behind them
  ...STATIONS.flatMap((d): Rect[] => {
    const seat = seatOf(d);
    return [
      [d.x0 - 0.3, d.y0 - 0.3, d.x0 + d.wx + 0.3, d.y0 + d.wy + 0.3],
      [seat.gx - 0.5, seat.gy - 0.5, seat.gx + 0.5, seat.gy + 0.5],
    ];
  }),
  [-0.1, 9.9, 1.0, 13.2], // bookshelf
  [0.1, 2.0, 1.4, 3.4], // server rack
  [12.5, 0, 13.8, 1.2], // filing cabinet
  [11.3, 0, 12.3, 1.0], // water cooler
  [0.2, 0.2, 1.2, 1.2], // corner plant
  [12.8, 2.8, 13.8, 4.0], // plant
  [0.2, 8.5, 1.2, 9.5], // plant
  [3.5, 12.1, 4.5, 13.2], // plant
  [12.8, 9.1, 13.8, 10.1], // plant
  [10.9, 11.5, 13.3, 12.7], // sofa
  [11.4, 12.7, 12.8, 13.6], // coffee table
  [13.35, 11.3, 13.9, 12.0], // floor lamp
];

const COOLER_AT = { gx: 11.4, gy: 0.2 };

/** Footprints (grid units) of the big furniture. Used for shadows, draw order and the tests. */
type Box = { x0: number; y0: number; x1: number; y1: number };
const SHELF_BOX: Box = { x0: 0.05, y0: 10.4, x1: 0.75, y1: 12.8 };
const RACK_BOX: Box = { x0: 0.3, y0: 2.3, x1: 1.1, y1: 3.1 };
const CABINET_BOX: Box = { x0: 12.8, y0: 0.2, x1: 13.5, y1: 0.9 };
const COOLER_BOX: Box = {
  x0: COOLER_AT.gx + 0.05,
  y0: COOLER_AT.gy + 0.1,
  x1: COOLER_AT.gx + 0.75,
  y1: COOLER_AT.gy + 0.8,
};
const SOFA_BOX: Box = { x0: 11.0, y0: 11.6, x1: 13.2, y1: 12.55 };
const TABLE_BOX: Box = { x0: 11.5, y0: 12.8, x1: 12.7, y1: 13.4 };
const PROP_BOXES: Box[] = [
  SHELF_BOX,
  RACK_BOX,
  CABINET_BOX,
  COOLER_BOX,
  SOFA_BOX,
  TABLE_BOX,
];

function isBlocked(x: number, y: number, exempt: GridPt[]) {
  for (const e of exempt) {
    if (Math.hypot(x - e.gx, y - e.gy) < 0.95) return false;
  }
  return OBSTACLES.some(
    (r) => x >= r[0] && x <= r[2] && y >= r[1] && y <= r[3],
  );
}

const snapNode = (v: number) =>
  Math.min(NAV_COUNT - 1, Math.max(0, Math.round((v - NAV_MIN) / NAV_STEP)));

/** Shortest route (8-way BFS, no corner cutting). Returns grid waypoints, or null. */
function findPath(from: GridPt, to: GridPt): GridPt[] | null {
  // Only an endpoint that itself sits on a blocked cell (a seat, tucked behind its desk) gets an
  // exemption bubble so the walker can get out. Free endpoints must not: the bubble let routes
  // cut across the corner of a desk.
  const exempt: GridPt[] = [];
  if (isBlocked(from.gx, from.gy, [])) exempt.push(from);
  if (isBlocked(to.gx, to.gy, [])) exempt.push(to);
  const free = (i: number, j: number) =>
    i >= 0 &&
    j >= 0 &&
    i < NAV_COUNT &&
    j < NAV_COUNT &&
    !isBlocked(NAV_MIN + i * NAV_STEP, NAV_MIN + j * NAV_STEP, exempt);

  const si = snapNode(from.gx);
  const sj = snapNode(from.gy);
  const ti = snapNode(to.gx);
  const tj = snapNode(to.gy);
  if (!free(ti, tj)) return null;

  const prev = new Int32Array(NAV_COUNT * NAV_COUNT).fill(-2);
  const queue: number[] = [sj * NAV_COUNT + si];
  prev[sj * NAV_COUNT + si] = -1;
  for (let head = 0; head < queue.length; head += 1) {
    const cur = queue[head];
    const ci = cur % NAV_COUNT;
    const cj = Math.floor(cur / NAV_COUNT);
    if (ci === ti && cj === tj) break;
    for (let di = -1; di <= 1; di += 1) {
      for (let dj = -1; dj <= 1; dj += 1) {
        if (di === 0 && dj === 0) continue;
        const ni = ci + di;
        const nj = cj + dj;
        if (!free(ni, nj)) continue;
        if (di !== 0 && dj !== 0 && (!free(ci + di, cj) || !free(ci, cj + dj)))
          continue;
        const idx = nj * NAV_COUNT + ni;
        if (prev[idx] !== -2) continue;
        prev[idx] = cur;
        queue.push(idx);
      }
    }
  }
  const goal = tj * NAV_COUNT + ti;
  if (prev[goal] === -2) return null;

  const nodes: GridPt[] = [];
  for (let cur = goal; cur !== -1; cur = prev[cur]) {
    nodes.push({
      gx: NAV_MIN + (cur % NAV_COUNT) * NAV_STEP,
      gy: NAV_MIN + Math.floor(cur / NAV_COUNT) * NAV_STEP,
    });
  }
  nodes.reverse();

  // exact start/end + drop nodes that sit on a straight line
  const route: GridPt[] = [from, ...nodes, to];
  return route.filter((pt, i) => {
    if (i === 0 || i === route.length - 1) return true;
    const a = route[i - 1];
    const b = route[i + 1];
    return !(
      Math.abs(
        (pt.gx - a.gx) * (b.gy - pt.gy) - (pt.gy - a.gy) * (b.gx - pt.gx),
      ) < 1e-6
    );
  });
}

/* ------------------------------------------------------------------ */
/* Speech / thought bubbles                                            */
/* ------------------------------------------------------------------ */
type BubbleKind = "talk" | "coffee" | "note" | "book" | "look";

type Bubble = {
  root: Container;
  bg: Graphics;
  dots: Graphics[];
  kind: BubbleKind | null;
};

function makeBubble(): Bubble {
  const root = new Container();
  root.position.set(0, -76);
  root.visible = false;
  root.eventMode = "none";
  const bg = new Graphics();
  root.addChild(bg);
  const dots = [-7, 0, 7].map((x) => {
    const d = new Graphics();
    d.rect(x - 1, -9, 3, 3).fill(INK);
    d.visible = false;
    root.addChild(d);
    return d;
  });
  return { root, bg, dots, kind: null };
}

function setBubble(b: Bubble, kind: BubbleKind | null) {
  if (b.kind === kind) return;
  b.kind = kind;
  b.root.visible = kind !== null;
  b.bg.clear();
  b.dots.forEach((d) => {
    d.visible = false;
  });
  if (!kind) return;
  const g = b.bg;
  g.poly([-4, 1, 4, 1, 0, 7]).fill(0xffffff).stroke({ color: INK, width: 2 });
  g.rect(-14, -17, 28, 19).fill(0xffffff).stroke({ color: INK, width: 2 });
  g.rect(-4, 0, 8, 2).fill(0xffffff);
  if (kind === "coffee") {
    px(g, -6, -10, 9, 7, 0x8a5a3a);
    px(g, 3, -9, 3, 4, 0x8a5a3a);
    px(g, -4, -14, 1, 3, 0xaab0c8);
    px(g, 0, -14, 1, 3, 0xaab0c8);
  } else if (kind === "note") {
    px(g, -6, -13, 12, 11, 0xffe08a);
    px(g, -4, -10, 8, 1, INK);
    px(g, -4, -7, 6, 1, INK);
    px(g, -4, -4, 7, 1, INK);
  } else if (kind === "book") {
    px(g, -7, -13, 14, 11, 0xc94f65);
    px(g, -5, -11, 11, 8, 0xf2f0e8);
    px(g, -1, -11, 1, 8, 0xc9c3b2);
  } else if (kind === "look") {
    px(g, -1, -14, 3, 8, INK);
    px(g, -1, -4, 3, 3, INK);
  }
}

/* ------------------------------------------------------------------ */
/* Stations (one clickable workstation per department)                 */
/* ------------------------------------------------------------------ */
export type StationView = {
  def: StationDef;
  root: Container;
  art: Container;
  ring: Graphics;
  sign: Graphics;
  label: Text;
  cursors: Graphics[];
  hovered: boolean;
  /** true while the pointer is over the (walking) employee instead of the desk */
  hoverAgent: boolean;
  /** where the name tag floats when the employee is at the desk */
  tag: { x: number; y: number };
  /** where the seated employee's container goes */
  seatPt: { x: number; y: number };
};

function makeStation(
  d: StationDef,
  onSelect: () => void,
  onEmployee: () => void,
  onHover: (view: StationView, hovered: boolean) => void,
): { view: StationView; character: PixelEmployeeCharacter } {
  const root = new Container();
  root.label = `${d.id}-station`;
  root.eventMode = "static";
  root.cursor = "pointer";
  root.zIndex = P(d.x0 + d.wx, d.y0 + d.wy).y;

  // Silhouette hit area: the desk + seated employee
  const x1 = d.x0 + d.wx;
  const y1 = d.y0 + d.wy;
  const seat = seatOf(d);
  const seatPt = P(seat.gx, seat.gy, SEAT_LIFT);
  const tagY = seatPt.y - 92; // name tag floats above the employee (and their bubble)
  root.hitArea = new Polygon(
    flat([
      { x: seatPt.x - 24, y: seatPt.y - 62 },
      { x: seatPt.x + 24, y: seatPt.y - 62 },
      P(x1, d.y0, 0),
      P(x1, y1, 0),
      P(d.x0, y1, 0),
      P(d.x0, d.y0, 0),
    ]),
  );

  // Floor highlight (selection / hover)
  const ring = new Graphics();
  ring
    .poly(
      flat([
        P(d.x0 - 0.5, d.y0 - 1.2),
        P(x1 + 0.5, d.y0 - 1.2),
        P(x1 + 0.5, y1 + 0.5),
        P(d.x0 - 0.5, y1 + 0.5),
      ]),
    )
    .fill({ color: d.color, alpha: 0.16 })
    .stroke({ color: d.color, width: 3 });
  ring.visible = false;
  ring.eventMode = "none";
  root.addChild(ring);

  const art = new Container();
  art.eventMode = "passive";
  root.addChild(art);

  // 1) chair (behind everything)
  const chair = new Graphics();
  chair.eventMode = "none";
  drawChair(chair, seat.gx, seat.gy);
  art.addChild(chair);

  // 2) the employee (starts seated; may get up and walk around)
  const character = createPixelEmployee(d.id, { seated: true });
  character.container.position.set(seatPt.x, seatPt.y);
  character.container.on(
    "pointertap",
    (event: { stopPropagation: () => void }) => {
      event.stopPropagation();
      onEmployee();
    },
  );
  art.addChild(character.container);

  // 3) desk + monitors (in front of the employee's lower body)
  const desk = new Graphics();
  desk.eventMode = "none";
  drawDeskBody(desk, d);
  const cursorPoints = drawDeskProps(desk, d);
  art.addChild(desk);

  const cursors = cursorPoints.map((pt) => {
    const c = new Graphics();
    c.rect(0, 0, 3, 2).fill(0xffffff);
    c.position.set(Math.round(pt.x), Math.round(pt.y));
    c.eventMode = "none";
    art.addChild(c);
    return c;
  });

  // Name tag (only shown on hover)
  const label = new Text({
    text: d.id === "command" ? d.label : `${d.number} ${d.label}`,
    style: { fontFamily: FONT, fontSize: 8, fill: 0xf2f0e8 },
  });
  label.anchor.set(0.5);
  label.position.set(seatPt.x, tagY);
  label.eventMode = "none";
  const plateWidth = Math.ceil(label.width) + 14;
  const plate = new Graphics();
  plate.rect(-plateWidth / 2, -8, plateWidth, 16).fill(0xffffff);
  plate.position.set(seatPt.x, tagY);
  plate.tint = INK;
  plate.eventMode = "none";
  plate.visible = false;
  label.visible = false;
  root.addChild(plate, label);

  const view: StationView = {
    def: d,
    root,
    art,
    ring,
    sign: plate,
    label,
    cursors,
    hovered: false,
    hoverAgent: false,
    tag: { x: seatPt.x, y: tagY },
    seatPt: { x: seatPt.x, y: seatPt.y },
  };
  root.on("pointerover", () => onHover(view, true));
  root.on("pointerout", () => onHover(view, false));
  root.on("pointertap", onSelect);
  return { view, character };
}

/* ------------------------------------------------------------------ */
/* Employees wandering around the office                               */
/* ------------------------------------------------------------------ */
type Trip = { kind: BubbleKind; at: GridPt; guest?: string };

type Agent = {
  id: string;
  def: StationDef;
  view: StationView;
  character: PixelEmployeeCharacter;
  bubble: Bubble;
  state: "seated" | "walking" | "acting" | "returning";
  /** seconds until the next state change */
  timer: number;
  path: GridPt[];
  pos: GridPt;
  trip: Trip | null;
  /** id of the colleague currently visiting this desk */
  hosting: string | null;
  walkClock: number;
  facing: 1 | -1;
  phase: number;
};

const WALK_SPEED = 1.7; // tiles per second
const MAX_AWAY = 2; // never let more than this many desks sit empty at once

const POINTS_OF_INTEREST: Array<{ kind: BubbleKind; at: GridPt }> = [
  { kind: "note", at: { gx: 8.9, gy: 1.0 } }, // kanban board (right end, clear of the Idea Lab desk)
  { kind: "look", at: { gx: 2.5, gy: 1.5 } }, // window
  { kind: "coffee", at: { gx: 10.4, gy: 13.0 } }, // lounge coffee table
  { kind: "book", at: { gx: 1.5, gy: 11.4 } }, // bookshelf
  { kind: "coffee", at: { gx: COOLER_AT.gx + 0.4, gy: COOLER_AT.gy + 1.3 } }, // water cooler
];

/** A free spot next to a colleague's desk where a visitor can stand and chat. */
function visitSpot(d: StationDef): GridPt | null {
  const mid = d.y0 + 0.5;
  const candidates: GridPt[] = [
    { gx: d.x0 + d.wx + 0.8, gy: mid },
    { gx: d.x0 - 0.8, gy: mid },
    { gx: d.x0 + d.wx / 2, gy: d.y0 + d.wy + 0.9 },
  ];
  for (const c of candidates) {
    const pt = {
      gx: NAV_MIN + snapNode(c.gx) * NAV_STEP,
      gy: NAV_MIN + snapNode(c.gy) * NAV_STEP,
    };
    if (!isBlocked(pt.gx, pt.gy, [])) return pt;
  }
  return null;
}

/* ------------------------------------------------------------------ */
/* Whole scene                                                         */
/* ------------------------------------------------------------------ */
export type OfficeScene = {
  world: Container;
  /** Re-apply selection / hover styling (cheap; touches a few display objects). */
  applyState: () => void;
  /** Advance the idle animation. */
  update: (seconds: number) => void;
};

type SceneHandlers = {
  onSelect: (id: string) => void;
  onEmployeeSelect: (id: string) => void;
  getActive: () => string;
  /** Random source in [0, 1). Defaults to Math.random (tests pass a seeded one). */
  random?: () => number;
};

export function buildOfficeScene(handlers: SceneHandlers): OfficeScene {
  const rand = handlers.random ?? Math.random;
  const world = new Container();

  const shell = new Graphics();
  shell.eventMode = "none";
  drawFloor(shell);
  drawFloorDecor(shell);
  drawBackWalls(shell);
  world.addChild(shell);

  const entities = new Container();
  entities.sortableChildren = true;
  world.addChild(entities);

  // Furniture + decoration, depth-sorted with the workstations
  const addProp = (g: Graphics, zIndex: number) => {
    g.eventMode = "none";
    g.zIndex = zIndex;
    entities.addChild(g);
  };

  const shelf = new Graphics();
  drawBookshelf(shelf, SHELF_BOX.x0, SHELF_BOX.y0);
  addProp(shelf, P(SHELF_BOX.x1, SHELF_BOX.y1).y);

  const rack = new Graphics();
  drawServerRack(rack, 0.3, 2.3);
  addProp(rack, P(1.1, 3.1).y);

  const cabinet = new Graphics();
  drawFilingCabinet(cabinet, CABINET_BOX.x0, CABINET_BOX.y0);
  addProp(cabinet, P(CABINET_BOX.x1, CABINET_BOX.y1).y);

  const cooler = new Graphics();
  drawCooler(cooler, COOLER_AT.gx + 0.05, COOLER_AT.gy + 0.1);
  addProp(cooler, P(COOLER_AT.gx + 0.75, COOLER_AT.gy + 0.8).y);

  const sofa = new Graphics();
  drawSofa(sofa, SOFA_BOX);
  addProp(sofa, P(SOFA_BOX.x1, SOFA_BOX.y1).y);

  const table = new Graphics();
  drawCoffeeTable(table, TABLE_BOX);
  addProp(table, P(TABLE_BOX.x1, TABLE_BOX.y1).y);

  const lamp = makeFloorLamp();
  const lp = P(13.4, 11.6);
  lamp.position.set(lp.x, lp.y);
  addProp(lamp, lp.y);

  const plants: Array<[number, number, boolean]> = [
    [0.7, 0.7, false],
    [13.3, 3.4, true],
    [0.7, 9.0, false],
    [4.0, 12.6, true],
    [13.3, 9.6, false],
  ];
  plants.forEach(([gx, gy, berries]) => {
    const plant = makePlant(berries);
    const p = P(gx, gy);
    plant.position.set(p.x, p.y);
    addProp(plant, p.y);
  });

  const views = new Map<string, StationView>();
  const agents = new Map<string, Agent>();

  // Everything a walker can pass in front of or behind, with its draw order key.
  type Solid = Box & { z: number };
  const solids: Solid[] = PROP_BOXES.map((b) => ({ ...b, z: P(b.x1, b.y1).y }));

  const applyState = () => {
    const active = handlers.getActive();
    views.forEach((view, id) => {
      const isActive = id === active;
      const hot = view.hovered;
      view.art.y = hot && !view.hoverAgent ? -2 : 0; // whole-pixel lift keeps pixels crisp
      view.ring.visible = isActive || hot;
      view.ring.alpha = 1;
      view.root.alpha = isActive || hot ? 1 : 0.92;
      view.sign.visible = hot;
      view.label.visible = hot;
      view.sign.tint = isActive ? view.def.color : INK;
      view.label.style.fill = isActive ? INK : 0xf2f0e8;
    });
    agents.forEach((agent, id) => {
      agent.character.container.alpha = id === active ? 1 : 0.85;
    });
  };

  STATIONS.forEach((def, index) => {
    const { view, character } = makeStation(
      def,
      () => handlers.onSelect(def.id),
      () => handlers.onEmployeeSelect(def.id),
      (v, hovered) => {
        v.hovered = hovered;
        if (!hovered) v.hoverAgent = false;
        applyState();
      },
    );
    views.set(def.id, view);
    entities.addChild(view.root);
    solids.push({
      x0: def.x0,
      y0: def.y0,
      x1: def.x0 + def.wx,
      y1: def.y0 + def.wy,
      z: view.root.zIndex,
    });

    const bubble = makeBubble();
    character.container.addChild(bubble.root);

    const agent: Agent = {
      id: def.id,
      def,
      view,
      character,
      bubble,
      state: "seated",
      timer: 3 + index * 2.6 + rand() * 3,
      path: [],
      pos: { gx: seatOf(def).gx, gy: seatOf(def).gy },
      trip: null,
      hosting: null,
      walkClock: 0,
      facing: 1,
      phase: index * 1.3,
    };
    agents.set(def.id, agent);

    // Hovering a walking employee shows their name tag above them
    character.container.on("pointerover", () => {
      if (agent.state === "seated") return;
      view.hovered = true;
      view.hoverAgent = true;
      applyState();
    });
    character.container.on("pointerout", () => {
      if (!view.hoverAgent) return;
      view.hovered = false;
      view.hoverAgent = false;
      applyState();
    });
  });
  applyState();

  /* ---- trip logic ---- */
  const awayCount = () => {
    let n = 0;
    agents.forEach((a) => {
      if (a.state !== "seated") n += 1;
    });
    return n;
  };

  const placeOnFloor = (a: Agent) => {
    const p = P(a.pos.gx, a.pos.gy);
    a.character.container.position.set(Math.round(p.x), Math.round(p.y));
    // Draw order. A big box cannot be sorted by one corner, so a walker is compared with each box
    // using the isometric rule: in front if further right (gx) or further forward (gy) than the
    // box, behind if further left or further back. Without this, someone standing in front-left of
    // a desk was drawn BEHIND it.
    let z = Math.round(p.y);
    const { gx, gy } = a.pos;
    for (const s of solids) {
      if (
        gx < s.x0 - 2.5 ||
        gx > s.x1 + 2.5 ||
        gy < s.y0 - 2.5 ||
        gy > s.y1 + 2.5
      )
        continue;
      const front = gx >= s.x1 || gy >= s.y1;
      const behind = gx <= s.x0 || gy <= s.y0;
      if (front && !behind) z = Math.max(z, s.z + 0.5);
      else if (behind && !front) z = Math.min(z, s.z - 0.5);
    }
    a.character.container.zIndex = z;
  };

  const standUp = (a: Agent) => {
    a.character.setSeated(false);
    entities.addChild(a.character.container); // reparent: walking people sort with the furniture
    a.walkClock = 0;
    placeOnFloor(a);
  };

  const sitDown = (a: Agent) => {
    const seat = seatOf(a.def);
    a.pos = { gx: seat.gx, gy: seat.gy };
    a.character.setSeated(true);
    a.view.art.addChildAt(a.character.container, 1); // between chair and desk
    a.character.container.position.set(a.view.seatPt.x, a.view.seatPt.y);
    a.character.container.zIndex = 0;
    a.character.body.scale.x = 1;
    a.character.body.y = EMPLOYEE_BODY_REST_Y;
    a.state = "seated";
    a.trip = null;
    a.timer = 9 + rand() * 10;
  };

  /** Pick somewhere to go and start walking. Returns false if nothing is reachable. */
  const startTrip = (a: Agent): boolean => {
    const seat = seatOf(a.def);
    const options: Trip[] = POINTS_OF_INTEREST.map((p) => ({
      kind: p.kind,
      at: p.at,
    }));
    agents.forEach((other) => {
      if (other === a || other.state !== "seated" || other.hosting) return;
      const spot = visitSpot(other.def);
      if (spot) options.push({ kind: "talk", at: spot, guest: other.id });
    });
    // shuffle, then take the first one that has a route
    for (let i = options.length - 1; i > 0; i -= 1) {
      const j = Math.floor(rand() * (i + 1));
      [options[i], options[j]] = [options[j], options[i]];
    }
    for (const trip of options) {
      const route = findPath({ gx: seat.gx, gy: seat.gy }, trip.at);
      if (!route) continue;
      a.trip = trip;
      a.path = route.slice(1);
      a.pos = { gx: seat.gx, gy: seat.gy };
      a.state = "walking";
      if (trip.guest) {
        const host = agents.get(trip.guest);
        if (host) host.hosting = a.id;
      }
      standUp(a);
      return true;
    }
    return false;
  };

  const startReturn = (a: Agent) => {
    const seat = seatOf(a.def);
    setBubble(a.bubble, null);
    if (a.trip?.guest) {
      const host = agents.get(a.trip.guest);
      if (host) {
        setBubble(host.bubble, null);
        host.hosting = null;
        host.timer = Math.max(host.timer, 4 + rand() * 4);
      }
    }
    const route = findPath(a.pos, { gx: seat.gx, gy: seat.gy });
    a.path = route ? route.slice(1) : [{ gx: seat.gx, gy: seat.gy }];
    a.state = "returning";
  };

  /** Move along the path; returns true when the end has been reached. */
  const walk = (a: Agent, dt: number): boolean => {
    let budget = WALK_SPEED * dt;
    while (budget > 0 && a.path.length > 0) {
      const next = a.path[0];
      const dx = next.gx - a.pos.gx;
      const dy = next.gy - a.pos.gy;
      const dist = Math.hypot(dx, dy);
      const screenDx = (dx - dy) * HW;
      if (Math.abs(screenDx) > 0.01) a.facing = screenDx > 0 ? 1 : -1;
      if (dist <= budget) {
        a.pos = { gx: next.gx, gy: next.gy };
        budget -= dist;
        a.path.shift();
      } else {
        a.pos = {
          gx: a.pos.gx + (dx / dist) * budget,
          gy: a.pos.gy + (dy / dist) * budget,
        };
        budget = 0;
      }
    }
    placeOnFloor(a);
    return a.path.length === 0;
  };

  let lastSeconds = 0;

  const update = (seconds: number) => {
    const dt = Math.min(0.1, Math.max(0, seconds - lastSeconds));
    lastSeconds = seconds;

    const activeView = views.get(handlers.getActive());
    if (activeView && !activeView.hovered) {
      activeView.ring.alpha = 0.55 + 0.45 * (0.5 + 0.5 * Math.sin(seconds * 4));
    }

    const typingStep = Math.floor(seconds * 6) % 2 === 0;
    const caret = Math.floor(seconds * 2) % 2 === 0;
    const talkFrame = Math.floor(seconds * 3);

    agents.forEach((a) => {
      const { character, bubble } = a;
      const view = a.view;

      // ---- state machine ----
      if (a.state === "seated") {
        a.timer -= dt;
        if (a.timer <= 0 && !a.hosting) {
          if (awayCount() >= MAX_AWAY || !startTrip(a))
            a.timer = 3 + rand() * 4;
        }
      } else if (a.state === "walking") {
        if (walk(a, dt) && a.trip) {
          a.state = "acting";
          a.timer = a.trip.kind === "talk" ? 5.5 : 3.5 + rand() * 2.5;
          setBubble(bubble, a.trip.kind);
          if (a.trip.guest) {
            const host = agents.get(a.trip.guest);
            if (host) setBubble(host.bubble, "talk");
          }
        }
      } else if (a.state === "acting") {
        a.timer -= dt;
        if (a.timer <= 0) startReturn(a);
      } else if (walk(a, dt)) {
        sitDown(a);
      }

      // ---- pose ----
      const moving = a.state === "walking" || a.state === "returning";
      if (a.state === "seated") {
        // Typing in bursts with short thinking pauses (not while a colleague is chatting)
        const typing =
          !a.hosting && Math.floor(seconds * 0.5 + a.phase) % 3 !== 2;
        character.body.y =
          EMPLOYEE_BODY_REST_Y + (typing && typingStep ? -1 : 0);
        // hands take turns hitting the keys
        character.armL.y = typing && typingStep ? 1 : 0;
        character.armR.y = typing && !typingStep ? 1 : 0;
      } else if (moving) {
        a.walkClock += dt;
        const step = Math.floor(a.walkClock * 6) % 2 === 0;
        character.body.scale.x = a.facing;
        character.body.y = EMPLOYEE_BODY_REST_Y + (step ? -1 : 0);
        character.legL.y = step ? -2 : 0;
        character.legR.y = step ? 0 : -2;
        character.armL.y = step ? 1 : -1;
        character.armR.y = step ? -1 : 1;
      } else {
        character.legL.y = 0;
        character.legR.y = 0;
        character.armL.y = 0;
        character.armR.y = 0;
        // nod while chatting, otherwise stand still
        const nod = a.trip?.kind === "talk" && talkFrame % 2 === 0;
        character.body.y = EMPLOYEE_BODY_REST_Y + (nod ? -1 : 0);
      }
      character.setTalking(bubble.kind === "talk" && talkFrame % 2 === 0);
      if (bubble.kind === "talk") {
        const n = 1 + (talkFrame % 3);
        bubble.dots.forEach((d, i) => {
          d.visible = i < n;
        });
      }
      const blinkPeriod = 3.2 + a.phase * 0.35;
      character.eyes.scale.y = seconds % blinkPeriod < 0.12 ? 0.15 : 1;

      // ---- name tag follows a walking employee while they are hovered ----
      if (view.hoverAgent && a.state !== "seated") {
        const c = character.container;
        view.sign.position.set(c.x, c.y - 92);
        view.label.position.set(c.x, c.y - 92);
      } else {
        view.sign.position.set(view.tag.x, view.tag.y);
        view.label.position.set(view.tag.x, view.tag.y);
      }

      view.cursors.forEach((c, i) => {
        c.visible = i === 0 ? caret : !caret;
      });
    });
  };

  return { world, applyState, update };
}

/** Navigation internals, exported only so the layout can be unit-tested (no desk overlaps, every trip reachable). */
export const __nav = {
  findPath,
  isBlocked,
  OBSTACLES,
  POINTS_OF_INTEREST,
  visitSpot,
  seatOf,
  PROP_BOXES,
};
