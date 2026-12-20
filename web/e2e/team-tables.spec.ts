import {
  test,
  expect,
  type Browser,
  type BrowserContext,
  type Page,
} from "@playwright/test";
import type { Snapshot } from "../src/game/types";

// Team tables in several browsers against the real engine (v0.9.3), the journeys v0.5.1 and
// v0.8.7 left: a Two-Headed Giant table of four people, two teams of two, and a King's Table of two
// people and four bots. Each player opens the game in a browser of their own, plays a few turns,
// and sees what its seat may: a teammate's hand, a shared life total, the Kings and Generals; one
// side concedes and the other wins as a team. Every game frame is checked for the hands no seat may
// see. SysOp hosts; the others are made by scripts/e2e_player.py, whose session tokens come in
// CD_E2E_PLAYER_SESSION (rival) and CD_E2E_TEAM_SESSIONS (two more, comma-separated, CI's ogre and troll).
// Since v1.0.0 a third journey is here too, because it seats one of the same accounts and an
// account sits at one open table at a time: a deck lent to a friend, played at its lender's
// private table (docs/decks.md). SysOp lends; the first of CD_E2E_TEAM_SESSIONS borrows. It is
// not the second player of the friends' journey (rival), whose friendship with SysOp that
// journey makes and ends while this one runs.
// And a fourth, for the same reason (an account plays one game at a time): the sandbox, played by
// that same account, which owns none of its sandbox deck's cards but the basic lands.
// And a fifth: a private table watched by a friend, who is then the host's coach (docs/tables.md,
// docs/games.md). SysOp hosts, the first team account plays, the second watches.
const sysopPassword = process.env.CD_E2E_SYSOP_PASSWORD;
const playerSession = process.env.CD_E2E_PLAYER_SESSION;
const teamSessions = (process.env.CD_E2E_TEAM_SESSIONS ?? "")
  .split(",")
  .map((token) => token.trim())
  .filter(Boolean);
const gamesOn = process.env.CD_E2E_GAMES === "1";

const SETTINGS = {
  fullscreenOnStart: false,
  responseTimerSeconds: 0,
  animationSpeed: "faster",
  effectsVolume: 0,
  muted: true,
  painter: "auto",
};

/** One browser's game frames: the latest snapshot, and anything its seat must not see. */
class Seat {
  latest: Snapshot | null = null;
  frames = 0;
  problems: string[] = [];
  /** Seats whose hand this seat saw (its teammate's, at Two-Headed Giant). */
  handsSeen = new Set<number>();

  constructor(
    readonly page: Page,
    readonly name: string,
    /** The seats whose hand this seat may see besides its own. */
    private readonly maySee: (seat: number) => boolean,
  ) {
    page.on("websocket", (socket) => {
      if (!/\/games\/[^/]+\/events$/.test(socket.url())) return;
      socket.on("framereceived", ({ payload }) =>
        this.receive(String(payload)),
      );
    });
    page.on("pageerror", (error) =>
      this.problems.push(`${name}: page error: ${error.message}`),
    );
  }

  receive(frame: string) {
    this.frames += 1;
    for (const word of ["seat_token", "service_token", "X-Service-Token"])
      if (frame.includes(word))
        this.problems.push(`${this.name}: a frame carries ${word}`);
    const message = JSON.parse(frame) as { type: string; snapshot?: Snapshot };
    if (message.type !== "snapshot" || !message.snapshot) return;
    const snapshot = message.snapshot;
    for (const other of snapshot.view?.opponents ?? []) {
      const raw = other as unknown as Record<string, unknown>;
      if (raw.library != null)
        this.problems.push(`${this.name}: seat ${other.seat}'s library`);
      if (other.hand == null) continue;
      const controlled =
        other.controlled_by != null &&
        other.controlled_by === snapshot.view?.seat;
      if (this.maySee(other.seat) || controlled) this.handsSeen.add(other.seat);
      else this.problems.push(`${this.name}: seat ${other.seat}'s hand`);
    }
    if (!this.latest || snapshot.revision >= this.latest.revision)
      this.latest = snapshot;
  }
}

async function contexts(browser: Browser, count: number) {
  const made: BrowserContext[] = [];
  for (let i = 0; i < count; i++) {
    const context = await browser.newContext({
      viewport: { width: 1600, height: 900 },
    });
    await context.addInitScript((value) => {
      localStorage.setItem("cd.table.v1", value);
    }, JSON.stringify(SETTINGS));
    made.push(context);
  }
  return made;
}

/** Signs a generated player in by its session cookie. */
async function signIn(context: BrowserContext, token: string, base: string) {
  await context.addCookies([
    {
      name: "__Host-cd_session",
      value: token,
      domain: new URL(base).hostname,
      path: "/",
      httpOnly: true,
      secure: true,
      sameSite: "Lax",
    },
  ]);
}

