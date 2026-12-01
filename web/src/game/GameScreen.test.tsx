import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { useLayoutEffect, useState } from "react";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import { forgetRollout } from "../app/rollout";
import { ChatContext, type Chat } from "../chat/chat";
import { GameScreen } from "./GameScreen";
import { tableFixture } from "./table/fixtures";
import type {
  GameView,
  PlayerView,
  PriorityControls,
  Prompt,
  Snapshot,
} from "./types";

vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  client: { GET: vi.fn(async () => ({ data: undefined })) },
}));

/** The game's WebSocket, driven by the test in the server's place. */
class FakeSocket {
  static readonly OPEN = 1;
  static made: FakeSocket[] = [];
  readyState = 0;
  sent: { type: string; command?: Record<string, unknown> }[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.made.push(this);
  }
  send(data: string) {
    this.sent.push(JSON.parse(data));
  }
  close() {
    this.readyState = 3;
  }
  accept() {
    this.readyState = FakeSocket.OPEN;
    this.onopen?.();
  }
  deliver(message: object) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
  commands() {
    return this.sent.flatMap((message) =>
      message.type === "command" && message.command ? [message.command] : [],
    );
  }
}

function player(seat: number, name: string): PlayerView {
  return {
    seat,
    name,
    life: 20,
    counters: {},
    library_count: 40,
    hand_count: 7,
    graveyard: [],
    exile: [],
    mana_pool: { white: 0, blue: 0, black: 0, red: 0, green: 0, colorless: 0 },
    lost: false,
    won: false,
    color_identity: null,
    command_zone: [],
    commanders: [],
  };
}
// Alice's seat view: what her own tab and SysOp observing her game both receive.
const view: GameView = {
  seat: 0,
  turn: 12,
  active_seat: 0,
  priority_seat: 0,
  phase: "precombat_main",
  step: null,
  you: player(0, "Alice"),
  opponents: [player(1, "Bot 2")],
  hand: [],
  battlefield: [],
  stack: [],
  combat: [],
  revealed: [],
  looked_at: [],
  messages: [],
  priority: null,
};

function priority(id: string): Prompt {
  return {
    id,
    kind: "priority",
    message: `Prompt ${id}`,
    detail: null,
    options: [
      {
        id: "1",
        action: "pass",
        label: null,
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
    view,
    result: null,
    log_count: 0,
    log_from: 0,
    log: [],
  };
}

const welcome = (seat: number | null, controlled: boolean) => ({
  type: "welcome",
  game_id: "g1",
  connection_id: "c",
  seat,
  role: "observer",
  controlled,
});

beforeAll(() => {
  // jsdom may not open dialogs; the screen only needs open and close to exist.
  const dialog = HTMLDialogElement.prototype;
  dialog.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  dialog.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute("open");
  };
});
beforeEach(() => {
  FakeSocket.made = [];
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the game screen", () => {
  it("speaks neutrally to SysOp observing another player's finished game", () => {
    render(<GameScreen gameId="g1" me={null} />);
    const socket = FakeSocket.made[0];
    act(() => {
      socket.accept();
      socket.deliver(welcome(null, true));
      socket.deliver({
        type: "snapshot",
        snapshot: {
          ...snapshot(40, null),
          status: "finished",
          result: {
            kind: "completed",
            winner_seat: 0,
            draw: false,
            conceded_seats: [],
            turns: 12,
            error: null,
          },
        },
      });
    });
    expect(screen.getAllByText("Alice won in 12 turns.")).not.toHaveLength(0);
    expect(screen.getAllByText("Game over")).not.toHaveLength(0);
    expect(screen.queryByText(/You won|Defeat|Victory/)).toBeNull();
    expect(
      screen.getByRole("region", { name: "Alice's side of the table" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /^Alice's hand/ }),
    ).toBeInTheDocument();
    // jsdom has no WebGL: the DOM paints the table.
    expect(document.querySelector("[data-renderer]")).toHaveAttribute(
      "data-renderer",
      "dom",
    );
    expect(screen.queryByText("Your hand")).toBeNull();
    expect(screen.queryByText("Your turn", { exact: false })).toBeNull();
  });

  it("P answers only the prompt on screen, never one that arrived since", async () => {
    render(<GameScreen gameId="g1" me={null} />);
    const socket = FakeSocket.made[0];
    act(() => {
      socket.accept();
      socket.deliver(welcome(0, false));
      socket.deliver({
        type: "lease",
        role: "controller",
        controlled: true,
        reason: "granted",
      });
      socket.deliver({
        type: "snapshot",
        snapshot: snapshot(5, priority("A")),
      });
    });
    expect(screen.getByText("Prompt A")).toBeInTheDocument();
    // The bots plan only on what their seat may see (AI02, v0.3.1): no notice says otherwise.
    expect(screen.queryByText(/read your hand/)).toBeNull();
    expect(screen.queryByRole("note")).toBeNull();

    // Prompt B arrives, and P is pressed before React draws it: prompt A is still on screen.
    socket.deliver({ type: "snapshot", snapshot: snapshot(7, priority("B")) });
    fireEvent.keyDown(document.body, { key: "p" });
    expect(socket.commands()).toEqual([]);

    await waitFor(() =>
      expect(screen.getByText("Prompt B")).toBeInTheDocument(),
    );
    fireEvent.keyDown(document.body, { key: "p" });
    expect(socket.commands()).toEqual([
      expect.objectContaining({
        prompt_id: "B",
        expected_revision: 7,
        payload: { option_id: "1" },
      }),
    ]);
  });

  it("P held down answers one prompt, not each one its repeats meet (v0.8.3)", () => {
    render(<GameScreen gameId="g1" me={null} />);
    const socket = FakeSocket.made[0];
    act(() => {
      socket.accept();
      socket.deliver(welcome(0, false));
      socket.deliver({
        type: "lease",
        role: "controller",
        controlled: true,
        reason: "granted",
      });
      socket.deliver({
        type: "snapshot",
        snapshot: snapshot(5, priority("A")),
      });
    });
    fireEvent.keyDown(document.body, { key: "p" });
    expect(socket.commands()).toHaveLength(1);
    // The answer lands and the next prompt is drawn while the key is still down.
    const [answered] = socket.commands();
    act(() => {
      socket.deliver({
        type: "command_result",
        action_id: answered!.action_id,
        status: 200,
        body: {},
      });
      socket.deliver({
        type: "snapshot",
        snapshot: snapshot(7, priority("B")),
      });
    });
    expect(screen.getByText("Prompt B")).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: "p", repeat: true });
    fireEvent.keyDown(document.body, { key: "p", repeat: true });
    expect(socket.commands()).toHaveLength(1);
  });

  it("P answers a prompt the moment it is drawn, before later effects run", () => {
    // Presses P during the commit that draws a new prompt: after the page shows it, before the
    // effects React runs once the commit is done.
    let press = () => {};
    function Presser() {
      const [presses, setPresses] = useState(0);
      press = () => setPresses((count) => count + 1);
      useLayoutEffect(() => {
        if (presses > 0)
          document.body.dispatchEvent(
            new KeyboardEvent("keydown", { key: "p", bubbles: true }),
          );
      }, [presses]);
      return null;
    }
    render(
      <>
        <GameScreen gameId="g1" me={null} />
        <Presser />
      </>,
    );
    const socket = FakeSocket.made[0];
    act(() => {
      socket.accept();
      socket.deliver(welcome(0, false));
      socket.deliver({
        type: "lease",
        role: "controller",
        controlled: true,
        reason: "granted",
      });
      socket.deliver({
        type: "snapshot",
        snapshot: snapshot(5, priority("A")),
      });
    });
    act(() => {
      socket.deliver({
        type: "snapshot",
        snapshot: snapshot(7, priority("B")),
      });
      press();
    });
    expect(screen.getByText("Prompt B")).toBeInTheDocument();
    expect(socket.commands()).toEqual([
      expect.objectContaining({ prompt_id: "B", expected_revision: 7 }),
    ]);
  });

  it("says when the game is open in too many tabs", () => {
    render(<GameScreen gameId="g1" me={null} />);
    const socket = FakeSocket.made[0];
    act(() => {
      socket.accept();
      socket.deliver({ type: "error", code: "too_many_connections" });
      socket.onclose?.({ code: 4429 });
    });
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This game is open in too many tabs.",
    );
    expect(screen.getByText("Reconnecting…")).toBeInTheDocument();
  });
});

