import { describe, expect, it } from "vitest";
import { BATCH_LIMIT, batchGroups, defendersOf, pileBatch } from "./batch";
import type { GameView, PlayerView, Prompt, PromptOption } from "./types";

function toggle(
  id: number,
  label: string | null,
  selected = false,
  action: PromptOption["action"] = "toggle_attacker",
): PromptOption {
  return {
    id: String(id),
    action,
    label,
    object_id: `o${id}`,
    seat: null,
    selected,
  };
}

function declaration(kind: Prompt["kind"], options: PromptOption[]): Prompt {
  return {
    id: "p",
    kind,
    message: "",
    detail: null,
    options: [
      ...options,
      {
        id: "done",
        action: "done",
        label: "Done",
        object_id: null,
        seat: null,
        selected: false,
      },
    ],
    amounts: null,
    piles: null,
    xmage_query: null,
  };
}

describe("batch groups", () => {
  it("offers each name with two or more, the declared apart from the undeclared", () => {
    const groups = batchGroups(
      declaration("declare_attackers", [
        toggle(1, "Goblin"),
        toggle(2, "Goblin"),
        toggle(3, "Goblin", true),
        toggle(4, "Goblin", true),
        toggle(5, "Goblin"),
        toggle(6, "Hill Giant"),
        toggle(7, "Soldier", true),
      ]),
    );
    expect(groups.map((group) => [group.text, group.batch])).toEqual([
      ["Attack with all 3 Goblin", { objects: ["o1", "o2", "o5"] }],
      [
        "Stop attacking with all 2 Goblin",
        { objects: ["o3", "o4"], declare: false },
      ],
    ]);
  });

  it("words a block, and leaves the attacker to the game's question", () => {
    const [group] = batchGroups(
      declaration("declare_blockers", [
        toggle(1, "Saproling", false, "toggle_blocker"),
        toggle(2, "Saproling", false, "toggle_blocker"),
      ]),
    );
    expect(group.text).toBe("Block with all 2 Saproling");
    expect(group.batch).toEqual({ objects: ["o1", "o2"] });
  });

  it("leaves out what the seat cannot name, and every other prompt", () => {
    // Face-down creatures have no label: each is declared by itself.
    expect(
      batchGroups(
        declaration("declare_attackers", [toggle(1, null), toggle(2, null)]),
      ),
    ).toEqual([]);
    expect(
      batchGroups({
        ...declaration("declare_attackers", [
          toggle(1, "Goblin"),
          toggle(2, "Goblin"),
        ]),
        kind: "priority",
      }),
    ).toEqual([]);
    expect(batchGroups(null)).toEqual([]);
  });

  it("names how many it takes when a board holds more than one command does", () => {
    const many = Array.from({ length: BATCH_LIMIT + 50 }, (_, index) =>
      toggle(index + 1, "Goblin"),
    );
    const [group] = batchGroups(declaration("declare_attackers", many));
    expect(group.batch.objects).toHaveLength(BATCH_LIMIT);
    expect(group.text).toBe(`Attack with ${BATCH_LIMIT} of the 300 Goblin`);
  });
});

// v1.0.0 (the owner's decision 47): the defender first, and a pile's own button.

function seated(seat: number, change: Partial<PlayerView> = {}): PlayerView {
  return { seat, name: `Player ${seat}`, lost: false, ...change } as PlayerView;
}
function table(you: PlayerView | null, opponents: PlayerView[]): GameView {
  return { you, opponents } as unknown as GameView;
}

