import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { GameContext, type GameContextValue } from "../Board";
import type { Alliances, Seat } from "../types";
import { AllianceContext, allianceBox, type TableAlliances } from "./Alliance";
import {
  fixtureInput,
  tableFixture,
  type FixtureName,
  type TableFixture,
} from "./fixtures";
import { overlaps } from "./geometry";
import { layoutTable } from "./layout";
import { PlayerPlate } from "./PlayerPlate";
import { buildTableModel } from "./tableModel";
import { TableContext } from "./TableContext";
import type { Painter } from "./types";
import { createTableUi } from "./uiStore";
import styles from "./table.module.css";

function plate(
  f: TableFixture | FixtureName,
  seat: Seat,
  options: {
    painter?: Painter;
    expandedSeat?: Seat | null;
    canAnswer?: boolean;
    /** At a human table (v0.4.4): the alliances the plates show. */
    alliances?: TableAlliances;
    /** At a table (v1.0.0): who the table waits for, and who has more time. */
    pace?: GameContextValue["pace"];
    /** Declaring attackers where several players may be attacked (v1.0.0). */
    defender?: GameContextValue["defender"];
  } = {},
) {
  const input = fixtureInput(typeof f === "string" ? tableFixture(f) : f, {
    canAnswer: options.canAnswer,
  });
  const model = buildTableModel(input);
  const layout = layoutTable(model, {
    expandedSeat: options.expandedSeat ?? null,
    textScale: 1,
  });
  const player = [model.anchored, ...model.opponents].find(
    (p) => p?.seat === seat,
  )!;
  const game: GameContextValue = {
    ...input.context,
    choose: vi.fn(),
    zoom: vi.fn(),
    preview: vi.fn(),
    pace: options.pace,
    defender: options.defender,
  };
  const ui = createTableUi();
  const painter = options.painter ?? "dom";
  const onBrowse = vi.fn();
  const onExpand = vi.fn();
  const view = render(
    <GameContext.Provider value={game}>
      <TableContext.Provider
        value={{ painter, ui, layout, model, fit: null, drag: null }}
      >
        <AllianceContext.Provider value={options.alliances ?? null}>
          <PlayerPlate
            player={player}
            node={layout.players.get(seat)!}
            tiles={layout.zones.filter((tile) => tile.seat === seat)}
            onBrowse={onBrowse}
            onExpand={onExpand}
          />
        </AllianceContext.Provider>
      </TableContext.Provider>
    </GameContext.Provider>,
  );
  return { ...view, game, ui, model, onBrowse, onExpand };
}

