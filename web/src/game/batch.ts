import type {
  BatchPayload,
  GameView,
  ObjectId,
  Prompt,
  PromptOption,
  Seat,
} from "./types";

// Batch declarations (v0.9.12, the specification's section 14). A board of thirty tokens is
// thirty answers to declare by hand. The engine takes several creatures in one command and
// declares each as it declares one alone (contracts/engine-command.schema.json); this says which
// creatures a declaration's prompt offers alike, so the screen can offer them together. A batch
// never confirms the declaration: Done stays the player's own.
//
// Since v1.0.0 (the owner's decision 47): where several players may be attacked, the defender is
// chosen first, on their plate or in the panel, and every batch of attackers is aimed at them;
// and a pile on the table has its own button, where it stands.

/** The most creatures the engine takes in one batch. */
export const BATCH_LIMIT = 250;

/** Creatures of one name a declaration offers, to declare or to withdraw together. */
export interface BatchGroup {
  key: string;
  /** What the button says: "Attack with all 12 Goblin". */
  text: string;
  batch: BatchPayload;
}

/** The player a batch of attackers is aimed at: the answer the batch carries to "which player
 * does it attack?", so the game does not ask. */
export interface Defender {
  seat: Seat;
  /** As the table names them: "Bob". */
  name: string;
}

/** The players the seat's attackers may be aimed at, when there is a choice to make: the
 * opponents still in the game that the seat may attack, two or more. Empty for every other
 * prompt, in a duel, and for one who only watches. A teammate is nobody's defender; at King's
 * Table only the players the seat can attack now are. Planeswalkers and battles are not offered
 * here: an attack on one is declared creature by creature, and the game asks. */
export function defendersOf(
  view: GameView | null,
  prompt: Prompt | null,
): Seat[] {
  if (!view?.you || prompt?.kind !== "declare_attackers") return [];
  const mine = view.you.team ?? null;
  const seats = view.opponents
    .filter(
      (player) =>
        !player.lost &&
        player.attackable !== false &&
        (mine === null || (player.team ?? null) !== mine),
    )
    .map((player) => player.seat);
  return seats.length > 1 ? seats : [];
}

const WORDS = {
  toggle_attacker: { declare: "Attack with", withdraw: "Stop attacking with" },
  toggle_blocker: { declare: "Block with", withdraw: "Stop blocking with" },
} as const;

/** The groups a declaration's prompt offers: creatures the engine names alike, two or more, the
 * undeclared apart from the declared. A creature the seat cannot name (face down) is in none: it
 * is declared by itself. Empty for every other prompt. With a defender chosen (v1.0.0), a batch
 * of attackers says whom it attacks and carries the answer. */
export function batchGroups(
  prompt: Prompt | null,
  defender: Defender | null = null,
): BatchGroup[] {
  if (
    !prompt ||
    (prompt.kind !== "declare_attackers" && prompt.kind !== "declare_blockers")
  )
    return [];
  const action =
    prompt.kind === "declare_attackers" ? "toggle_attacker" : "toggle_blocker";
  const found = new Map<
    string,
    { label: string; declare: boolean; objects: ObjectId[] }
  >();
  for (const option of prompt.options) {
    if (option.action !== action || !option.object_id || !option.label)
      continue;
    const key = `${option.selected ? "withdraw" : "declare"}:${option.label}`;
    const group = found.get(key) ?? {
      label: option.label,
      declare: !option.selected,
      objects: [],
    };
    group.objects.push(option.object_id);
    found.set(key, group);
  }
  const groups: BatchGroup[] = [];
  for (const [key, group] of found) {
    if (group.objects.length < 2) continue;
    const objects = group.objects.slice(0, BATCH_LIMIT);
    const aimed =
      group.declare && action === "toggle_attacker" ? defender : null;
    const words = aimed
      ? `Attack ${aimed.name} with`
      : WORDS[action][group.declare ? "declare" : "withdraw"];
    const count =
      objects.length === group.objects.length
        ? `all ${objects.length}`
        : `${objects.length} of the ${group.objects.length}`;
    groups.push({
      key,
      text: `${words} ${count} ${group.label}`,
      batch: !group.declare
        ? { objects, declare: false }
        : aimed
          ? { objects, then: { seat: aimed.seat } }
          : { objects },
    });
  }
  return groups;
}

/** A pile's own batch (v1.0.0): what its button on the table says and sends. */
export interface PileBatch {
  /** On the button: "Attack with all 12", "Attack Bob with all 12", "Block with all 5". */
  text: string;
  /** On a button too narrow for that (a pile drawn as one card): "All 12". */
  short: string;
  /** Its accessible name, which says what the pile is: "Attack with all 12 Goblin Token". */
  label: string;
  batch: BatchPayload;
}

/** The batch a pile on the table offers at a declaration: every one of its members, when the
 * prompt offers to declare each of them and none is declared yet; null otherwise, and for a
 * pile of one. `offered` is what the prompt offers each member, member by member. A pile past
 * the engine's limit declares its first 250, and says so. */
export function pileBatch(
  prompt: Prompt | null,
  name: string,
  offered: PromptOption[][],
  defender: Defender | null = null,
): PileBatch | null {
  if (
    !prompt ||
    (prompt.kind !== "declare_attackers" &&
      prompt.kind !== "declare_blockers") ||
    offered.length < 2
  )
    return null;
  const action =
    prompt.kind === "declare_attackers" ? "toggle_attacker" : "toggle_blocker";
  const all: ObjectId[] = [];
  for (const options of offered) {
    const option = options.find(
      (each) => each.action === action && !each.selected && each.object_id,
    );
    if (!option?.object_id) return null;
    all.push(option.object_id);
  }
  const objects = all.slice(0, BATCH_LIMIT);
  const aimed = action === "toggle_attacker" ? defender : null;
  const words = aimed ? `Attack ${aimed.name} with` : WORDS[action].declare;
  const count =
    objects.length === all.length
      ? `all ${objects.length}`
      : `${objects.length} of the ${all.length}`;
  return {
    text: `${words} ${count}`,
    short: count.replace(/^a/, "A"),
    label: `${words} ${count} ${name}`,
    batch: aimed ? { objects, then: { seat: aimed.seat } } : { objects },
  };
}
