import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Me } from "../api";
import { Admin } from "../Admin";
import { mockApi, reply } from "../decks/fixtures";
import { Activity } from "./Activity";
import { isoDay, zone } from "./activity";

// Administration's Activity tab (v1.0.5, the owner's request of 2026-12-03): the accounts as
// they stand, the trends, every account with its history, and the timeline of everything on
// record for one account or for all of them.

const ADA = "00000000-0000-4000-8000-00000000ada0";
const BOB = "00000000-0000-4000-8000-00000000b0b0";

const OVERVIEW = {
  now: "2026-12-04T01:47:00Z",
  since: "2026-10-20T19:00:00Z",
  accounts: {
    total: 250,
    active: 240,
    banned: 7,
    disabled: 3,
    pending: 0,
    denied: 0,
    deleted: 10,
  },
  administrators: 1,
  moderators: 2,
  online: 5,
  signed_in: 64,
  seen: { day: 58, week: 114, month: 179 },
  joined: { day: 26, week: 68, month: 117 },
  games: { day: 165, week: 445, month: 1727 },
  never_played: 88,
};

function point(start: string, signups: number, games: number) {
  return {
    start,
    signups,
    sign_ins: signups * 3,
    accounts_signed_in: signups * 2,
    games,
    players: games ? 1 : 0,
  };
}
const TRENDS = {
  bucket: "day",
  time_zone: "America/Phoenix",
  start: "2026-11-30",
  end: "2026-12-03",
  points: [
    point("2026-11-30", 2, 0),
    point("2026-12-01", 0, 4),
    point("2026-12-02", 17, 9),
    point("2026-12-03", 18, 12),
  ],
  totals: { ...point("2026-11-30", 37, 25), accounts_signed_in: 61 },
};

function line(id: string, handle: string, more: object = {}) {
  return {
    id,
    handle,
    display_name: handle,
    email: `${handle}@example.com`,
    status: "active",
    roles: [],
    created_at: "2026-11-01T05:00:00Z",
    last_sign_in_at: "2026-12-03T20:00:00Z",
    last_seen_at: "2026-12-03T21:00:00Z",
    sign_ins: 3,
    games: 2,
    wins: 1,
    losses: 1,
    draws: 0,
    last_game_at: "2026-12-03T21:00:00Z",
    tokens: 4404,
    banned_until: null,
    ...more,
  };
}
const ACCOUNTS = {
  total: 120,
  offset: 0,
  items: [
    line(ADA, "ada"),
    line(BOB, "bob", {
      roles: ["moderator"],
      games: 0,
      wins: 0,
      losses: 0,
      last_seen_at: null,
      tokens: 5000,
    }),
  ],
};
const SUMMARY = {
  ...line(ADA, "ada"),
  email_verified: true,
  ban_reason: null,
  alliance: "chandra",
  first_sign_in_at: "2026-11-01T05:00:00Z",
  live_sessions: 1,
  deleted_at: null,
  reset_at: null,
  no_results: 0,
  games_by_format: { commander: 2 },
  tokens_earned: 5150,
  tokens_spent: 746,
  packs_bought: 1,
  packs_opened: 1,
  decks_bought: 0,
  auctions_listed: 1,
  auctions_sold: 1,
  auctions_won: 0,
  bids: 0,
};

function happened(
  id: string,
  kind: string,
  summary: string,
  more: object = {},
) {
  return {
    id,
    at: "2026-12-03T21:00:00Z",
    group: "games",
    kind,
    account: { id: ADA, label: "ada" },
    other: null,
    summary,
    tokens: null,
    source_address: null,
    game_id: null,
    details: {},
    ...more,
  };
}
const EVENTS = {
  items: [
    happened("audit:1", "admin.user_banned", "Suspended the account", {
      group: "audit",
      account: { id: null, label: "Site administrator" },
      other: { id: BOB, label: "bob" },
      details: { reason: "Rude", until: null },
    }),
    happened("tokens:1", "tokens_pack", "Bought at Leng's Card Shop: A pack", {
      group: "tokens",
      tokens: -746,
    }),
    happened("result:1", "game_won", "Won a Commander game · 2 players"),
    happened("audit:2", "signed_in", "Signed in", {
      group: "sign_ins",
      account: { id: BOB, label: "bob" },
      source_address: "203.0.113.7",
    }),
  ],
  next_cursor: "older",
};