describe("a player's plate", () => {
  it("names you, titles you with your deck and says whose turn and priority it is", () => {
    plate("duel", 0);
    expect(screen.getByText("You")).toHaveAttribute("title", "You");
    expect(screen.getByText("Mono Green Creatures")).toBeInTheDocument();
    expect(screen.getByText("Active turn")).toBeInTheDocument();
    expect(screen.getByText("Priority")).toBeInTheDocument();
  });

  it("says a bot is thinking while it holds priority, once, in its block (v1.0.5, v1.1.6)", () => {
    // Your own priority is yours to use: nothing thinks for you.
    const yours = plate("duel", 0);
    expect(screen.getByText("Priority")).toBeInTheDocument();
    expect(screen.queryByText("Thinking")).toBeNull();
    expect(yours.container.querySelector("[data-thinking]")).toBeNull();
    yours.unmount();
    // The bot without priority waits its turn.
    const waiting = plate("duel", 1);
    expect(screen.queryByText("Thinking")).toBeNull();
    waiting.unmount();
    // With priority it is deciding: the badge in its block says so, with its dots, and no pill
    // says it again. The word is in the plate for a screen reader, and is not drawn.
    const fixture = tableFixture("duel");
    fixture.snapshot.view!.priority_seat = 1;
    const deciding = plate(fixture, 1);
    expect(screen.queryByText("Priority")).toBeNull();
    const words = screen
      .getAllByText("Thinking")
      .filter((found) => !found.closest("[aria-hidden]"));
    expect(words).toHaveLength(1);
    expect(words[0]).toHaveClass(styles.unseen);
    expect(words[0]).not.toHaveClass(styles.pill);
    expect(deciding.container.querySelectorAll("[data-thinking]")).toHaveLength(
      1,
    );
    const over = deciding.container.querySelector("[data-thinking]")!;
    expect(over).toHaveAttribute("aria-hidden", "true");
    expect(over.querySelectorAll("i")).toHaveLength(3);
    // On the drawn table too, where the plates are the page's own over the canvas.
    deciding.unmount();
    const scene = plate(fixture, 1, { painter: "webgl" });
    expect(scene.container.querySelector("[data-thinking]")).not.toBeNull();
    scene.unmount();
    // A bot that is out decides nothing.
    const out = tableFixture("duel");
    out.snapshot.view!.priority_seat = 1;
    for (const player of out.snapshot.view!.opponents) player.lost = true;
    const gone = plate(out, 1);
    expect(gone.container.querySelector("[data-thinking]")).toBeNull();
  });

  it("stands a bot's Thinking in the middle of its block, larger than over its portrait (v1.1.5)", () => {
    const thinks = (name: FixtureName, seat: Seat) => {
      const fixture = tableFixture(name);
      fixture.snapshot.view!.priority_seat = seat;
      fixture.snapshot.prompt = null;
      return fixture;
    };
    const badge = (view: ReturnType<typeof plate>) =>
      view.container.querySelector<HTMLElement>("[data-thinking]")!;
    // King's Table, the owner's picture of 2026-12-24: the second opponent's column.
    const kings = plate(thinks("kings", 4), 4);
    expect(badge(kings)).toHaveAttribute("data-thinking", "block");
    const { left, width, top, fontSize } = badge(kings).style;
    expect(parseFloat(left) + parseFloat(width) / 2).toBe(384 + 192);
    // Under the pills, which end at 188, and more than twice the 11 su it had.
    expect(parseFloat(top)).toBe(188);
    expect(parseFloat(fontSize)).toBe(24);
    kings.unmount();
    // A chip has no blank space of its own: there it stays over the small portrait.
    const chip = plate(thinks("four", 1), 1, { expandedSeat: 2 });
    expect(badge(chip)).toHaveAttribute("data-thinking", "portrait");
  });

  it("titles an opponent by what they are, and by their deck only for SysOp", () => {
    const { unmount } = plate("duel", 1);
    expect(screen.getByText("Bot 2")).toBeInTheDocument();
    expect(screen.getByText("Bot")).toBeInTheDocument();
    unmount();
    plate("sysop", 1);
    expect(screen.getByText("Mono Red Burn")).toBeInTheDocument();
  });

  it("chooses the defender of several attackers from a player's portrait (v1.0.0)", () => {
    const choose = vi.fn();
    const defender = (chosen: Seat | null) => ({
      seats: [1, 2].map((seat) => ({ seat, name: `Bot ${seat + 1}` })),
      chosen: chosen === null ? null : { seat: chosen, name: "Bot 2" },
      choose,
    });
    // An opponent the seat may attack: the portrait is a button that is pressed or not.
    const first = plate("three", 1, { defender: defender(null) });
    const portrait = screen.getByRole("button", {
      name: /Aim several attackers at Bot 2$/,
    });
    expect(portrait).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByText("Defender")).toBeNull();
    fireEvent.click(portrait);
    expect(choose).toHaveBeenCalledWith(1);
    first.unmount();
    // Chosen: the plate says so in words, and pressing again chooses nobody.
    const chosen = plate("three", 1, { defender: defender(1) });
    expect(screen.getByText("Defender")).toBeInTheDocument();
    const pressed = screen.getByRole("button", {
      name: /Aim several attackers at Bot 2$/,
    });
    expect(pressed).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(pressed);
    expect(choose).toHaveBeenLastCalledWith(null);
    chosen.unmount();
    // Your own plate, and a player the seat may not attack, choose nothing.
    plate("three", 0, { defender: defender(1) });
    expect(screen.queryByRole("button", { name: /Aim several/ })).toBeNull();
    expect(screen.queryByText("Defender")).toBeNull();
    cleanup();
    plate("three", 2, {
      defender: { ...defender(null), seats: [{ seat: 1, name: "Bot 2" }] },
    });
    expect(screen.queryByRole("button", { name: /Aim several/ })).toBeNull();
  });

  it("says who the table waits for, and who has more time (v1.0.0)", () => {
    // No pace in a game against the bots: nothing is said.
    const { unmount } = plate("duel", 1);
    expect(screen.queryByText("Deciding")).toBeNull();
    expect(screen.queryByText("More time")).toBeNull();
    unmount();
    const pace = { deciding: new Set([1]), moreTime: new Set([0, 1]) };
    const opponent = plate("duel", 1, { pace });
    expect(screen.getByText("Deciding")).toHaveAttribute(
      "data-tone",
      "deciding",
    );
    expect(screen.getByText("More time")).toBeInTheDocument();
    opponent.unmount();
    // Your own plate: you asked for more time, and the table is not waiting for you.
    plate("duel", 0, { pace });
    expect(screen.queryByText("Deciding")).toBeNull();
    expect(screen.getByText("More time")).toBeInTheDocument();
    cleanup();
    // A player who is out is not waited for.
    plate("four", 3, {
      pace: { deciding: new Set([3]), moreTime: new Set([3]) },
    });
    expect(screen.queryByText("Deciding")).toBeNull();
    expect(screen.queryByText("More time")).toBeNull();
  });

  it("marks a player who is out, and one who won", () => {
    plate("four", 3);
    expect(screen.getByText("Out")).toBeInTheDocument();
    const f = tableFixture("duel");
    f.snapshot.view!.opponents[0].won = true;
    plate(f, 1);
    expect(screen.getByText("Winner")).toBeInTheDocument();
  });

  it("gives life, hand and library in words, the graveyard by its tile", () => {
    plate("duel", 0);
    expect(screen.getByRole("img", { name: "18 life" })).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "7 cards in hand" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "46 cards in library" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Graveyard 2" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /graveyard/i })).toBeNull();
  });

  it("opens each zone's browser from its tile, marking a zone with something offered", () => {
    const f = tableFixture("duel");
    const spike = f.snapshot.view!.you!.graveyard[0];
    f.snapshot.prompt!.options.push({
      id: "80",
      action: "cast",
      label: null,
      object_id: spike.id,
      seat: null,
      selected: false,
    });
    const { onBrowse } = plate(f, 0);
    const graveyard = screen.getByRole("button", { name: "Graveyard 2" });
    expect(graveyard).toHaveAttribute("data-zone", "graveyard");
    expect(graveyard).toHaveAttribute("data-actionable");
    fireEvent.click(graveyard);
    expect(onBrowse).toHaveBeenCalledWith({
      kind: "zone",
      seat: 0,
      zone: "graveyard",
    });
    const exile = screen.getByRole("button", { name: "Exile 0" });
    expect(exile).not.toHaveAttribute("data-actionable");
    fireEvent.click(exile);
    expect(onBrowse).toHaveBeenLastCalledWith({
      kind: "zone",
      seat: 0,
      zone: "exile",
    });
  });

  it("makes the library a button while a card shows some of it (v0.9.14)", () => {
    // As it was: a library is a pile and a count, and nothing to click.
    plate("revealed", 0);
    expect(screen.queryByRole("button", { name: /^Library/ })).toBeNull();
    cleanup();

    // The top of your library, shown by a card that lets you look at it and cast it.
    const f = tableFixture("revealed");
    const group = f.snapshot.view!.looked_at[0];
    group.library_seat = 0;
    f.snapshot.prompt!.options.push({
      id: "81",
      action: "cast",
      label: null,
      object_id: group.cards[0].id,
      seat: null,
      selected: false,
    });
    const { onBrowse, model } = plate(f, 0);
    expect(model.anchored?.library).toEqual(
      group.cards.map((card) => `looked_at:${card.id}`),
    );
    const library = screen.getByRole("button", {
      name: `Library ${f.snapshot.view!.you!.library_count}, 2 shown`,
    });
    expect(library).toHaveAttribute("data-zone", "library");
    expect(library).toHaveAttribute("data-actionable");
    fireEvent.click(library);
    expect(onBrowse).toHaveBeenCalledWith({ kind: "library", seat: 0 });
    // The other player's library shows nothing, and stays a pile.
    expect(model.opponents[0]?.library).toEqual([]);
  });

  it("opens the command zone, with the commander tax", () => {
    const { onBrowse } = plate("three", 0);
    fireEvent.click(screen.getByRole("button", { name: "Command 1 · Tax 2" }));
    expect(onBrowse).toHaveBeenCalledWith({
      kind: "zone",
      seat: 0,
      zone: "command",
    });
  });

  it("answers through the portrait, or is disabled when the tab cannot answer", () => {
    const { game, unmount } = plate("four", 1);
    const target = screen.getByRole("button", { name: /^Bot 2: 31 life\. / });
    expect(target).toHaveAttribute("data-player", "1");
    expect(target).not.toHaveAttribute("aria-haspopup");
    fireEvent.click(target);
    expect(game.choose).toHaveBeenCalledWith(
      expect.objectContaining({ seat: 1 }),
    );
    unmount();
    plate("four", 1, { canAnswer: false });
    expect(
      screen.getByRole("button", { name: /^Bot 2: 31 life/ }),
    ).toBeDisabled();
  });

  it("opens a menu above your own portrait when you are offered twice", () => {
    const f = tableFixture("four");
    f.snapshot.prompt!.options.push({
      id: "81",
      action: "choose",
      label: "You, again",
      object_id: null,
      seat: 0,
      selected: false,
    });
    const { game, ui } = plate(f, 0);
    fireEvent.click(screen.getByRole("button", { name: /^You: 27 life\. / }));
    const menu = screen.getByRole("menu");
    expect(menu).toHaveAttribute("data-placement", "above");
    expect(ui.get().menu).toBe("player:0");
    const items = within(menu).getAllByRole("menuitem");
    expect(items.map((item) => item.dataset.option)).toEqual(["1", "81"]);
    fireEvent.click(items[1]);
    expect(game.choose).toHaveBeenCalledWith(
      expect.objectContaining({ id: "81" }),
    );
    expect(ui.get().menu).toBeNull();
  });

  it("shows the mana pool, counters and commander damage taken", () => {
    const { unmount } = plate("duel", 0);
    const pool = screen.getByRole("img", { name: "Mana pool: 1 green" });
    expect(pool.querySelector('[data-symbol="G"]')).toHaveTextContent("1G");
    unmount();
    plate("duel", 1);
    expect(screen.getByText("2 poison")).toBeInTheDocument();
    const f = tableFixture("three");
    plate(f, 1);
    expect(
      screen.getByText("6 from your Krenko, Mob Boss"),
    ).toBeInTheDocument();
  });

  it("names whose commander damaged you", () => {
    plate("four", 0);
    expect(screen.getByText(/^4 from Bot 2’s Omnath/)).toBeInTheDocument();
  });

  it("lists the commanders for screen readers", () => {
    const { unmount } = plate("three", 0);
    expect(
      screen.getByText("Krenko, Mob Boss: command zone, tax 2, 6 to Bot 2"),
    ).toBeInTheDocument();
    unmount();
    plate("three", 2);
    expect(
      screen.getByText(/^Talrand, Sky Summoner: battlefield, tax 2$/),
    ).toBeInTheDocument();
  });

  it("shows your board and a lone opponent's in the browser", () => {
    const { onBrowse, unmount } = plate("duel", 0);
    fireEvent.click(screen.getByRole("button", { name: "Show your board" }));
    expect(onBrowse).toHaveBeenCalledWith({ kind: "battlefield", seat: 0 });
    unmount();
    const opponent = plate("duel", 1);
    fireEvent.click(screen.getByRole("button", { name: "Show Bot 2's board" }));
    expect(opponent.onBrowse).toHaveBeenCalledWith({
      kind: "battlefield",
      seat: 1,
    });
  });

  it("expands one of several opponents in place, and collapses it again", () => {
    const quiet = () => {
      const f = tableFixture("three");
      f.snapshot.prompt = null;
      return f;
    };
    const { onExpand, unmount } = plate(quiet(), 1);
    const expand = screen.getByRole("button", { name: "Expand Bot 2's board" });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(expand);
    expect(onExpand).toHaveBeenCalledWith(1);
    unmount();
    const expanded = plate(quiet(), 1, { expandedSeat: 1 });
    const collapse = screen.getByRole("button", {
      name: "Expand Bot 2's board",
    });
    expect(collapse).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(collapse);
    expect(expanded.onExpand).toHaveBeenCalledWith(null);
  });

  it("draws the sigil and the timer's bar itself only with the dom painter", () => {
    const running = {
      timer: {
        key: "p-duel|attack:7:declare_attackers",
        phase: "running" as const,
        remainingMs: 2000,
        totalMs: 8000,
        subject: null,
      },
    };
    const bars = () =>
      Array.from(document.querySelectorAll<HTMLElement>("span")).filter(
        (span) => span.style.width === "25%",
      );
    const { ui, unmount } = plate("duel", 0);
    expect(document.querySelector('svg[data-sigil="colour"]')).not.toBeNull();
    expect(bars()).toHaveLength(0);
    act(() => ui.set(running));
    expect(bars()).toHaveLength(1);
    act(() => ui.set({ timer: { ...running.timer, phase: "stopped" } }));
    expect(bars()).toHaveLength(0);
    unmount();
    const scene = plate("duel", 0, { painter: "webgl" });
    expect(document.querySelector("svg[data-sigil]")).toBeNull();
    act(() => scene.ui.set(running));
    expect(bars()).toHaveLength(0);
  });

  it("names the phase beside your portrait, in the table's words", () => {
    const { unmount } = plate("duel", 0);
    expect(screen.getByText("First main")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
    unmount();
    plate("three", 0);
    expect(screen.getByText("Combat")).toBeInTheDocument();
  });

  it("sizes life and the counts in rem, so Larger text enlarges them as it does names", () => {
    plate("duel", 0);
    const life = document.querySelector<HTMLElement>(`.${styles.numeral}`)!;
    expect(life).toHaveTextContent("18");
    expect(life.style.fontSize).toMatch(/^\d+(\.\d+)?rem$/);
    const counts = document.querySelectorAll<HTMLElement>(`.${styles.count}`);
    expect(counts.length).toBeGreaterThan(0);
    counts.forEach((count) =>
      expect(count.style.fontSize).toMatch(/^\d+(\.\d+)?rem$/),
    );
  });

  it("draws an opponent's sigil grey", () => {
    plate("duel", 1);
    expect(document.querySelector('svg[data-sigil="grey"]')).not.toBeNull();
  });
});

