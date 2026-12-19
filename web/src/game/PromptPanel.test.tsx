import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { client } from "../api";
import { GameContext, type GameContextValue } from "./Board";
import type { GameState } from "./connection";
import { objectIndex, optionsByObject, optionsBySeat } from "./model";
import { PromptPanel, SETTLE_MS } from "./PromptPanel";
import type { TimerView } from "./table/types";
import type {
  AmountEntry,
  GameView,
  PlayerView,
  Prompt,
  PromptOption,
  Snapshot,
} from "./types";
import { tableFixture } from "./table/fixtures";

vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  client: { GET: vi.fn(async () => ({ data: undefined })) },
}));

function option(id: string, action: PromptOption["action"]): PromptOption {
  return {
    id,
    action,
    label: null,
    object_id: null,
    seat: null,
    selected: false,
  };
}

function priority(id: string): Prompt {
  return {
    id,
    kind: "priority",
    message: `Prompt ${id}`,
    detail: null,
    options: [option("1", "pass"), option("2", "cast"), option("3", "cast")],
    amounts: null,
    piles: null,
    xmage_query: null,
  };
}

function amounts(id: string, entries: AmountEntry[], total: number): Prompt {
  return {
    id,
    kind: "assign_amounts",
    message: "Assign combat damage",
    detail: null,
    options: [],
    amounts: { total_min: total, total_max: total, entries },
    piles: null,
    xmage_query: null,
  };
}

const entry = (max: number, suggested: number): AmountEntry => ({
  label: "Blocker",
  min: 0,
  max,
  suggested,
});

function snapshot(revision: number, prompt: Prompt | null): Snapshot {
  return {
    game_id: "g1",
    revision,
    status: prompt ? "your_prompt" : "waiting",
    seat: 0,
    settings: {
      format: "legacy",
      rules_profile: "legacy",
      seats: [],
      skill: 3,
      turn_cap: 20,
      idle_timeout_seconds: 900,
      spectator_delay_seconds: 0,
    },
    prompt,
    view: null,
    result: null,
    log_count: 0,
    log_from: 0,
    log: [],
  };
}

function state(snap: Snapshot, pending = false): GameState {
  return {
    phase: "open",
    ended: null,
    seat: 0,
    role: "controller",
    spectating: false,
    coaching: null,
    coaches: [],
    controlled: true,
    takenOver: false,
    snapshot: snap,
    log: [],
    inspection: null,
    pending: pending
      ? {
          v: 1,
          game_id: "g1",
          action_id: "a",
          expected_revision: snap.revision,
          type: "submit_choice",
          payload: { option_id: "2" },
        }
      : null,
    refusal: null,
    interrupted: false,
    recovering: false,
    recovered: false,
    saved: null,
    savedTable: null,
    suspension: null,
    suspensionEnded: null,
    crowded: false,
    priority: null,
    presence: null,
    voteRefusal: null,
    pace: null,
    nudged: null,
    nudgeRefusal: null,
    chat: null,
    outbox: [],
    alliances: null,
    allianceRefusal: null,
  };
}

/** The panel inside the game's context, as GameScreen draws it for one state. */
function Panel({
  game,
  timer = null,
  onStopTimer = vi.fn(),
  onAnswer = vi.fn(),
  choose = vi.fn(),
  chooseBatch,
  defender,
  repeat,
}: {
  game: GameState;
  timer?: TimerView | null;
  onStopTimer?: () => void;
  onAnswer?: (payload: object) => void;
  choose?: (option: PromptOption) => void;
  chooseBatch?: GameContextValue["chooseBatch"];
  defender?: GameContextValue["defender"];
  repeat?: GameContextValue["repeat"];
}) {
  const prompt = game.snapshot?.prompt ?? null;
  const context: GameContextValue = {
    view: null,
    prompt,
    index: objectIndex(null),
    byObject: optionsByObject(prompt),
    bySeat: optionsBySeat(prompt),
    canAnswer: game.pending === null,
    observing: false,
    choose,
    chooseBatch,
    defender,
    repeat,
    zoom: vi.fn(),
    preview: vi.fn(),
  };
  return (
    <GameContext.Provider value={context}>
      <button type="button">Elsewhere on the board</button>
      <PromptPanel
        state={game}
        onAnswer={onAnswer}
        onTakeControl={vi.fn()}
        onConcede={vi.fn()}
        timer={timer}
        onStopTimer={onStopTimer}
      />
    </GameContext.Provider>
  );
}

