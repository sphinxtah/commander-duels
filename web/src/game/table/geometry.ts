import type { Arrangement, Diamond, Point, Rect, Regions, SU } from "./types";

// The table's geometry in stage units (su): every number the layout uses lives here, so the
// table can be tuned on screenshots while the tests hold its invariants (design §8). Rectangles
// are written by their edges, as the design's tables give them.

/** The perspective size law: a card centred at y is drawn at s(y) of its size at the near edge. */
export const s = (y: SU): number => (y + 1620) / 2700;

export const BASE_CARD = { w: 150, h: 209.52 } as const;

/** Row cards are scaled by `c` on top of s(y): smaller opponents as more of them share the top. */
export const C_FACTOR: Record<Arrangement, { you: number; opponents: number }> =
  {
    duel: { you: 0.9, opponents: 0.9 },
    three: { you: 0.9, opponents: 0.78 },
    four: { you: 0.9, opponents: 0.66 },
    // King's Table (v0.8.7): five opponents. At 0.5 a row card shrunk to 72% still keeps a hit
    // 36 su wide on the back row.
    six: { you: 0.9, opponents: 0.5 },
  };

/** A row card's size at its centre line. */
export function rowCard(yCentre: SU, c: number): { w: SU; h: SU } {
  const k = s(yCentre) * c;
  return { w: BASE_CARD.w * k, h: BASE_CARD.h * k };
}

export const MIN_HIT = 36;
export const MIN_HAND_SLICE = 40;
/** Cards shown with their own hit in a pile, or attachments beside a host, before a "+N". */
export const PILE_CAP = 5;
/** With reduced clutter (v0.9.12) a pile is one card and its count. */
export const COMPACT_PILE_CAP = 1;
export const ATTACHMENT_CAP = 4;
/** The smallest scale a row may shrink its cards to before they overlap. */
export const MIN_ROW_SCALE = 0.72;
/** The space a row keeps at its end for "+M" when its units cannot all have hits. */
export const ROW_MORE = 56;

