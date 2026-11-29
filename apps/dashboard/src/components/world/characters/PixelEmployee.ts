import { Container, Graphics, Rectangle } from "pixi.js";
import type { DepartmentId } from "../officeScene";

/** Screen directions: SW = towards the lower-left of the screen (towards the viewer, desks), etc. */
export type Direction = "SW" | "SE" | "NE" | "NW";

type HairStyle = "side" | "messy" | "bun" | "cap" | "bob";

type EmployeePalette = {
  uniform: number;
  accent: number;
  hair: number;
  skin: number;
  accessory: number;
  style: HairStyle;
};

const INK = 0x171a30;
const PANTS = 0x56617e;
const SHIRT = 0xf2f0e8;
const MOUTH = 0x8a4a40;
const FEET_OFFSET = 30; // sprite is drawn with feet at y = 30

const palettes: Record<DepartmentId, EmployeePalette> = {
  command: {
    uniform: 0xf6c85f,
    accent: 0xe4a93e,
    hair: 0x29243a,
    skin: 0xf0c39a,
    accessory: 0xf2f0e8,
    style: "side",
  },
  bugs: {
    uniform: 0xf07878,
    accent: 0xc94f65,
    hair: 0x342b36,
    skin: 0xc68a5b,
    accessory: 0x8be0ba,
    style: "messy",
  },
  ideas: {
    uniform: 0xa58be7,
    accent: 0x8064c8,
    hair: 0x7b4036,
    skin: 0xf6d2b5,
    accessory: 0xf6d878,
    style: "bun",
  },
  launch: {
    uniform: 0x75a9e8,
    accent: 0x477fc5,
    hair: 0x29354c,
    skin: 0x8d5a3b,
    accessory: 0xf6c85f,
    style: "cap",
  },
  community: {
    uniform: 0x62d6a5,
    accent: 0x35a980,
    hair: 0x2f2a2a,
    skin: 0xe8b48a,
    accessory: 0xf2f0e8,
    style: "bob",
  },
};

export type PixelEmployeeCharacter = {
  /** Origin of this container is the character's FEET, so it can be placed on a tile. */
  container: Container;
  /** Flip body.scale.x to face left/right; bob body.y for steps. Rest position is y = -30. */
  body: Container;
  legL: Graphics;
  legR: Graphics;
  /** Arms swing while walking and "type" while seated (move by whole pixels only). */
  armL: Graphics;
  armR: Graphics;
  eyes: Graphics;
  /** Sit down (no legs/shadow, small click area) or stand up (legs + shadow, full click area). */
  setSeated: (seated: boolean) => void;
  /** Mouth open/closed (used while chatting). */
  setTalking: (open: boolean) => void;
  /** Turn to face one of the four isometric directions (back of the head shows when facing away). */
  setDirection: (dir: Direction) => void;
  /** Walk cycle: -1 / 0 / 1 swings legs and arms along the facing axis. */
  setStride: (step: -1 | 0 | 1) => void;
};

export const EMPLOYEE_BODY_REST_Y = -FEET_OFFSET;

const shade = (color: number, factor: number) => {
  const r = Math.min(255, Math.round(((color >> 16) & 255) * factor));
  const g = Math.min(255, Math.round(((color >> 8) & 255) * factor));
  const b = Math.min(255, Math.round((color & 255) * factor));
  return (r << 16) | (g << 8) | b;
};

type V = [number, number];

/** Filled polygon with a crisp 1px ink outline (outline sits on pixel centres, so it stays 1px). */
const facet = (g: Graphics, pts: V[], color: number, outline = true) => {
  g.poly(pts.flat()).fill(color);
  if (outline)
    g.poly(pts.flatMap(([x, y]) => [x + 0.5, y + 0.5])).stroke({
      color: INK,
      width: 1,
    });
};