describe("the amounts form", () => {
  it("starts each prompt from its own entries, even when the lengths differ", () => {
    const view = render(
      <Panel
        game={state(
          snapshot(5, amounts("a", [entry(4, 2), entry(4, 1), entry(4, 1)], 4)),
        )}
      />,
    );
    // The next prompt arrives with the waiting state in between never drawn.
    view.rerender(
      <Panel
        game={state(snapshot(7, amounts("b", [entry(2, 1), entry(2, 1)], 2)))}
      />,
    );
    const inputs = screen.getAllByRole("spinbutton");
    expect(inputs.map((input) => (input as HTMLInputElement).value)).toEqual([
      "1",
      "1",
    ]);
    expect(
      screen.getByRole("button", { name: "Confirm amounts" }),
    ).toBeEnabled();
  });

  it("keeps what the player typed when the same prompt comes at a new revision", () => {
    const prompt = () => amounts("a", [entry(4, 2), entry(4, 2)], 4);
    const view = render(<Panel game={state(snapshot(5, prompt()))} />);
    const [first, second] = screen.getAllByRole("spinbutton");
    fireEvent.change(first, { target: { value: "3" } });
    fireEvent.change(second, { target: { value: "1" } });
    view.rerender(<Panel game={state(snapshot(6, prompt()))} />);
    expect(
      screen
        .getAllByRole("spinbutton")
        .map((input) => (input as HTMLInputElement).value),
    ).toEqual(["3", "1"]);
  });
});

describe("large boards (v0.9.12)", () => {
  const goblin = (id: string, selected = false): PromptOption => ({
    id,
    action: "toggle_attacker",
    label: "Goblin",
    object_id: `o${id}`,
    seat: null,
    selected,
  });
  const attack: Prompt = {
    id: "a",
    kind: "declare_attackers",
    message: "Select attackers",
    detail: null,
    options: [
      goblin("1"),
      goblin("2"),
      goblin("3", true),
      goblin("4", true),
      option("5", "done"),
    ],
    amounts: null,
    piles: null,
    xmage_query: null,
  };

  it("declares and withdraws like creatures with one command, by a button the keyboard reaches", () => {
    const chooseBatch = vi.fn();
    const choose = vi.fn();
    render(
      <Panel
        game={state(snapshot(5, attack))}
        choose={choose}
        chooseBatch={chooseBatch}
      />,
    );
    const several = screen.getByRole("heading", {
      level: 3,
      name: "Several at once",
    }).parentElement!;
    const all = within(several).getByRole("button", {
      name: "Attack with all 2 Goblin",
    });
    // An ordinary button: in the tab order, pressed with Enter or Space as any other.
    expect(all.tabIndex).toBe(0);
    all.focus();
    expect(document.activeElement).toBe(all);
    fireEvent.click(all);
    expect(chooseBatch).toHaveBeenCalledWith({ objects: ["o1", "o2"] });
    fireEvent.click(
      within(several).getByRole("button", {
        name: "Stop attacking with all 2 Goblin",
      }),
    );
    expect(chooseBatch).toHaveBeenLastCalledWith({
      objects: ["o3", "o4"],
      declare: false,
    });
    // Nothing is confirmed for the player, and each creature keeps its own button.
    expect(choose).not.toHaveBeenCalled();
    expect(document.querySelector('[data-action="done"]')).not.toBeNull();
    expect(
      screen.getAllByRole("button", { name: /Goblin$/, pressed: false }),
    ).toHaveLength(2);
  });

  it("chooses the defender first where several players may be attacked (v1.0.0)", () => {
    const chooseBatch = vi.fn();
    const aim = vi.fn();
    const defender = (chosen: number | null) => ({
      seats: [1, 2].map((seat) => ({ seat, name: `Seat ${seat}` })),
      chosen: chosen === null ? null : { seat: chosen, name: `Seat ${chosen}` },
      choose: aim,
    });
    const view = render(
      <Panel
        game={state(snapshot(5, attack))}
        chooseBatch={chooseBatch}
        defender={defender(null)}
      />,
    );
    // A radio group the keyboard reaches: each player the seat may attack, and "Ask me".
    const group = screen.getByRole("radiogroup", {
      name: "Aim several attackers at",
    });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((radio) => radio.textContent)).toEqual([
      "Seat 1",
      "Seat 2",
      "Ask me",
    ]);
    expect(radios.map((radio) => radio.getAttribute("aria-checked"))).toEqual([
      "false",
      "false",
      "true",
    ]);
    // With nobody chosen the batch carries no answer: the game asks once.
    fireEvent.click(
      screen.getByRole("button", { name: "Attack with all 2 Goblin" }),
    );
    expect(chooseBatch).toHaveBeenLastCalledWith({ objects: ["o1", "o2"] });
    fireEvent.click(radios[1]);
    expect(aim).toHaveBeenCalledWith(2);
    view.rerender(
      <Panel
        game={state(snapshot(5, attack))}
        chooseBatch={chooseBatch}
        defender={defender(2)}
      />,
    );
    expect(
      within(group).getByRole("radio", { name: "Seat 2" }),
    ).toHaveAttribute("aria-checked", "true");
    // Aimed: the button says whom, and the batch carries the answer.
    fireEvent.click(
      screen.getByRole("button", { name: "Attack Seat 2 with all 2 Goblin" }),
    );
    expect(chooseBatch).toHaveBeenLastCalledWith({
      objects: ["o1", "o2"],
      then: { seat: 2 },
    });
    // Withdrawing is aimed at nobody.
    fireEvent.click(
      screen.getByRole("button", { name: "Stop attacking with all 2 Goblin" }),
    );
    expect(chooseBatch).toHaveBeenLastCalledWith({
      objects: ["o3", "o4"],
      declare: false,
    });
    fireEvent.click(within(group).getByRole("radio", { name: "Ask me" }));
    expect(aim).toHaveBeenLastCalledWith(null);
    // In a duel there is nothing to choose.
    view.rerender(
      <Panel game={state(snapshot(5, attack))} chooseBatch={chooseBatch} />,
    );
    expect(screen.queryByRole("radiogroup")).toBeNull();
  });

  it("offers none where the screen sends no batch, or while an answer is on its way", () => {
    const { unmount } = render(<Panel game={state(snapshot(5, attack))} />);
    expect(
      screen.queryByRole("heading", { name: "Several at once" }),
    ).toBeNull();
    unmount();
    render(
      <Panel game={state(snapshot(5, attack), true)} chooseBatch={vi.fn()} />,
    );
    expect(
      screen.getByRole("button", { name: "Attack with all 2 Goblin" }),
    ).toBeDisabled();
  });

  it("lists a yield with the passes, never on an object", () => {
    const prompt: Prompt = {
      ...priority("y"),
      options: [
        option("1", "pass"),
        option("2", "pass_until_stack_resolved"),
        {
          ...option("3", "yield"),
          label: "Pass, and keep passing for Impact Tremors",
        },
      ],
    };
    const choose = vi.fn();
    render(<Panel game={state(snapshot(5, prompt))} choose={choose} />);
    const passing = screen.getByRole("heading", {
      level: 3,
      name: "Keep passing",
    }).parentElement!;
    fireEvent.click(
      within(passing).getByRole("button", {
        name: "Pass, and keep passing for Impact Tremors",
      }),
    );
    expect(choose).toHaveBeenCalledWith(prompt.options[2]);
  });

  it("lists the yield that outlasts the turn beside it (v1.0.0)", () => {
    const prompt: Prompt = {
      ...priority("y"),
      options: [
        option("1", "pass"),
        {
          ...option("2", "yield"),
          label: "Pass, and keep passing for Impact Tremors",
        },
        {
          ...option("3", "yield_always"),
          label: "Pass, and keep passing for Impact Tremors until you stop it",
        },
      ],
    };
    const choose = vi.fn();
    render(<Panel game={state(snapshot(5, prompt))} choose={choose} />);
    const passing = screen.getByRole("heading", {
      level: 3,
      name: "Keep passing",
    }).parentElement!;
    fireEvent.click(
      within(passing).getByRole("button", {
        name: "Pass, and keep passing for Impact Tremors until you stop it",
      }),
    );
    expect(choose).toHaveBeenCalledWith(prompt.options[2]);
  });
});

