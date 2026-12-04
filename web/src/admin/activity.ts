import type { components } from "../generated/api";

// Administration's Activity tab (v1.0.5, the owner's request of 2026-12-03; docs/activity.md):
// what the page says and how it asks. The numbers and the timeline are the server's
// (api/activity.py); the words of a line of the timeline come with it.

export type Overview = components["schemas"]["ActivityOverview"];
export type Trends = components["schemas"]["ActivityTrends"];
export type TrendPoint = components["schemas"]["TrendPoint"];
export type AccountLine = components["schemas"]["AccountLine"];
export type AccountSummary = components["schemas"]["AccountSummary"];
export type ActivityEvent = components["schemas"]["ActivityEvent"];
export type Group = ActivityEvent["group"];
export type Bucket = Trends["bucket"];
export type Status = AccountLine["status"];

/** What a trend counts. One at a time: each has its own scale. */
export type Metric =
  "signups" | "sign_ins" | "accounts_signed_in" | "games" | "players";
export const METRICS: {
  id: Metric;
  name: string;
  one: string;
  many: string;
}[] = [
  { id: "signups", name: "Sign-ups", one: "sign-up", many: "sign-ups" },
  { id: "sign_ins", name: "Sign-ins", one: "sign-in", many: "sign-ins" },
  {
    id: "accounts_signed_in",
    name: "Accounts that signed in",
    one: "account signed in",
    many: "accounts signed in",
  },
  {
    id: "games",
    name: "Games finished",
    one: "game finished",
    many: "games finished",
  },
  {
    id: "players",
    name: "Accounts that played",
    one: "account played",
    many: "accounts played",
  },
];

export function counted(metric: Metric, count: number): string {
  const words = METRICS.find((found) => found.id === metric)!;
  return `${count.toLocaleString("en-US")} ${count === 1 ? words.one : words.many}`;
}

export const BUCKETS: { id: Bucket; name: string }[] = [
  { id: "day", name: "By day" },
  { id: "week", name: "By week" },
  { id: "month", name: "By month" },
];

/** The reader's own time zone, which the days of the report are counted in; the site's where
 * the browser does not say. */
export function zone(): string {
  try {
    return (
      Intl.DateTimeFormat().resolvedOptions().timeZone || "America/Phoenix"
    );
  } catch {
    return "America/Phoenix";
  }
}

/** A date as a day of the reader's calendar, as a date field writes it. */
export function isoDay(date: Date): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}

export type Range = { from: string; to: string; bucket: Bucket };
export type Preset = "30d" | "90d" | "12m" | "all" | "custom";
export const PRESETS: { id: Preset; name: string }[] = [
  { id: "30d", name: "Last 30 days" },
  { id: "90d", name: "Last 90 days" },
  { id: "12m", name: "Last 12 months" },
  { id: "all", name: "Since the first account" },
  { id: "custom", name: "A range of my own" },
];

/** A preset's range, ending today. `since` is when the first account was made, for "all". */
export function rangeOf(
  preset: Exclude<Preset, "custom">,
  today: Date,
  since: string | null | undefined,
): Range {
  const to = isoDay(today);
  const back = (days: number) => {
    const day = new Date(today);
    day.setDate(day.getDate() - days);
    return isoDay(day);
  };
  if (preset === "30d") return { from: back(29), to, bucket: "day" };
  if (preset === "90d") return { from: back(89), to, bucket: "day" };
  if (preset === "12m") {
    const first = new Date(today.getFullYear(), today.getMonth() - 11, 1);
    return { from: isoDay(first), to, bucket: "month" };
  }
  const first = since ? new Date(since) : today;
  const days = Math.round((today.getTime() - first.getTime()) / 86_400_000);
  // Days while they fit the chart, then weeks, then months.
  const bucket: Bucket = days <= 120 ? "day" : days <= 730 ? "week" : "month";
  return { from: isoDay(first), to, bucket };
}

/** A day of the calendar, read as that day wherever the reader is. */
function calendar(day: string): Date {
  const [year, month, date] = day.split("-").map(Number);
  return new Date(year!, month! - 1, date!);
}

/** What a point of a trend is called: its day, the week from its Sunday, or its month. */
export function bucketLabel(start: string, bucket: Bucket): string {
  const day = calendar(start);
  if (bucket === "month")
    return day.toLocaleDateString("en-US", { month: "short", year: "numeric" });
  const words = day.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
  });
  return bucket === "week" ? `Week of ${words}` : words;
}