const controls: PriorityControls = {
  passing: null,
  your_turn: ["main1", "main2"],
  opponent_turn: ["end_of_turn"],
  stop_on_new_stack_objects: true,
  stop_on_attackers: true,
  stop_on_blockers: true,
  pass_after_casting: false,
  full_control: false,
};

/** Bot 2 has cast a spell in its own turn, and Alice may respond: the response timer's moment. */
const responding: GameView = {
  ...view,
  active_seat: 1,
  priority_seat: 0,
  stack: [
    {
      id: "s1",
      kind: "spell",
      controller_seat: 1,
      name: "Lightning Bolt",
      text: null,
      hidden: false,
      targets: [],
    },
  ],
  priority: controls,
};

/** The table with Alice's tab in control, showing `shown` with prompt A at revision 5. */
function playing(shown: GameView, prompt: Prompt | null = priority("A")) {
  render(<GameScreen gameId="g1" me={null} />);
  const socket = FakeSocket.made[0];
  act(() => {
    socket.accept();
    socket.deliver(welcome(0, false));
    socket.deliver({
      type: "lease",
      role: "controller",
      controlled: true,
      reason: "granted",
    });
    socket.deliver({
      type: "snapshot",
      snapshot: { ...snapshot(5, prompt), view: shown },
    });
  });
  return socket;
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe("the response timer on the table", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("passes for the player once, for the prompt and revision on screen", () => {
    const socket = playing(responding);
    const timer = document.querySelector("[data-timer]");
    expect(timer).toHaveAttribute("role", "timer");
    expect(timer).toHaveAttribute("data-remaining", "8");
    expect(screen.getByRole("button", { name: /Stop Timer/ })).toHaveAttribute(
      "data-timer-stop",
    );
    advance(7900);
    expect(socket.commands()).toEqual([]);
    advance(300);
    expect(socket.commands()).toEqual([
      expect.objectContaining({
        type: "submit_choice",
        prompt_id: "A",
        expected_revision: 5,
        payload: { option_id: "1" },
      }),
    ]);
    advance(20_000);
    expect(socket.commands()).toHaveLength(1);
  });

  it.each([
    ["Space", { key: " " }],
    ["T", { key: "t" }],
  ])(
    "stops for good with %s, and never presses the focused Continue",
    (_, key) => {
      const socket = playing(responding);
      const first = document.querySelector<HTMLElement>("[data-first]")!;
      first.focus();
      const down = new KeyboardEvent("keydown", {
        ...key,
        bubbles: true,
        cancelable: true,
      });
      const up = new KeyboardEvent("keyup", {
        ...key,
        bubbles: true,
        cancelable: true,
      });
      act(() => {
        first.dispatchEvent(down);
        first.dispatchEvent(up);
      });
      expect(down.defaultPrevented).toBe(true);
      if (key.key === " ") expect(up.defaultPrevented).toBe(true);
      expect(document.querySelector("[data-timer]")).toHaveAttribute(
        "data-timer",
        "stopped",
      );
      expect(screen.queryByRole("button", { name: /Stop Timer/ })).toBeNull();
      advance(20_000);
      expect(socket.commands()).toEqual([]);
    },
  );

  it("stops with Stop Timer, and focus goes to Continue", () => {
    const socket = playing(responding);
    const stop = screen.getByRole("button", { name: /Stop Timer/ });
    stop.focus();
    act(() => stop.click());
    expect(screen.queryByRole("button", { name: /Stop Timer/ })).toBeNull();
    expect(document.activeElement).toBe(document.querySelector("[data-first]"));
    expect(document.activeElement).toHaveAccessibleName(
      "Continue (Pass priority)",
    );
    advance(20_000);
    expect(socket.commands()).toEqual([]);
  });

  it("never runs for a choice of the player's own, such as an empty stack in their turn", () => {
    const socket = playing({ ...view, priority: controls });
    expect(document.querySelector("[data-timer]")).toBeNull();
    advance(20_000);
    expect(socket.commands()).toEqual([]);
  });
});

describe("Escape on the table", () => {
  const passing: GameView = {
    ...view,
    priority: { ...controls, passing: "until_end_of_turn" },
  };
  const escape = () => {
    const event = new KeyboardEvent("keydown", {
      key: "Escape",
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      document.body.dispatchEvent(event);
    });
    return event;
  };

  it("stops a pass with the Priority drawer closed", () => {
    const socket = playing(passing, null);
    expect(
      screen.getByText("Passing until the end of the turn."),
    ).toBeInTheDocument();
    expect(document.querySelector('[data-drawer="priority"]')).toHaveAttribute(
      "hidden",
    );
    escape();
    expect(socket.commands()).toEqual([
      expect.objectContaining({
        type: "set_priority",
        payload: { cancel_passes: true },
      }),
    ]);
  });

  it("closes one layer per press before it stops a pass, and drawers are never dialogs", () => {
    const socket = playing(passing, null);
    const toggle = screen.getByRole("button", { name: "Game log" });
    fireEvent.click(toggle);
    const drawer = document.querySelector('[data-drawer="log"]')!;
    expect(drawer.tagName).not.toBe("DIALOG");
    expect(drawer).toHaveAttribute("data-open");
    fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
    expect(document.getElementById("game-menu")).not.toHaveAttribute("hidden");

    expect(escape().defaultPrevented).toBe(true);
    expect(document.getElementById("game-menu")).toHaveAttribute("hidden");
    expect(escape().defaultPrevented).toBe(true);
    expect(drawer).not.toHaveAttribute("data-open");
    expect(document.activeElement).toBe(toggle);
    expect(socket.commands()).toEqual([]);

    escape();
    expect(socket.commands()).toEqual([
      expect.objectContaining({ type: "set_priority" }),
    ]);
    for (const element of document.querySelectorAll("[data-drawer]"))
      expect(element.tagName).not.toBe("DIALOG");
    // The alerts plate (N2–N4) holds the only alerts.
    expect(screen.queryAllByRole("alert")).toEqual([]);
  });
});