describe("one answer for the rest of a group (v1.0.0)", () => {
  const target: Prompt = {
    id: "t",
    kind: "choose_target",
    message: "Select any target",
    detail: null,
    options: [
      { ...option("1", "choose"), label: "Bob", seat: 1 },
      { ...option("2", "choose"), label: "Grizzly Bears", object_id: "o7" },
    ],
    amounts: null,
    piles: null,
    xmage_query: null,
    repeat: { more: 11 },
  };

  it("offers a box above the choices, which says what it does and when it ends", () => {
    const set = vi.fn();
    render(
      <Panel game={state(snapshot(5, target))} repeat={{ on: false, set }} />,
    );
    const box = screen.getByRole("checkbox", {
      name: "The same target for the other 11",
    });
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(
      /gives your answer again each time it asks this same question for the same card.*when you press Escape/,
    );
    fireEvent.click(box);
    expect(set).toHaveBeenCalledWith(true);
    // The choices are the prompt's own, as ever.
    expect(screen.getByRole("button", { name: "Bob" })).toBeEnabled();
  });

  it("shows the box ticked, and takes the tick back", () => {
    const set = vi.fn();
    render(
      <Panel game={state(snapshot(5, target))} repeat={{ on: true, set }} />,
    );
    const box = screen.getByRole("checkbox", {
      name: "The same target for the other 11",
    });
    expect(box).toBeChecked();
    fireEvent.click(box);
    expect(set).toHaveBeenCalledWith(false);
  });

  it("offers none where the game does not, and none can be ticked while an answer is on its way", () => {
    const { unmount } = render(<Panel game={state(snapshot(5, target))} />);
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    unmount();
    render(
      <Panel
        game={state(snapshot(5, target), true)}
        repeat={{ on: false, set: vi.fn() }}
      />,
    );
    expect(
      screen.getByRole("checkbox", {
        name: "The same target for the other 11",
      }),
    ).toBeDisabled();
  });
});