async function signInSysop(page: Page) {
  await page.goto("/#sysop");
  await page.getByLabel("Password").fill(sysopPassword!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/#admin$/);
}

/** A Legacy deck of the account's own, through the deck builder's import. */
async function importDeck(page: Page, title: string, lines: string[]) {
  await page.goto("/#decks");
  await page.getByRole("button", { name: "Import a list" }).click();
  const importer = page.getByRole("dialog", { name: "Import a deck list" });
  await importer.getByRole("radio", { name: "Legacy" }).check();
  await importer.getByLabel("Deck list").fill(lines.join("\n"));
  await importer.getByRole("button", { name: "Preview" }).click();
  await importer.getByLabel("Deck name").fill(title);
  await importer.getByRole("button", { name: "Create the deck" }).click();
  await expect(page).toHaveURL(/#deck\/[0-9a-f-]{36}$/);
  return page.url().split("#deck/")[1];
}

/** Answers this seat's prompts as a simple player until the game reaches the turn or ends. */
async function playUntil(seat: Seat, turn: number) {
  const panel = seat.page.locator('section[aria-labelledby="prompt-title"]');
  const deadline = Date.now() + 6 * 60_000;
  while (Date.now() < deadline) {
    const latest = seat.latest;
    if (latest?.result || (latest?.view?.turn ?? 0) >= turn) return;
    const prompt = latest?.status === "your_prompt" ? latest.prompt : null;
    const shown =
      prompt &&
      (await panel.getAttribute("data-prompt").catch(() => null)) ===
        prompt.id &&
      (await panel.getAttribute("data-revision").catch(() => null)) ===
        String(latest!.revision);
    if (!prompt || !shown) {
      await seat.page.waitForTimeout(200);
      continue;
    }
    const pick =
      prompt.options.find((o) => o.action === "keep") ??
      prompt.options.find((o) => o.action === "play_land") ??
      prompt.options.find((o) => ["pass", "done", "yes"].includes(o.action)) ??
      prompt.options.find((o) => o.action !== "cancel") ??
      prompt.options[0];
    await seat.page.locator(`[data-option="${pick.id}"]`).first().click();
    const revision = latest!.revision;
    await expect
      .poll(
        () =>
          (seat.latest?.revision ?? 0) > revision ||
          Boolean(seat.latest?.result),
        { timeout: 120_000 },
      )
      .toBe(true);
  }
  throw new Error(`${seat.name}: the game did not reach turn ${turn}.`);
}

async function concede(page: Page) {
  await page.getByRole("button", { name: "Game menu" }).click();
  await page
    .getByRole("group", { name: "Game menu" })
    .getByRole("button", { name: "Concede" })
    .click();
  await page
    .getByRole("dialog", { name: "Concede this game?" })
    .getByRole("button", { name: "Concede" })
    .click();
}

/** Closes a failed journey's game, so the next journeys find a free engine. */
async function closeGame(page: Page) {
  await page
    .evaluate(async () => {
      const id = /#game\/([0-9a-f-]{36})/.exec(location.hash)?.[1];
      if (!id) return;
      const me = (await (await fetch("/api/v1/me")).json()) as {
        csrf_token: string;
      };
      await fetch(`/api/v1/games/${id}/close`, {
        method: "POST",
        headers: { "X-CSRF-Token": me.csrf_token },
      });
    })
    .catch(() => undefined);
}

test.describe("team tables in several browsers", () => {
  test.setTimeout(15 * 60_000);
  test.use({ actionTimeout: 30_000 });

  test("Two-Headed Giant with four people: one life a team, the teammate's hand, a concession for the team", async ({
    browser,
  }, testInfo) => {
    test.skip(
      !gamesOn || !sysopPassword || !playerSession || teamSessions.length < 2,
      "Needs the engine, SysOp and three more accounts: CD_E2E_GAMES=1, CD_E2E_SYSOP_PASSWORD, " +
        "CD_E2E_PLAYER_SESSION and CD_E2E_TEAM_SESSIONS (scripts/e2e_player.py).",
    );
    const base = testInfo.project.use.baseURL!;
    const made = await contexts(browser, 4);
    const [hostContext, mateContext, leftContext, rightContext] = made;
    await signIn(mateContext, playerSession!, base);
    await signIn(leftContext, teamSessions[0], base);
    await signIn(rightContext, teamSessions[1], base);
    const pages = await Promise.all(made.map((context) => context.newPage()));
    const [host, mate, left, right] = pages;
    const stamp = Date.now();
    // Each team's decks share only basic lands (810.2b): every deck is one basic land.
    const decks: [Page, string, string][] = [
      [host, `2HG host ${stamp}`, "60 Mountain"],
      [mate, `2HG mate ${stamp}`, "60 Plains"],
      [left, `2HG left ${stamp}`, "60 Forest"],
      [right, `2HG right ${stamp}`, "60 Island"],
    ];
    try {
      await signInSysop(host);
      for (const [page, title, line] of decks)
        await importDeck(page, title, [line]);

      // SysOp opens a Two-Headed Giant table for four people, and sits in Team 1.
      await host.goto("/#tables");
      await host
        .getByRole("button", { name: "Open a table", exact: true })
        .click();
      const form = host.getByRole("region", { name: "Open a table" });
      await form.getByRole("radio", { name: /^Two-Headed Giant/ }).check();
      await form
        .getByLabel("Your deck")
        .selectOption({ label: `2HG host ${stamp}` });
      await form.getByRole("button", { name: "Open the table" }).click();
      await expect(host).toHaveURL(/#tables\/[A-Za-z0-9_-]{8,32}$/);
      const invite = await host.getByLabel("Invite link").inputValue();

      // The teammate joins Team 1; the other two, Team 2. Each gets ready.
      for (const [page, team, title] of [
        [mate, "Team 1", `2HG mate ${stamp}`],
        [left, "Team 2", `2HG left ${stamp}`],
        [right, "Team 2", `2HG right ${stamp}`],
      ] as const) {
        await page.goto(invite);
        await expect(
          page.getByRole("heading", { name: "Two-Headed Giant table" }),
        ).toBeVisible();
        await page.getByLabel("Your deck").selectOption({ label: title });
        await page.getByRole("button", { name: `Join ${team}` }).click();
        await expect(
          page
            .getByRole("region", { name: new RegExp(`^${team}`) })
            .getByText("Your team"),
        ).toBeVisible();
        await page.getByRole("button", { name: "Ready" }).click();
        await expect(
          page.getByRole("button", { name: "Not ready" }),
        ).toBeVisible();
      }

      const start = host.getByRole("button", { name: "Start the game" });
      await expect(start).toBeEnabled({ timeout: 20_000 });
      await start.click();
      await expect(host).toHaveURL(/#game\/[0-9a-f-]{36}$/, {
        timeout: 30_000,
      });
      const gameId = host.url().split("#game/")[1];
      for (const page of [mate, left, right])
        await expect(page).toHaveURL(new RegExp(`#game/${gameId}$`), {
          timeout: 20_000,
        });

      // Seats 0 and 1 are Team 1, 2 and 3 Team 2: a teammate's hand is the only other one seen.
      const teammate = (seat: number) => (seat < 2 ? 1 - seat : 5 - seat);
      const seats = [host, mate, left, right].map(
        (page, index) =>
          new Seat(
            page,
            ["host", "mate", "left", "right"][index],
            (other) => other === teammate(index),
          ),
      );
      for (const seat of seats) await seat.page.reload();
      await Promise.all(seats.map((seat) => playUntil(seat, 3)));
      for (const [index, seat] of seats.entries()) {
        const view = seat.latest!.view!;
        expect(view.seat).toBe(index);
        const mateView = view.opponents.find(
          (other) => other.seat === teammate(index),
        )!;
        // One life total a team (810.4); the teammate's hand is open to its team (810.5).
        expect(mateView.life).toBe(view.you!.life);
        expect(seat.handsSeen.has(teammate(index))).toBe(true);
      }
      await host.screenshot({
        path: testInfo.outputPath("two-headed-giant.jpg"),
        type: "jpeg",
        quality: 80,
      });

      // One player of Team 2 concedes: their team leaves the game (810.8b), and Team 1 wins
      // together at once, though neither winner answers anything.
      await concede(left);
      for (const page of [host, mate])
        await expect(page.getByRole("dialog", { name: "Victory" })).toBeVisible(
          { timeout: 90_000 },
        );
      for (const page of [left, right])
        await expect(page.getByRole("dialog", { name: "Defeat" })).toBeVisible({
          timeout: 90_000,
        });
      console.log(
        `[2hg] game ${gameId}: ${seats.map((s) => `${s.name} ${s.frames}`).join(", ")} frames, ` +
          `turn ${seats[0].latest?.view?.turn}, result ${seats[0].latest?.result?.kind}`,
      );
      expect(seats.flatMap((seat) => seat.problems)).toEqual([]);
    } finally {
      await closeGame(host);
      for (const context of made) await context.close();
    }
  });

  test("King's Table with two people and four bots: the Kings and Generals, a King's concession", async ({
    browser,
  }, testInfo) => {
    test.skip(
      !gamesOn || !sysopPassword || !playerSession,
      "Needs the engine, SysOp and a second account: CD_E2E_GAMES=1, CD_E2E_SYSOP_PASSWORD and " +
        "CD_E2E_PLAYER_SESSION (scripts/e2e_player.py).",
    );
    const base = testInfo.project.use.baseURL!;
    const made = await contexts(browser, 2);
    const [hostContext, guestContext] = made;
    await signIn(guestContext, playerSession!, base);
    const host = await hostContext.newPage();
    const guest = await guestContext.newPage();
    const stamp = Date.now();
    try {
      await signInSysop(host);
      const hostDeck = await importDeck(host, `King A ${stamp}`, [
        "60 Mountain",
      ]);
      await importDeck(guest, `King B ${stamp}`, ["60 Forest"]);

      // SysOp opens a King's Table of Legacy decks as Team A's King (seat 1), bots in four seats,
      // leaving Team B's King (seat 4) for the player.
      const code = await host.evaluate(async (deckId) => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          csrf_token: string;
        };
        const answer = await fetch("/api/v1/tables", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": me.csrf_token,
          },
          body: JSON.stringify({
            format: "kings_table",
            seats: 6,
            bots: 4,
            bot_skill: 1,
            turn_cap: 60,
            visibility: "private",
            deck_id: deckId,
            seat: 1,
            bot_seats: [0, 2, 3, 5],
            kings_table: {
              deck_format: "legacy",
              life: "all_40",
              king_attacks_anyone: true,
            },
          }),
        });
        const body = (await answer.json()) as { code?: string };
        if (!answer.ok) throw new Error(JSON.stringify(body));
        return body.code!;
      }, hostDeck);
      await host.goto(`/#tables/${code}`);
      await expect(
        host.getByRole("heading", { name: "King's Table table" }),
      ).toBeVisible();

      await guest.goto(`/#tables/${code}`);
      await guest
        .getByLabel("Your deck")
        .selectOption({ label: `King B ${stamp}` });
      await guest
        .getByRole("button", { name: "Take the first open seat" })
        .click();
      await guest.getByRole("button", { name: "Ready" }).click();
      await expect(
        guest.getByRole("button", { name: "Not ready" }),
      ).toBeVisible();
      const start = host.getByRole("button", { name: "Start the game" });
      await expect(start).toBeEnabled({ timeout: 20_000 });
      await start.click();
      await expect(host).toHaveURL(/#game\/[0-9a-f-]{36}$/, {
        timeout: 30_000,
      });
      const gameId = host.url().split("#game/")[1];
      await expect(guest).toHaveURL(new RegExp(`#game/${gameId}$`), {
        timeout: 20_000,
      });
      // Teammates may look at each other's hands (King's Table's rules): seats 0 to 2 are Team A,
      // 3 to 5 Team B; no other hand reaches either King.
      const team = (seat: number) => (seat < 3 ? 0 : 1);
      const seats = [
        new Seat(host, "King A", (other) => team(other) === 0),
        new Seat(guest, "King B", (other) => team(other) === 1),
      ];
      for (const seat of seats) await seat.page.reload();
      await Promise.all(seats.map((seat) => playUntil(seat, 3)));
      expect(seats[0].latest!.view!.seat).toBe(1);
      expect(seats[1].latest!.view!.seat).toBe(4);
      expect([...seats[0].handsSeen].sort()).toEqual([0, 2]);
      expect([...seats[1].handsSeen].sort()).toEqual([3, 5]);
      // Legacy decks have no commanders, and no command zone holds the engine's Deploy emblem
      // (v1.1.3), which was drawn behind each commander under the picture of a real card of
      // that name: every command zone is empty.
      for (const seat of seats) {
        const view = seat.latest!.view!;
        const zones = [view.you, ...view.opponents].flatMap(
          (player) => player?.command_zone ?? [],
        );
        expect(zones.map((card) => card.name)).toEqual([]);
      }
      await host.screenshot({
        path: testInfo.outputPath("kings-table.jpg"),
        type: "jpeg",
        quality: 80,
      });

      // Team B's King concedes: Team A wins at once, its bots with it.
      await concede(guest);
      await expect(host.getByRole("dialog", { name: "Victory" })).toBeVisible({
        timeout: 120_000,
      });
      await expect(guest.getByRole("dialog", { name: "Defeat" })).toBeVisible({
        timeout: 120_000,
      });
      const result = seats[0].latest?.result as
        { winner_team?: number | null } | undefined;
      expect(result?.winner_team).toBe(0);
      console.log(
        `[kings] game ${gameId}: ${seats.map((s) => `${s.name} ${s.frames}`).join(", ")} frames, ` +
          `turn ${seats[0].latest?.view?.turn}`,
      );
      expect(seats.flatMap((seat) => seat.problems)).toEqual([]);
    } finally {
      await closeGame(host);
      for (const context of made) await context.close();
    }
  });
});