describe("the timeline at the table (v1.0.0)", () => {
  it("has its own diamond and drawer beside the log's, and reads the game only while it is open", async () => {
    const { client } = await import("../api");
    const asked = () =>
      (vi.mocked(client.GET).mock.calls as unknown as unknown[][]).filter(
        (call) => call[0] === "/api/v1/games/{game_id}/timeline",
      ).length;
    playing(view, null);
    const before = asked();
    const toggle = screen.getByRole("button", { name: "Timeline" });
    const drawer = document.querySelector('[data-drawer="timeline"]')!;
    expect(drawer).toHaveAttribute("hidden");
    expect(drawer.tagName).not.toBe("DIALOG");
    // The table's text log stays what it was.
    expect(
      screen.getByRole("button", { name: "Game log" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("log", { name: "Game log" })).toBeInTheDocument();

    fireEvent.click(toggle);
    expect(drawer).toHaveAttribute("data-open");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(
      within(drawer as HTMLElement).getByRole("heading", { name: "Timeline" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(asked()).toBeGreaterThan(before));
    // Rules open in a tab of their own from a table; the search is the timeline's own.
    expect(
      within(drawer as HTMLElement).getByRole("search", {
        name: "Narrow the timeline",
      }),
    ).toBeInTheDocument();

    fireEvent.click(toggle);
    expect(drawer).toHaveAttribute("hidden");
    expect(within(drawer as HTMLElement).queryByRole("search")).toBeNull();
    // No chip without a large resolution: nothing is offered, nothing opens by itself.
    expect(screen.queryByRole("button", { name: /What changed/ })).toBeNull();
  });
});

describe("a human table's game (v0.4.0)", () => {
  it("offers the vote on an away player, then shows what the game paid and leads to the lobby", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    const result = {
      kind: "completed",
      winner_seat: 0,
      draw: false,
      conceded_seats: [1],
      turns: 12,
    };
    const human = (seat: number, handle: string) => ({
      seat,
      player: "human",
      handle,
      portrait: null,
      deck: seat === 0 ? "Red deck" : null,
      left: null,
    });
    let finished = false;
    // The game's summary; its rematch (v0.5.0) has its own tests (queues/queues.test.tsx).
    get.mockImplementation((async (path: string) =>
      path.endsWith("/rematch")
        ? { data: undefined }
        : {
            data: {
              game: {
                id: "g1",
                kind: "table",
                format: "legacy",
                status: finished ? "finished" : "active",
                seats: [human(0, "alice"), human(1, "bob")],
                your_seat: 0,
                bot_skill: 4,
                turn_cap: 60,
                created_at: "2026-10-21T10:00:00Z",
                finished_at: finished ? "2026-10-21T10:30:00Z" : null,
                result: finished ? result : null,
                tokens: finished ? 50 : null,
              },
              snapshot: null,
            },
          }) as never);
    try {
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver(welcome(0, false));
        socket.deliver({
          type: "lease",
          role: "controller",
          controlled: true,
          reason: "granted",
        });
        socket.deliver({
          type: "snapshot",
          snapshot: snapshot(5, priority("A")),
        });
        socket.deliver({
          type: "presence",
          away_after: 120,
          seats: [
            {
              seat: 0,
              connected: true,
              away_seconds: null,
              left: null,
              removable: false,
              yes: [],
              no: [],
              needed: 1,
            },
            {
              seat: 1,
              connected: false,
              away_seconds: 150,
              left: null,
              removable: true,
              yes: [],
              no: [],
              needed: 1,
            },
          ],
        });
      });
      fireEvent.click(
        await screen.findByRole("button", { name: "Vote to remove bob" }),
      );
      expect(socket.sent.at(-1)).toEqual({
        type: "vote",
        seat: 1,
        remove: true,
      });
      expect(
        screen.getByRole("heading", { level: 1, name: /Table game/ }),
      ).toBeInTheDocument();
      // The other player goes by their handle at the table, not the engine's "Bot 2".
      expect(
        screen.getByRole("article", { name: "bob, seat 2" }),
      ).toBeInTheDocument();
      expect(screen.queryByText("Bot 2")).toBeNull();

      finished = true;
      act(() =>
        socket.deliver({
          type: "snapshot",
          snapshot: {
            ...snapshot(6, null),
            status: "finished",
            result: { ...result, error: null },
          },
        }),
      );
      await waitFor(() =>
        expect(
          screen.getAllByText("This game paid you 50 tokens."),
        ).not.toHaveLength(0),
      );
      for (const link of screen.getAllByRole("link", {
        name: "Back to the lobby",
      }))
        expect(link).toHaveAttribute("href", "#tables");
    } finally {
      get.mockImplementation(original);
    }
  });
});

describe("a described table's game (v1.0.0, Rule Zero)", () => {
  it("asks how the table fit once its end is recorded, and not while it runs", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    const result = {
      kind: "completed",
      winner_seat: 0,
      draw: false,
      conceded_seats: [1],
      turns: 12,
    };
    const human = (seat: number, handle: string) => ({
      seat,
      player: "human",
      handle,
      portrait: null,
      deck: seat === 0 ? "Red deck" : null,
      left: null,
    });
    let finished = false;
    const asked: string[] = [];
    get.mockImplementation((async (path: string) => {
      if (path.endsWith("/rematch")) return { data: undefined };
      if (path.endsWith("/table-fit")) {
        asked.push(path);
        return {
          data: { asked: true, intent_name: "Upgraded casual", fit: null },
        };
      }
      return {
        data: {
          game: {
            id: "g1",
            kind: "table",
            format: "legacy",
            status: finished ? "finished" : "active",
            seats: [human(0, "alice"), human(1, "bob")],
            your_seat: 0,
            bot_skill: 4,
            turn_cap: 60,
            created_at: "2026-10-21T10:00:00Z",
            finished_at: finished ? "2026-10-21T10:30:00Z" : null,
            result: finished ? result : null,
            tokens: finished ? 50 : null,
          },
          snapshot: null,
        },
      };
    }) as never);
    try {
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver(welcome(0, false));
        socket.deliver({
          type: "lease",
          role: "controller",
          controlled: true,
          reason: "granted",
        });
        socket.deliver({
          type: "snapshot",
          snapshot: snapshot(5, priority("A")),
        });
      });
      await screen.findByRole("heading", { level: 1, name: /Table game/ });
      // A running game asks nothing, of the server or of the player.
      expect(asked).toEqual([]);
      expect(screen.queryByText("How did the table fit?")).toBeNull();

      finished = true;
      act(() =>
        socket.deliver({
          type: "snapshot",
          snapshot: {
            ...snapshot(6, null),
            status: "finished",
            result: { ...result, error: null },
          },
        }),
      );
      // On the result, wherever it is shown: the one question and who sees the answer.
      await waitFor(() =>
        expect(screen.getAllByText("How did the table fit?")).not.toHaveLength(
          0,
        ),
      );
      expect(asked).toEqual(["/api/v1/games/{game_id}/table-fit"]);
      expect(
        screen.getAllByText(/Only the site's numbers count it/),
      ).not.toHaveLength(0);
      expect(
        screen.getAllByRole("button", {
          name: "As described",
          hidden: true,
        }),
      ).not.toHaveLength(0);
    } finally {
      get.mockImplementation(original);
    }
  });
});

describe("a game played with passive bots (v0.9.7)", () => {
  it("shows its result and its tokens as any other game's", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    const result = {
      kind: "completed",
      winner_seat: 0,
      draw: false,
      conceded_seats: [],
      turns: 9,
    };
    let finished = false;
    get.mockImplementation((async (path: string) =>
      path.endsWith("/rematch")
        ? { data: undefined }
        : {
            data: {
              game: {
                id: "g1",
                kind: "practice",
                format: "commander",
                status: finished ? "finished" : "active",
                seats: [
                  {
                    seat: 0,
                    player: "human",
                    handle: "alice",
                    portrait: null,
                    deck: "Red deck",
                    left: null,
                  },
                  {
                    seat: 1,
                    player: "bot",
                    handle: null,
                    portrait: null,
                    deck: null,
                    left: null,
                  },
                ],
                your_seat: 0,
                bot_skill: 6,
                turn_cap: 80,
                created_at: "2026-11-10T10:00:00Z",
                finished_at: finished ? "2026-11-10T10:30:00Z" : null,
                result: finished ? result : null,
                // The bots were passive at some point: the game pays as any other.
                tokens: finished ? 20 : null,
                passive_bots: finished ? null : false,
              },
              snapshot: null,
            },
          }) as never);
    try {
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver(welcome(0, false));
        socket.deliver({
          type: "lease",
          role: "controller",
          controlled: true,
          reason: "granted",
        });
        socket.deliver({
          type: "snapshot",
          snapshot: snapshot(5, priority("A")),
        });
      });
      finished = true;
      act(() =>
        socket.deliver({
          type: "snapshot",
          snapshot: {
            ...snapshot(6, null),
            status: "finished",
            result: { ...result, error: null },
          },
        }),
      );
      await waitFor(() =>
        expect(
          screen.getAllByText("This game paid you 20 tokens."),
        ).not.toHaveLength(0),
      );
      // Nothing says the game did not count: since v0.9.7 it does.
      expect(screen.queryByText(/Passive bots were used/)).toBeNull();
      expect(screen.queryByText(/counts for nothing/)).toBeNull();
    } finally {
      get.mockImplementation(original);
    }
  });
});

describe("a best-of-three match's game (v0.5.0)", () => {
  it("shows the score, concedes the match apart from the game, and leads to sideboarding", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    const post = vi.fn(async () => ({
      data: undefined,
      error: { message: "No." },
    }));
    Object.assign(client, { POST: post });
    const result = {
      kind: "completed",
      winner_seat: 1,
      draw: false,
      conceded_seats: [],
      turns: 9,
    };
    let finished = false;
    get.mockImplementation((async () => ({
      data: {
        game: {
          id: "g1",
          kind: "practice",
          format: "legacy",
          status: finished ? "finished" : "active",
          seats: [
            { seat: 0, player: "human", handle: "alice", deck: "Red" },
            { seat: 1, player: "bot", handle: null, deck: null },
          ],
          your_seat: 0,
          bot_skill: 4,
          turn_cap: 60,
          created_at: "2026-10-22T10:00:00Z",
          finished_at: finished ? "2026-10-22T10:30:00Z" : null,
          result: finished ? result : null,
          tokens: finished ? 0 : null,
          match: {
            id: "m1",
            best_of: 3,
            game: 2,
            status: finished ? "sideboarding" : "playing",
            wins: finished ? [1, 1] : [1, 0],
            winner_seat: null,
            draw: false,
          },
        },
        snapshot: null,
      },
    })) as never);
    try {
      playing(view);
      expect(await screen.findByText("Game 2 · 1–0")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
      expect(
        screen.getByRole("button", { name: "Concede the game" }),
      ).toBeInTheDocument();
      fireEvent.click(
        screen.getByRole("button", { name: "Concede the match" }),
      );
      expect(
        screen.getByRole("heading", { name: "Concede the match?" }),
      ).toBeInTheDocument();
      fireEvent.click(
        screen.getAllByRole("button", { name: "Concede the match" }).at(-1)!,
      );
      await waitFor(() =>
        expect(post).toHaveBeenCalledWith(
          "/api/v1/matches/{match_id}/concede",
          { params: { path: { match_id: "m1" } } },
        ),
      );

      finished = true;
      const socket = FakeSocket.made[0];
      act(() =>
        socket.deliver({
          type: "snapshot",
          snapshot: {
            ...snapshot(9, null),
            status: "finished",
            result: { ...result, error: null },
          },
        }),
      );
      await waitFor(() =>
        expect(screen.getAllByText("Match 1–1.")).not.toHaveLength(0),
      );
      for (const link of screen.getAllByRole("link", {
        name: "Sideboard for game 3",
      }))
        expect(link).toHaveAttribute("href", "#match/m1");
      // The countdown starts in an effect after the result shows, so it is waited for.
      await waitFor(() =>
        expect(
          screen.getAllByText(/Sideboarding opens in \d s/),
        ).not.toHaveLength(0),
      );
    } finally {
      get.mockImplementation(original);
    }
  });
});