describe("paying mana", () => {
  it("lists a special payment with the other mana options", () => {
    const prompt: Prompt = {
      id: "m",
      kind: "pay_mana",
      message: "Pay {2}{R}",
      detail: null,
      options: [
        option("1", "tap_source"),
        option("2", "special_payment"),
        option("3", "cancel"),
      ],
      amounts: null,
      piles: null,
      xmage_query: null,
    };
    render(<Panel game={state(snapshot(5, prompt))} />);
    const mana = screen.getByRole("heading", {
      level: 3,
      name: "Mana",
    }).parentElement!;
    expect(
      Array.from(mana.querySelectorAll("[data-option]")).map(
        (button) => button.textContent,
      ),
    ).toEqual(["Tap", "Special payment"]);
  });

  it("puts the pool's mana first, ahead of the sources to tap (v0.8.0)", () => {
    const prompt: Prompt = {
      id: "p",
      kind: "pay_mana",
      message: "Pay {1}{G}",
      detail: null,
      options: [
        option("1", "tap_source"),
        option("2", "tap_source"),
        option("3", "use_pool"),
        option("4", "cancel"),
      ],
      amounts: null,
      piles: null,
      xmage_query: null,
    };
    render(<Panel game={state(snapshot(5, prompt))} />);
    const mana = screen.getByRole("heading", {
      level: 3,
      name: "Mana",
    }).parentElement!;
    expect(
      Array.from(mana.querySelectorAll("[data-option]")).map((button) =>
        button.getAttribute("data-option"),
      ),
    ).toEqual(["3", "1", "2"]);
  });
});