describe("a player's Planeswalker portrait (v0.3.1)", () => {
  /** The duel, with Alice allied with `mine` and seat 1 a human allied with `theirs`. */
  function allied(mine: string | null, theirs: string | null): TableFixture {
    const f = tableFixture("duel");
    f.summarySeats = [
      { ...f.summarySeats[0], portrait: mine },
      { seat: 1, player: "human", handle: "bob", deck: null, portrait: theirs },
    ];
    return f;
  }

  it("stands in your diamond instead of the sigil, in colour and named", () => {
    plate(allied("rowan", null), 0);
    const portrait = screen.getByRole("img", { name: "Rowan portrait" });
    expect(portrait).toHaveAttribute("data-portrait", "rowan");
    const picture = portrait.querySelector("img")!;
    expect(picture).toHaveAttribute("src", "/portraits/rowan-256.webp");
    expect(picture).toHaveAttribute("alt", "");
    expect(picture).not.toHaveAttribute("data-grey");
    expect(picture).toHaveClass(styles.picture);
    // Upright in front of the frame, never cut to it: not inside the sigil's clipped diamond.
    expect(portrait).not.toHaveClass(styles.portrait);
    expect(document.querySelector("svg[data-sigil]")).toBeNull();
    // Your life is still your life.
    expect(screen.getByRole("img", { name: "18 life" })).toBeInTheDocument();
  });

  it("is grey for an opponent, as their sigil is", () => {
    plate(allied(null, "chandra"), 1);
    const picture = screen
      .getByRole("img", { name: "Chandra portrait" })
      .querySelector("img")!;
    expect(picture).toHaveAttribute("data-grey");
  });

  it("keeps the sigil, still named, when the picture does not load", () => {
    plate(allied("the-sphinx", null), 0);
    const portrait = screen.getByRole("img", { name: "The Sphinx portrait" });
    fireEvent.error(portrait.querySelector("img")!);
    const fallback = screen.getByRole("img", { name: "The Sphinx portrait" });
    expect(fallback.querySelector("img")).toBeNull();
    expect(fallback.querySelector('svg[data-sigil="colour"]')).not.toBeNull();
  });

  it("keeps the sigil for anything that is not a roster ID, asking for nothing", () => {
    plate(allied("../api/v1/me", null), 0);
    expect(document.querySelector('img[src^="/portraits/"]')).toBeNull();
    expect(screen.queryByRole("img", { name: /portrait/ })).toBeNull();
    expect(document.querySelector('svg[data-sigil="colour"]')).not.toBeNull();
  });

  it("is only named with the webgl painter, which draws it on the canvas", () => {
    plate(allied("rowan", null), 0, { painter: "webgl" });
    expect(
      screen.getByRole("img", { name: "Rowan portrait" }),
    ).toBeInTheDocument();
    expect(document.querySelector('img[src^="/portraits/"]')).toBeNull();
    expect(document.querySelector("svg[data-sigil]")).toBeNull();
  });
});