describe("save, resume and recovery at the table (v1.0.0)", () => {
  /** The game's summary as the API gives it, and whether save and resume is open to the account. */
  async function served(game: Record<string, unknown>, open: boolean) {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    forgetRollout();
    get.mockImplementation((async (path: string) =>
      path === "/api/v1/rollout"
        ? {
            data: {
              workflows: [{ id: "save_resume", available: open }],
            },
          }
        : path === "/api/v1/games/{game_id}"
          ? {
              data: {
                game: {
                  id: "g1",
                  kind: "practice",
                  format: "legacy",
                  status: "active",
                  seats: [],
                  your_seat: 0,
                  bot_skill: 3,
                  turn_cap: 20,
                  created_at: "2026-11-14T10:00:00Z",
                  finished_at: null,
                  result: null,
                  match: null,
                  campaign: null,
                  ...game,
                },
                snapshot: null,
              },
            }
          : { data: undefined }) as never);
    return {
      client,
      restore: () => {
        get.mockImplementation(original);
        forgetRollout();
      },
    };
  }

  it("saves a game against the bots from the Game menu, after saying what a save is", async () => {
    const { client, restore } = await served({}, true);
    const post = vi.fn(async () => ({ data: { id: "s1" } }));
    Object.assign(client, { POST: post });
    try {
      const socket = playing(view);
      fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
      const save = await screen.findByRole("button", {
        name: "Save and leave",
      });
      fireEvent.click(save);
      expect(document.getElementById("game-menu")).toHaveAttribute("hidden");
      const dialog = screen.getByRole("dialog", {
        name: "Save this game and leave?",
      });
      // The rules, before anything is saved.
      expect(dialog).toHaveTextContent("A saved game waits 30 days");
      expect(dialog).toHaveTextContent("You can hold 5 saved games");
      expect(dialog).toHaveTextContent("A save ends when the game is upgraded");
      expect(post).not.toHaveBeenCalled();

      fireEvent.click(
        screen.getAllByRole("button", { name: "Save and leave" }).at(-1)!,
      );
      await waitFor(() =>
        expect(post).toHaveBeenCalledWith("/api/v1/games/{game_id}/save", {
          params: { path: { game_id: "g1" } },
        }),
      );
      await waitFor(() => expect(window.location.hash).toBe("#play/games"));

      // The server tells the tab and lets it go: the table says where the game waits.
      act(() => {
        socket.deliver({ type: "saved", game_id: "g1", save_id: "s1" });
        socket.onclose?.({ code: 1000 });
      });
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This game is saved.",
      );
      expect(screen.getByRole("link", { name: "Your games" })).toHaveAttribute(
        "href",
        "#play/games",
      );
      expect(FakeSocket.made).toHaveLength(1);
    } finally {
      window.location.hash = "";
      restore();
    }
  });

  it("leaves a saved campaign duel for the campaign's map, where it waits", async () => {
    const { client, restore } = await served(
      {
        campaign: {
          encounter: 3,
          opponent: "warden-03",
          name: "The Warden",
          title: "The Ember Gate",
          hints: false,
          deck: "own",
          finale: null,
          outcome: null,
          challenge: false,
        },
      },
      true,
    );
    const post = vi.fn(async () => ({ data: { id: "s1" } }));
    Object.assign(client, { POST: post });
    try {
      const socket = playing(view);
      fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
      fireEvent.click(
        await screen.findByRole("button", { name: "Save and leave" }),
      );
      fireEvent.click(
        screen.getAllByRole("button", { name: "Save and leave" }).at(-1)!,
      );
      await waitFor(() => expect(window.location.hash).toBe("#campaign"));

      act(() => {
        socket.deliver({ type: "saved", game_id: "g1", save_id: "s1" });
        socket.onclose?.({ code: 1000 });
      });
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This duel is saved. It waits on the campaign's map",
      );
      expect(
        within(screen.getByRole("alert")).getByRole("link", {
          name: "Back to the campaign",
        }),
      ).toHaveAttribute("href", "#campaign");
    } finally {
      window.location.hash = "";
      restore();
    }
  });

  it("says why a save was refused and keeps the game on the table", async () => {
    const { client, restore } = await served({}, true);
    const post = vi.fn(async () => ({
      error: {
        code: "save_limit",
        message:
          "You hold 5 saved games. Resume or discard one before saving another.",
      },
    }));
    Object.assign(client, { POST: post });
    try {
      playing(view);
      fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
      fireEvent.click(
        await screen.findByRole("button", { name: "Save and leave" }),
      );
      fireEvent.click(
        screen.getAllByRole("button", { name: "Save and leave" }).at(-1)!,
      );
      const dialog = screen.getByRole("dialog", {
        name: "Save this game and leave?",
      });
      await waitFor(() =>
        expect(dialog).toHaveTextContent("You hold 5 saved games."),
      );
      expect(window.location.hash).toBe("");
      fireEvent.click(screen.getByRole("button", { name: "Keep playing" }));
      expect(screen.getByText("Connected")).toBeInTheDocument();
    } finally {
      restore();
    }
  });

  it("offers no save where the workflow is closed, at a table, or in a match", async () => {
    for (const [game, open] of [
      [{}, false],
      [{ kind: "table" }, true],
      [
        {
          match: {
            id: "m1",
            game: 1,
            best_of: 3,
            status: "playing",
            wins: [0, 0],
          },
        },
        true,
      ],
    ] as const) {
      const { restore } = await served(game, open);
      try {
        const { unmount } = render(<GameScreen gameId="g1" me={null} />);
        const socket = FakeSocket.made.at(-1)!;
        act(() => {
          socket.accept();
          socket.deliver(welcome(0, false));
          socket.deliver({
            type: "lease",
            role: "controller",
            controlled: true,
            reason: "granted",
          });
          socket.deliver({
            type: "snapshot",
            snapshot: snapshot(5, priority("A")),
          });
        });
        fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
        // The summary and the workflows have been asked for and answered.
        await act(async () => {
          await Promise.resolve();
          await Promise.resolve();
        });
        expect(
          screen.queryByRole("button", { name: "Save and leave" }),
        ).toBeNull();
        unmount();
      } finally {
        restore();
      }
    }
  });

  it("proposes, answers and follows the suspension of a private table's game", async () => {
    const { client, restore } = await served(
      {
        kind: "table",
        table: { code: "TABLECODE1234", suspendable: true },
        seats: [
          { seat: 0, player: "human", handle: "alice", left: null },
          { seat: 1, player: "human", handle: "bob", left: null },
        ],
      },
      true,
    );
    const post = vi.fn(async () => ({ data: { status: "voting" } }));
    const remove = vi.fn(async () => ({ data: undefined }));
    Object.assign(client, { POST: post, DELETE: remove });
    try {
      const socket = playing(view);
      act(() =>
        socket.deliver({
          type: "presence",
          away_after: 120,
          seats: [0, 1].map((seat) => ({
            seat,
            connected: true,
            away_seconds: null,
            left: null,
            removable: false,
            yes: [],
            no: [],
            needed: 1,
          })),
        }),
      );
      fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
      fireEvent.click(
        await screen.findByRole("button", { name: "Suspend the game" }),
      );
      // One player's own save is not offered at a table.
      expect(
        screen.queryByRole("button", { name: "Save and leave" }),
      ).toBeNull();
      const dialog = screen.getByRole("dialog", {
        name: "Propose to suspend this game?",
      });
      expect(dialog).toHaveTextContent("Every player still in the game");
      expect(dialog).toHaveTextContent("one of the host's saved games");
      expect(dialog).toHaveTextContent("A save ends when the game is upgraded");
      fireEvent.click(
        screen.getByRole("button", { name: "Propose to suspend" }),
      );
      await waitFor(() =>
        expect(post).toHaveBeenCalledWith("/api/v1/tables/{code}/suspension", {
          params: { path: { code: "TABLECODE1234" } },
        }),
      );

      // Another player's proposal: asked to agree or decline.
      act(() =>
        socket.deliver({
          type: "suspension",
          proposed_by: 1,
          agreed: [1],
          needed: [0, 1],
          declined_by: null,
        }),
      );
      const vote = screen.getByRole("region", { name: "Suspending the game" });
      expect(vote).toHaveTextContent(
        "bob proposes to suspend this game and play it on later. Waiting for you.",
      );
      expect(vote).toHaveTextContent("1 of 2 agreed");
      // While a proposal stands, the menu offers no second one.
      fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
      expect(
        screen.queryByRole("button", { name: "Suspend the game" }),
      ).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Decline" }));
      await waitFor(() =>
        expect(remove).toHaveBeenCalledWith(
          "/api/v1/tables/{code}/suspension",
          {
            params: { path: { code: "TABLECODE1234" } },
          },
        ),
      );
      act(() =>
        socket.deliver({
          type: "suspension",
          proposed_by: null,
          agreed: [],
          needed: [0, 1],
          declined_by: 0,
        }),
      );
      expect(vote).toHaveTextContent(
        "You ended the proposal to suspend the game. It goes on.",
      );

      // Proposed again and agreed to by all: the table says where the game is played on.
      act(() =>
        socket.deliver({
          type: "suspension",
          proposed_by: 1,
          agreed: [1],
          needed: [0, 1],
          declined_by: null,
        }),
      );
      post.mockClear();
      fireEvent.click(screen.getByRole("button", { name: "Agree to suspend" }));
      await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
      act(() => {
        socket.deliver({
          type: "saved",
          game_id: "g1",
          save_id: "s1",
          table: "TABLECODE1234",
        });
        socket.onclose?.({ code: 1000 });
      });
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This game is suspended. It is played on at its table",
      );
      expect(
        screen.getByRole("link", { name: "Go to the table" }),
      ).toHaveAttribute("href", "#tables/TABLECODE1234");
    } finally {
      restore();
    }
  });

  it("says that the game is being recovered, and that it came back", () => {
    vi.useFakeTimers();
    try {
      const socket = playing(view);
      act(() => socket.onclose?.({ code: 4503 }));
      expect(
        screen.getByText(/The server restarted and is recovering this game/),
      ).toBeInTheDocument();
      expect(screen.queryByRole("alert")).toBeNull();

      advance(1000);
      const next = FakeSocket.made[1];
      act(() => {
        next.accept();
        next.deliver(welcome(0, false));
        next.deliver({
          type: "snapshot",
          snapshot: snapshot(1_000_005, priority("B")),
        });
      });
      expect(
        screen.queryByText(/The server restarted and is recovering/),
      ).toBeNull();
      expect(
        screen.getByText(
          "Recovered after a restart: the game goes on where it stood",
        ),
      ).toBeInTheDocument();
      // The notice goes by itself.
      advance(12_000);
      expect(screen.queryByText(/Recovered after a restart/)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says in words when a reconnect takes more than a moment", () => {
    vi.useFakeTimers();
    try {
      const socket = playing(view);
      act(() => socket.onclose?.({ code: 1006 }));
      expect(screen.getByText("Reconnecting…")).toBeInTheDocument();
      expect(screen.queryByText(/nothing you played is lost/)).toBeNull();
      // Every attempt fails for a while.
      advance(2600);
      expect(
        screen.getByText(/The connection to the server dropped/),
      ).toHaveTextContent("nothing you played is lost");
      const next = FakeSocket.made.at(-1)!;
      act(() => {
        next.accept();
        next.deliver(welcome(0, false));
      });
      expect(
        screen.queryByText(/The connection to the server dropped/),
      ).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says that a game could not be recovered, with no result and nobody the loser", () => {
    const socket = playing(view);
    act(() => socket.deliver({ type: "interrupted", game_id: "g1" }));
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(
      "This game could not be recovered after a server restart",
    );
    expect(alert).toHaveTextContent("nobody won or lost");
  });

  it("shows a game found saved as saved, with the way to resume it", async () => {
    const { restore } = await served({ status: "saved" }, true);
    try {
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver({ type: "error", code: "game_not_live" });
        socket.onclose?.({ code: 4410 });
      });
      const alert = await screen.findByText(/This game is saved\./);
      expect(alert).toBeInTheDocument();
      expect(
        screen.queryByText("This game is no longer running on the server."),
      ).toBeNull();
      expect(screen.getByRole("link", { name: "Your games" })).toHaveAttribute(
        "href",
        "#play/games",
      );
    } finally {
      restore();
    }
  });
});