describe("the choices keep their place (v1.1.2)", () => {
  // The owner's report of 2026-12-19: paying from his mana pool, the cost's line shrank, the
  // choices slid up under his pointer, and the next press sacrificed his Black Lotus.
  const source = (id: string, label: string): PromptOption => ({
    ...option(id, "tap_source"),
    label,
  });
  const pay = (
    id: string,
    message: string,
    options: PromptOption[],
  ): Prompt => ({
    id,
    kind: "pay_mana",
    message,
    detail: null,
    options: [...options, option("x", "cancel")],
    amounts: null,
    piles: null,
    xmage_query: null,
  });
  const spacer = () => document.querySelector<HTMLElement>("[data-steady]")!;

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  /** jsdom lays nothing out: the first choice is at `natural`, lower by the spacer before it. */
  function layOut(top: { natural: number; apart?: number }) {
    vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(
      function (this: HTMLElement) {
        const before = this.previousElementSibling;
        if (!(before instanceof HTMLElement) || !before.dataset.steady)
          return 0;
        const height = parseFloat(before.style.height) || 0;
        // A spacer with a height keeps the margins around it apart.
        return top.natural + height + (height > 0 ? (top.apart ?? 0) : 0);
      },
    );
  }

  it("never moves the first choice up while one kind of question is asked again", () => {
    const top = { natural: 120 };
    layOut(top);
    const swamps = [source("1", "Swamp"), source("2", "Swamp")];
    const { rerender } = render(
      <Panel game={state(snapshot(1, pay("a", "Pay {4}{B}{B}{B}", swamps)))} />,
    );
    expect(spacer().dataset.steady).toBe("true");
    expect(spacer().style.height).toBe("");
    // The cost is on one line now: the room its second line took is kept.
    top.natural = 96;
    rerender(<Panel game={state(snapshot(2, pay("b", "Pay {B}", swamps)))} />);
    expect(spacer().style.height).toBe("24px");
    // A longer question takes more, and keeps that.
    top.natural = 130;
    rerender(<Panel game={state(snapshot(3, pay("c", "Pay {B}", swamps)))} />);
    expect(spacer().style.height).toBe("");
    top.natural = 96;
    rerender(<Panel game={state(snapshot(4, pay("d", "Pay {B}", swamps)))} />);
    expect(spacer().style.height).toBe("34px");
    // The table waits in between: the next payment's choices are still where they were.
    rerender(<Panel game={state(snapshot(5, null))} />);
    rerender(<Panel game={state(snapshot(6, pay("e", "Pay {B}", swamps)))} />);
    expect(spacer().style.height).toBe("34px");
    // Another kind of question starts again from its own lines, and so does the payment after it.
    top.natural = 80;
    rerender(<Panel game={state(snapshot(7, priority("f")))} />);
    expect(spacer().style.height).toBe("");
    top.natural = 96;
    rerender(<Panel game={state(snapshot(8, pay("g", "Pay {B}", swamps)))} />);
    expect(spacer().style.height).toBe("");
  });

  it("takes back what the spacer's own margins add", () => {
    const top = { natural: 120, apart: 6 };
    layOut(top);
    const swamps = [source("1", "Swamp")];
    const { rerender } = render(
      <Panel game={state(snapshot(1, pay("a", "Pay {4}{B}{B}{B}", swamps)))} />,
    );
    top.natural = 96;
    rerender(<Panel game={state(snapshot(2, pay("b", "Pay {B}", swamps)))} />);
    expect(spacer().style.height).toBe("18px");
  });

  /** A press of the mouse at a place, as a browser sends it. */
  const press = (control: Element) =>
    fireEvent.click(control, { detail: 1, clientX: 40, clientY: 200 });
  /** jsdom draws nothing: the choice the resting pointer is over has a box around the press. */
  function pointerOver(id: () => string | null) {
    const box = (x: number, y: number, w: number, h: number) =>
      ({
        x,
        y,
        width: w,
        height: h,
        left: x,
        top: y,
        right: x + w,
        bottom: y + h,
        toJSON: () => ({}),
      }) as DOMRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        const under = id();
        return under !== null && this.dataset.option === under
          ? box(20, 180, 400, 40)
          : box(0, 0, 0, 0);
      },
    );
  }
  const choice = (id: string) =>
    document.querySelector<HTMLElement>(`[data-option="${id}"]`)!;

  it("holds a choice that slid under a resting pointer, unless it is the same again", () => {
    vi.useFakeTimers();
    let under: string | null = null;
    pointerOver(() => under);
    const choose = vi.fn();
    const lotus = source("3", "Black Lotus");
    const { rerender } = render(
      <Panel
        choose={choose}
        game={state(
          snapshot(
            1,
            pay("a", "Pay {B}{B}", [
              source("1", "Swamp"),
              source("2", "Swamp"),
              lotus,
            ]),
          ),
        )}
      />,
    );
    press(choice("1"));
    expect(choose).toHaveBeenCalledTimes(1);
    // The other Swamp came under the pointer: the same again, pressed at once.
    under = "2";
    rerender(
      <Panel
        choose={choose}
        game={state(
          snapshot(2, pay("b", "Pay {B}", [source("2", "Swamp"), lotus])),
        )}
      />,
    );
    expect(choice("2").dataset.settling).toBeUndefined();
    press(choice("2"));
    expect(choose).toHaveBeenCalledTimes(2);
    // Now the Black Lotus did: a press already on its way does nothing.
    under = "3";
    rerender(
      <Panel
        choose={choose}
        game={state(snapshot(3, pay("c", "Pay {B}", [lotus])))}
      />,
    );
    expect(choice("3").dataset.settling).toBe("true");
    press(choice("3"));
    expect(choose).toHaveBeenCalledTimes(2);
    // Cancel beside it is not held: only what is under the pointer is.
    expect(choice("x").dataset.settling).toBeUndefined();
    // A moment later it is a choice like any other.
    act(() => {
      vi.advanceTimersByTime(SETTLE_MS);
    });
    expect(choice("3").dataset.settling).toBeUndefined();
    press(choice("3"));
    expect(choose).toHaveBeenCalledTimes(3);
    expect(choose).toHaveBeenLastCalledWith(lotus);
  });

  it("never holds the keyboard, nor a pointer that has moved", () => {
    vi.useFakeTimers();
    let under: string | null = null;
    pointerOver(() => under);
    const choose = vi.fn();
    const lotus = source("3", "Black Lotus");
    const first = pay("a", "Pay {B}{B}", [source("1", "Swamp"), lotus]);
    const { rerender } = render(
      <Panel choose={choose} game={state(snapshot(1, first))} />,
    );
    press(choice("1"));
    under = "3";
    rerender(
      <Panel
        choose={choose}
        game={state(snapshot(2, pay("b", "Pay {B}", [lotus])))}
      />,
    );
    expect(choice("3").dataset.settling).toBe("true");
    // Enter or Space on the focused choice: a click with no place.
    fireEvent.click(choice("3"));
    expect(choose).toHaveBeenCalledTimes(2);

    // The same slide again; this time the player moves the pointer onto the choice they mean.
    rerender(<Panel choose={choose} game={state(snapshot(3, first))} />);
    press(choice("1"));
    rerender(
      <Panel
        choose={choose}
        game={state(snapshot(4, pay("c", "Pay {B}", [lotus])))}
      />,
    );
    expect(choice("3").dataset.settling).toBe("true");
    fireEvent.pointerMove(choice("3"), { clientX: 40, clientY: 230 });
    expect(choice("3").dataset.settling).toBeUndefined();
    press(choice("3"));
    expect(choose).toHaveBeenCalledTimes(4);
  });

  it("holds nothing where the pointer rests on no choice", () => {
    pointerOver(() => null);
    const choose = vi.fn();
    const lotus = source("3", "Black Lotus");
    const { rerender } = render(
      <Panel
        choose={choose}
        game={state(
          snapshot(1, pay("a", "Pay {B}{B}", [source("1", "Swamp"), lotus])),
        )}
      />,
    );
    press(choice("1"));
    rerender(
      <Panel
        choose={choose}
        game={state(snapshot(2, pay("b", "Pay {B}", [lotus])))}
      />,
    );
    expect(choice("3").dataset.settling).toBeUndefined();
    press(choice("3"));
    expect(choose).toHaveBeenCalledTimes(2);
  });
});

