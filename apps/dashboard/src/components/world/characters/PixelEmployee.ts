import { Container, Graphics, Rectangle } from "pixi.js";
import type { DepartmentId } from "../officeScene";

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
};

export const EMPLOYEE_BODY_REST_Y = -FEET_OFFSET;

const shade = (color: number, factor: number) => {
  const r = Math.min(255, Math.round(((color >> 16) & 255) * factor));
  const g = Math.min(255, Math.round(((color >> 8) & 255) * factor));
  const b = Math.min(255, Math.round((color & 255) * factor));
  return (r << 16) | (g << 8) | b;
};

type Rect = [x: number, y: number, w: number, h: number, color: number];

/**
 * Draws rectangles with a crisp 1px INK silhouette: every rect is first painted
 * 1px larger in ink, then all fills go on top, so only the OUTER edge of the whole
 * group is outlined (internal seams keep their colour contrast instead).
 */
const solid = (g: Graphics, rects: Rect[]) => {
  for (const [x, y, w, h] of rects)
    g.rect(x - 1, y - 1, w + 2, h + 2).fill(INK);
  for (const [x, y, w, h, c] of rects) g.rect(x, y, w, h).fill(c);
};

const dots = (g: Graphics, rects: Rect[]) => {
  for (const [x, y, w, h, c] of rects) g.rect(x, y, w, h).fill(c);
};

type EmployeeOptions = {
  /** Sitting at a desk: no legs/shadow, and the click area covers only the visible upper body. */
  seated?: boolean;
};