test.describe("a deck lent to a friend, in two browsers (v1.0.0)", () => {
  test.setTimeout(10 * 60_000);
  test.use({ actionTimeout: 30_000 });

  test("a friend looks at an offered deck, accepts it, and plays it at its lender's private table", async ({
    browser,
  }, testInfo) => {
    test.skip(
      !gamesOn || !sysopPassword || teamSessions.length < 1,
      "Needs the engine, SysOp and one more account: CD_E2E_GAMES=1, CD_E2E_SYSOP_PASSWORD and " +
        "CD_E2E_TEAM_SESSIONS (scripts/e2e_player.py).",
    );
    const base = testInfo.project.use.baseURL!;
    const made = await contexts(browser, 2);
    const [lenderContext, friendContext] = made;
    await signIn(friendContext, teamSessions[0], base);
    const lender = await lenderContext.newPage();
    const friend = await friendContext.newPage();
    const stamp = Date.now();
    const lent = `Lent burn ${stamp}`;
    const own = `Lender's own ${stamp}`;
    // The friend owns none of the lent deck's cards but its basic lands.
    const lentCards = ["4 Lightning Bolt", "4 Hill Giant", "52 Mountain"];
    try {
      await signInSysop(lender);
      await importDeck(lender, lent, lentCards);
      await importDeck(lender, own, ["60 Forest"]);

      // Lending is behind its gate: SysOp opens it to everyone (the friend is no staff) and
      // leaves it open, as the other journeys do with theirs. The two become friends.
      await friend.goto("/#decks");
      const borrower = await friend.evaluate(async () => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          id: string;
          handle: string;
        };
        return { id: me.id, handle: me.handle };
      });
      const owner = await lender.evaluate(async (friendId) => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          id: string;
          handle: string;
          csrf_token: string;
        };
        const headers = {
          "Content-Type": "application/json",
          "X-CSRF-Token": me.csrf_token,
        };
        const gate = await fetch("/api/v1/admin/rollout/deck_lending", {
          method: "PUT",
          headers,
          body: JSON.stringify({ stage: "on" }),
        });
        const asked = await fetch(`/api/v1/friends/${friendId}`, {
          method: "PUT",
          headers,
        });
        return {
          id: me.id,
          handle: me.handle,
          gate: gate.status,
          asked: asked.status,
        };
      }, borrower.id);
      expect(owner).toMatchObject({ gate: 200, asked: 200 });
      const friendship = await friend.evaluate(async (lenderId) => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          csrf_token: string;
        };
        const answered = await fetch(`/api/v1/friends/${lenderId}`, {
          method: "PUT",
          headers: { "X-CSRF-Token": me.csrf_token },
        });
        return ((await answered.json()) as { friendship: string }).friendship;
      }, owner.id);
      expect(friendship).toBe("friends");
      // A page asks which workflows are open to it once, as it loads: both load again.
      await Promise.all([lender.reload(), friend.reload()]);

      // The lender offers the deck from its row, after the page says what lending means.
      await lender.goto("/#decks");
      const lentRow = lender
        .getByRole("listitem")
        .filter({ has: lender.getByRole("link", { name: lent, exact: true }) });
      await lentRow.getByRole("button", { name: "Lend", exact: true }).click();
      const lend = lender.getByRole("dialog", {
        name: `Lend ${lent} to a friend`,
      });
      await expect(lend).toContainText(
        "While they have it, you cannot play this deck yourself",
      );
      await expect(lend).toContainText(
        "They play it only at a private table where you sit too.",
      );
      await lend
        .getByRole("radio", { name: borrower.handle, exact: true })
        .check();
      await lend
        .getByRole("button", { name: `Offer it to ${borrower.handle}` })
        .click();
      await expect(lentRow).toContainText(
        `Offered to ${borrower.handle}, who has not answered yet.`,
      );

      // The friend is told by the bell, looks at the list, and accepts.
      await friend.goto("/#notifications");
      await expect(
        friend.getByText(`${owner.handle} offers to lend you a deck.`).first(),
      ).toBeVisible();
      await friend.goto("/#decks");
      const theirs = friend.getByRole("region", { name: "Decks lent to you" });
      await expect(theirs).toContainText(`from ${owner.handle}`);
      await theirs.getByRole("button", { name: `Look at it: ${lent}` }).click();
      const list = friend.getByRole("dialog", {
        name: `${lent}, from ${owner.handle}`,
      });
      await expect(list).toContainText("Version 1, as it was lent");
      for (const line of lentCards)
        await expect(
          list
            .getByRole("listitem")
            .filter({ hasText: line.replace(" ", " × ") }),
        ).toHaveCount(1);
      await list.getByRole("button", { name: "Close" }).click();
      await theirs.getByRole("button", { name: `Accept: ${lent}` }).click();
      await expect(theirs).toContainText("Yours to play until");
      await friend.screenshot({
        path: testInfo.outputPath("lent-to-you.jpg"),
        type: "jpeg",
        quality: 80,
      });

      // As a real deck handed over: its owner cannot open a table with it now. (The Decks
      // page would learn of the answer within half a minute by itself; loaded again, at once.)
      await lender.reload();
      await expect(lentRow).toContainText(`Lent to ${borrower.handle} until`);
      await expect(lentRow).toContainText("you cannot play it meanwhile");
      await lender.goto("/#tables");
      await lender
        .getByRole("button", { name: "Open a table", exact: true })
        .click();
      const form = lender.getByRole("region", { name: "Open a table" });
      await form.getByRole("radio", { name: /^Legacy/ }).check();
      const choice = form.getByLabel("Your deck");
      await expect(
        choice.getByRole("option", {
          name: `${lent} (lent to ${borrower.handle})`,
        }),
      ).toHaveJSProperty("disabled", true);
      // The server says the same to a request that names it.
      const refused = await lender.evaluate(async (title) => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          csrf_token: string;
        };
        const decks = (await (await fetch("/api/v1/decks")).json()) as {
          id: string;
          title: string;
        }[];
        const answered = await fetch("/api/v1/tables", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": me.csrf_token,
          },
          body: JSON.stringify({
            format: "legacy",
            visibility: "private",
            deck_id: decks.find((deck) => deck.title === title)!.id,
          }),
        });
        return {
          status: answered.status,
          code: ((await answered.json()) as { code: string }).code,
        };
      }, lent);
      expect(refused).toEqual({ status: 409, code: "deck_lent" });

      // The lender opens a private table with another deck; the friend sits down with the
      // borrowed one, and the seat says so to both.
      await choice.selectOption({ label: own });
      await form.getByLabel("Who may join").selectOption("private");
      await form.getByRole("button", { name: "Open the table" }).click();
      await expect(lender).toHaveURL(/#tables\/[A-Za-z0-9_-]{8,32}$/);
      const invite = await lender.getByLabel("Invite link").inputValue();
      await friend.goto(invite);
      await friend
        .getByLabel("Your deck")
        .selectOption({ label: `${lent} (borrowed from ${owner.handle})` });
      await friend.getByRole("button", { name: "Take a seat" }).click();
      for (const page of [friend, lender])
        await expect(page.getByText("Borrowed deck").first()).toBeVisible({
          timeout: 15_000,
        });
      await lender.screenshot({
        path: testInfo.outputPath("borrowed-seat.jpg"),
        type: "jpeg",
        quality: 80,
      });
      await friend.getByRole("button", { name: "Ready" }).click();
      const start = lender.getByRole("button", { name: "Start the game" });
      await expect(start).toBeEnabled({ timeout: 15_000 });

      // The game plays the deck that was lent: the friend's hand holds its cards.
      const seats = [
        new Seat(lender, "lender", () => false),
        new Seat(friend, "friend", () => false),
      ];
      await start.click();
      await expect(lender).toHaveURL(/#game\/[0-9a-f-]{36}$/, {
        timeout: 30_000,
      });
      const gameId = lender.url().split("#game/")[1];
      await expect(friend).toHaveURL(new RegExp(`#game/${gameId}$`), {
        timeout: 15_000,
      });
      await Promise.all(seats.map((seat) => playUntil(seat, 2)));
      const hand = seats[1].latest!.view!.hand.map((card) => card.name);
      expect(hand.length).toBeGreaterThan(0);
      for (const name of hand)
        expect(["Lightning Bolt", "Hill Giant", "Mountain"]).toContain(name);

      // Taken back while the game runs: the loan ends, and the game plays on to its end.
      const mode = await lender.evaluate(
        async ([title, id]) => {
          const me = (await (await fetch("/api/v1/me")).json()) as {
            csrf_token: string;
          };
          const loans = (await (await fetch("/api/v1/loans")).json()) as {
            given: { id: string; deck: { title: string } }[];
          };
          const loan = loans.given.find((found) => found.deck.title === title);
          const ended = await fetch(`/api/v1/loans/${loan!.id}`, {
            method: "DELETE",
            headers: { "X-CSRF-Token": me.csrf_token },
          });
          const game = (await (await fetch(`/api/v1/games/${id}`)).json()) as {
            game: { status: string };
          };
          return { ended: ended.status, status: game.game.status };
        },
        [lent, gameId],
      );
      expect(mode).toEqual({ ended: 200, status: "active" });
      await concede(friend);
      await expect(lender.getByRole("dialog", { name: "Victory" })).toBeVisible(
        { timeout: 90_000 },
      );
      await expect(friend.getByRole("dialog", { name: "Defeat" })).toBeVisible({
        timeout: 90_000,
      });
      console.log(
        `[lending] game ${gameId}: ${seats.map((s) => `${s.name} ${s.frames}`).join(", ")} frames, ` +
          `turn ${seats[0].latest?.view?.turn}, result ${seats[0].latest?.result?.kind}`,
      );
      expect(seats.flatMap((seat) => seat.problems)).toEqual([]);

      // The deck is its owner's again, and no longer among the friend's.
      await lender.goto("/#decks");
      await expect(
        lentRow.getByRole("button", { name: "Lend", exact: true }),
      ).toBeVisible();
      await expect(lentRow).not.toContainText("Lent to");
      const left = await friend.evaluate(async () => {
        const loans = (await (await fetch("/api/v1/loans")).json()) as {
          taken: { deck: { title: string } }[];
        };
        return loans.taken.map((loan) => loan.deck.title);
      });
      expect(left).not.toContain(lent);
      await friend.goto("/#decks");
      await expect(
        friend.getByRole("heading", { name: "A strategy to call your own." }),
      ).toBeVisible();
      await expect(
        friend.getByRole("button", { name: `Look at it: ${lent}` }),
      ).toHaveCount(0);
    } finally {
      await closeGame(lender);
      for (const context of made) await context.close();
    }
  });
});