describe("the prompt on screen", () => {
  it("is named on the panel, for the browser tests to wait on", () => {
    const view = render(<Panel game={state(snapshot(5, priority("A")))} />);
    const panel = () => document.querySelector("section")!;
    expect(panel()).toHaveAttribute("data-prompt", "A");
    expect(panel()).toHaveAttribute("data-revision", "5");
    view.rerender(<Panel game={state(snapshot(6, null))} />);
    expect(panel()).not.toHaveAttribute("data-prompt");
    expect(panel()).toHaveAttribute("data-revision", "6");
  });
});

describe("keyboard focus in the prompt panel", () => {
  it("moves to the next prompt's first control after an answer from the panel", () => {
    const view = render(<Panel game={state(snapshot(5, priority("A")))} />);
    document.querySelector<HTMLElement>('[data-option="2"]')!.focus();

    // The answer is sent, then the table waits: the focused button is disabled, then removed.
    view.rerender(<Panel game={state(snapshot(5, priority("A")), true)} />);
    view.rerender(<Panel game={state(snapshot(6, null))} />);
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { level: 2, name: /Table/ }),
    );

    view.rerender(<Panel game={state(snapshot(7, priority("B")))} />);
    const first = document.querySelector("[data-first]");
    expect(first).toHaveTextContent("Pass priority");
    expect(document.activeElement).toBe(first);
  });

  it("returns to the same control when the same prompt is enabled again", () => {
    const view = render(<Panel game={state(snapshot(5, priority("A")))} />);
    const third = document.querySelector<HTMLElement>('[data-option="3"]')!;
    third.focus();
    // Chromium drops focus from a button as it is disabled (jsdom does not, so the test does).
    third.blur();
    view.rerender(<Panel game={state(snapshot(5, priority("A")), true)} />);
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { level: 2, name: /Priority/ }),
    );
    // The answer is refused: the prompt is enabled again.
    view.rerender(<Panel game={state(snapshot(5, priority("A")))} />);
    expect(document.activeElement).toBe(
      document.querySelector('[data-option="3"]'),
    );
  });

  it("leaves focus alone once the player has moved on to the board", () => {
    const view = render(<Panel game={state(snapshot(5, priority("A")))} />);
    document.querySelector<HTMLElement>("[data-first]")!.focus();
    const board = screen.getByRole("button", {
      name: "Elsewhere on the board",
    });
    fireEvent.pointerDown(board);
    board.focus();
    view.rerender(<Panel game={state(snapshot(6, null))} />);
    view.rerender(<Panel game={state(snapshot(7, priority("B")))} />);
    expect(document.activeElement).toBe(board);
  });
});

function attackers(selected: boolean): Prompt {
  return {
    id: "d",
    kind: "declare_attackers",
    message: "Declare attackers",
    detail: null,
    options: [
      option("1", "done"),
      { ...option("2", "toggle_attacker"), selected },
      option("3", "all_attack"),
    ],
    amounts: null,
    piles: null,
    xmage_query: null,
  };
}

describe("the lead diamonds", () => {
  it("lead with the primary and Attack With All, named with what they do", () => {
    render(<Panel game={state(snapshot(5, attackers(false)))} />);
    const first = document.querySelector("[data-first]")!;
    expect(first).toHaveAccessibleName("No Attacks (Done)");
    expect(first).toHaveAttribute("aria-keyshortcuts", "P");
    const all = document.querySelector('[data-action="all_attack"]')!;
    expect(all).toHaveAccessibleName("Attack With All");
    // Each option appears once: Attack With All has left the Combat group.
    const combat = screen.getByRole("heading", {
      level: 3,
      name: "Combat",
    }).parentElement!;
    expect(
      within(combat)
        .getAllByRole("button")
        .map((button) => button.dataset.action),
    ).toEqual(["toggle_attacker"]);
    expect(document.querySelectorAll('[data-option="3"]')).toHaveLength(1);
  });

  it("say Attack once an attacker is chosen, and Continue for a pass", () => {
    const view = render(<Panel game={state(snapshot(5, attackers(true)))} />);
    expect(document.querySelector("[data-first]")).toHaveAccessibleName(
      "Attack (Done)",
    );
    view.rerender(<Panel game={state(snapshot(6, priority("A")))} />);
    const first = document.querySelector("[data-first]")!;
    expect(first).toHaveAccessibleName("Continue (Pass priority)");
    // The words beside the diamond are only the table's own short ones.
    expect(
      first.querySelector("span:not([aria-hidden])")?.firstChild,
    ).toHaveProperty("textContent", "Continue");
  });

  it("add Stop Timer after them while the timer runs, and move focus off it once stopped", () => {
    const running: TimerView = {
      key: "A|s1",
      phase: "running",
      remainingMs: 6000,
      totalMs: 8000,
      subject: "Bot 1's Lightning Bolt",
    };
    const onStopTimer = vi.fn();
    const view = render(
      <Panel
        game={state(snapshot(5, priority("A")))}
        timer={running}
        onStopTimer={onStopTimer}
      />,
    );
    const stop = screen.getByRole("button", { name: "Stop Timer" });
    expect(stop).toHaveAttribute("data-timer-stop");
    expect(stop).toHaveAttribute("aria-keyshortcuts", "Space T");
    expect(stop).not.toHaveAttribute("data-option");
    const buttons: Element[] = Array.from(document.querySelectorAll("button"));
    expect(buttons.indexOf(stop)).toBe(
      buttons.indexOf(
        document.querySelector<HTMLButtonElement>("[data-first]")!,
      ) + 1,
    );
    stop.focus();
    fireEvent.click(stop);
    expect(onStopTimer).toHaveBeenCalledTimes(1);
    // jsdom keeps focus on a removed button's place as the body, as Chromium does.
    stop.blur();
    view.rerender(
      <Panel
        game={state(snapshot(5, priority("A")))}
        timer={{ ...running, phase: "stopped" }}
        onStopTimer={onStopTimer}
      />,
    );
    expect(screen.queryByRole("button", { name: "Stop Timer" })).toBeNull();
    expect(document.activeElement).toBe(document.querySelector("[data-first]"));
  });
});

