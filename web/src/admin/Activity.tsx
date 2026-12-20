import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { client, describe } from "../api";
import styles from "../Account.module.css";
import {
  BUCKETS,
  GROUPS,
  KINDS,
  METRICS,
  NO_ACCOUNT_FILTERS,
  NO_EVENT_FILTERS,
  PRESETS,
  SEEN,
  SORTS,
  STATUS_NAMES,
  accountQuery,
  ago,
  counted,
  dayWords,
  detailWords,
  eventQuery,
  fileHref,
  rangeOf,
  signed,
  when,
  zone,
  type AccountFilters,
  type AccountLine,
  type AccountSummary,
  type ActivityEvent,
  type Bucket,
  type EventFilters,
  type Group,
  type Metric,
  type Overview,
  type Preset,
  type Range,
  type Seen,
  type Sort,
  type Status,
  type Trends,
} from "./activity";
import { TrendChart } from "./TrendChart";
import report from "./activity.module.css";

// Administration's Activity tab (v1.0.5, the owner's request of 2026-12-03): "a page in
// Administration that shows me historical signup data, game result data, etc. … a full report
// page with filters so I can investigate any user activity … current user account counts, last
// signins, when they joined." For SysOp and administrators (admin.audit.read).
//
// From the top: the accounts as they stand, the trends over a range of days, and two reports:
// the accounts with their history in numbers, and the timeline of everything on record, for one
// account or for all of them. Either report is downloaded as a file with its filters.

const PAGE = 50;
const STATUSES: (Status | "")[] = [
  "",
  "active",
  "banned",
  "disabled",
  "deleted",
];

/** An account chosen for the timeline: its id and what it is called. */
type Chosen = { id: string; label: string };

function number(value: number): string {
  return value.toLocaleString("en-US");
}