/**
 * An isometric box (2:1 pixel ratio): `a` = half width of the footprint diamond (keep it even),
 * `yb` = y of the footprint's centre, `h` = height. The LEFT face is the one that looks at the
 * viewer (employees face the lower-left, towards their desk), the RIGHT face is the shaded side.
 */
const isoBox = (
  g: Graphics,
  cx: number,
  yb: number,
  a: number,
  h: number,
  color: number,
) => {
  const s = a / 2;
  facet(
    g,
    [
      [cx - a, yb - h],
      [cx, yb + s - h],
      [cx, yb + s],
      [cx - a, yb],
    ],
    shade(color, 0.96),
  );
  facet(
    g,
    [
      [cx, yb + s - h],
      [cx + a, yb - h],
      [cx + a, yb],
      [cx, yb + s],
    ],
    shade(color, 0.68),
  );
  facet(
    g,
    [
      [cx, yb - s - h],
      [cx + a, yb - h],
      [cx, yb + s - h],
      [cx - a, yb - h],
    ],
    shade(color, 1.2),
  );
};

/** The top face of a box again, in another colour (hair, hats). */
const capTop = (
  g: Graphics,
  cx: number,
  yb: number,
  a: number,
  h: number,
  color: number,
) =>
  facet(
    g,
    [
      [cx, yb - a / 2 - h],
      [cx + a, yb - h],
      [cx, yb + a / 2 - h],
      [cx - a, yb - h],
    ],
    color,
  );

type Plane = { side: "L" | "R"; cx: number; yb: number; a: number; h: number };

/** A rectangle painted ON a box face: t = pixels along the face, z = pixels down from its top edge. */
const onFace = (
  g: Graphics,
  f: Plane,
  t0: number,
  t1: number,
  z0: number,
  z1: number,
  color: number,
) => {
  const yTop = (t: number) =>
    f.side === "L" ? f.yb - f.h + t / 2 : f.yb + f.a / 2 - f.h - t / 2;
  const x = (t: number) => (f.side === "L" ? f.cx - f.a + t : f.cx + t);
  g.poly(
    [
      [x(t0), yTop(t0) + z0],
      [x(t1), yTop(t1) + z0],
      [x(t1), yTop(t1) + z1],
      [x(t0), yTop(t0) + z1],
    ]
      .flat()
      .map(Math.round),
  ).fill(color);
};

type EmployeeOptions = {
  /** Sitting at a desk: no legs/shadow, arms reach the keyboard, small click area. */
  seated?: boolean;
};

// Body blocks (sprite space: feet at y = 30)
const HEAD = { cx: 0, yb: -2, a: 10, h: 15 };
const TORSO = { cx: 0, yb: 18, a: 10, h: 16 };
const plane = (
  side: "L" | "R",
  b: { cx: number; yb: number; a: number; h: number },
): Plane => ({
  side,
  ...b,
});

/** Forward vector on screen, which side is front/back/side, and which axis the arms/legs line up on. */
const DIRS: Record<
  Direction,
  {
    vx: number;
    vy: number;
    front: "L" | "R" | null;
    back: "L" | "R" | null;
    axis: "X" | "Y";
  }
> = {
  SW: { vx: -1, vy: 0.5, front: "L", back: null, axis: "X" },
  SE: { vx: 1, vy: 0.5, front: "R", back: null, axis: "Y" },
  NE: { vx: 1, vy: -0.5, front: null, back: "L", axis: "X" },
  NW: { vx: -1, vy: -0.5, front: null, back: "R", axis: "Y" },
};

/** How far each hairstyle reaches down the front (sideburn), side and back of the head. */
const HAIR_LEN: Record<
  HairStyle,
  { burn: number; side: number; back: number }
> = {
  side: { burn: 8, side: 8, back: 11 },
  messy: { burn: 7, side: 8, back: 11 },
  bun: { burn: 12, side: 13, back: 13 },
  cap: { burn: 8, side: 9, back: 9 },
  bob: { burn: 13, side: 14, back: 14 },
};