test.describe("a private table watched by a friend and then coached, in three browsers (v1.0.0)", () => {
  test.setTimeout(12 * 60_000);
  test.use({ actionTimeout: 30_000 });

  test("an invited friend watches the public view and talks apart; as a coach they see one hand; each is ended", async ({
    browser,
  }, testInfo) => {
    test.skip(
      !gamesOn || !sysopPassword || teamSessions.length < 2,
      "Needs the engine, SysOp and two more accounts: CD_E2E_GAMES=1, CD_E2E_SYSOP_PASSWORD and " +
        "two tokens in CD_E2E_TEAM_SESSIONS (scripts/e2e_player.py).",
    );
    const base = testInfo.project.use.baseURL!;
    const made = await contexts(browser, 3);
    const [hostContext, guestContext, friendContext] = made;
    await signIn(guestContext, teamSessions[0], base);
    await signIn(friendContext, teamSessions[1], base);
    const host = await hostContext.newPage();
    const guest = await guestContext.newPage();
    const friend = await friendContext.newPage();
    const stamp = Date.now();
    const whoAmI = (page: Page) =>
      page.evaluate(async () => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          id: string;
          handle: string;
        };
        return { id: me.id, handle: me.handle };
      });
    try {
      await signInSysop(host);
      await importDeck(host, `Watched forests ${stamp}`, ["60 Forest"]);
      await importDeck(guest, `Watched mountains ${stamp}`, ["60 Mountain"]);
      await friend.goto("/#tables");
      const watcher = await whoAmI(friend);
      const second = await whoAmI(guest);

      // Both workflows are behind their gates: SysOp opens them to everyone and leaves them
      // open, as the other journeys do with theirs. The host and the friend become friends.
      const owner = await host.evaluate(async (friendId) => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          id: string;
          handle: string;
          csrf_token: string;
        };
        const headers = {
          "Content-Type": "application/json",
          "X-CSRF-Token": me.csrf_token,
        };
        const gates: number[] = [];
        for (const workflow of ["spectators", "coaching"])
          gates.push(
            (
              await fetch(`/api/v1/admin/rollout/${workflow}`, {
                method: "PUT",
                headers,
                body: JSON.stringify({ stage: "on" }),
              })
            ).status,
          );
        const asked = await fetch(`/api/v1/friends/${friendId}`, {
          method: "PUT",
          headers,
        });
        return { id: me.id, handle: me.handle, gates, asked: asked.status };
      }, watcher.id);
      expect(owner).toMatchObject({ gates: [200, 200], asked: 200 });
      const friendship = await friend.evaluate(async (hostId) => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          csrf_token: string;
        };
        const answered = await fetch(`/api/v1/friends/${hostId}`, {
          method: "PUT",
          headers: { "X-CSRF-Token": me.csrf_token },
        });
        return ((await answered.json()) as { friendship: string }).friendship;
      }, owner.id);
      expect(friendship).toBe("friends");

      // The host opens a private table that the friends its players invite may watch.
      await host.goto("/#tables");
      await host.reload();
      await host
        .getByRole("button", { name: "Open a table", exact: true })
        .click();
      const form = host.getByRole("region", { name: "Open a table" });
      await form.getByRole("radio", { name: /^Legacy/ }).check();
      await form
        .getByLabel("Your deck")
        .selectOption({ label: `Watched forests ${stamp}` });
      await form.getByLabel("Who may join").selectOption("private");
      const watch = form.getByLabel("Who may watch");
      await expect(
        watch.getByRole("option", { name: /^Anyone/ }),
      ).toHaveJSProperty("disabled", true);
      await watch.selectOption("invited");
      await form.getByRole("button", { name: "Open the table" }).click();
      await expect(host).toHaveURL(/#tables\/[A-Za-z0-9_-]{8,32}$/);
      const code = host.url().split("#tables/")[1];
      const invite = await host.getByLabel("Invite link").inputValue();
      await guest.goto(invite);
      await guest
        .getByLabel("Your deck")
        .selectOption({ label: `Watched mountains ${stamp}` });
      await guest.getByRole("button", { name: "Take a seat" }).click();
      await guest.getByRole("button", { name: "Ready" }).click();

      // The host invites the friend to watch, who is told by the bell and waits at the table.
      const panel = host.getByRole("region", { name: "Spectators" });
      await panel
        .getByRole("button", { name: "Invite friends to watch" })
        .click();
      const inviting = host.getByRole("dialog", {
        name: "Invite friends to watch",
      });
      await inviting
        .getByRole("checkbox", { name: new RegExp(`^${watcher.handle}`) })
        .check();
      await inviting.getByRole("button", { name: "Invite to watch" }).click();
      await expect(
        panel.getByRole("list", { name: "Invited to watch" }),
      ).toContainText(watcher.handle);
      await host.screenshot({
        path: testInfo.outputPath("spectators-panel.jpg"),
        type: "jpeg",
        quality: 80,
      });
      await friend.goto("/#notifications");
      await expect(
        friend
          .getByText(`${owner.handle} invites you to watch a Legacy table.`)
          .first(),
      ).toBeVisible();
      await friend.goto(`/#tables/${code}`);
      await friend.reload();
      await expect(
        friend.getByText("You may watch this table’s game once it starts"),
      ).toBeVisible();

      // The game starts: the spectator is taken to it, and is sent the public view alone.
      const seats = [
        new Seat(host, "host", () => false),
        new Seat(guest, "guest", () => false),
      ];
      const spectator = new Seat(friend, "spectator", () => false);
      const start = host.getByRole("button", { name: "Start the game" });
      await expect(start).toBeEnabled({ timeout: 15_000 });
      await start.click();
      await expect(host).toHaveURL(/#game\/[0-9a-f-]{36}$/, {
        timeout: 30_000,
      });
      const gameId = host.url().split("#game/")[1];
      for (const page of [guest, friend])
        await expect(page).toHaveURL(new RegExp(`#game/${gameId}$`), {
          timeout: 20_000,
        });
      await expect(friend.getByText("Spectating · live")).toBeVisible({
        timeout: 30_000,
      });
      await Promise.all(seats.map((seat) => playUntil(seat, 2)));
      await expect
        .poll(() => spectator.latest?.view?.turn ?? 0, { timeout: 60_000 })
        .toBeGreaterThanOrEqual(2);
      const watched = spectator.latest!;
      expect(watched.status).toBe("spectating");
      expect(watched.prompt).toBeNull();
      expect(watched.view!.hand).toEqual([]);
      expect(watched.view!.you?.hand ?? null).toBeNull();
      expect(
        [watched.view!.you, ...watched.view!.opponents]
          .map((player) => player?.seat)
          .sort(),
      ).toEqual([0, 1]);

      // From behind either player, with no Concede; and the spectators' own chat.
      await friend.getByRole("button", { name: "Game menu" }).click();
      const menu = friend.getByRole("group", { name: "Game menu" });
      await expect(menu.getByRole("button", { name: /Concede/ })).toHaveCount(
        0,
      );
      await menu
        .getByRole("button", { name: `Watch from behind ${second.handle}` })
        .click();
      // The table is redrawn around them: its regions are named for the scene that paints them.
      await expect(
        friend.getByRole("region", {
          name: `${second.handle}'s side of the table`,
        }),
      ).toHaveCount(1);
      await expect(
        friend.getByText("You are watching this game as a spectator."),
      ).toBeVisible();
      await friend.keyboard.press("Escape");
      await friend.getByRole("button", { name: "Spectators’ chat" }).click();
      const said = `watching ${stamp}`;
      const box = friend.getByRole("textbox", {
        name: "Message to the other spectators",
      });
      await box.fill(said);
      await box.press("Enter");
      await expect(
        friend.getByRole("list", { name: "Messages among the spectators" }),
      ).toContainText(`You: ${said}`);
      await friend.screenshot({
        path: testInfo.outputPath("spectating.jpg"),
        type: "jpeg",
        quality: 80,
      });
      // No player is sent a word of it.
      for (const page of [host, guest])
        await expect(page.getByText(said)).toHaveCount(0);

      // The host removes the spectator: their table closes, and the game is theirs no more.
      const removed = await host.evaluate(
        async ([table, player, game]) => {
          const me = (await (await fetch("/api/v1/me")).json()) as {
            csrf_token: string;
          };
          const gone = await fetch(
            `/api/v1/tables/${table}/spectators/${player}`,
            { method: "DELETE", headers: { "X-CSRF-Token": me.csrf_token } },
          );
          return { gone: gone.status, game };
        },
        [code, watcher.id, gameId],
      );
      expect(removed.gone).toBe(200);
      await expect(
        friend.getByText("This game is not available to this account."),
      ).toBeVisible({ timeout: 20_000 });
      const refused = await friend.evaluate(
        async (id) => (await fetch(`/api/v1/games/${id}`)).status,
        gameId,
      );
      expect(refused).toBe(404);
      expect(spectator.problems).toEqual([]);

      // Coaching: the host takes the same friend as their coach, and the table is told.
      await host.getByRole("button", { name: "Game menu" }).click();
      await host
        .getByRole("group", { name: "Game menu" })
        .getByRole("button", { name: "Coach", exact: true })
        .click();
      const coachDialog = host.getByRole("dialog", {
        name: "A coach for this game",
      });
      await coachDialog
        .getByLabel("Your coach")
        .selectOption({ label: watcher.handle });
      await coachDialog
        .getByRole("button", { name: "Show them my hand" })
        .click();
      await expect(coachDialog).toContainText(
        `${watcher.handle} is your coach`,
      );
      await coachDialog.getByRole("button", { name: "Keep playing" }).click();
      await expect(
        host.getByText(`Your coach: ${watcher.handle}`),
      ).toBeVisible();
      await expect(
        guest.getByText(`${owner.handle} has a coach: ${watcher.handle}`),
      ).toBeVisible({ timeout: 15_000 });

      // The coach is told by the bell, and sees the seat as its player does: the same hand.
      await friend.goto("/#notifications");
      await expect(
        friend
          .getByText(`${owner.handle} asks you to coach them`, { exact: false })
          .first(),
      ).toBeVisible();
      const coach = new Seat(friend, "coach", () => false);
      await friend.goto(`/#game/${gameId}`);
      await friend.reload();
      await expect(
        friend.getByText(
          `Coaching ${owner.handle}: you see what they see, and cannot act`,
        ),
      ).toBeVisible({ timeout: 30_000 });
      await expect
        .poll(() => coach.latest?.view?.hand.length ?? 0, { timeout: 30_000 })
        .toBeGreaterThan(0);
      const names = (snapshot: Snapshot | null) =>
        (snapshot?.view?.hand ?? []).map((card) => card.name).sort();
      await expect
        .poll(() => names(coach.latest).join("|"), { timeout: 30_000 })
        .toBe(names(seats[0].latest).join("|"));
      expect(coach.latest!.view!.seat).toBe(seats[0].latest!.view!.seat);
      await friend.getByRole("button", { name: "Game menu" }).click();
      const coachMenu = friend.getByRole("group", { name: "Game menu" });
      await expect(
        coachMenu.getByRole("button", { name: /Concede/ }),
      ).toHaveCount(0);
      await expect(
        coachMenu.getByRole("button", { name: "Stop coaching" }),
      ).toBeVisible();
      await friend.keyboard.press("Escape");
      await friend.screenshot({
        path: testInfo.outputPath("coaching.jpg"),
        type: "jpeg",
        quality: 80,
      });

      // The player ends it: the coach's table closes, and the others are told.
      await host.getByRole("button", { name: "Game menu" }).click();
      await host
        .getByRole("group", { name: "Game menu" })
        .getByRole("button", { name: "Coach", exact: true })
        .click();
      await coachDialog.getByRole("button", { name: "End coaching" }).click();
      await expect(coachDialog.getByLabel("Your coach")).toBeVisible();
      await coachDialog.getByRole("button", { name: "Close" }).click();
      await expect(
        friend.getByText("This game is not available to this account."),
      ).toBeVisible({ timeout: 20_000 });
      await expect(
        guest.getByText(`${owner.handle} has a coach: ${watcher.handle}`),
      ).toHaveCount(0);
      expect(coach.problems).toEqual([]);

      await concede(guest);
      await expect(host.getByRole("dialog", { name: "Victory" })).toBeVisible({
        timeout: 90_000,
      });
      console.log(
        `[watching] game ${gameId}: ${[...seats, spectator, coach].map((s) => `${s.name} ${s.frames}`).join(", ")} frames, ` +
          `turn ${seats[0].latest?.view?.turn}, result ${seats[0].latest?.result?.kind}`,
      );
      expect(seats.flatMap((seat) => seat.problems)).toEqual([]);
    } finally {
      await closeGame(host);
      for (const context of made) await context.close();
    }
  });
});