describe("Report a problem at the table (v0.4.1)", () => {
  it("opens from the Game menu and names the game and its turn", async () => {
    const { client } = await import("../api");
    const post = vi.fn(async () => ({
      data: { id: "r1", created_at: "2026-10-21T12:00:00Z", screenshot: false },
      response: new Response(null, { status: 201 }),
    }));
    Object.assign(client, { POST: post });
    playing(view);
    fireEvent.click(screen.getByRole("button", { name: "Game menu" }));
    fireEvent.click(screen.getByRole("button", { name: "Report a problem" }));
    // The menu closes; the dialog opens over the table.
    expect(document.getElementById("game-menu")).toHaveAttribute("hidden");
    const dialog = screen.getByRole("dialog", { name: "Report a problem" });
    expect(dialog).toHaveTextContent("the game and turn");
    fireEvent.change(screen.getByLabelText("Summary"), {
      target: { value: "A creature vanished" },
    });
    fireEvent.change(
      screen.getByLabelText("What happened? What did you expect?"),
      { target: { value: "It left the battlefield on its own." } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Send report" }));
    await screen.findByRole("heading", {
      name: "Thank you. Your report was sent.",
    });
    expect(post).toHaveBeenCalledWith("/api/v1/reports", {
      body: expect.objectContaining({
        summary: "A creature vanished",
        context: expect.objectContaining({ game_id: "g1", game_turn: 12 }),
      }),
    });
  });
});

describe("the chat bar's diamond (v0.5.1)", () => {
  it("is on the band at every table, counts friends' messages and brings the bar out", () => {
    const setTableOpen = vi.fn();
    const chat = {
      unread: 2,
      tableOpen: false,
      setTableOpen,
    } as unknown as Chat;
    render(
      <ChatContext.Provider value={chat}>
        <GameScreen gameId="g1" me={null} />
      </ChatContext.Provider>,
    );
    const socket = FakeSocket.made[0];
    act(() => {
      socket.accept();
      socket.deliver(welcome(0, false));
      socket.deliver({
        type: "lease",
        role: "controller",
        controlled: true,
        reason: "granted",
      });
      socket.deliver({
        type: "snapshot",
        snapshot: snapshot(5, priority("A")),
      });
    });
    // A practice game, with no table chat: the diamond takes the chat's slot.
    expect(screen.queryByRole("button", { name: /Table chat/ })).toBeNull();
    const diamond = screen.getByRole("button", {
      name: "Friends and messages, 2 unread",
    });
    expect(diamond).toHaveAttribute("aria-expanded", "false");
    expect(diamond).toHaveAttribute("aria-controls", "chat-bar");
    fireEvent.click(diamond);
    expect(setTableOpen).toHaveBeenCalledWith(true);
    // P pressed in the chat bar is the chat's, never the table's pass.
    const bar = document.body.appendChild(document.createElement("aside"));
    bar.setAttribute("data-chat-bar", "");
    const friend = bar.appendChild(document.createElement("button"));
    fireEvent.keyDown(friend, { key: "p" });
    expect(socket.commands()).toEqual([]);
    fireEvent.keyDown(document.body, { key: "p" });
    expect(socket.commands()).toEqual([
      expect.objectContaining({ prompt_id: "A" }),
    ]);
    bar.remove();
  });
});

describe("a human table's chat and alliances (v0.4.4)", () => {
  it("is only at a human table's game", () => {
    render(<GameScreen gameId="g1" me={null} />);
    const socket = FakeSocket.made[0];
    act(() => {
      socket.accept();
      socket.deliver(welcome(0, false));
      socket.deliver({ type: "snapshot", snapshot: snapshot(5, null) });
    });
    expect(screen.queryByRole("button", { name: /Table chat/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Alliance/ })).toBeNull();
  });

  it("counts what arrives while folded, sends from its box, and offers alliances on the plates", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    const human = (seat: number, handle: string) => ({
      seat,
      player: "human",
      handle,
      portrait: null,
      deck: null,
      left: null,
    });
    get.mockImplementation((async () => ({
      data: {
        game: {
          id: "g1",
          kind: "table",
          format: "legacy",
          status: "active",
          seats: [human(0, "alice"), human(1, "bob")],
          your_seat: 0,
          bot_skill: 4,
          turn_cap: 60,
          created_at: "2026-10-22T10:00:00Z",
          finished_at: null,
          result: null,
          tokens: null,
        },
        snapshot: null,
      },
    })) as never);
    const line = (id: string, body: string) => ({
      id,
      channel: "table",
      kind: "text",
      seat: 1,
      sender: { id: "u-bob", handle: "bob" },
      body,
      seats: [],
      client_id: null,
      created_at: "2026-10-22T10:00:00+00:00",
    });
    try {
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver(welcome(0, false));
        socket.deliver({
          type: "lease",
          role: "controller",
          controlled: true,
          reason: "granted",
        });
        socket.deliver({ type: "snapshot", snapshot: snapshot(5, null) });
        socket.deliver({
          type: "chat_history",
          messages: [line("1", "Good luck")],
        });
        socket.deliver({ type: "alliances", alliances: [], offers: [] });
      });
      const toggle = await screen.findByRole("button", { name: "Table chat" });
      act(() =>
        socket.deliver({ type: "chat", message: line("2", "Your move") }),
      );
      expect(toggle).toHaveAccessibleName("Table chat, 1 unread");
      expect(document.querySelector("[data-announcer]")).toHaveTextContent(
        "bob: Your move",
      );

      fireEvent.click(toggle);
      expect(document.querySelector('[data-drawer="chat"]')).toHaveAttribute(
        "data-open",
      );
      expect(toggle).toHaveAccessibleName("Table chat");
      const box = screen.getByRole("textbox", { name: "Message to the table" });
      expect(box).toHaveFocus();
      fireEvent.change(box, { target: { value: "Thinking" } });
      fireEvent.keyDown(box, { key: "Enter" });
      expect(socket.sent.at(-1)).toEqual({
        type: "chat",
        channel: "table",
        text: "Thinking",
        client_id: expect.any(String),
      });
      expect(
        screen.getByRole("list", { name: "Messages to the table" }),
      ).toHaveTextContent("You: ThinkingSending…");
      // P typed in the box is a letter, not a pass.
      fireEvent.keyDown(box, { key: "p" });
      expect(socket.commands()).toEqual([]);

      fireEvent.click(
        screen.getByRole("button", { name: "Alliance with bob" }),
      );
      fireEvent.click(
        screen.getByRole("menuitem", { name: "Offer an alliance" }),
      );
      expect(socket.sent.at(-1)).toEqual({
        type: "alliance",
        action: "offer",
        seat: 1,
      });
      act(() =>
        socket.deliver({
          type: "alliances",
          alliances: [],
          offers: [{ from: 0, to: 1 }],
        }),
      );
      expect(screen.getByText("Offer sent")).toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Withdraw the offer to bob" }),
      ).toBeInTheDocument();
    } finally {
      get.mockImplementation(original);
    }
  });
});