export function createPixelEmployee(
  department: DepartmentId,
  options: EmployeeOptions = {},
): PixelEmployeeCharacter {
  let seated = options.seated === true;
  let dir: Direction = "SW";
  let stride: -1 | 0 | 1 = 0;
  let talking = false;
  const p = palettes[department];
  const hair = p.hair;

  const container = new Container();
  container.label = `${department}-employee`;
  container.eventMode = "static";
  container.cursor = "pointer";
  container.interactiveChildren = false;
  const SEATED_HIT = new Rectangle(-18, -60, 36, 34);
  const STANDING_HIT = new Rectangle(-18, -64, 36, 70);
  container.hitArea = seated ? SEATED_HIT : STANDING_HIT;

  // Contact shadow on the ground (stays put while the body bobs).
  const shadow = new Graphics();
  shadow.ellipse(0, 1, 15, 6).fill({ color: 0x2a1608, alpha: 0.4 });
  shadow.visible = !seated;
  container.addChild(shadow);

  const body = new Container();
  body.y = EMPLOYEE_BODY_REST_Y;
  body.sortableChildren = true;
  container.addChild(body);

  const legL = new Graphics();
  const legR = new Graphics();
  const armL = new Graphics();
  const armR = new Graphics();
  const sprite = new Graphics();
  const face = new Graphics();
  const eyes = new Graphics();
  const mouth = new Graphics();
  body.addChild(legL, legR, armL, armR, sprite, face, eyes, mouth);

  const drawMouth = (headF: Plane | null) => {
    mouth.clear();
    mouth.visible = headF !== null;
    if (!headF) return;
    if (talking) {
      onFace(mouth, headF, 4, 7, 10, 13, MOUTH);
      onFace(mouth, headF, 5, 6, 11, 12, 0xe58a86);
    } else {
      onFace(mouth, headF, 4, 7, 11, 12, MOUTH);
    }
  };

  /** Redraws every part for the current direction + seated state (only runs when one of them changes). */
  const rebuild = () => {
    const d = DIRS[dir];
    const frontSide = d.front;
    const backSide = d.back;
    const sideSide: "L" | "R" = (frontSide ?? backSide) === "L" ? "R" : "L";
    const headL = plane("L", HEAD);
    const headR = plane("R", HEAD);
    const torsoL = plane("L", TORSO);
    const torsoR = plane("R", TORSO);
    const headFront = frontSide ? (frontSide === "L" ? headL : headR) : null;
    const torsoFront = frontSide ? (frontSide === "L" ? torsoL : torsoR) : null;
    const roleOf = (side: "L" | "R") =>
      side === frontSide ? "front" : side === backSide ? "back" : "side";
    const headOf = (side: "L" | "R") => (side === "L" ? headL : headR);
    const len = HAIR_LEN[p.style];

    [legL, legR, armL, armR, sprite, face, eyes].forEach((g) => g.clear());

    // ---- legs (two blocks side by side along the body's side axis) ----
    const legOff: Array<[number, number]> =
      d.axis === "X"
        ? [
            [-4, -2],
            [4, 2],
          ]
        : [
            [-4, 2],
            [4, -2],
          ];
    const makeLeg = (g: Graphics, [ox, oy]: [number, number], tone: number) => {
      isoBox(g, ox, 29 + oy, 4, 3, 0x2a3050);
      isoBox(g, ox, 26 + oy, 4, 8, shade(PANTS, tone));
    };
    makeLeg(legL, legOff[0], 1);
    makeLeg(legR, legOff[1], 0.92);
    legL.visible = !seated;
    legR.visible = !seated;

    // ---- torso ----
    isoBox(sprite, TORSO.cx, TORSO.yb, TORSO.a, TORSO.h, p.uniform);
    onFace(sprite, torsoL, 0, 10, 12, 16, p.accent);
    onFace(sprite, torsoR, 0, 10, 12, 16, shade(p.accent, 0.68));
    if (torsoFront) {
      onFace(sprite, torsoFront, 3, 7, 0, 2, SHIRT); // collar
      onFace(sprite, torsoFront, 2, 3, 0, 8, p.accent); // lanyard
      onFace(sprite, torsoFront, 7, 8, 0, 8, p.accent);
      onFace(sprite, torsoFront, 3, 7, 6, 11, SHIRT); // badge
      onFace(sprite, torsoFront, 3, 7, 6, 8, p.accent);
      onFace(sprite, torsoFront, 4, 6, 9, 10, 0xaab0c8);
      if (department === "command") {
        onFace(sprite, torsoFront, 4, 6, 0, 11, 0xc94f65); // tie
      } else if (department === "bugs") {
        onFace(sprite, torsoFront, 3, 4, 2, 7, 0xf2f0e8); // hoodie strings
        onFace(sprite, torsoFront, 6, 7, 2, 7, 0xf2f0e8);
      }
    } else {
      // back view: a lanyard strap over the shoulders
      const tb = backSide === "L" ? torsoL : torsoR;
      onFace(sprite, tb, 2, 3, 0, 6, p.accent);
      onFace(sprite, tb, 7, 8, 0, 6, p.accent);
    }

    // ---- head + hair ----
    isoBox(sprite, HEAD.cx, HEAD.yb, HEAD.a, HEAD.h, p.skin);
    const topColor = p.style === "cap" ? p.accessory : hair;
    capTop(sprite, HEAD.cx, HEAD.yb, HEAD.a, HEAD.h, topColor);
    (["L", "R"] as const).forEach((side) => {
      const f = headOf(side);
      const role = roleOf(side);
      if (p.style === "cap") {
        onFace(
          sprite,
          f,
          0,
          10,
          0,
          role === "front" ? 3 : 4,
          role === "front"
            ? p.accessory
            : shade(p.accessory, side === "L" ? 0.96 : 0.68),
        );
        if (role !== "front")
          onFace(
            sprite,
            f,
            0,
            10,
            4,
            len[role === "back" ? "back" : "side"],
            hair,
          );
        return;
      }
      if (role === "front") {
        onFace(sprite, f, 0, 10, 0, 3, hair);
        if (side === "L") onFace(sprite, f, 0, 2, 3, len.burn, hair);
        else onFace(sprite, f, 8, 10, 3, len.burn, hair);
      } else {
        onFace(
          sprite,
          f,
          0,
          10,
          0,
          role === "back" ? len.back : len.side,
          hair,
        );
      }
    });
    // back-of-head vector (for the bun)
    const bx = -d.vx;
    const by = -d.vy * 2;
    if (p.style === "bun") isoBox(sprite, bx * 3, -18 + by, 6, 5, hair);
    if (p.style === "messy") {
      isoBox(sprite, -5, -16, 4, 3, hair);
      isoBox(sprite, 3, -17, 4, 4, hair);
    }
    if (p.style === "cap" && frontSide) {
      const m = frontSide === "L" ? 1 : -1;
      facet(
        sprite,
        [
          [-10 * m, -17],
          [0, -12],
          [-5 * m, -9],
          [-15 * m, -14],
        ],
        shade(p.accessory, 0.8),
      );
    }
    if (department === "ideas") {
      const f = headOf(sideSide);
      const t0 = sideSide === "R" ? 6 : 2;
      onFace(sprite, f, t0, t0 + 2, 5, 11, 0xf6d878); // pencil behind the ear
      onFace(sprite, f, t0, t0 + 2, 4, 5, 0xe85a5a);
    } else if (department === "community") {
      isoBox(sprite, -11, -4, 2, 6, 0x2a3050); // ear cups
      isoBox(sprite, 11, -4, 2, 6, 0x2a3050);
      sprite
        .moveTo(-11, -13)
        .lineTo(-10, -20)
        .lineTo(0, -25)
        .lineTo(10, -20)
        .lineTo(11, -13)
        .stroke({ color: 0x2a3050, width: 2 });
      if (frontSide) {
        const m = frontSide === "L" ? 1 : -1;
        sprite.rect(m === 1 ? -12 : 5, -1, 7, 2).fill(0x2a3050); // mic boom
        sprite.rect(m === 1 ? -7 : 4, -3, 3, 3).fill(p.accent);
      }
    }

    // ---- arms hang at the torso's sides; seated they reach forward to the keyboard ----
    const armOff: Array<[number, number]> =
      d.axis === "X"
        ? [
            [-7, -3],
            [7, 3],
          ]
        : [
            [-7, 3],
            [7, -3],
          ];
    const reach = seated ? 6 : 0;
    const makeArm = (g: Graphics, [ox, oy]: [number, number], tone: number) => {
      const x = ox + d.vx * reach;
      const y = oy + d.vy * reach * 2 * 0.5 - (seated ? 2 : 0);
      isoBox(g, x, 15 + y, 4, 4, p.skin);
      isoBox(g, x, 11 + y, 4, 8, shade(p.uniform, tone));
    };
    makeArm(armL, armOff[0], 1);
    makeArm(armR, armOff[1], 0.9);

    // ---- face (only when facing the viewer) ----
    face.visible = headFront !== null;
    eyes.visible = headFront !== null;
    if (headFront) {
      onFace(face, headFront, 2, 4, 4, 5, hair); // brows
      onFace(face, headFront, 6, 8, 4, 5, hair);
      if (department === "bugs") {
        onFace(face, headFront, 0, 10, 5, 10, INK);
        onFace(face, headFront, 1, 5, 6, 9, shade(p.accessory, 1.1));
        onFace(face, headFront, 5, 9, 6, 9, shade(p.accessory, 1.1));
      }
      onFace(eyes, headFront, 2, 4, 6, 9, INK);
      onFace(eyes, headFront, 6, 8, 6, 9, INK);
      const ex = frontSide === "L" ? -5 : 5;
      eyes.pivot.set(ex, -7);
      eyes.position.set(ex, -7);
    }
    drawMouth(headFront);

    // ---- depth order: the arm/leg on the far side goes behind the torso ----
    const backArm = d.axis === "X" ? armL : armR;
    const frontArm = d.axis === "X" ? armR : armL;
    legL.zIndex = 0;
    legR.zIndex = 0;
    backArm.zIndex = 1;
    sprite.zIndex = 2;
    frontArm.zIndex = 3;
    face.zIndex = 4;
    eyes.zIndex = 5;
    mouth.zIndex = 6;
  };

  const applyStride = () => {
    const f = DIRS[dir].vx;
    legL.x = stride * 2 * f;
    legR.x = -stride * 2 * f;
    armL.x = -stride * 2 * f;
    armR.x = stride * 2 * f;
  };

  rebuild();

  const setSeated = (value: boolean) => {
    shadow.visible = !value;
    container.hitArea = value ? SEATED_HIT : STANDING_HIT;
    legL.y = 0;
    legR.y = 0;
    armL.y = 0;
    armR.y = 0;
    if (value === seated) return;
    seated = value;
    rebuild();
  };

  const setTalking = (open: boolean) => {
    if (open === talking) return;
    talking = open;
    const f = DIRS[dir].front;
    drawMouth(f ? plane(f, HEAD) : null);
  };

  const setDirection = (next: Direction) => {
    if (next === dir) return;
    dir = next;
    rebuild();
    applyStride();
  };

  const setStride = (step: -1 | 0 | 1) => {
    if (step === stride) return;
    stride = step;
    applyStride();
  };

  return {
    container,
    body,
    legL,
    legR,
    armL,
    armR,
    eyes,
    setSeated,
    setTalking,
    setDirection,
    setStride,
  };
}