test.describe("the sandbox, played by an account that owns none of its deck's cards (v1.0.0)", () => {
  test.setTimeout(10 * 60_000);
  test.use({ actionTimeout: 30_000 });

  test("a sandbox deck is made, played against bots that do nothing, restarted, and earns nothing", async ({
    browser,
  }, testInfo) => {
    test.skip(
      !gamesOn || !sysopPassword || teamSessions.length < 1,
      "Needs the engine, SysOp and one more account: CD_E2E_GAMES=1, CD_E2E_SYSOP_PASSWORD and " +
        "CD_E2E_TEAM_SESSIONS (scripts/e2e_player.py).",
    );
    const base = testInfo.project.use.baseURL!;
    const made = await contexts(browser, 2);
    const [staffContext, playerContext] = made;
    await signIn(playerContext, teamSessions[0], base);
    const staff = await staffContext.newPage();
    const page = await playerContext.newPage();
    const title = `Sandbox burn ${Date.now()}`;
    try {
      // The sandbox is behind its gate: SysOp opens it to everyone and leaves it open.
      await signInSysop(staff);
      const gate = await staff.evaluate(async () => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          csrf_token: string;
        };
        const changed = await fetch("/api/v1/admin/rollout/sandbox", {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": me.csrf_token,
          },
          body: JSON.stringify({ stage: "on" }),
        });
        return changed.status;
      });
      expect(gate).toBe(200);

      // The player makes a sandbox deck, after the page says what one is.
      await page.goto("/#decks");
      await page.getByRole("button", { name: "New sandbox deck" }).click();
      const create = page.getByRole("dialog", { name: "A new sandbox deck" });
      await expect(create).toContainText(
        "built from every card in the game, whether you own it or not",
      );
      await create.getByLabel("Name").fill(title);
      await create.getByRole("radio", { name: /^Legacy/ }).check();
      await create.getByRole("button", { name: "Create" }).click();
      await expect(page).toHaveURL(/#deck\/[0-9a-f-]{36}$/);
      const deckId = page.url().split("#deck/")[1];
      // The editor's finder starts on every card for it, and says each card's own count.
      await expect(
        page
          .getByRole("group", { name: "Search in" })
          .getByRole("radio", { name: "All cards" }),
      ).toBeChecked();

      // Its list is written through the API, as the editor would save it: cards the player
      // does not own beside the basic lands they do.
      const saved = await page.evaluate(async (id) => {
        const me = (await (await fetch("/api/v1/me")).json()) as {
          csrf_token: string;
        };
        const found = async (name: string) => {
          const cards = (await (
            await fetch(`/api/v1/cards?q=${encodeURIComponent(name)}`)
          ).json()) as { items: { id: string; name: string; owned: number }[] };
          return cards.items.find((card) => card.name === name)!;
        };
        const [bolt, giant, mountain] = await Promise.all(
          ["Lightning Bolt", "Hill Giant", "Mountain"].map(found),
        );
        const deck = (await (await fetch(`/api/v1/decks/${id}`)).json()) as {
          draft: { version: number };
        };
        const answered = await fetch(`/api/v1/decks/${id}/draft`, {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": me.csrf_token,
          },
          body: JSON.stringify({
            version: deck.draft.version,
            entries: [
              { card_id: bolt.id, quantity: 4, location: "main" },
              { card_id: giant.id, quantity: 4, location: "main" },
              { card_id: mountain.id, quantity: 52, location: "main" },
            ],
          }),
        });
        const body = (await answered.json()) as {
          validation: { playable: boolean };
        };
        return {
          status: answered.status,
          playable: body.validation.playable,
          owned: [bolt.owned, giant.owned],
        };
      }, deckId);
      expect(saved).toEqual({ status: 200, playable: true, owned: [0, 0] });

      // Listed apart, marked, ready for the sandbox; not among the decks a table is opened with.
      await page.goto("/#decks");
      await page.reload();
      const row = page
        .getByRole("list", { name: "Sandbox decks" })
        .getByRole("listitem")
        .filter({ has: page.getByRole("link", { name: title, exact: true }) });
      await expect(row).toContainText("Sandbox deck");
      await expect(row).toContainText("Ready for the sandbox");
      await page.screenshot({
        path: testInfo.outputPath("sandbox-decks.jpg"),
        type: "jpeg",
        quality: 80,
      });

      // The game is started from the deck: the setup says it earns nothing.
      await row.getByRole("button", { name: `Sandbox: ${title}` }).click();
      const setup = page.getByRole("dialog", {
        name: `Play ${title} in the sandbox`,
      });
      await expect(setup).toContainText("A sandbox game earns nothing");
      await setup
        .getByRole("checkbox", { name: "Bots that do nothing" })
        .check();
      const seat = new Seat(page, "sandbox", () => false);
      await setup
        .getByRole("button", { name: "Start the sandbox game" })
        .click();
      await expect(page).toHaveURL(/#game\/[0-9a-f-]{36}$/, {
        timeout: 30_000,
      });
      const first = page.url().split("#game/")[1];
      await playUntil(seat, 2);
      const hand = seat.latest!.view!.hand.map((card) => card.name);
      expect(hand.length).toBeGreaterThan(0);
      for (const name of hand)
        expect(["Lightning Bolt", "Hill Giant", "Mountain"]).toContain(name);
      const state = await page.evaluate(async (id) => {
        const game = (await (await fetch(`/api/v1/games/${id}`)).json()) as {
          game: { sandbox: boolean; passive_bots: boolean | null };
        };
        return [game.game.sandbox, game.game.passive_bots];
      }, first);
      expect(state).toEqual([true, true]);

      // Restarted from the Game menu: this game ends, and the same setup starts again.
      await page.getByRole("button", { name: "Game menu" }).click();
      await page
        .getByRole("group", { name: "Game menu" })
        .getByRole("button", { name: "Restart" })
        .click();
      const restart = page.getByRole("dialog", {
        name: "Restart this sandbox game?",
      });
      await expect(restart).toContainText("the same setup starts again");
      await restart.getByRole("button", { name: "Restart" }).click();
      await expect(page).not.toHaveURL(new RegExp(`#game/${first}$`), {
        timeout: 60_000,
      });
      await expect(page).toHaveURL(/#game\/[0-9a-f-]{36}$/);
      const second = page.url().split("#game/")[1];
      // A new game's revisions begin again: its frames are read by a seat of its own.
      const again = new Seat(page, "sandbox again", () => false);
      await page.reload();
      await playUntil(again, 1);

      // Conceded: the result says nothing was earned, and the account's tokens are what they were.
      const before = await page.evaluate(async () => {
        const tokens = (await (await fetch("/api/v1/me/tokens")).json()) as {
          balance: number;
        };
        return tokens.balance;
      });
      await concede(page);
      const result = page.getByRole("dialog", { name: "Defeat" });
      await expect(result).toBeVisible({ timeout: 90_000 });
      await expect(
        page.getByText("A sandbox game: nothing was earned").first(),
      ).toBeVisible();
      const after = await page.evaluate(async (id) => {
        const tokens = (await (await fetch("/api/v1/me/tokens")).json()) as {
          balance: number;
        };
        const game = (await (await fetch(`/api/v1/games/${id}`)).json()) as {
          game: { status: string; sandbox: boolean };
        };
        return { tokens: tokens.balance, sandbox: game.game.sandbox };
      }, second);
      expect(after).toEqual({ tokens: before, sandbox: true });
      console.log(
        `[sandbox] games ${first} and ${second}: ${seat.frames} and ${again.frames} frames, ` +
          `result ${again.latest?.result?.kind}`,
      );
      expect([...seat.problems, ...again.problems]).toEqual([]);

      // Its Workshop: sample hands with no game, and what a normal deck would need.
      await page.goto(`/?workshop#deck/${deckId}/workshop`);
      await page.getByRole("tab", { name: "Sample hands" }).click();
      await page.getByRole("button", { name: "Draw a sample hand" }).click();
      await expect(
        page.getByRole("list", { name: "The hand" }).getByRole("listitem"),
      ).toHaveCount(7);
      await page.getByRole("button", { name: "Mulligan" }).click();
      await expect(
        page.getByRole("status").filter({ hasText: "to put on the bottom" }),
      ).toBeVisible();
      await page.getByRole("tab", { name: "Missing cards" }).click();
      await expect(page.getByRole("tabpanel")).toContainText("Lightning Bolt");
      await expect(page.getByRole("tabpanel")).toContainText("Hill Giant");
    } finally {
      await closeGame(page);
      for (const context of made) await context.close();
    }
  });
});