describe("the defender of a batch of attackers", () => {
  const attack = declaration("declare_attackers", [toggle(1, "Goblin")]);

  it("is chosen among the opponents the seat may attack, where there are several", () => {
    const view = table(seated(0), [seated(1), seated(2), seated(3)]);
    expect(defendersOf(view, attack)).toEqual([1, 2, 3]);
    // A player who is out is nobody's defender.
    expect(
      defendersOf(
        table(seated(0), [seated(1), seated(2, { lost: true }), seated(3)]),
        attack,
      ),
    ).toEqual([1, 3]);
  });

  it("is no choice in a duel, at another prompt, or for one who only watches", () => {
    expect(defendersOf(table(seated(0), [seated(1)]), attack)).toEqual([]);
    expect(
      defendersOf(
        table(seated(0), [seated(1), seated(2, { lost: true })]),
        attack,
      ),
    ).toEqual([]);
    const view = table(seated(0), [seated(1), seated(2)]);
    expect(
      defendersOf(view, declaration("declare_blockers", [toggle(1, "Goblin")])),
    ).toEqual([]);
    expect(defendersOf(view, null)).toEqual([]);
    expect(defendersOf(table(null, [seated(1), seated(2)]), attack)).toEqual(
      [],
    );
    expect(defendersOf(null, attack)).toEqual([]);
  });

  it("is never a teammate, and at King's Table only a player the seat can attack now", () => {
    // Two-Headed Giant: the other team's two players.
    expect(
      defendersOf(
        table(seated(0, { team: 0 }), [
          seated(1, { team: 0 }),
          seated(2, { team: 1 }),
          seated(3, { team: 1 }),
        ]),
        attack,
      ),
    ).toEqual([2, 3]);
    // King's Table: range and teams leave two of the five.
    expect(
      defendersOf(
        table(seated(0, { team: 0 }), [
          seated(1, { team: 0, attackable: false }),
          seated(2, { team: 0, attackable: false }),
          seated(3, { team: 1, attackable: true }),
          seated(4, { team: 1, attackable: false }),
          seated(5, { team: 1, attackable: true }),
        ]),
        attack,
      ),
    ).toEqual([3, 5]);
  });

  it("is said by a batch of attackers, which carries the answer; nothing else changes", () => {
    const prompt = declaration("declare_attackers", [
      toggle(1, "Goblin"),
      toggle(2, "Goblin"),
      toggle(3, "Goblin", true),
      toggle(4, "Goblin", true),
    ]);
    const groups = batchGroups(prompt, { seat: 2, name: "Bob" });
    expect(groups.map((group) => [group.text, group.batch])).toEqual([
      [
        "Attack Bob with all 2 Goblin",
        { objects: ["o1", "o2"], then: { seat: 2 } },
      ],
      // Withdrawing asks nothing: it is aimed at nobody.
      [
        "Stop attacking with all 2 Goblin",
        { objects: ["o3", "o4"], declare: false },
      ],
    ]);
    // Blockers are aimed at an attacker, which the game asks for: no defender is carried.
    const block = declaration("declare_blockers", [
      toggle(1, "Wall", false, "toggle_blocker"),
      toggle(2, "Wall", false, "toggle_blocker"),
    ]);
    expect(batchGroups(block, { seat: 2, name: "Bob" })[0]).toMatchObject({
      text: "Block with all 2 Wall",
      batch: { objects: ["o1", "o2"] },
    });
  });
});

describe("a pile's own batch", () => {
  const attack = declaration("declare_attackers", [
    toggle(1, "Goblin Token"),
    toggle(2, "Goblin Token"),
    toggle(3, "Goblin Token"),
    toggle(4, "Goblin Token", true),
  ]);
  const offered = (...ids: number[]) =>
    ids.map((id) => attack.options.filter((each) => each.id === String(id)));

  it("declares every member, in a few words on the button and with the pile's name for a screen reader", () => {
    expect(pileBatch(attack, "Goblin Token", offered(1, 2, 3))).toEqual({
      text: "Attack with all 3",
      short: "All 3",
      label: "Attack with all 3 Goblin Token",
      batch: { objects: ["o1", "o2", "o3"] },
    });
    expect(
      pileBatch(attack, "Goblin Token", offered(1, 2, 3), {
        seat: 1,
        name: "Bob",
      }),
    ).toEqual({
      text: "Attack Bob with all 3",
      short: "All 3",
      label: "Attack Bob with all 3 Goblin Token",
      batch: { objects: ["o1", "o2", "o3"], then: { seat: 1 } },
    });
    const block = declaration("declare_blockers", [
      toggle(1, "Saproling", false, "toggle_blocker"),
      toggle(2, "Saproling", false, "toggle_blocker"),
    ]);
    expect(
      pileBatch(
        block,
        "Saproling",
        [1, 2].map((id) =>
          block.options.filter((each) => each.id === String(id)),
        ),
        { seat: 1, name: "Bob" },
      ),
    ).toEqual({
      text: "Block with all 2",
      short: "All 2",
      label: "Block with all 2 Saproling",
      batch: { objects: ["o1", "o2"] },
    });
  });

  it("is offered only when the prompt offers to declare every member, and for two or more", () => {
    // One member is declared already, or is offered nothing: the pile has no button.
    expect(pileBatch(attack, "Goblin Token", offered(1, 2, 4))).toBeNull();
    expect(
      pileBatch(attack, "Goblin Token", [...offered(1, 2), []]),
    ).toBeNull();
    expect(pileBatch(attack, "Goblin Token", offered(1))).toBeNull();
    expect(pileBatch(null, "Goblin Token", offered(1, 2))).toBeNull();
    const priority = { ...attack, kind: "priority" as const };
    expect(pileBatch(priority, "Goblin Token", offered(1, 2))).toBeNull();
  });

  it("declares the engine's limit of a larger pile, and says so", () => {
    const many = Array.from({ length: BATCH_LIMIT + 5 }, (_, index) =>
      toggle(index + 1, "Goblin Token"),
    );
    const found = pileBatch(
      declaration("declare_attackers", many),
      "Goblin Token",
      many.map((each) => [each]),
    )!;
    expect(found.text).toBe(`Attack with ${BATCH_LIMIT} of the 255`);
    expect(found.short).toBe(`${BATCH_LIMIT} of the 255`);
    expect(found.batch.objects).toHaveLength(BATCH_LIMIT);
  });
});