describe("a spectator's game (v1.0.0)", () => {
  it("shows the public view from behind a player of their choice, with their own chat and nothing to act on", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    const human = (seat: number, handle: string) => ({
      seat,
      player: "human",
      handle,
      portrait: null,
      deck: null,
      left: null,
    });
    get.mockImplementation((async () => ({
      data: {
        game: {
          id: "g1",
          kind: "table",
          format: "legacy",
          status: "active",
          seats: [human(0, "alice"), human(1, "bob")],
          your_seat: null,
          spectating: true,
          spectator_delay: 60,
          bot_skill: 4,
          turn_cap: 60,
          created_at: "2026-11-16T10:00:00Z",
          finished_at: null,
          result: null,
          tokens: null,
        },
        snapshot: null,
      },
    })) as never);
    // The public view as the server draws it: from behind the first player, no hand, no prompt.
    const watched: Snapshot = {
      ...snapshot(5, null),
      status: "spectating",
      seat: null,
      view: {
        ...view,
        you: player(0, "Human 1"),
        opponents: [player(1, "Human 2")],
      },
    };
    const line = (id: string, body: string) => ({
      id,
      channel: "spectators",
      kind: "text",
      seat: null,
      sender: { id: "u-cy", handle: "cy" },
      body,
      seats: [],
      client_id: null,
      created_at: "2026-11-16T10:00:00+00:00",
    });
    try {
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver({ ...welcome(null, false), role: "spectator" });
        socket.deliver({ type: "snapshot", snapshot: watched });
        socket.deliver({ type: "chat_history", messages: [] });
      });
      // A spectator takes no seat's lease.
      expect(socket.sent.map((message) => message.type)).toEqual(["hello"]);
      expect(
        await screen.findByText("Spectating · a minute behind"),
      ).toBeInTheDocument();
      // The players go by their handles, and the one watched from behind shows card backs.
      expect(
        screen.getByRole("region", { name: "alice's side of the table" }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { name: /^alice's hand/ }),
      ).toBeInTheDocument();
      expect(screen.queryByText("Your hand")).toBeNull();

      // The menu: no Concede, and each player to watch from behind.
      fireEvent.click(screen.getByRole("button", { name: /^Game menu/ }));
      const menu = screen.getByRole("group", { name: "Game menu" });
      expect(
        within(menu).queryByRole("button", { name: /Concede/ }),
      ).toBeNull();
      expect(
        within(menu).getByRole("button", { name: "Watch from behind alice" }),
      ).toHaveAttribute("aria-pressed", "true");
      fireEvent.click(
        within(menu).getByRole("button", { name: "Watch from behind bob" }),
      );
      expect(
        screen.getByRole("region", { name: "bob's side of the table" }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { name: /^bob's hand/ }),
      ).toBeInTheDocument();

      // The spectators' own chat, in the chat's drawer: no table chat, no emote, no alliance.
      expect(screen.queryByRole("button", { name: /^Alliance/ })).toBeNull();
      expect(screen.queryByRole("button", { name: /^Timeline/ })).toBeNull();
      const toggle = screen.getByRole("button", { name: "Spectators’ chat" });
      act(() => socket.deliver({ type: "chat", message: line("1", "Nice") }));
      expect(toggle).toHaveAccessibleName("Spectators’ chat, 1 unread");
      fireEvent.click(toggle);
      const box = screen.getByRole("textbox", {
        name: "Message to the other spectators",
      });
      fireEvent.change(box, { target: { value: "Agreed" } });
      fireEvent.keyDown(box, { key: "Enter" });
      expect(socket.sent.at(-1)).toEqual({
        type: "chat",
        channel: "spectators",
        text: "Agreed",
        client_id: expect.any(String),
      });
      expect(
        screen.getByRole("list", { name: "Messages among the spectators" }),
      ).toHaveTextContent("cy: Nice");
      expect(screen.queryByRole("tab")).toBeNull();
      expect(screen.queryByRole("button", { name: "Hello!" })).toBeNull();
    } finally {
      get.mockImplementation(original);
    }
  });
});

describe("coaching (v1.0.0)", () => {
  const human = (seat: number, handle: string) => ({
    seat,
    player: "human",
    handle,
    portrait: null,
    deck: null,
    left: null,
  });
  const game = (fields: object) => ({
    id: "g1",
    kind: "practice",
    format: "legacy",
    status: "active",
    seats: [
      human(0, "alice"),
      { ...human(1, "Bot 2"), player: "bot", handle: null },
    ],
    your_seat: 0,
    bot_skill: 4,
    turn_cap: 60,
    created_at: "2026-11-16T10:00:00Z",
    finished_at: null,
    result: null,
    tokens: null,
    ...fields,
  });
  const cy = { id: "u-cy", handle: "cy", avatar: "sigil", alliance: null };

  it("shows a coach the seat as its player sees it, with nothing to act on, and lets them leave", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    get.mockImplementation((async () => ({
      data: {
        game: game({ your_seat: null, coaching: 0 }),
        snapshot: null,
      },
    })) as never);
    const ended = vi.fn(async () => ({
      data: { coaches: [], can_invite: false, reason: null },
    }));
    Object.assign(client, { DELETE: ended });
    try {
      render(
        <GameScreen
          gameId="g1"
          me={{ id: "u-cy", handle: "cy", permissions: [] } as never}
        />,
      );
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver({ ...welcome(null, true), role: "coach", coached: 0 });
        socket.deliver({
          type: "snapshot",
          snapshot: snapshot(5, priority("A")),
        });
        socket.deliver({
          type: "coaches",
          coaches: [{ seat: 0, handle: "cy" }],
        });
      });
      // A coach takes no seat's lease, and answers nothing.
      expect(socket.sent.map((message) => message.type)).toEqual(["hello"]);
      expect(
        await screen.findByText(
          "Coaching alice: you see what they see, and cannot act",
        ),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { name: /^alice's hand/ }),
      ).toBeInTheDocument();
      expect(screen.queryByText(/has a coach|Your coach/)).toBeNull();
      fireEvent.keyDown(document.body, { key: "p" });
      expect(socket.commands()).toEqual([]);

      fireEvent.click(screen.getByRole("button", { name: /^Game menu/ }));
      const menu = within(screen.getByRole("group", { name: "Game menu" }));
      expect(menu.queryByRole("button", { name: /Concede/ })).toBeNull();
      expect(menu.queryByRole("button", { name: "Coach" })).toBeNull();
      fireEvent.click(menu.getByRole("button", { name: "Stop coaching" }));
      await waitFor(() => expect(window.location.hash).toBe("#play"));
      expect(ended).toHaveBeenCalledWith(
        "/api/v1/games/{game_id}/coaches/{player_id}",
        { params: { path: { game_id: "g1", player_id: "u-cy" } } },
      );
    } finally {
      get.mockImplementation(original);
      window.location.hash = "";
    }
  });

  it("lets a player take a friend as their coach and end it, and says who is coached", async () => {
    const { client } = await import("../api");
    const get = vi.mocked(client.GET);
    const original = get.getMockImplementation()!;
    const coached = {
      coaches: [
        { seat: 0, player: "alice", coach: cy, yours: true, you: false },
      ],
      can_invite: false,
      reason: "You have a coach already: end that first.",
    };
    const state = {
      coaching: { coaches: [], can_invite: true, reason: null } as object,
    };
    get.mockImplementation((async (path: string) => {
      if (path === "/api/v1/rollout")
        return {
          data: {
            workflows: [{ id: "coaching", name: "Coaching", available: true }],
          },
        };
      if (path === "/api/v1/games/{game_id}/coaches")
        return { data: state.coaching };
      if (path === "/api/v1/friends")
        return {
          data: {
            friends: [{ ...cy, presence: null }],
            incoming: [],
            outgoing: [],
            waiting: [],
          },
        };
      if (path === "/api/v1/games/{game_id}")
        return { data: { game: game({}), snapshot: null } };
      return { data: undefined };
    }) as never);
    const post = vi.fn(async () => {
      state.coaching = coached;
      return { data: coached };
    });
    const ended = vi.fn(async () => {
      state.coaching = { coaches: [], can_invite: true, reason: null };
      return { data: state.coaching };
    });
    Object.assign(client, { POST: post, DELETE: ended });
    forgetRollout();
    try {
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver(welcome(0, false));
        socket.deliver({
          type: "lease",
          role: "controller",
          controlled: true,
          reason: "granted",
        });
        socket.deliver({ type: "snapshot", snapshot: snapshot(5, null) });
      });
      fireEvent.click(screen.getByRole("button", { name: /^Game menu/ }));
      fireEvent.click(await screen.findByRole("button", { name: "Coach" }));
      const dialog = within(
        await screen.findByRole("dialog", { name: "A coach for this game" }),
      );
      const choice = (await dialog.findByLabelText(
        "Your coach",
      )) as HTMLSelectElement;
      const show = dialog.getByRole("button", { name: "Show them my hand" });
      expect(show).toBeDisabled();
      fireEvent.change(choice, { target: { value: "u-cy" } });
      fireEvent.click(show);
      await waitFor(() =>
        expect(post).toHaveBeenCalledWith("/api/v1/games/{game_id}/coaches", {
          params: { path: { game_id: "g1" } },
          body: { player: "u-cy" },
        }),
      );
      expect(await dialog.findByText(/is your coach/)).toHaveTextContent(
        "cy is your coach",
      );
      // The server tells everyone at the game: the player's own table says it too.
      act(() =>
        socket.deliver({
          type: "coaches",
          coaches: [
            { seat: 0, handle: "cy" },
            { seat: 1, handle: "dee" },
          ],
        }),
      );
      expect(screen.getByText("Your coach: cy")).toBeInTheDocument();
      expect(screen.getByText("Bot 2 has a coach: dee")).toBeInTheDocument();

      fireEvent.click(dialog.getByRole("button", { name: "End coaching" }));
      await waitFor(() =>
        expect(ended).toHaveBeenCalledWith(
          "/api/v1/games/{game_id}/coaches/{player_id}",
          { params: { path: { game_id: "g1", player_id: "u-cy" } } },
        ),
      );
      expect(await dialog.findByLabelText("Your coach")).toBeInTheDocument();
    } finally {
      get.mockImplementation(original);
      forgetRollout();
    }
  });
});