type Asked = { params?: { query?: Record<string, unknown>; path?: object } };
function query(options: unknown): Record<string, unknown> {
  return (options as Asked).params?.query ?? {};
}

function site() {
  const api = mockApi();
  api.on("GET /api/v1/admin/activity/overview", () => reply(200, OVERVIEW));
  api.on("GET /api/v1/admin/activity/trends", () => reply(200, TRENDS));
  api.on("GET /api/v1/admin/activity/accounts", () => reply(200, ACCOUNTS));
  api.on("GET /api/v1/admin/activity/accounts/{user_id}", () =>
    reply(200, SUMMARY),
  );
  api.on("GET /api/v1/admin/activity/events", (options) =>
    reply(
      200,
      query(options).cursor
        ? {
            items: [happened("result:0", "game_lost", "Lost a Legacy game")],
            next_cursor: null,
          }
        : EVENTS,
    ),
  );
  /** The queries of every request made to a route, in order. */
  const asked = (route: string) =>
    api.calls
      .filter((call) => call.route === `GET /api/v1/admin/activity/${route}`)
      .map((call) => query(call.options));
  return { api, asked };
}

async function settle() {
  for (let i = 0; i < 4; i++)
    await act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));
}

async function shown() {
  render(<Activity />);
  await settle();
  return within(screen.getByRole("region", { name: "Activity" }));
}

async function choose(field: HTMLElement, value: string) {
  await act(async () => {
    fireEvent.change(field, { target: { value } });
  });
  await settle();
}

async function press(button: HTMLElement) {
  await act(async () => button.click());
  await settle();
}

afterEach(() => vi.restoreAllMocks());