export function createPixelEmployee(
  department: DepartmentId,
  options: EmployeeOptions = {},
): PixelEmployeeCharacter {
  const seated = options.seated === true;
  const p = palettes[department];
  const skinShade = shade(p.skin, 0.84);
  const uniformLight = shade(p.uniform, 1.14);
  const uniformDark = shade(p.uniform, 0.82);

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
  shadow.ellipse(0, 1, 13, 5).fill({ color: 0x0b0e1c, alpha: 0.45 });
  shadow.visible = !seated;
  container.addChild(shadow);

  const body = new Container();
  body.y = EMPLOYEE_BODY_REST_Y;
  container.addChild(body);

  // ---- legs: two pieces so they can step alternately (1px-snapped, no rotation = no blur) ----
  const legL = new Graphics();
  solid(legL, [
    [-8, 15, 6, 11, PANTS],
    [-10, 25, 8, 5, 0x2a3050],
  ]);
  dots(legL, [[-8, 15, 1, 10, shade(PANTS, 1.18)]]);
  const legR = new Graphics();
  solid(legR, [
    [3, 15, 6, 11, shade(PANTS, 0.9)],
    [3, 25, 8, 5, 0x2a3050],
  ]);
  body.addChild(legL, legR);
  legL.visible = !seated;
  legR.visible = !seated;

  // ---- torso + head (one Graphics, one silhouette) ----
  const sprite = new Graphics();
  const hair = p.hair;
  const hairLight = shade(hair, 1.45);
  const parts: Rect[] = [
    // torso with sloped shoulders
    [-8, -4, 16, 1, p.uniform],
    [-11, -3, 22, 1, p.uniform],
    [-12, -2, 24, 19, p.uniform],
    // neck
    [-3, -7, 6, 4, skinShade],
    // ears
    [-10, -15, 2, 4, p.skin],
    [8, -15, 2, 4, p.skin],
    // face with softened jaw
    [-9, -21, 18, 14, p.skin],
    [-8, -7, 16, 1, p.skin],
    [-7, -6, 14, 1, skinShade],
  ];

  // hair + headwear, by style (asymmetric on purpose so flipping reads as turning)
  switch (p.style) {
    case "side":
      parts.push(
        [-10, -26, 20, 7, hair],
        [-10, -20, 5, 2, hair],
        [-10, -19, 2, 6, hair],
        [8, -19, 2, 5, hair],
      );
      break;
    case "messy":
      parts.push(
        [-10, -25, 20, 6, hair],
        [-8, -28, 3, 3, hair],
        [-3, -29, 4, 4, hair],
        [3, -28, 4, 3, hair],
        [-10, -19, 2, 5, hair],
        [8, -19, 2, 5, hair],
      );
      break;
    case "bun":
      parts.push(
        [-11, -25, 22, 6, hair],
        [-3, -31, 7, 6, hair],
        [-11, -19, 3, 14, hair],
        [8, -19, 3, 14, hair],
        [-8, -20, 8, 2, hair],
      );
      break;
    case "cap":
      parts.push(
        [-10, -26, 20, 7, p.accessory],
        [-11, -20, 17, 2, shade(p.accessory, 0.8)],
        [-10, -19, 2, 5, hair],
        [8, -19, 2, 5, hair],
      );
      break;
    case "bob":
      parts.push(
        [-11, -25, 22, 6, hair],
        [-11, -20, 4, 11, hair],
        [7, -20, 4, 11, hair],
        [-8, -20, 12, 2, hair],
      );
      break;
  }
  solid(sprite, parts);

  // --- uniform detail (no outline) ---
  dots(sprite, [
    [-12, -2, 1, 18, uniformLight], // lit left edge
    [9, -2, 3, 18, uniformDark], // shaded right side
    [-12, 11, 24, 5, p.accent], // hem band
    [-4, -4, 8, 3, SHIRT], // collar
    [-2, -3, 4, 3, skinShade],
    [-12, 15, 24, 1, shade(p.accent, 0.8)],
  ]);
  // lanyard + badge on the chest, in the department colour
  dots(sprite, [
    [-5, -3, 1, 9, p.accent],
    [4, -3, 1, 9, p.accent],
    [-3, 5, 6, 7, SHIRT],
    [-3, 5, 6, 2, p.accent],
    [-2, 8, 4, 1, 0xaab0c8],
    [-2, 10, 3, 1, 0xaab0c8],
  ]);

  // --- hair highlights ---
  if (p.style === "side")
    dots(sprite, [
      [-7, -25, 8, 1, hairLight],
      [-10, -19, 2, 1, hairLight],
    ]);
  if (p.style === "messy")
    dots(sprite, [
      [-8, -27, 2, 1, hairLight],
      [-3, -28, 3, 1, hairLight],
      [-8, -24, 6, 1, hairLight],
    ]);
  if (p.style === "bun")
    dots(sprite, [
      [-3, -30, 4, 1, shade(hair, 1.5)],
      [-8, -24, 10, 1, hairLight],
    ]);
  if (p.style === "bob")
    dots(sprite, [
      [-8, -24, 10, 1, hairLight],
      [-11, -19, 1, 8, hairLight],
    ]);
  if (p.style === "cap") {
    dots(sprite, [
      [-4, -24, 8, 1, shade(p.accessory, 1.2)],
      [-2, -23, 4, 4, shade(p.accessory, 0.78)], // logo patch
      [-1, -22, 2, 2, INK],
    ]);
  }

  // --- department extras ---
  if (department === "command") {
    // tie: the boss
    dots(sprite, [
      [-1, -3, 3, 3, 0xc94f65],
      [-1, 0, 3, 9, 0xc94f65],
      [-1, 9, 3, 1, shade(0xc94f65, 0.7)],
    ]);
  } else if (department === "bugs") {
    // glasses with mint lenses
    dots(sprite, [
      [-8, -19, 8, 1, INK],
      [-8, -14, 8, 1, INK],
      [-8, -19, 1, 6, INK],
      [-1, -19, 1, 6, INK],
      [0, -17, 2, 1, INK],
      [2, -19, 8, 1, INK],
      [2, -14, 8, 1, INK],
      [2, -19, 1, 6, INK],
      [9, -19, 1, 6, INK],
    ]);
    dots(sprite, [
      [-7, -18, 6, 4, shade(p.accessory, 1.1)],
      [2 + 1, -18, 6, 4, shade(p.accessory, 1.1)],
      [-7, -18, 2, 1, 0xffffff],
      [3, -18, 2, 1, 0xffffff],
    ]);
    // hoodie drawstrings
    dots(sprite, [
      [-3, -2, 1, 5, 0xf2f0e8],
      [2, -2, 1, 5, 0xf2f0e8],
    ]);
  } else if (department === "ideas") {
    // pencil behind the ear
    dots(sprite, [
      [9, -22, 2, 8, 0xf6d878],
      [9, -24, 2, 2, 0xe85a5a],
      [9, -14, 2, 1, 0x8a5a3a],
    ]);
  } else if (department === "community") {
    // headset: band + ear cups + mic boom
    dots(sprite, [
      [-11, -27, 22, 2, 0x2a3050],
      [-12, -21, 3, 8, 0x2a3050],
      [-12, -19, 3, 4, p.uniform],
      [9, -21, 3, 8, 0x2a3050],
      [9, -19, 3, 4, p.uniform],
      [8, -10, 2, 4, 0x2a3050],
      [4, -8, 5, 2, 0x2a3050],
      [3, -9, 2, 3, p.accent],
    ]);
  }
  body.addChild(sprite);

  // ---- arms: sleeve + hand; separate so they can swing / type ----
  const makeArm = (x: number, side: 1 | -1) => {
    const arm = new Graphics();
    solid(arm, [
      [x, 0, 5, 10, p.uniform],
      [x, 9, 5, 6, p.skin],
    ]);
    dots(arm, [
      [
        side === 1 ? x + 3 : x,
        1,
        2,
        8,
        side === 1 ? uniformDark : uniformLight,
      ],
      [x, 9, 5, 1, p.accent],
    ]);
    return arm;
  };
  const armL = makeArm(-17, -1);
  const armR = makeArm(12, 1);
  body.addChild(armL, armR);

  // ---- face (eyes blink in place; mouth opens while chatting) ----
  const face = new Graphics();
  // brows + nose + blush
  dots(face, [
    [-6, -18, 4, 1, hair],
    [2, -18, 4, 1, hair],
    [1, -12, 2, 1, skinShade],
    [-8, -11, 2, 2, 0xe58a86],
    [6, -11, 2, 2, 0xe58a86],
  ]);
  body.addChild(face);
  if (department === "bugs") {
    // brows sit above the glasses frame
    face.clear();
    dots(face, [
      [-6, -21, 4, 1, hair],
      [2, -21, 4, 1, hair],
      [1, -12, 2, 1, skinShade],
      [-8, -11, 2, 2, 0xe58a86],
      [6, -11, 2, 2, 0xe58a86],
    ]);
  }

  // Eyes: pivot at their own centre so a blink squashes IN PLACE.
  const eyes = new Graphics();
  dots(eyes, [
    [-5, -16, 3, 4, INK],
    [3, -16, 3, 4, INK],
    [-5, -16, 1, 1, 0xffffff],
    [3, -16, 1, 1, 0xffffff],
  ]);
  eyes.pivot.set(0, -14);
  eyes.position.set(0, -14);
  body.addChild(eyes);

  const mouth = new Graphics();
  body.addChild(mouth);
  const drawMouth = (open: boolean) => {
    mouth.clear();
    if (open) {
      dots(mouth, [
        [-2, -10, 5, 3, MOUTH],
        [-1, -9, 3, 1, 0xe58a86],
      ]);
    } else {
      dots(mouth, [
        [-2, -9, 4, 1, MOUTH],
        [-3, -10, 1, 1, MOUTH],
        [2, -10, 1, 1, MOUTH],
      ]);
    }
  };
  drawMouth(false);

  const setSeated = (value: boolean) => {
    shadow.visible = !value;
    legL.visible = !value;
    legR.visible = !value;
    container.hitArea = value ? SEATED_HIT : STANDING_HIT;
    legL.y = 0;
    legR.y = 0;
    armL.y = 0;
    armR.y = 0;
  };

  let talking = false;
  const setTalking = (open: boolean) => {
    if (open === talking) return;
    talking = open;
    drawMouth(open);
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
  };
}