describe("alliances on the plates (v0.4.4)", () => {
  const names = ["alice", "bob", "cara", "dan"];
  function table(
    alliances: Alliances,
    fields: Partial<TableAlliances> = {},
  ): TableAlliances {
    return {
      mine: 0,
      alliances,
      open: new Set([1, 2, 3]),
      handle: (seat) => names[seat],
      act: vi.fn(),
      ...fields,
    };
  }
  const none: Alliances = { alliances: [], offers: [] };

  it("offers an alliance from another player's Alliance menu", () => {
    const alliances = table(none);
    const { ui } = plate("duel", 1, { alliances });
    const button = screen.getByRole("button", { name: "Alliance with bob" });
    expect(button).toHaveAttribute("aria-haspopup", "menu");
    fireEvent.click(button);
    expect(ui.get().menu).toBe("alliance:1");
    const menu = screen.getByRole("menu", { name: "Alliance with bob" });
    const offer = within(menu).getByRole("menuitem", {
      name: "Offer an alliance",
    });
    expect(offer).toHaveFocus();
    fireEvent.click(offer);
    expect(alliances.act).toHaveBeenCalledWith("offer", 1);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(button).toHaveFocus();
  });

  it("marks an ally and an offer, with the actions each allows", () => {
    const { unmount } = plate("duel", 1, {
      alliances: table({ alliances: [[0, 1]], offers: [] }),
    });
    expect(screen.getByText("Ally")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Alliance with bob" }));
    expect(
      screen.getAllByRole("menuitem").map((item) => item.textContent),
    ).toEqual(["End the alliance"]);
    unmount();

    const alliances = table({ alliances: [], offers: [{ from: 1, to: 0 }] });
    plate("duel", 1, { alliances });
    expect(screen.getByText("Offers alliance")).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Alliance with bob" });
    expect(button).toHaveAttribute("data-standing", "offering");
    fireEvent.click(button);
    expect(
      screen.getAllByRole("menuitem").map((item) => item.textContent),
    ).toEqual(["Accept the alliance", "Decline"]);
    fireEvent.click(screen.getByRole("menuitem", { name: "Decline" }));
    expect(alliances.act).toHaveBeenCalledWith("decline", 1);
  });

  it("shows whom a player is allied with, on your plate and theirs", () => {
    const alliances = table({
      alliances: [
        [0, 1],
        [2, 3],
      ],
      offers: [],
    });
    const { unmount } = plate("four", 0, { alliances });
    expect(screen.getByText("Allied with bob")).toBeInTheDocument();
    // Your own plate has no Alliance button.
    expect(screen.queryByRole("button", { name: /^Alliance/ })).toBeNull();
    unmount();
    plate("four", 2, { alliances });
    expect(screen.getByText("Allied with dan")).toBeInTheDocument();
  });

  it("gives no actions for a player it may not ally with, nor outside a human table", () => {
    const { unmount } = plate("duel", 1, {
      alliances: table(none, { open: new Set() }),
    });
    expect(screen.queryByRole("button", { name: /^Alliance/ })).toBeNull();
    unmount();
    plate("duel", 1);
    expect(screen.queryByRole("button", { name: /^Alliance/ })).toBeNull();
    expect(screen.queryByText("Ally")).toBeNull();
  });

  it("has no Alliance button at King's Table, whose teams are fixed alliances (v0.8.7)", () => {
    // The API sends King's Table's teams as fixed alliances, as Two-Headed Giant's: each two of a
    // team allied from the start, none to offer, and so no Alliance button in the narrow columns.
    plate("kings", 3, {
      alliances: table(
        {
          alliances: [
            [0, 1],
            [0, 2],
            [1, 2],
          ],
          offers: [],
          fixed: true,
        },
        { mine: 2, open: new Set([0, 1, 3, 4, 5]) },
      ),
    });
    expect(screen.queryByRole("button", { name: /^Alliance/ })).toBeNull();
  });

  it("sits clear of the plate's other controls in every arrangement", () => {
    for (const name of ["duel", "three", "four"] as const) {
      const f = tableFixture(name);
      const model = buildTableModel(fixtureInput(f));
      const layout = layoutTable(model, { expandedSeat: null, textScale: 1 });
      for (const player of model.opponents) {
        const node = layout.players.get(player.seat)!;
        if (node.chip) continue;
        const box = allianceBox(node);
        const hits = [
          node.target,
          ...layout.zones.flatMap((tile) => (tile.hit ? [tile.hit] : [])),
          ...[...layout.nodes.values()].flatMap((n) => (n.hit ? [n.hit] : [])),
        ];
        for (const hit of hits)
          expect(
            overlaps(box, hit),
            `${name}: seat ${player.seat}'s Alliance button`,
          ).toBe(false);
        expect(box.x).toBeGreaterThanOrEqual(0);
      }
    }
  });
});

describe("a Two-Headed Giant plate (v0.5.0, v0.5.1)", () => {
  it("is marked as your teammate's, with shared life, and counts the hand shown on the table", () => {
    plate("giant", 1);
    expect(screen.getByText("Your teammate")).toBeInTheDocument();
    const pill = screen.getByText("Teammate", { exact: true });
    expect(pill).toHaveAttribute("data-tone", "team");
    // The cards themselves lie face up by the plate, each named there (DomLayer).
    const hand = screen.getByRole("img", {
      name: "6 cards in your teammate's hand",
    });
    expect(hand).not.toHaveAttribute("title");
    expect(screen.getByRole("img", { name: "24 team life" })).toBeVisible();
  });

  it("marks the other team's, and shows the team's poison on both its plates", () => {
    for (const seat of [2, 3] as const) {
      const { unmount } = plate("giant", seat);
      expect(screen.queryByText("Teammate", { exact: true })).toBeNull();
      expect(screen.getByText("Other team")).toHaveAttribute(
        "data-tone",
        "foe",
      );
      expect(
        screen.getByRole("img", { name: /^\d+ cards in hand$/ }),
      ).toBeVisible();
      // Bot 3 has 4 poison counters and Bot 4 has 3: the team has 7 (810.10a).
      expect(screen.getByText("7 team poison")).toBeInTheDocument();
      expect(screen.queryByText(/^\d+ poison$/)).toBeNull();
      unmount();
    }
  });

  it("leaves the team pill off a chip, which has no room for it", () => {
    plate("giant", 2, { expandedSeat: 1 });
    expect(screen.queryByText("Other team")).toBeNull();
    expect(screen.getByText("Bot 3")).toBeInTheDocument();
  });

  it("puts no team pill on your own plate, and no poison when the team has none", () => {
    plate("giant", 0);
    expect(screen.queryByText("Teammate", { exact: true })).toBeNull();
    expect(screen.queryByText("Other team")).toBeNull();
    expect(screen.queryByText(/poison/)).toBeNull();
  });

  it("numbers each team for SysOp observing", () => {
    for (const [seat, team] of [
      [0, "Team 1"],
      [1, "Team 1"],
      [2, "Team 2"],
      [3, "Team 2"],
    ] as const) {
      const { unmount } = plate("giantSysop", seat);
      expect(screen.getByText(team)).toHaveAttribute(
        "data-tone",
        team === "Team 1" ? "team" : "foe",
      );
      expect(screen.queryByText("Your teammate")).toBeNull();
      unmount();
    }
  });

  it("is a plate as at any table outside Two-Headed Giant", () => {
    plate("four", 1);
    expect(screen.queryByText(/^Team \d$|^Teammate$|^Other team$/)).toBeNull();
  });
});

describe("a King's Table plate (v0.8.7)", () => {
  it("crowns a King, and says the life a player started at", () => {
    const { container } = plate("kings", 1);
    expect(
      screen.getByText("♔ King · started at 40 · Bot"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "36 life, started at 40" }),
    ).toBeVisible();
    expect(container.querySelector("[data-seat='1']")).toHaveAttribute(
      "data-role",
      "king",
    );
  });

  it("marks a teammate apart from an opponent", () => {
    const { unmount } = plate("kings", 0);
    expect(screen.getByText("Teammate", { exact: true })).toHaveAttribute(
      "data-tone",
      "team",
    );
    expect(screen.getByText("General · started at 20 · Bot")).toBeVisible();
    unmount();
    plate("kings", 5);
    expect(screen.getByText("Other team")).toHaveAttribute("data-tone", "foe");
  });

  it("shows range and attack apart: in range, and whom you can attack", () => {
    // Bot 4, beside you and in range: both.
    let view = plate("kings", 3);
    expect(screen.getByText("In range")).toHaveAttribute("data-tone", "range");
    expect(screen.getByText("Can attack")).toHaveAttribute(
      "data-tone",
      "attack",
    );
    expect(view.container.querySelector("[data-seat='3']")).toMatchObject({
      dataset: { inRange: "true", attackable: "true" },
    });
    view.unmount();
    // Your teammate the King: in range, never attacked.
    view = plate("kings", 1);
    expect(screen.getByText("In range")).toBeInTheDocument();
    expect(screen.queryByText("Can attack")).toBeNull();
    view.unmount();
    // Team B's King, out of range: neither.
    view = plate("kings", 4);
    expect(screen.queryByText("In range")).toBeNull();
    expect(screen.queryByText("Can attack")).toBeNull();
    view.unmount();
    // Your own plate says neither of you.
    plate("kings", 2);
    expect(screen.queryByText("In range")).toBeNull();
  });

  it("keeps the pills small in five opponents' narrow columns", () => {
    const { container } = plate("kings", 3);
    expect(container.querySelector(`.${styles.pills}`)).toHaveAttribute(
      "data-compact",
    );
  });

  it("shows commander damage taken, as in Commander", () => {
    plate("kings", 2);
    expect(screen.getByText("6 from Bot 4’s Krenko, Mob Boss")).toBeVisible();
  });

  it("names each team by its letter to a spectator, and no range", () => {
    plate("kingsSpectator", 4);
    expect(screen.getByText("Team B")).toBeInTheDocument();
    expect(screen.queryByText("In range")).toBeNull();
    expect(screen.queryByText("Can attack")).toBeNull();
  });
});