function Tiles({ overview }: { overview: Overview }) {
  const accounts = overview.accounts;
  const tiles: [string, number][] = [
    ["Accounts", accounts.total],
    ["Active", accounts.active],
    ["Suspended", accounts.banned],
    ["Disabled", accounts.disabled],
    ["Deleted", accounts.deleted],
    ["Online now", overview.online],
    ["Signed in", overview.signed_in],
    ["Never played", overview.never_played],
    ["Administrators", overview.administrators],
    ["Moderators", overview.moderators],
  ];
  // Accounts from before the doors opened (v1.0.2): shown only while any is left.
  if (accounts.pending) tiles.push(["Waiting for approval", accounts.pending]);
  if (accounts.denied) tiles.push(["Denied", accounts.denied]);
  return (
    <>
      <dl className={report.tiles}>
        {tiles.map(([name, count]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{number(count)}</dd>
          </div>
        ))}
      </dl>
      <table className={report.windows}>
        <caption className={styles.visuallyHidden}>
          The last day, week and month
        </caption>
        <thead>
          <tr>
            <td />
            <th scope="col">Last 24 hours</th>
            <th scope="col">Last 7 days</th>
            <th scope="col">Last 30 days</th>
          </tr>
        </thead>
        <tbody>
          {(
            [
              ["Accounts that joined", overview.joined],
              ["Accounts seen", overview.seen],
              ["Games finished", overview.games],
            ] as const
          ).map(([name, found]) => (
            <tr key={name}>
              <th scope="row">{name}</th>
              <td>{number(found.day)}</td>
              <td>{number(found.week)}</td>
              <td>{number(found.month)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

/** The trends: one measure at a time over a range of days, counted in the reader's own days. */
function TrendsPanel({ since, tz }: { since: string | null; tz: string }) {
  const [preset, setPreset] = useState<Preset>("30d");
  const [range, setRange] = useState<Range>(() =>
    rangeOf("30d", new Date(), since),
  );
  const [metric, setMetric] = useState<Metric>("signups");
  const [trends, setTrends] = useState<Trends | null>(null);
  const [message, setMessage] = useState("");
  const latest = useRef(0);
  useEffect(() => {
    if (!range.from || !range.to) return;
    const ticket = ++latest.current;
    void client
      .GET("/api/v1/admin/activity/trends", {
        params: {
          query: { from: range.from, to: range.to, bucket: range.bucket, tz },
        },
      })
      .catch(() => ({ data: undefined, error: undefined }))
      .then(({ data, error }) => {
        if (ticket !== latest.current) return;
        if (!data) return setMessage(describe(error));
        setMessage("");
        setTrends(data);
      });
  }, [range, tz]);

  function choose(next: Preset) {
    setPreset(next);
    if (next !== "custom") setRange(rangeOf(next, new Date(), since));
  }
  const words = METRICS.find((found) => found.id === metric)!;
  const points = useMemo(
    () =>
      (trends?.points ?? []).map((point) => ({
        start: point.start,
        count: point[metric],
      })),
    [trends, metric],
  );
  const by = BUCKETS.find((found) => found.id === (trends?.bucket ?? "day"))!;
  const title = trends
    ? `${words.name} ${by.name.toLowerCase()}, ${dayWords(trends.start)} to ${dayWords(trends.end)}`
    : words.name;
  return (
    <>
      <h3 className={report.heading} id="trends-title">
        Over time
      </h3>
      <div className={`${styles.filters} ${report.filterBar}`}>
        <label className={styles.field}>
          <span>Measure</span>
          <select
            value={metric}
            onChange={(event) => setMetric(event.target.value as Metric)}
          >
            {METRICS.map((found) => (
              <option key={found.id} value={found.id}>
                {found.name}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span>Range</span>
          <select
            value={preset}
            onChange={(event) => choose(event.target.value as Preset)}
          >
            {PRESETS.map((found) => (
              <option key={found.id} value={found.id}>
                {found.name}
              </option>
            ))}
          </select>
        </label>
        {preset === "custom" && (
          <>
            <label className={styles.field}>
              <span>From</span>
              <input
                type="date"
                value={range.from}
                max={range.to}
                onChange={(event) =>
                  setRange((current) => ({
                    ...current,
                    from: event.target.value,
                  }))
                }
              />
            </label>
            <label className={styles.field}>
              <span>To</span>
              <input
                type="date"
                value={range.to}
                min={range.from}
                onChange={(event) =>
                  setRange((current) => ({
                    ...current,
                    to: event.target.value,
                  }))
                }
              />
            </label>
          </>
        )}
        <label className={styles.field}>
          <span>Grouped</span>
          <select
            value={range.bucket}
            onChange={(event) => {
              setPreset("custom");
              setRange((current) => ({
                ...current,
                bucket: event.target.value as Bucket,
              }));
            }}
          >
            {BUCKETS.map((found) => (
              <option key={found.id} value={found.id}>
                {found.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {message && (
        <p role="alert" className={styles.error}>
          {message}
        </p>
      )}
      {trends && (
        <>
          <p className={report.total}>
            <strong>{number(trends.totals[metric])}</strong>
            {counted(metric, trends.totals[metric]).replace(
              /^[\d,]+ /,
              "",
            )}{" "}
            from {dayWords(trends.start)} to {dayWords(trends.end)}
            {metric === "accounts_signed_in" || metric === "players"
              ? ", each counted once"
              : ""}
            .
          </p>
          <TrendChart
            points={points}
            bucket={trends.bucket}
            metric={metric}
            title={title}
          />
          <p className={styles.fine}>
            Days are the days of your own clock ({trends.time_zone}); a week
            starts on Sunday.
          </p>
        </>
      )}
    </>
  );
}

function Who({ line }: { line: AccountLine }) {
  return (
    <span className={report.who}>
      <strong>{line.handle ?? line.display_name}</strong>{" "}
      {line.handle && line.display_name !== line.handle && (
        <small>{line.display_name} </small>
      )}
      {/* An address is there to be copied: it still selects (v1.1.4). */}
      {line.email && <small data-selectable>{line.email}</small>}
    </span>
  );
}

function labelOf(line: AccountLine): string {
  return line.handle ?? line.display_name;
}

/** The accounts' report: every account with when it joined, signed in and was seen, and its
 * sign-ins, games and tokens; searched, filtered, sorted, and downloaded as it stands. */
function AccountsReport({
  tz,
  onOpen,
}: {
  tz: string;
  onOpen: (account: Chosen) => void;
}) {
  const [filters, setFilters] = useState<AccountFilters>(NO_ACCOUNT_FILTERS);
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<{
    total: number;
    items: AccountLine[];
  } | null>(null);
  const [message, setMessage] = useState("");
  const latest = useRef(0);
  const now = useMemo(() => new Date(), [page]);
  useEffect(() => {
    const ticket = ++latest.current;
    void client
      .GET("/api/v1/admin/activity/accounts", {
        params: {
          query: { ...accountQuery(filters, tz), limit: PAGE, offset },
        },
      })
      .catch(() => ({ data: undefined, error: undefined }))
      .then(({ data, error }) => {
        if (ticket !== latest.current) return;
        if (!data) return setMessage(describe(error));
        setMessage("");
        setPage(data);
      });
  }, [filters, offset, tz]);

  function change(next: Partial<AccountFilters>) {
    setOffset(0);
    setFilters((current) => ({ ...current, ...next }));
  }
  function find(event: FormEvent) {
    event.preventDefault();
    change({ q: search });
  }
  const shown = page?.items.length ?? 0;
  return (
    <>
      <form
        className={`${styles.filters} ${report.filterBar}`}
        role="search"
        aria-label="Find accounts"
        onSubmit={find}
      >
        <label className={styles.field}>
          <span>Name or email</span>
          <input
            type="search"
            value={search}
            maxLength={64}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label className={styles.field}>
          <span>Status</span>
          <select
            value={filters.status}
            onChange={(event) =>
              change({ status: event.target.value as Status | "" })
            }
          >
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {status ? STATUS_NAMES[status] : "All but deleted"}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span>Role</span>
          <select
            value={filters.role}
            onChange={(event) =>
              change({ role: event.target.value as AccountFilters["role"] })
            }
          >
            <option value="">Anyone</option>
            <option value="administrator">Administrators</option>
            <option value="moderator">Moderators</option>
            <option value="player">Players only</option>
          </select>
        </label>
        <label className={styles.field}>
          <span>Last seen</span>
          <select
            value={filters.seen}
            onChange={(event) => change({ seen: event.target.value as Seen })}
          >
            {SEEN.map((found) => (
              <option key={found.id} value={found.id}>
                {found.name}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span>Games</span>
          <select
            value={filters.played}
            onChange={(event) =>
              change({
                played: event.target.value as AccountFilters["played"],
              })
            }
          >
            <option value="any">Played or not</option>
            <option value="yes">Has finished a game</option>
            <option value="no">Never finished a game</option>
          </select>
        </label>
        <label className={styles.field}>
          <span>Joined from</span>
          <input
            type="date"
            value={filters.joinedFrom}
            max={filters.joinedTo || undefined}
            onChange={(event) => change({ joinedFrom: event.target.value })}
          />
        </label>
        <label className={styles.field}>
          <span>Joined to</span>
          <input
            type="date"
            value={filters.joinedTo}
            min={filters.joinedFrom || undefined}
            onChange={(event) => change({ joinedTo: event.target.value })}
          />
        </label>
        <label className={styles.field}>
          <span>Sort by</span>
          <select
            value={filters.sort}
            onChange={(event) => change({ sort: event.target.value as Sort })}
          >
            {SORTS.map((found) => (
              <option key={found.id} value={found.id}>
                {found.name}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span>Order</span>
          <select
            value={filters.order}
            onChange={(event) =>
              change({ order: event.target.value as "asc" | "desc" })
            }
          >
            <option value="desc">Newest or most first</option>
            <option value="asc">Oldest or fewest first</option>
          </select>
        </label>
        <button className={styles.secondary} type="submit">
          Find
        </button>
      </form>
      {message && (
        <p role="alert" className={styles.error}>
          {message}
        </p>
      )}
      {page && (
        <>
          <div className={report.under}>
            <p className={styles.fine} role="status">
              {page.total === 0
                ? "No account matches."
                : `${number(offset + 1)} to ${number(offset + shown)} of ${number(page.total)} ${page.total === 1 ? "account" : "accounts"}`}
            </p>
            <a
              className={`${styles.secondary} ${report.download}`}
              href={fileHref("accounts", accountQuery(filters, tz))}
              download
            >
              Download these accounts (CSV)
            </a>
          </div>
          <div className={styles.tableWrap}>
            <table className={styles.audit} aria-label="Accounts">
              <thead>
                <tr>
                  <th scope="col">Account</th>
                  <th scope="col">Status</th>
                  <th scope="col">Joined</th>
                  <th scope="col">Last sign-in</th>
                  <th scope="col">Last seen</th>
                  <th scope="col" className={report.number}>
                    Sign-ins
                  </th>
                  <th scope="col" className={report.number}>
                    Games
                  </th>
                  <th scope="col" className={report.number}>
                    Won, lost, drawn
                  </th>
                  <th scope="col" className={report.number}>
                    Tokens
                  </th>
                  <th scope="col">
                    <span className={styles.visuallyHidden}>Activity</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((line) => (
                  <tr key={line.id}>
                    <th scope="row">
                      <Who line={line} />
                    </th>
                    <td>
                      {STATUS_NAMES[line.status]}
                      {line.roles.length > 0 && (
                        <span className={report.detail}>
                          {line.roles.join(", ")}
                        </span>
                      )}
                    </td>
                    <td className={report.nowrap}>{when(line.created_at)}</td>
                    <td className={report.nowrap}>
                      {when(line.last_sign_in_at)}
                    </td>
                    <td
                      className={report.nowrap}
                      title={when(line.last_seen_at)}
                    >
                      {ago(line.last_seen_at, now)}
                    </td>
                    <td className={report.number}>{number(line.sign_ins)}</td>
                    <td className={report.number}>{number(line.games)}</td>
                    <td className={report.number}>
                      {line.wins}–{line.losses}–{line.draws}
                    </td>
                    <td className={report.number}>{number(line.tokens)}</td>
                    <td>
                      <button
                        type="button"
                        className={report.account}
                        onClick={() =>
                          onOpen({ id: line.id, label: labelOf(line) })
                        }
                      >
                        Activity{" "}
                        <span className={styles.visuallyHidden}>
                          of {labelOf(line)}
                        </span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {page.total > PAGE && (
            <div className={report.pager}>
              <button
                type="button"
                className={styles.secondary}
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE))}
              >
                Earlier page
              </button>
              <button
                type="button"
                className={styles.secondary}
                disabled={offset + PAGE >= page.total}
                onClick={() => setOffset(offset + PAGE)}
              >
                Next page
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}

/** One account's whole summary, over its timeline. */
function AccountCard({
  account,
  onClose,
}: {
  account: Chosen;
  onClose: () => void;
}) {
  const [summary, setSummary] = useState<AccountSummary | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let active = true;
    setSummary(null);
    void client
      .GET("/api/v1/admin/activity/accounts/{user_id}", {
        params: { path: { user_id: account.id } },
      })
      .catch(() => ({ data: undefined, error: undefined }))
      .then(({ data, error }) => {
        if (!active) return;
        if (!data) return setMessage(describe(error));
        setMessage("");
        setSummary(data);
      });
    return () => {
      active = false;
    };
  }, [account.id]);
  const facts: [string, string][] = summary
    ? [
        [
          "Status",
          STATUS_NAMES[summary.status] +
            (summary.status === "banned"
              ? summary.banned_until
                ? ` until ${when(summary.banned_until)}`
                : " for good"
              : "") +
            (summary.ban_reason ? `: ${summary.ban_reason}` : ""),
        ],
        ["Roles", summary.roles.join(", ") || "Player"],
        [
          "Email",
          summary.email
            ? `${summary.email}${summary.email_verified ? "" : " (not verified by Google)"}`
            : "—",
        ],
        ["Joined", when(summary.created_at)],
        ["First sign-in", when(summary.first_sign_in_at)],
        ["Last sign-in", when(summary.last_sign_in_at)],
        ["Last seen", when(summary.last_seen_at)],
        [
          "Sign-ins",
          `${number(summary.sign_ins)}, ${summary.live_sessions} ${summary.live_sessions === 1 ? "session" : "sessions"} open now`,
        ],
        [
          "Games finished",
          `${number(summary.games)}: ${summary.wins} won, ${summary.losses} lost, ${summary.draws} drawn` +
            (summary.no_results
              ? `, ${summary.no_results} with no result`
              : ""),
        ],
        [
          "By format",
          Object.entries(summary.games_by_format)
            .map(([format, count]) => `${format.replaceAll("_", " ")} ${count}`)
            .join(", ") || "—",
        ],
        ["Last game", when(summary.last_game_at)],
        [
          "Tokens",
          `${number(summary.tokens)} now: ${number(summary.tokens_earned)} gained, ${number(summary.tokens_spent)} spent`,
        ],
        [
          "Card shop",
          `${number(summary.packs_bought)} bought, ${number(summary.packs_opened)} opened` +
            (summary.decks_bought
              ? `, ${summary.decks_bought} starter decks at a table`
              : ""),
        ],
        [
          "Auctions",
          `${number(summary.auctions_listed)} listed, ${number(summary.auctions_sold)} sold, ${number(summary.auctions_won)} bought, ${number(summary.bids)} bids`,
        ],
        ["Alliance", summary.alliance ?? "—"],
      ]
    : [];
  if (summary?.reset_at) facts.push(["Reset by staff", when(summary.reset_at)]);
  if (summary?.deleted_at) facts.push(["Deleted", when(summary.deleted_at)]);
  return (
    <section className={report.card} aria-labelledby="activity-account">
      <div className={report.topRow}>
        <h3 id="activity-account">{account.label}</h3>
        <button type="button" className={styles.secondary} onClick={onClose}>
          Show every account
        </button>
      </div>
      {message && (
        <p role="alert" className={styles.error}>
          {message}
        </p>
      )}
      {summary && (
        <dl className={report.facts}>
          {facts.map(([name, said]) => (
            <div key={name}>
              <dt>{name}</dt>
              {/* The address is there to be copied: it still selects (v1.1.4). */}
              <dd data-selectable={name === "Email" || undefined}>{said}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

/** The timeline: everything on record, newest first, for the account chosen or for everyone. */
function Timeline({
  tz,
  account,
  onAccount,
}: {
  tz: string;
  account: Chosen | null;
  onAccount: (account: Chosen | null) => void;
}) {
  const [filters, setFilters] = useState<EventFilters>(NO_EVENT_FILTERS);
  const [events, setEvents] = useState<ActivityEvent[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState("");
  const latest = useRef(0);
  const kindId = useId();
  const asked = useMemo(
    () => ({ ...filters, user: account?.id ?? null }),
    [filters, account],
  );
  const load = useCallback(
    async (after?: string) => {
      const ticket = ++latest.current;
      setBusy(true);
      if (!after) setCursor(null);
      const { data, error } = await client
        .GET("/api/v1/admin/activity/events", {
          params: {
            query: { ...eventQuery(asked, tz), cursor: after, limit: 100 },
          },
        })
        .catch(() => ({ data: undefined, error: undefined }));
      if (ticket !== latest.current) return;
      setBusy(false);
      if (!data) return setMessage(describe(error));
      setMessage("");
      setEvents((current) =>
        after ? [...current, ...data.items] : data.items,
      );
      setCursor(data.next_cursor);
    },
    [asked, tz],
  );
  useEffect(() => {
    void load();
  }, [load]);

  function toggle(group: Group, on: boolean) {
    setFilters((current) => ({
      ...current,
      groups: on
        ? GROUPS.map((found) => found.id).filter(
            (id) => id === group || current.groups.includes(id),
          )
        : current.groups.filter((id) => id !== group),
    }));
  }
  const nothing = filters.groups.length === 0 && !filters.kind;
  return (
    <>
      {account && (
        <AccountCard account={account} onClose={() => onAccount(null)} />
      )}
      <fieldset className={report.groups} disabled={Boolean(filters.kind)}>
        <legend>Show</legend>
        {GROUPS.map((group) => (
          <label key={group.id}>
            <input
              type="checkbox"
              checked={filters.groups.includes(group.id)}
              onChange={(event) => toggle(group.id, event.target.checked)}
            />
            {group.name}
          </label>
        ))}
      </fieldset>
      <div className={`${styles.filters} ${report.filterBar}`}>
        <label className={styles.field} htmlFor={kindId}>
          <span>Only one kind</span>
          <select
            id={kindId}
            value={filters.kind}
            onChange={(event) =>
              setFilters((current) => ({
                ...current,
                kind: event.target.value,
              }))
            }
          >
            <option value="">Everything ticked above</option>
            {GROUPS.map((group) => (
              <optgroup key={group.id} label={group.name}>
                {KINDS[group.id].map((kind) => (
                  <option key={kind.id} value={kind.id}>
                    {kind.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span>From</span>
          <input
            type="date"
            value={filters.from}
            max={filters.to || undefined}
            onChange={(event) =>
              setFilters((current) => ({
                ...current,
                from: event.target.value,
              }))
            }
          />
        </label>
        <label className={styles.field}>
          <span>To</span>
          <input
            type="date"
            value={filters.to}
            min={filters.from || undefined}
            onChange={(event) =>
              setFilters((current) => ({ ...current, to: event.target.value }))
            }
          />
        </label>
      </div>
      {message && (
        <p role="alert" className={styles.error}>
          {message}
        </p>
      )}
      <div className={report.under}>
        <p className={styles.fine} role="status">
          {busy
            ? "Reading…"
            : nothing
              ? "Tick what to show."
              : events.length === 0
                ? "Nothing on record matches."
                : `${number(events.length)} ${events.length === 1 ? "line" : "lines"}, newest first${cursor ? "; there are older ones" : ""}`}
        </p>
        <a
          className={`${styles.secondary} ${report.download}`}
          href={fileHref("events", eventQuery(asked, tz))}
          download
        >
          Download this timeline (CSV)
        </a>
      </div>
      <div className={styles.tableWrap}>
        <table className={styles.audit} aria-label="Activity">
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Account</th>
              <th scope="col" className={report.what}>
                What
              </th>
              <th scope="col" className={report.number}>
                Tokens
              </th>
              <th scope="col">Address</th>
            </tr>
          </thead>
          <tbody>
            {events.map((event) => {
              const said = detailWords(event.details);
              const whose = event.account;
              return (
                <tr key={event.id}>
                  <td className={report.nowrap}>{when(event.at)}</td>
                  <td>
                    {whose?.id && whose.id !== account?.id ? (
                      <button
                        type="button"
                        className={report.account}
                        onClick={() =>
                          onAccount({ id: whose.id!, label: whose.label })
                        }
                      >
                        {whose.label}
                      </button>
                    ) : (
                      (whose?.label ?? "—")
                    )}
                  </td>
                  <td>
                    {event.summary}
                    {event.other && (
                      <span className={report.detail}>
                        {event.group === "audit" ? "To" : "With"}{" "}
                        {event.other.label}
                      </span>
                    )}
                    {event.group === "audit" && said && (
                      <span className={report.detail}>{said}</span>
                    )}
                  </td>
                  <td className={report.number}>
                    {event.tokens === null || event.tokens === undefined
                      ? ""
                      : signed(event.tokens)}
                  </td>
                  <td>{event.source_address ?? ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {cursor && (
        <button
          type="button"
          className={styles.secondary}
          disabled={busy}
          onClick={() => void load(cursor)}
        >
          Show older activity
        </button>
      )}
    </>
  );
}

export function Activity() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [message, setMessage] = useState("");
  const [asked, setAsked] = useState(0);
  const [busy, setBusy] = useState(true);
  const [view, setView] = useState<"accounts" | "timeline">("accounts");
  const [account, setAccount] = useState<Chosen | null>(null);
  const tz = useMemo(zone, []);
  useEffect(() => {
    let active = true;
    void client
      .GET("/api/v1/admin/activity/overview")
      .catch(() => ({ data: undefined, error: undefined }))
      .then(({ data, error }) => {
        if (!active) return;
        setBusy(false);
        if (!data) return setMessage(describe(error));
        setMessage("");
        setOverview(data);
      });
    return () => {
      active = false;
    };
  }, [asked]);
  return (
    <section className={styles.panel} aria-labelledby="activity-title">
      <div className={report.topRow}>
        <h2 id="activity-title">Activity</h2>
        <button
          type="button"
          className={styles.secondary}
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setAsked((count) => count + 1);
          }}
        >
          {busy ? "Reading…" : "Read again"}
        </button>
      </div>
      <p className={styles.fine}>
        Who has joined, who signs in and what they do, from what the site
        already keeps: nothing here is new record, and no private chat is read.
        {overview && ` As of ${when(overview.now)}.`}
      </p>
      {message && (
        <p role="alert" className={styles.error}>
          {message}
        </p>
      )}
      {overview && (
        <>
          <h3 className={report.heading}>The accounts now</h3>
          <Tiles overview={overview} />
          <TrendsPanel since={overview.since ?? null} tz={tz} />
        </>
      )}
      <div className={report.views} role="tablist" aria-label="Reports">
        <button
          type="button"
          role="tab"
          aria-selected={view === "accounts"}
          onClick={() => setView("accounts")}
        >
          Every account
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={view === "timeline"}
          onClick={() => setView("timeline")}
        >
          Timeline{account ? `: ${account.label}` : ""}
        </button>
      </div>
      <div role="tabpanel">
        {view === "accounts" ? (
          <AccountsReport
            tz={tz}
            onOpen={(chosen) => {
              setAccount(chosen);
              setView("timeline");
            }}
          />
        ) : (
          <Timeline tz={tz} account={account} onAccount={setAccount} />
        )}
      </div>
    </section>
  );
}