describe("pace at a table (v1.0.0)", () => {
  it("says who the table waits for, offers the nudge, and shows another player's nudge", () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date("2026-11-30T12:00:00Z"));
      render(<GameScreen gameId="g1" me={null} />);
      const socket = FakeSocket.made[0];
      act(() => {
        socket.accept();
        socket.deliver(welcome(0, false));
        socket.deliver({
          type: "lease",
          role: "controller",
          controlled: true,
          reason: "granted",
        });
        socket.deliver({ type: "snapshot", snapshot: snapshot(5, null) });
      });
      const notices = screen.getByLabelText("Table notices");
      expect(within(notices).queryByText(/Waiting for/)).toBeNull();
      const pace = {
        type: "pace",
        pace: "brisk",
        notice_seconds: 30,
        nudge_seconds: 60,
        extended_factor: 2,
        more_time: [1],
        waiting: [{ seat: 1, for_ms: 0, nudged_by: [] }],
      };
      act(() => socket.deliver(pace));
      // From the start the opponent's plate says who is deciding, and that they have more time.
      const plate = document.querySelector('[data-seat="1"]') as HTMLElement;
      expect(within(plate).getByText("Deciding")).toBeInTheDocument();
      expect(within(plate).getByText("More time")).toBeInTheDocument();
      expect(within(notices).queryByText(/Waiting for/)).toBeNull();
      // Brisk says so after 30 seconds; with more time, after 60. Nudges after 120.
      const waitedFor = (ms: number, nudged: number[] = []) =>
        act(() =>
          socket.deliver({
            ...pace,
            waiting: [{ seat: 1, for_ms: ms, nudged_by: nudged }],
          }),
        );
      waitedFor(58_000);
      expect(within(notices).queryByText(/Waiting for/)).toBeNull();
      // The tab counts on by itself from what it was told.
      act(() => void vi.advanceTimersByTime(2_100));
      expect(within(notices).getByText(/Waiting for Bot 2/)).toHaveTextContent(
        "has more time",
      );
      expect(document.querySelector("[data-announcer]")).toHaveTextContent(
        "The table is waiting for Bot 2.",
      );
      expect(screen.queryByRole("button", { name: "Nudge Bot 2" })).toBeNull();
      waitedFor(120_000);
      fireEvent.click(screen.getByRole("button", { name: "Nudge Bot 2" }));
      expect(socket.sent).toContainEqual({ type: "nudge", seat: 1 });
      waitedFor(121_000, [0]);
      expect(screen.queryByRole("button", { name: "Nudge Bot 2" })).toBeNull();
      // The table comes to wait for this player, and another nudges them.
      act(() => {
        socket.deliver({
          ...pace,
          waiting: [{ seat: 0, for_ms: 61_000, nudged_by: [1] }],
        });
        socket.deliver({ type: "nudged", by: 1 });
      });
      expect(
        within(notices).getByText(/The table is waiting for you/),
      ).toBeInTheDocument();
      expect(
        within(notices).getByText(
          "Bot 2 nudged you: the table is waiting for you",
        ),
      ).toBeInTheDocument();
      expect(within(plate).queryByText("Deciding")).toBeNull();
      // Nothing was answered or passed for anyone: the tab sent the one nudge and no command.
      expect(socket.commands()).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("one answer for the rest of a group (v1.0.0)", () => {
  it("gives a ticked answer for the rest too, and a new question starts unticked", () => {
    render(<GameScreen gameId="fx-three" me={null} />);
    const socket = FakeSocket.made[0];
    const fixture = tableFixture("three").snapshot;
    // Three like triggers ask their target one after another: the first asks, two more wait.
    const target = (id: string, more: number): Snapshot["prompt"] => ({
      id,
      kind: "choose_target",
      message: "Select any target",
      detail: null,
      options: [
        {
          id: "1",
          action: "choose",
          label: "Bot 2",
          object_id: null,
          seat: 1,
          selected: false,
        },
        {
          id: "2",
          action: "choose",
          label: "Bot 3",
          object_id: null,
          seat: 2,
          selected: false,
        },
      ],
      amounts: null,
      piles: null,
      xmage_query: null,
      repeat: { more },
    });
    const shown = { ...fixture, prompt: target("T1", 2) };
    act(() => {
      socket.accept();
      socket.deliver(welcome(0, false));
      socket.deliver({
        type: "lease",
        role: "controller",
        controlled: true,
        reason: "granted",
      });
      socket.deliver({ type: "snapshot", snapshot: shown });
    });
    const panel = () =>
      within(document.querySelector<HTMLElement>("[data-prompt]")!);
    const box = () =>
      panel().getByRole("checkbox", { name: /^The same target for the other/ });
    expect(box()).toHaveAccessibleName("The same target for the other 2");
    expect(box()).not.toBeChecked();
    fireEvent.click(box());
    expect(box()).toBeChecked();
    // The answer pressed next is given for the rest of them too.
    fireEvent.click(panel().getByRole("button", { name: /Bot 3/ }));
    expect(socket.commands().at(-1)).toMatchObject({
      type: "submit_choice",
      prompt_id: "T1",
      payload: { repeat: { option_id: "2" } },
    });
    expect(
      socket
        .commands()
        .filter((command) => "option_id" in (command.payload as object)),
    ).toEqual([]);

    // The engine answers the like questions. When one comes to the player again (the repeat
    // ended: its target left), its box is unticked, and an answer is that question's alone.
    act(() => {
      socket.deliver({
        type: "command_result",
        action_id: socket.commands().at(-1)!.action_id,
        status: 200,
        body: { status: "accepted", revision: shown.revision + 1 },
      });
      socket.deliver({
        type: "snapshot",
        snapshot: {
          ...shown,
          revision: shown.revision + 3,
          prompt: target("T3", 1),
        },
      });
    });
    expect(box()).toHaveAccessibleName("The same target for the other one");
    expect(box()).not.toBeChecked();
    fireEvent.click(panel().getByRole("button", { name: /Bot 2/ }));
    expect(socket.commands().at(-1)).toMatchObject({
      type: "submit_choice",
      prompt_id: "T3",
      payload: { option_id: "1" },
    });
  });
});

describe("several attackers at once, on the table (v1.0.0)", () => {
  it("aims a pile at the defender chosen first, and forgets the choice with the declaration", () => {
    render(<GameScreen gameId="fx-three" me={null} />);
    const socket = FakeSocket.made[0];
    const fixture = tableFixture("three").snapshot;
    // As the engine sends them: every creature the prompt offers is named.
    const names = new Map(
      fixture.view!.battlefield.map((permanent) => [
        permanent.id,
        permanent.card.name,
      ]),
    );
    const shown = {
      ...fixture,
      prompt: {
        ...fixture.prompt!,
        options: fixture.prompt!.options.map((option) =>
          option.object_id
            ? { ...option, label: names.get(option.object_id) ?? null }
            : option,
        ),
      },
    };
    const lease = {
      type: "lease",
      role: "controller",
      controlled: true,
      reason: "granted",
    };
    act(() => {
      socket.accept();
      socket.deliver(welcome(0, false));
      socket.deliver(lease);
      socket.deliver({ type: "snapshot", snapshot: shown });
    });
    // The goblins the prompt offers to declare, piled on the table: the pile has its own button.
    const goblins = shown
      .prompt!.options.filter(
        (option) =>
          option.action === "toggle_attacker" &&
          !option.selected &&
          option.label === "Goblin Token",
      )
      .map((option) => option.object_id);
    expect(goblins.length).toBeGreaterThan(1);
    const pile = () =>
      document.querySelector<HTMLElement>("[data-pile-batch] button")!;
    expect(pile()).toHaveAccessibleName(
      `Attack with all ${goblins.length} Goblin Token`,
    );
    // Two players may be attacked: one is chosen first, on their plate.
    fireEvent.click(
      screen.getByRole("button", {
        name: /Aim several attackers at Bot 3$/,
      }),
    );
    const plate = document.querySelector('[data-seat="2"]') as HTMLElement;
    expect(within(plate).getByText("Defender")).toBeInTheDocument();
    expect(pile()).toHaveAccessibleName(
      `Attack Bot 3 with all ${goblins.length} Goblin Token`,
    );
    // The panel's own batch says the same, and its chooser shows the choice.
    expect(screen.getByRole("radio", { name: "Bot 3" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    fireEvent.click(pile());
    expect(socket.commands().at(-1)).toMatchObject({
      type: "submit_choice",
      payload: { batch: { objects: goblins, then: { seat: 2 } } },
    });
    // Done was not pressed for the player.
    expect(
      socket
        .commands()
        .filter((command) => "option_id" in (command.payload as object)),
    ).toEqual([]);

    // The declaration over, the choice is forgotten: the next combat starts with nobody chosen.
    act(() => {
      socket.deliver({
        type: "command_result",
        action_id: socket.commands().at(-1)!.action_id,
        status: 200,
        body: { status: "accepted", revision: shown.revision + 1 },
      });
      socket.deliver({
        type: "snapshot",
        snapshot: {
          ...shown,
          revision: shown.revision + 1,
          prompt: priority("P"),
        },
      });
    });
    expect(document.querySelector("[data-pile-batch]")).toBeNull();
    expect(within(plate).queryByText("Defender")).toBeNull();
    act(() =>
      socket.deliver({
        type: "snapshot",
        snapshot: { ...shown, revision: shown.revision + 2 },
      }),
    );
    expect(pile()).toHaveAccessibleName(
      `Attack with all ${goblins.length} Goblin Token`,
    );
    expect(screen.getByRole("radio", { name: "Ask me" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });
});

describe("a King's Table game (v0.8.7)", () => {
  function kings(change: Partial<Snapshot> = {}) {
    render(<GameScreen gameId="fx-kings" me={null} />);
    const socket = FakeSocket.made[0];
    const shown = { ...tableFixture("kings").snapshot, ...change };
    act(() => {
      socket.accept();
      socket.deliver(welcome(2, false));
      socket.deliver({ type: "snapshot", snapshot: shown });
    });
    return socket;
  }

  it("seats all five others around the table, says the settings, and names the mode", () => {
    kings();
    expect(
      screen.getByRole("heading", { name: /^King’s Table/ }),
    ).toBeInTheDocument();
    for (const name of [
      "Bot 4, seat 4, Team B's Right General, the other team, in your range, you can attack them",
      "Bot 5, seat 5, Team B's King, the other team, out of your range",
      "Bot 6, seat 6, Team B's Left General, the other team, out of your range",
      "Bot 1, seat 1, Team A's Left General, your teammate, out of your range",
      "Bot 2, seat 2, Team A's King, your teammate, in your range",
    ])
      expect(screen.getByRole("article", { name })).toBeInTheDocument();
    expect(document.querySelector("[data-arrangement]")).toHaveAttribute(
      "data-arrangement",
      "six",
    );
    // The game menu carries the settings for the whole game.
    expect(
      screen.getByText(
        "Commander decks · Generals 20, Kings 40 · King can attack anyone: off",
      ),
    ).toBeInTheDocument();
  });

  it("names the winning team when the game ends", () => {
    kings({
      status: "finished",
      prompt: null,
      result: {
        kind: "completed",
        winner_seat: 4,
        winner_seats: [3, 4, 5],
        draw: false,
        conceded_seats: [],
        turns: 21,
        error: null,
      },
    });
    expect(screen.getAllByText("Defeat")).not.toHaveLength(0);
    expect(
      screen.getAllByText("Team B won in 21 turns: Bot 4, Bot 5 and Bot 6."),
    ).not.toHaveLength(0);
  });

  it("calls both Kings at once a draw", () => {
    kings({
      status: "finished",
      prompt: null,
      result: {
        kind: "completed",
        winner_seat: null,
        winner_seats: [],
        draw: true,
        conceded_seats: [],
        turns: 30,
        error: null,
      },
    });
    expect(screen.getAllByText("A draw")).not.toHaveLength(0);
  });
});