export function dayWords(day: string): string {
  return calendar(day).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function when(value: string | null | undefined): string {
  return value
    ? new Date(value).toLocaleString("en-US", {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "—";
}

/** How long ago a moment was, in the largest unit that fits: "3 days ago". */
export function ago(value: string | null | undefined, now: Date): string {
  if (!value) return "Never";
  const minutes = Math.max(
    0,
    Math.round((now.getTime() - new Date(value).getTime()) / 60_000),
  );
  if (minutes < 1) return "Just now";
  const said = (count: number, unit: string) =>
    `${count} ${unit}${count === 1 ? "" : "s"} ago`;
  if (minutes < 60) return said(minutes, "minute");
  if (minutes < 60 * 24) return said(Math.round(minutes / 60), "hour");
  const days = Math.round(minutes / (60 * 24));
  if (days < 60) return said(days, "day");
  if (days < 730) return said(Math.round(days / 30), "month");
  return said(Math.round(days / 365), "year");
}

export const STATUS_NAMES: Record<Status, string> = {
  active: "Active",
  banned: "Suspended",
  disabled: "Disabled",
  pending: "Waiting for approval",
  denied: "Denied",
  deleted: "Deleted",
};

export const GROUPS: { id: Group; name: string }[] = [
  { id: "sign_ins", name: "Sign-ins" },
  { id: "games", name: "Games" },
  { id: "tokens", name: "Tokens" },
  { id: "shop", name: "Card shop" },
  { id: "auctions", name: "Auctions" },
  { id: "audit", name: "Account and staff actions" },
];

/** The kinds of activity a reader may ask for alone, by their group. The last group's are the
 * audit log's own actions, of which these are the ones that name an account most often. */
export const KINDS: Record<Group, { id: string; name: string }[]> = {
  sign_ins: [
    { id: "signed_up", name: "Joined" },
    { id: "signed_in", name: "Signed in" },
    { id: "signed_out", name: "Signed out" },
    { id: "signed_out_everywhere", name: "Signed out everywhere" },
    { id: "session_ended", name: "Ended a session" },
    { id: "sign_in_refused", name: "Sign-in refused" },
    { id: "sign_in_failed", name: "Sign-in failed" },
  ],
  games: [
    { id: "game_won", name: "Games won" },
    { id: "game_lost", name: "Games lost" },
    { id: "game_drawn", name: "Games drawn" },
    { id: "game_no_result", name: "Games with no result" },
  ],
  tokens: [
    { id: "tokens_bot_win", name: "Wins against bots" },
    { id: "tokens_human_win", name: "Wins against players" },
    { id: "tokens_quest", name: "Quest rewards" },
    { id: "tokens_achievement", name: "Achievement rewards" },
    { id: "tokens_campaign", name: "Campaign rewards" },
    { id: "tokens_welcome", name: "Welcome grants" },
    { id: "tokens_grant", name: "Given or taken by staff" },
    { id: "tokens_pack", name: "Spent at the card shop" },
    { id: "tokens_bid", name: "Auction bids held" },
    { id: "tokens_bid_return", name: "Auction bids returned" },
    { id: "tokens_sale", name: "Auction sales" },
    { id: "tokens_back_pay", name: "Back pay" },
  ],
  shop: [
    { id: "pack_bought", name: "Products bought" },
    { id: "pack_opened", name: "Packs opened" },
    { id: "deck_bought", name: "Starter decks bought at a table" },
  ],
  auctions: [
    { id: "auction_listed", name: "Cards listed" },
    { id: "auction_bid", name: "Bids" },
    { id: "auction_sold", name: "Cards sold" },
    { id: "auction_won", name: "Cards bought" },
    { id: "auction_expired", name: "Auctions with no sale" },
    { id: "auction_withdrawn", name: "Auctions withdrawn" },
    { id: "auction_cancelled", name: "Auctions cancelled by staff" },
  ],
  audit: [
    { id: "admin.user_banned", name: "Accounts suspended" },
    { id: "admin.user_unbanned", name: "Suspensions lifted" },
    { id: "admin.user_reset", name: "Accounts reset" },
    { id: "admin.user_deleted", name: "Accounts deleted" },
    { id: "admin.role_granted", name: "Roles granted" },
    { id: "admin.role_revoked", name: "Roles removed" },
    { id: "admin.sessions_revoked", name: "Accounts signed out by staff" },
    { id: "economy.tokens_granted", name: "Tokens given or taken" },
    { id: "shop.packs_granted", name: "Packs given" },
    { id: "progress.wins_set", name: "Wins set" },
    { id: "profile.updated", name: "Profiles updated" },
    { id: "admin.activity_exported", name: "Reports downloaded" },
  ],
};

export type Seen =
  "any" | "day" | "week" | "month" | "older_month" | "older_quarter" | "never";
export const SEEN: { id: Seen; name: string }[] = [
  { id: "any", name: "Any time" },
  { id: "day", name: "In the last 24 hours" },
  { id: "week", name: "In the last 7 days" },
  { id: "month", name: "In the last 30 days" },
  { id: "older_month", name: "Not for 30 days" },
  { id: "older_quarter", name: "Not for 90 days" },
  { id: "never", name: "Never" },
];

export type Sort =
  | "joined"
  | "last_seen"
  | "last_sign_in"
  | "sign_ins"
  | "games"
  | "wins"
  | "tokens"
  | "handle";
export const SORTS: { id: Sort; name: string }[] = [
  { id: "joined", name: "When they joined" },
  { id: "last_seen", name: "Last seen" },
  { id: "last_sign_in", name: "Last sign-in" },
  { id: "sign_ins", name: "Sign-ins" },
  { id: "games", name: "Games" },
  { id: "wins", name: "Wins" },
  { id: "tokens", name: "Tokens" },
  { id: "handle", name: "Handle" },
];

export type AccountFilters = {
  q: string;
  status: Status | "";
  role: "administrator" | "moderator" | "player" | "";
  seen: Seen;
  played: "any" | "yes" | "no";
  joinedFrom: string;
  joinedTo: string;
  sort: Sort;
  order: "asc" | "desc";
};
export const NO_ACCOUNT_FILTERS: AccountFilters = {
  q: "",
  status: "",
  role: "",
  seen: "any",
  played: "any",
  joinedFrom: "",
  joinedTo: "",
  sort: "joined",
  order: "desc",
};

/** The accounts' filters as the request's query: nothing is sent for a filter left open. */
export function accountQuery(filters: AccountFilters, tz: string) {
  return {
    q: filters.q.trim() || undefined,
    status: filters.status || undefined,
    role: filters.role || undefined,
    seen: filters.seen === "any" ? undefined : filters.seen,
    played: filters.played === "any" ? undefined : filters.played,
    joined_from: filters.joinedFrom || undefined,
    joined_to: filters.joinedTo || undefined,
    sort: filters.sort,
    order: filters.order,
    tz,
  };
}

export type EventFilters = {
  /** The groups shown; all of them is the same as none named. */
  groups: Group[];
  /** One kind alone, in place of the groups; empty for everything of the groups. */
  kind: string;
  from: string;
  to: string;
  user: string | null;
};
export const NO_EVENT_FILTERS: EventFilters = {
  groups: GROUPS.map((group) => group.id),
  kind: "",
  from: "",
  to: "",
  user: null,
};

export function eventQuery(filters: EventFilters, tz: string) {
  const every = filters.groups.length === GROUPS.length;
  return {
    user: filters.user ?? undefined,
    from: filters.from || undefined,
    to: filters.to || undefined,
    group: filters.kind || every ? undefined : filters.groups,
    kind: filters.kind ? [filters.kind] : undefined,
    tz,
  };
}

/** The address of a report as a file, with the filters as the page holds them. */
export function fileHref(
  name: "accounts" | "events",
  query: Record<string, string | string[] | undefined>,
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined) continue;
    for (const one of Array.isArray(value) ? value : [value])
      search.append(key, one);
  }
  return `/api/v1/admin/activity/${name}.csv?${search.toString()}`;
}

/** Tokens gained or spent, with the sign said: "+50" and "−746". */
export function signed(tokens: number): string {
  const amount = Math.abs(tokens).toLocaleString("en-US");
  return tokens < 0 ? `−${amount}` : `+${amount}`;
}

/** A line's details as the audit log writes them: "amount: 100 · reason: Thanks". */
export function detailWords(details: ActivityEvent["details"]): string {
  return Object.entries(details)
    .filter(([, value]) => value !== null && value !== "")
    .map(
      ([key, value]) =>
        `${key}: ${Array.isArray(value) ? value.join(", ") : String(value)}`,
    )
    .join(" · ");
}

/** Round steps for a chart's axis: at most four lines above the baseline, on whole numbers. */
export function axisSteps(most: number): number[] {
  if (most <= 0) return [0, 1];
  const rough = most / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(
    1,
    [1, 2, 5, 10].map((unit) => unit * power).find((unit) => unit >= rough) ??
      10 * power,
  );
  const steps = [0];
  while (steps[steps.length - 1]! < most)
    steps.push(steps[steps.length - 1]! + step);
  return steps;
}