export function rect(x0: SU, y0: SU, x1: SU, y1: SU): Rect {
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

export function diamond(cx: SU, cy: SU, side: SU): Diamond {
  return { cx, cy, side };
}

/** A diamond button's box: the bounding square of the turned square (side·√2). */
export function diamondBox(d: Diamond): Rect {
  const half = (d.side * Math.SQRT2) / 2;
  return { x: d.cx - half, y: d.cy - half, w: half * 2, h: half * 2 };
}

export function centre(r: Rect): Point {
  return { x: r.x + r.w / 2, y: r.y + r.h / 2 };
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

/** Whether p lies in r (left and top edges inclusive, right and bottom exclusive). */
export function contains(r: Rect, p: Point): boolean {
  return p.x >= r.x && p.x < r.x + r.w && p.y >= r.y && p.y < r.y + r.h;
}

/** Whether two rectangles share area; rectangles that only touch do not. */
export function overlaps(a: Rect, b: Rect, epsilon = 1e-6): boolean {
  return (
    a.x + a.w > b.x + epsilon &&
    b.x + b.w > a.x + epsilon &&
    a.y + a.h > b.y + epsilon &&
    b.y + b.h > a.y + epsilon
  );
}

/* ---------- the band (§8.2) ---------- */
export const BAND = {
  rect: rect(0, 488, 1920, 532),
  y: 510,
  hud: {
    side: 26,
    menu: 32,
    log: 76,
    // The timeline's diamond (v1.0.0) stands beside the log's; the ones after it moved over.
    timeline: 120,
    priority: 164,
    fullscreen: 208,
    inspection: 252,
  },
  turnText: rect(280, 494, 470, 526),
  status: rect(476, 494, 592, 526),
  /** Step text is right-aligned to x 1530, or 1410 while the combat icons show. */
  stepRight: 1530,
  stepRightCombat: 1410,
  stepWidth: 280,
  combatIcons: { x: [1436, 1466, 1496] as const, side: 17 },
  phases: { x: [1572, 1652, 1732, 1812, 1892] as const, side: 22.6 },
  emblem: diamond(960, 510, 112),
  emblemCaption: rect(860, 594, 1060, 630),
} as const;

/* ---------- the stack (§8.3) ---------- */
export const STACK = {
  lane: rect(600, 446, 1320, 574),
  top: { cx: 960, cy: 510, w: 92, h: 128 },
  /** Older items fan left behind the top one, each a little smaller. */
  step: 46,
  shrink: 0.94,
  drawn: 6,
  more: diamond(644, 510, 26),
  abilityScale: 0.8,
} as const;

/* ---------- the hand (§8.5) ---------- */
export const HAND = {
  area: rect(490, 948, 1440, 1080),
  centre: 965,
  card: { w: 180, h: 251.4 },
  maxStep: 150,
  spread: 770,
  minStep: 40,
  slots: 20,
  restTop: 948,
  arc: 20,
  halfWidth: 475,
  tilt: 3.2,
  maxTilt: 14,
  rise: { scale: 1.5, bottom: 1072, minX: 143, maxX: 1777 },
} as const;

export interface RowSpec {
  y: SU;
  x0: SU;
  x1: SU;
}

export interface PedestalSpec {
  pile: Rect;
  top: Rect;
  front: Rect;
}

/** One player's plate and zones, in absolute stage units. */
export interface SeatGeometry {
  area: Rect;
  portrait: Diamond;
  life: Diamond;
  target: Rect;
  counts: { hand: Diamond; graveyard: Diamond; library: Diamond };
  name: { anchor: Point; align: "left" | "right"; size: SU; maxWidth: SU };
  title: { anchor: Point; align: "left" | "right"; size: SU; maxWidth: SU };
  pills: Rect;
  statusRow: Rect;
  expand: Diamond;
  graveyard: Rect;
  exile: Rect;
  library: PedestalSpec;
  /** The command tile: its button and the picture on it. */
  command: { tile: Rect; card: Rect };
  front: RowSpec;
  back: RowSpec;
  thinking: ThinkingSpec;
}

/** Where a bot's Thinking may stand in its block (v1.1.5): centred between x0 and x1, from y0 (or
 * the status row's end, while that row lies over it and says something) down to y1, or to the
 * back row's cards where y1 is null. `size` is its words' at the normal text size. */
export interface ThinkingSpec {
  x0: SU;
  x1: SU;
  y0: SU;
  y1: SU | null;
  size: SU;
}
/** The badge's height and width for its words' size (table.module.css: a line of 1.1, the
 * padding, the word and its three dots; 8.33 wide in Chrome), and the ring of 1 su round it. */
export const THINKING_LINE = 1.55;
export const THINKING_WIDTH = 8.4;
export const THINKING_RING = 1;

/* ---------- your side (§8.4) ---------- */
// v1.1.2 (the owner's word: the prompt column wanted more room, "maybe we can shrink the player
// image"): your portrait is 96 su a side, not 124, and stands lower, with its lower corner where it
// was; the mana pool, the phase caption and its bar moved down with it into the room that was
// empty above your name. The column above them is 44 su taller (REGIONS.column).
export const YOU = {
  area: rect(0, 532, 1920, 1080),
  portrait: diamond(118, 932, 96),
  life: diamond(118, 1004, 56),
  target: rect(30, 864, 206, 1044),
  counts: {
    hand: diamond(186, 1022, 30),
    graveyard: diamond(232, 1022, 30),
    library: diamond(278, 1022, 30),
  },
  name: {
    anchor: { x: 220, y: 952 },
    align: "left" as const,
    size: 24,
    maxWidth: 250,
  },
  title: {
    anchor: { x: 220, y: 976 },
    align: "left" as const,
    size: 18,
    maxWidth: 250,
  },
  pills: rect(220, 981, 470, 1000),
  statusRow: rect(226, 862, 490, 886),
  phaseCaption: rect(220, 890, 470, 910),
  phaseBar: rect(220, 916, 470, 924),
  expand: diamond(330, 1022, 26),
  front: { y: 668, x0: 480, x1: 1560 },
  back: { y: 846, x0: 500, x1: 1560 },
  /** Your command cards: the top one here, earlier ones fanned 40 su to its left. */
  commandCard: rect(1604, 596, 1696, 724),
  commandFan: 40,
  commandCap: 2,
  commandPlate: rect(1600, 728, 1700, 764),
  exile: rect(1604, 780, 1696, 908),
  library: {
    pile: rect(1730, 676, 1850, 844),
    top: rect(1716, 840, 1864, 856),
    front: rect(1716, 856, 1864, 884),
  },
  graveyard: rect(1730, 896, 1850, 1064),
};

/* ---------- one opponent, or the expanded one (§8.6) ---------- */
export const DUEL: SeatGeometry = {
  area: rect(0, 0, 1920, 488),
  portrait: diamond(1802, 168, 124),
  life: diamond(1802, 260, 56),
  target: rect(1714, 80, 1890, 300),
  counts: {
    hand: diamond(1734, 278, 30),
    graveyard: diamond(1688, 278, 30),
    library: diamond(1642, 278, 30),
  },
  name: {
    anchor: { x: 1890, y: 40 },
    align: "right",
    size: 24,
    maxWidth: 440,
  },
  title: {
    anchor: { x: 1890, y: 64 },
    align: "right",
    size: 18,
    maxWidth: 440,
  },
  // Under the title and left of the portrait, clear of the chips when this is the expanded seat.
  pills: rect(1300, 68, 1710, 90),
  statusRow: rect(1430, 92, 1712, 116),
  expand: diamond(1872, 330, 26),
  graveyard: rect(65, 37, 155, 163),
  exile: rect(186, 47, 262, 153),
  library: {
    pile: rect(65, 217, 155, 343),
    top: rect(51, 343, 169, 355),
    front: rect(51, 355, 169, 380),
  },
  command: { tile: rect(182, 196, 266, 342), card: rect(186, 196, 262, 302) },
  back: { y: 196, x0: 290, x1: 1520 },
  front: { y: 350, x0: 290, x1: 1600 },
  // The middle of the stage, over their back row: the tiles end at x 266, the pills begin at 1300.
  thinking: { x0: 660, x1: 1260, y0: 0, y1: null, size: 30 },
};

/** The expanded opponent's Thinking: the chips have the middle of its top, so it stands under its
 * pills and status row, between its back row's end and its portrait, over its count diamonds. It
 * ends in the blank corner under the portrait's diamond, left of the life's. */
export const EXPANDED_THINKING: ThinkingSpec = {
  x0: 1524,
  x1: 1750,
  y0: 210,
  y1: 254,
  size: 26,
};

/** A column's geometry relative to its left edge X0 (three and four players). */
function column(
  x0: SU,
  width: SU,
  g: {
    name: { dx: SU; y: SU; size: SU; maxWidth: SU };
    title: { y: SU };
    pills: [SU, SU, SU, SU];
    statusRow: [SU, SU, SU, SU];
    portrait: [SU, SU, SU];
    life: [SU, SU, SU];
    target: [SU, SU, SU, SU];
    counts: { y: SU; side: SU; hand: SU; graveyard: SU; library: SU };
    expand: [SU, SU, SU];
    graveyard: [SU, SU, SU, SU];
    library: { pile: [SU, SU, SU, SU]; top: [SU, SU, SU, SU]; front: [SU, SU] };
    exile: [SU, SU, SU, SU];
    command: { tile: [SU, SU, SU, SU]; card: [SU, SU, SU, SU] };
    back: RowSpec;
    front: RowSpec;
    /** Its Thinking stands in the column's middle, from here down to the back row. */
    thinking: { y: SU; size: SU };
  },
): SeatGeometry {
  const r = ([a, b, c, d]: [SU, SU, SU, SU]) => rect(x0 + a, b, x0 + c, d);
  const dia = ([dx, y, side]: [SU, SU, SU]) => diamond(x0 + dx, y, side);
  const top = g.library.top;
  return {
    area: rect(x0, 0, x0 + width, 476),
    portrait: dia(g.portrait),
    life: dia(g.life),
    target: r(g.target),
    counts: {
      hand: diamond(x0 + g.counts.hand, g.counts.y, g.counts.side),
      graveyard: diamond(x0 + g.counts.graveyard, g.counts.y, g.counts.side),
      library: diamond(x0 + g.counts.library, g.counts.y, g.counts.side),
    },
    name: {
      anchor: { x: x0 + g.name.dx, y: g.name.y },
      align: "right",
      size: g.name.size,
      maxWidth: g.name.maxWidth,
    },
    title: {
      anchor: { x: x0 + g.name.dx, y: g.title.y },
      align: "right",
      size: 18,
      maxWidth: g.name.maxWidth,
    },
    pills: r(g.pills),
    statusRow: r(g.statusRow),
    expand: dia(g.expand),
    graveyard: r(g.graveyard),
    exile: r(g.exile),
    library: {
      pile: r(g.library.pile),
      top: r(top),
      front: rect(
        x0 + top[0],
        g.library.front[0],
        x0 + top[2],
        g.library.front[1],
      ),
    },
    command: { tile: r(g.command.tile), card: r(g.command.card) },
    back: { y: g.back.y, x0: x0 + g.back.x0, x1: x0 + g.back.x1 },
    front: { y: g.front.y, x0: x0 + g.front.x0, x1: x0 + g.front.x1 },
    thinking: {
      x0,
      x1: x0 + width,
      y0: g.thinking.y,
      y1: null,
      size: g.thinking.size,
    },
  };
}

/* ---------- two opponents (§8.7) ---------- */
export const THREE = {
  width: 960,
  columns: [0, 960] as const,
  seat: (x0: SU): SeatGeometry =>
    column(x0, 960, {
      name: { dx: 800, y: 40, size: 22, maxWidth: 440 },
      title: { y: 62 },
      pills: [360, 106, 800, 126],
      statusRow: [560, 80, 800, 104],
      portrait: [880, 86, 100],
      life: [880, 160, 44],
      target: [809, 15, 951, 191],
      counts: { y: 176, side: 24, hand: 828, graveyard: 792, library: 756 },
      expand: [934, 230, 26],
      graveyard: [16, 31, 88, 132],
      library: {
        pile: [100, 26, 172, 127],
        top: [89, 127, 183, 137],
        front: [137, 158],
      },
      exile: [185, 38, 247, 126],
      command: { tile: [264, 31, 336, 152], card: [268, 31, 332, 120] },
      back: { y: 222, x0: 20, x1: 730 },
      front: { y: 380, x0: 20, x1: 940 },
      thinking: { y: 126, size: 24 },
    }),
};

/* ---------- three opponents (§8.8) ---------- */
export const FOUR = {
  width: 640,
  columns: [0, 640, 1280] as const,
  seat: (x0: SU): SeatGeometry =>
    column(x0, 640, {
      name: { dx: 504, y: 36, size: 20, maxWidth: 230 },
      title: { y: 56 },
      pills: [274, 92, 504, 112],
      statusRow: [300, 66, 500, 88],
      portrait: [578, 74, 84],
      life: [578, 136, 38],
      target: [519, 15, 637, 163],
      counts: { y: 150, side: 21, hand: 534, graveyard: 504, library: 474 },
      expand: [604, 200, 26],
      graveyard: [10, 32, 70, 116],
      library: {
        pile: [76, 28, 136, 112],
        top: [67, 112, 145, 120],
        front: [120, 138],
      },
      exile: [144, 37, 196, 111],
      command: { tile: [206, 32, 266, 134], card: [209, 32, 263, 107] },
      back: { y: 232, x0: 14, x1: 570 },
      front: { y: 384, x0: 14, x1: 626 },
      thinking: { y: 138, size: 24 },
    }),
};

/* ---------- five opponents: King's Table (v0.8.7) ---------- */
/** Five columns of 384 su, the opponents in seat order from your left neighbour to your right.
 * A column is too narrow for the zone tiles beside its rows, so its plate is a header: the tiles
 * in a row at its top left, the portrait and life at its top right, the name, title, pills and
 * status under the tiles; the battlefield's two rows below, the whole column wide. */
export const SIX = {
  width: 384,
  columns: [0, 384, 768, 1152, 1536] as const,
  seat: (x0: SU): SeatGeometry =>
    column(x0, 384, {
      name: { dx: 284, y: 120, size: 18, maxWidth: 276 },
      title: { y: 140 },
      pills: [8, 144, 240, 188],
      statusRow: [8, 192, 376, 214],
      portrait: [336, 54, 62],
      life: [336, 116, 30],
      target: [292, 8, 380, 140],
      counts: { y: 160, side: 18, hand: 314, graveyard: 288, library: 262 },
      expand: [362, 160, 26],
      graveyard: [8, 10, 52, 72],
      library: {
        pile: [58, 10, 102, 72],
        top: [52, 72, 108, 78],
        front: [78, 92],
      },
      exile: [112, 14, 150, 68],
      command: { tile: [158, 10, 202, 94], card: [160, 10, 200, 66] },
      back: { y: 290, x0: 8, x1: 376 },
      front: { y: 396, x0: 8, x1: 376 },
      thinking: { y: 188, size: 24 },
    }),
};

/** An arrangement's opponent columns: their left edges and each one's geometry. */
export function columnsOf(arrangement: "three" | "four" | "six"): {
  columns: readonly SU[];
  seat: (x0: SU) => SeatGeometry;
} {
  return arrangement === "three" ? THREE : arrangement === "four" ? FOUR : SIX;
}

/* ---------- a teammate's hand (Two-Headed Giant, v0.5.1) ---------- */
/** A teammate's hand fans face up along the near edge of their area, by the band, as yours fans
 * along the stage's bottom edge. Their rows move up to make room, and the fan keeps to its side
 * of the stack's lane. Its cards are a little smaller than the four columns' row cards; the
 * magnifier shows each one large. */
export const TEAM_HAND = {
  card: { w: 62, h: (62 * BASE_CARD.h) / BASE_CARD.w },
  top: 396,
  /** The fan's ends inside the area, and its distance from the stack's lane. */
  inset: { left: 20, right: 50, lane: 10 },
  maxStep: 50,
  arc: 2,
  tilt: 1.5,
  maxTilt: 6,
  /** Row centres for a seat that shows a hand: its fan's cards and its front row never meet. */
  rows: {
    duel: { back: 180, front: 326 },
    three: { back: 210, front: 330 },
    four: { back: 220, front: 344 },
    // King's Table's teammates (v0.8.7): rows nearer the header, the fan under them.
    six: { back: 275, front: 354 },
  } as Record<Arrangement, { back: SU; front: SU }>,
};

/** A seat's geometry while it shows a teammate's hand: its rows a little higher. */
export function withTeamHand(
  g: SeatGeometry,
  rows: { back: SU; front: SU },
): SeatGeometry {
  return {
    ...g,
    back: { ...g.back, y: rows.back },
    front: { ...g.front, y: rows.front },
  };
}

/* ---------- chips: collapsed opponents while another is expanded (§8.8) ---------- */
export const CHIP = {
  /** Chip centres for the opponents left over: one in three players, two in four. */
  centres: { three: [920], four: [720, 1120], six: [] } as Record<
    "three" | "four" | "six",
    SU[]
  >,
  y: 64,
  half: 110,
  top: 20,
  bottom: 108,
  portrait: { dx: -64, side: 64 },
  life: { dx: -26, dy: 22, side: 30 },
  name: { dx: -14, y: 54, size: 18, maxWidth: 124 },
  counts: { y: 92, side: 18, dx: [16, 46, 76] as [SU, SU, SU] },
  /** Expand and the chipped battlefield's "+N" sit just right of the chip button. */
  expand: { dx: 130, y: 40, side: 26 },
  more: { dx0: 112, dx1: 168, y0: 64, y1: 104 },
};

/** King's Table's chips (v0.8.7): four opponents left over beside the expanded one, so each chip
 * is narrower, between the expanded board's tiles (to x 266) and its pills (from x 1300). */
export const SMALL_CHIP: typeof CHIP = {
  centres: { three: [], four: [], six: [380, 602, 824, 1046] },
  y: 64,
  half: 80,
  top: 20,
  bottom: 108,
  portrait: { dx: -46, side: 48 },
  life: { dx: -14, dy: 22, side: 26 },
  name: { dx: -2, y: 50, size: 16, maxWidth: 78 },
  counts: { y: 92, side: 16, dx: [14, 38, 62] as [SU, SU, SU] },
  expand: { dx: 100, y: 40, side: 26 },
  more: { dx0: 82, dx1: 126, y0: 64, y1: 104 },
};

/** The chips of an arrangement. */
export function chipOf(arrangement: Arrangement): typeof CHIP {
  return arrangement === "six" ? SMALL_CHIP : CHIP;
}

/* ---------- regions (§8.9) ---------- */
export const REGIONS: Regions = {
  // 316 su tall since v1.1.2 (272 before): it ends where your portrait and mana pool now begin.
  column: rect(16, 540, 460, 856),
  drawer: rect(1416, 24, 1896, 1056),
  gameMenu: rect(16, 140, 356, 480),
  alerts: rect(560, 330, 1360, 470),
  magnifier: {
    right: {
      1: {
        card: rect(1466, 200, 1896, 800),
        panel: rect(1150, 200, 1450, 620),
      },
      2: { card: rect(1296, 120, 1896, 960), panel: rect(980, 120, 1280, 720) },
    },
    left: {
      1: { card: rect(24, 200, 454, 800), panel: rect(470, 200, 770, 620) },
      2: { card: rect(24, 120, 624, 960), panel: rect(640, 120, 940, 720) },
    },
  },
};

/** Option menus: 320 su wide, 44 su per item, below the hit when there is room. */
export const MENU = { width: 320, item: 44, margin: 8 } as const;

/** The Alliance button on another player's plate at a human table (v0.4.4): left of their
 * portrait, under their pills and status row, clear of their back row in every arrangement. */
export const ALLIANCE_BUTTON = { w: 150, h: 32, gap: 8, drop: 6 } as const;

/* ---------- drops (§8.9) ---------- */
export const DROPS = {
  yours: rect(480, 588, 1560, 932),
  band: rect(600, 488, 1320, 532),
  opponentsHalf: rect(0, 0, 1920, 480),
} as const;

/* ---------- the table plane (§8.1) ---------- */
export const PLANE = {
  quad: [
    { x: -22, y: -60 },
    { x: 1942, y: -60 },
    { x: 2660, y: 1080 },
    { x: -740, y: 1080 },
  ] as [Point, Point, Point, Point],
  vanishingPoint: { x: 960, y: -1620 },
  fieldLines: [-100, 2020] as const,
  rims: [124, 938] as const,
  /** Diamond sockets are a little larger than what sits in them. */
  socketMargin: 16,
  bandSocket: diamond(960, 510, 120),
} as const;