function labelled(id: string, label: string): PromptOption {
  return { ...option(id, "choose"), label };
}

describe("long choices", () => {
  it("are filtered as the player types, and Enter takes the only match", () => {
    const labels = [
      ...Array.from({ length: 300 }, (_, i) => `Type ${i}`),
      "Goblin",
    ];
    const prompt: Prompt = {
      id: "c",
      kind: "choose_choice",
      message: "Choose a creature type",
      detail: null,
      options: labels.map((label, i) => labelled(String(i + 1), label)),
      amounts: null,
      piles: null,
      xmage_query: null,
    };
    const choose = vi.fn();
    render(<Panel game={state(snapshot(5, prompt))} choose={choose} />);
    const filter = screen.getByRole("searchbox", {
      name: "Filter 301 choices",
    });
    fireEvent.change(filter, { target: { value: "gob" } });
    const shown = Array.from(
      document.querySelectorAll<HTMLElement>('[data-action="choose"]'),
    ).map((button) => button.textContent);
    expect(shown).toEqual(["Goblin"]);
    fireEvent.keyDown(filter, { key: "Enter" });
    expect(choose).toHaveBeenCalledWith(
      expect.objectContaining({ label: "Goblin" }),
    );
  });

  it("keep a short list as plain buttons", () => {
    const prompt: Prompt = {
      id: "c",
      kind: "choose_choice",
      message: "Choose a color",
      detail: null,
      options: ["White", "Blue", "Black", "Red", "Green"].map((label, i) =>
        labelled(String(i + 1), label),
      ),
      amounts: null,
      piles: null,
      xmage_query: null,
    };
    render(<Panel game={state(snapshot(5, prompt))} />);
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(screen.getByRole("button", { name: "Green" })).toBeEnabled();
  });
});