describe("the activity report", () => {
  it("counts the accounts as they stand, and the last day, week and month", async () => {
    const { api } = site();
    const panel = await shown();
    const said = (name: string) =>
      panel.getByText(name, { selector: "dt" }).nextSibling;
    expect(said("Accounts")).toHaveTextContent("250");
    expect(said("Active")).toHaveTextContent("240");
    expect(said("Suspended")).toHaveTextContent("7");
    expect(said("Deleted")).toHaveTextContent("10");
    expect(said("Online now")).toHaveTextContent("5");
    expect(said("Signed in")).toHaveTextContent("64");
    expect(said("Never played")).toHaveTextContent("88");
    // No account waits for approval since the doors opened: the tile is not drawn.
    expect(panel.queryByText("Waiting for approval")).toBeNull();
    expect(
      panel.getByRole("row", { name: /Accounts that joined/ }),
    ).toHaveTextContent("Accounts that joined2668117");
    expect(
      panel.getByRole("row", { name: /Games finished/ }),
    ).toHaveTextContent("1654451,727");
    const before = api.calls.length;
    await press(panel.getByRole("button", { name: "Read again" }));
    expect(api.calls.slice(before).map((call) => call.route)).toEqual([
      "GET /api/v1/admin/activity/overview",
    ]);
  });

  it("says when the numbers could not be read", async () => {
    const { api } = site();
    api.on("GET /api/v1/admin/activity/overview", () =>
      reply(403, { code: "forbidden", message: "Not for this account." }),
    );
    const panel = await shown();
    expect(panel.getAllByRole("alert")[0]).toHaveTextContent(
      "Not for this account.",
    );
  });

  it("draws one measure over the last thirty days, in the reader's own days", async () => {
    const { asked } = site();
    const panel = await shown();
    const today = new Date();
    const first = new Date(today);
    first.setDate(first.getDate() - 29);
    expect(asked("trends")).toEqual([
      { from: isoDay(first), to: isoDay(today), bucket: "day", tz: zone() },
    ]);
    expect(
      panel.getByRole("img", {
        name: "Sign-ups by day, Nov 30, 2026 to Dec 3, 2026",
      }),
    ).toBeInTheDocument();
    expect(panel.getByText("37")).toBeInTheDocument();
    expect(panel.getByText(/sign-ups from Nov 30, 2026/)).toBeInTheDocument();
    // The same numbers as a table, for a reader who does not see the chart.
    await press(panel.getByRole("button", { name: "Show as a table" }));
    const table = within(panel.getByRole("table", { name: /Sign-ups by day/ }));
    expect(table.getByRole("row", { name: /Dec 2/ })).toHaveTextContent(
      "Dec 217",
    );
    // Another measure of the same answer: nothing is asked again.
    await choose(panel.getByLabelText(/^Measure/), "games");
    expect(asked("trends")).toHaveLength(1);
    expect(
      panel.getByRole("img", { name: /^Games finished by day/ }),
    ).toBeInTheDocument();
    expect(table.getByRole("row", { name: /Dec 2/ })).toHaveTextContent(
      "Dec 29",
    );
    // Accounts are counted once over the whole range, and the page says so.
    await choose(panel.getByLabelText(/^Measure/), "accounts_signed_in");
    expect(panel.getByText(/each counted once/)).toHaveTextContent(
      "61accounts signed in",
    );
  });

  it("asks again for another range, and for a range of the reader's own", async () => {
    const { asked } = site();
    const panel = await shown();
    await choose(panel.getByLabelText(/^Range/), "12m");
    expect(asked("trends")[1]).toMatchObject({ bucket: "month" });
    // Since the first account: its day, as the overview gave it.
    await choose(panel.getByLabelText(/^Range/), "all");
    expect(asked("trends")[2]).toMatchObject({
      from: isoDay(new Date(OVERVIEW.since)),
      bucket: "day",
    });
    await choose(panel.getByLabelText(/^Range/), "custom");
    await choose(panel.getByLabelText(/^From/), "2026-11-01");
    await choose(panel.getByLabelText(/^To/), "2026-11-30");
    await choose(panel.getByLabelText(/^Grouped/), "week");
    expect(asked("trends").at(-1)).toEqual({
      from: "2026-11-01",
      to: "2026-11-30",
      bucket: "week",
      tz: zone(),
    });
  });

  it("says why a trend could not be drawn", async () => {
    const { api } = site();
    api.on("GET /api/v1/admin/activity/trends", () =>
      reply(422, {
        code: "range_too_long",
        message: "That is more than 400 days: ask for weeks or months.",
      }),
    );
    const panel = await shown();
    expect(panel.getByRole("alert")).toHaveTextContent(
      "That is more than 400 days",
    );
    expect(panel.queryByRole("img")).toBeNull();
  });

  it("lists every account with when it joined, signed in and was seen", async () => {
    const { asked } = site();
    const panel = await shown();
    expect(asked("accounts")).toEqual([
      { sort: "joined", order: "desc", tz: zone(), limit: 50, offset: 0 },
    ]);
    expect(panel.getByText("1 to 2 of 120 accounts")).toBeInTheDocument();
    const table = within(panel.getByRole("table", { name: "Accounts" }));
    const ada = table.getByRole("row", { name: /^ada/ });
    expect(ada).toHaveTextContent("ada@example.com");
    expect(ada).toHaveTextContent("321–1–04,404");
    const bob = table.getByRole("row", { name: /^bob/ });
    expect(bob).toHaveTextContent("moderator");
    expect(bob).toHaveTextContent("Never");
    expect(
      panel.getByRole("link", { name: "Download these accounts (CSV)" }),
    ).toHaveAttribute(
      "href",
      `/api/v1/admin/activity/accounts.csv?sort=joined&order=desc&tz=${encodeURIComponent(zone())}`,
    );
  });

  it("filters, sorts and pages the accounts, and downloads what is shown", async () => {
    const { asked } = site();
    const panel = await shown();
    await press(panel.getByRole("button", { name: "Next page" }));
    expect(asked("accounts").at(-1)).toMatchObject({ offset: 50 });
    // A filter starts again at the first page.
    await choose(panel.getByLabelText(/^Status/), "banned");
    expect(asked("accounts").at(-1)).toMatchObject({
      status: "banned",
      offset: 0,
    });
    await choose(panel.getByLabelText(/^Last seen/), "older_month");
    await choose(panel.getByLabelText(/^Games/), "no");
    await choose(panel.getByLabelText(/^Role/), "player");
    await choose(panel.getByLabelText(/^Joined from/), "2026-11-01");
    await choose(panel.getByLabelText(/^Sort by/), "tokens");
    await choose(panel.getByLabelText(/^Order/), "asc");
    fireEvent.change(panel.getByLabelText(/^Name or email/), {
      target: { value: "example.com" },
    });
    await press(panel.getByRole("button", { name: "Find" }));
    expect(asked("accounts").at(-1)).toEqual({
      q: "example.com",
      status: "banned",
      role: "player",
      seen: "older_month",
      played: "no",
      joined_from: "2026-11-01",
      sort: "tokens",
      order: "asc",
      tz: zone(),
      limit: 50,
      offset: 0,
    });
    const href = panel
      .getByRole("link", { name: "Download these accounts (CSV)" })
      .getAttribute("href")!;
    expect(href).toContain("status=banned");
    expect(href).toContain("q=example.com");
    expect(href).not.toContain("limit=");
  });

  it("opens one account's summary over its timeline", async () => {
    const { asked, api } = site();
    const panel = await shown();
    await press(panel.getByRole("button", { name: "Activity of ada" }));
    expect(panel.getByRole("tab", { name: "Timeline: ada" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(
      api.calls.find(
        (call) =>
          call.route === "GET /api/v1/admin/activity/accounts/{user_id}",
      )?.options,
    ).toMatchObject({ params: { path: { user_id: ADA } } });
    const card = within(panel.getByRole("region", { name: "ada" }));
    const said = (name: string) =>
      card.getByText(name, { selector: "dt" }).nextSibling;
    expect(said("Email")).toHaveTextContent("ada@example.com");
    expect(said("Sign-ins")).toHaveTextContent("3, 1 session open now");
    expect(said("Games finished")).toHaveTextContent(
      "2: 1 won, 1 lost, 0 drawn",
    );
    expect(said("Tokens")).toHaveTextContent(
      "4,404 now: 5,150 gained, 746 spent",
    );
    expect(said("Auctions")).toHaveTextContent(
      "1 listed, 1 sold, 0 bought, 0 bids",
    );
    // The timeline is that account's alone, and so is its file.
    expect(asked("events")).toEqual([{ user: ADA, tz: zone(), limit: 100 }]);
    expect(
      panel.getByRole("link", { name: "Download this timeline (CSV)" }),
    ).toHaveAttribute(
      "href",
      `/api/v1/admin/activity/events.csv?user=${ADA}&tz=${encodeURIComponent(zone())}`,
    );
    await press(card.getByRole("button", { name: "Show every account" }));
    expect(asked("events").at(-1)).toEqual({ tz: zone(), limit: 100 });
    expect(panel.queryByRole("region", { name: "ada" })).toBeNull();
  });

  it("reads the timeline of everyone, a line for each thing on record", async () => {
    const { asked } = site();
    const panel = await shown();
    await press(panel.getByRole("tab", { name: "Timeline" }));
    const table = within(panel.getByRole("table", { name: "Activity" }));
    const rows = table.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    // What staff did names who it was done to, and says the trail's own details.
    expect(rows[0]).toHaveTextContent(
      "Site administratorSuspended the accountTo bobreason: Rude",
    );
    // SysOp is the site administrator to an administrator, with no account to open.
    expect(
      within(rows[0]!).queryByRole("button", { name: "Site administrator" }),
    ).toBeNull();
    // Tokens are said with their sign, and only on the ledger's own lines.
    expect(rows[1]).toHaveTextContent("−746");
    expect(rows[2]).toHaveTextContent("Won a Commander game · 2 players");
    expect(rows[3]).toHaveTextContent("203.0.113.7");
    expect(
      panel.getByText("4 lines, newest first; there are older ones"),
    ).toBeInTheDocument();
    // Older lines are added under the ones shown.
    await press(panel.getByRole("button", { name: "Show older activity" }));
    expect(asked("events").at(-1)).toMatchObject({ cursor: "older" });
    expect(table.getAllByRole("row").slice(1)).toHaveLength(5);
    expect(
      panel.queryByRole("button", { name: "Show older activity" }),
    ).toBeNull();
    // A line's account opens that account's own timeline.
    await press(table.getAllByRole("button", { name: "bob" })[0]!);
    expect(asked("events").at(-1)).toEqual({
      user: BOB,
      tz: zone(),
      limit: 100,
    });
    expect(
      panel.getByRole("tab", { name: "Timeline: bob" }),
    ).toBeInTheDocument();
  });

  it("narrows the timeline by what happened and when", async () => {
    const { asked } = site();
    const panel = await shown();
    await press(panel.getByRole("tab", { name: "Timeline" }));
    await press(panel.getByRole("checkbox", { name: "Sign-ins" }));
    await press(
      panel.getByRole("checkbox", { name: "Account and staff actions" }),
    );
    expect(asked("events").at(-1)).toEqual({
      group: ["games", "tokens", "shop", "auctions"],
      tz: zone(),
      limit: 100,
    });
    await choose(panel.getByLabelText("From"), "2026-11-01");
    await choose(panel.getByLabelText("To"), "2026-11-30");
    expect(asked("events").at(-1)).toMatchObject({
      from: "2026-11-01",
      to: "2026-11-30",
    });
    // One kind alone stands in place of the groups, which wait until it is let go.
    await choose(panel.getByLabelText("Only one kind"), "admin.user_banned");
    expect(asked("events").at(-1)).toEqual({
      kind: ["admin.user_banned"],
      from: "2026-11-01",
      to: "2026-11-30",
      tz: zone(),
      limit: 100,
    });
    expect(panel.getByRole("group", { name: "Show" })).toBeDisabled();
    expect(
      panel
        .getByRole("link", { name: "Download this timeline (CSV)" })
        .getAttribute("href"),
    ).toContain("from=2026-11-01&to=2026-11-30&kind=admin.user_banned&");
    // With nothing ticked there is nothing to show, and the page says what to do.
    await choose(panel.getByLabelText("Only one kind"), "");
    for (const name of ["Games", "Tokens", "Card shop", "Auctions"])
      await press(panel.getByRole("checkbox", { name }));
    expect(panel.getByText("Tick what to show.")).toBeInTheDocument();
  });

  it("is a tab of Administration for who reads the audit log", async () => {
    site().api.on("GET /api/v1/admin/audit", () =>
      reply(200, { items: [], next_cursor: null }),
    );
    const auditor = {
      id: "00000000-0000-4000-8000-0000000000a9",
      kind: "player",
      status: "active",
      handle: "ops",
      permissions: ["admin.audit.read"],
      roles: ["administrator"],
    } as unknown as Me;
    const { unmount } = render(<Admin me={auditor} heading={createRef()} />);
    await settle();
    await press(screen.getByRole("tab", { name: "Activity" }));
    expect(screen.getByRole("tab", { name: "Activity" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(
      screen.getByRole("heading", { name: "Activity" }),
    ).toBeInTheDocument();
    unmount();
    // A moderator reads accounts and no audit trail: the tab is not theirs.
    const moderator = {
      ...auditor,
      permissions: ["admin.users.read"],
      roles: ["moderator"],
    } as unknown as Me;
    const api = mockApi();
    api.on("GET /api/v1/admin/users", () =>
      reply(200, { items: [], next_cursor: null }),
    );
    api.on("GET /api/v1/admin/signups", () =>
      reply(403, { code: "forbidden", message: "No." }),
    );
    api.on("GET /api/v1/admin/drain", () =>
      reply(403, { code: "forbidden", message: "No." }),
    );
    api.on("GET /api/v1/roster", () => reply(200, []));
    render(<Admin me={moderator} heading={createRef()} />);
    await settle();
    expect(screen.queryByRole("tab", { name: "Activity" })).toBeNull();
  });
});