describe("naming a card", () => {
  const prompt: Prompt = {
    id: "n",
    kind: "choose_name",
    message: "Choose a card name",
    detail: null,
    options: [labelled("1", "Three Tree City")],
    amounts: null,
    piles: null,
    xmage_query: null,
  };

  it("sends the typed name, and offers the cards the player can see", async () => {
    vi.useFakeTimers();
    const search = vi.mocked(client.GET);
    search.mockResolvedValue({
      data: { items: [{ name: "Black Lotus" }] },
    } as never);
    const onAnswer = vi.fn();
    render(<Panel game={state(snapshot(5, prompt))} onAnswer={onAnswer} />);
    expect(
      screen.getByRole("heading", { level: 3, name: "Cards you can see" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Three Tree City" }),
    ).toBeEnabled();
    const input = screen.getByRole("combobox", { name: "Card name" });
    fireEvent.change(input, { target: { value: "  black lot" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300);
    });
    expect(search).toHaveBeenCalledWith("/api/v1/cards", {
      params: { query: { q: '"black lot"', page_size: 8 } },
    });
    expect(
      Array.from(document.querySelectorAll("datalist option")).map(
        (option) => (option as HTMLOptionElement).value,
      ),
    ).toEqual(["Black Lotus"]);
    fireEvent.change(input, { target: { value: " Black Lotus " } });
    fireEvent.click(screen.getByRole("button", { name: "Name this card" }));
    expect(onAnswer).toHaveBeenCalledWith({ text: "Black Lotus" });
    vi.useRealTimers();
  });
});

describe("turn control (rule 723, v0.5.1)", () => {
  function seated(
    seat: number,
    name: string,
    controlledBy: number | null,
  ): PlayerView {
    return {
      seat,
      name,
      controlled_by: controlledBy,
      life: 20,
      counters: {},
      library_count: 40,
      hand_count: 3,
      graveyard: [],
      exile: [],
      mana_pool: {
        white: 0,
        blue: 0,
        black: 0,
        red: 0,
        green: 0,
        colorless: 0,
      },
      lost: false,
      won: false,
      color_identity: null,
      command_zone: [],
      commanders: [],
    };
  }
  /** Ada's view (seat 0) at a table with bob (seat 1), in bob's turn 8. */
  function view(you: number | null, bob: number | null): GameView {
    return {
      seat: 0,
      turn: 8,
      active_seat: you === null ? 1 : 0,
      priority_seat: you === null ? 1 : 0,
      phase: "precombat_main",
      step: "precombat_main",
      you: seated(0, "ada", you),
      opponents: [seated(1, "bob", bob)],
      hand: [],
      battlefield: [],
      stack: [],
      combat: [],
      revealed: [],
      looked_at: [],
      messages: [],
      priority: null,
    };
  }

  it("marks a choice made for the player whose turn you control as theirs", () => {
    const snap = {
      ...snapshot(5, { ...priority("p"), for_seat: 1 }),
      view: view(null, 0),
    };
    render(<Panel game={state(snap)} />);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      /^Priority for bob/,
    );
    expect(
      screen.getByText("You make this choice for bob: you control bob’s turn."),
    ).toBeInTheDocument();
    // The choice itself is the prompt's as ever: its options are answered as any other.
    expect(screen.getByText("Prompt p")).toBeInTheDocument();
  });

  it("names nobody else's decision on your own prompts", () => {
    const snap = { ...snapshot(5, priority("p")), view: view(null, null) };
    render(<Panel game={state(snap)} />);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      /^Priority(?! for)/,
    );
    expect(screen.queryByText(/you control/)).toBeNull();
  });

  it("tells the controlled player who makes their choices", () => {
    const snap = { ...snapshot(5, null), view: view(1, null) };
    render(<Panel game={state(snap)} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "bob controls your turn and makes your choices while the control lasts.",
    );
  });
});

describe("Two-Headed Giant's team decisions (rules 805.5 to 805.7, v0.6.1)", () => {
  it("says on a priority prompt whether a pass passes for the team", () => {
    const passed = { ...priority("p"), team: { teammate_passed: true } };
    const { unmount } = render(<Panel game={state(snapshot(5, passed))} />);
    expect(
      screen.getByText(
        "Your teammate has passed: a pass now passes for your team, and the other team gets priority.",
      ),
    ).toBeInTheDocument();
    unmount();
    const holding = { ...priority("q"), team: { teammate_passed: false } };
    render(<Panel game={state(snapshot(6, holding))} />);
    expect(
      screen.getByText(
        "Your team has priority: after a pass, your teammate may still act before the other team.",
      ),
    ).toBeInTheDocument();
  });

  it("adds nothing to prompts outside team games", () => {
    render(<Panel game={state(snapshot(5, priority("p")))} />);
    expect(document.querySelector("[data-team-note]")).toBeNull();
  });
});

describe("the top of a library a card shows (v0.9.14)", () => {
  const listed = () =>
    screen.queryByRole("heading", {
      name: "Looking at: Top of your library",
    }) !== null;

  function shown(change: (snap: Snapshot) => void): boolean {
    const snap = tableFixture("revealed").snapshot;
    change(snap);
    const view = render(<Panel game={state(snap)} />);
    const found = listed();
    // What is revealed from elsewhere stays in the column whatever the library does.
    expect(
      screen.getByRole("heading", { name: "Revealed: Bot 2's hand" }),
    ).toBeInTheDocument();
    view.unmount();
    return found;
  }

  it("is listed by the library on the table, not in the prompt column", () => {
    // A group the view does not place in a library is listed, as before.
    expect(shown(() => {})).toBe(true);
    // The library's own: the pile on the table lists it.
    expect(
      shown((snap) => {
        snap.view!.looked_at[0].library_seat = 0;
      }),
    ).toBe(false);
    // At priority it stays with the library even when one of its cards may be cast.
    expect(
      shown((snap) => {
        const group = snap.view!.looked_at[0];
        group.library_seat = 0;
        snap.prompt = {
          ...snap.prompt!,
          kind: "priority",
          options: [
            {
              id: "90",
              action: "cast",
              label: null,
              object_id: group.cards[0].id,
              seat: null,
              selected: false,
            },
          ],
        };
      }),
    ).toBe(false);
    // A choice asked of its cards is shown in the column too, so that it cannot be missed.
    expect(
      shown((snap) => {
        const group = snap.view!.looked_at[0];
        group.library_seat = 0;
        snap.prompt!.options.push({
          id: "91",
          action: "choose",
          label: null,
          object_id: group.cards[0].id,
          seat: null,
          selected: false,
        });
      }),
    ).toBe(true);
  });
});
