import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { client, describe, type AdminUser, type Me } from "../api";
import account from "../Account.module.css";
import shell from "../App.module.css";
import type { components } from "../generated/api";
import { dollars, Pricing } from "./Pricing";
import { productKind, purchaseKey, tokens } from "./shop";
import styles from "./shop.module.css";

// Leng's card shop in Administration (v0.4.0): the price list, with each product's market value,
// its price in tokens and how it came about; changing a price or taking a product off sale, each
// with a reason the audit trail keeps; the booster data job's runs, with "run now"; and, for
// SysOp, packs given to any account. Since v1.0.0 every price is static: worked out from a value
// in US dollars at the shop's rate (Pricing), kept apart from the market value, and changed only
// by an administrator, with a record of every change. Staff see dollars here; players never do.

type AdminView = components["schemas"]["ShopAdminView"];
type AdminProduct = components["schemas"]["AdminProduct"];
type BoosterRun = components["schemas"]["BoosterRun"];
type PriceRecord = components["schemas"]["PriceRecord"];

type Show =
  | "all"
  | "selling"
  | "problems"
  | "unopenable"
  | "off"
  | "manual"
  | "review"
  | "differs";
const shows: Record<Show, string> = {
  all: "Every product",
  selling: "On sale now",
  problems: "Booster data missing or unresolved",
  unopenable: "Contents that cannot be opened",
  off: "Taken off sale",
  manual: "Priced by staff",
  review: "Needs a price or a review",
  differs: "Not at the rate's price",
};

const runNames: Record<string, string> = {
  running: "Running",
  succeeded: "New collations",
  unchanged: "Nothing changed",
  failed: "Failed",
  fenced: "Stopped (another run took over)",
};

const dataNames: Record<AdminProduct["data_status"], string> = {
  waiting: "Waiting for its first read",
  ready: "Ready",
  unresolved: "Cards not in the catalog",
  missing: "No booster data at MTGJSON",
};

const basisNames: Record<AdminProduct["price_basis"], string> = {
  rate: "from its value at the rate",
  manual: "set by staff",
  fixed: "its own price (basic land packs)",
  legacy: "kept from before v1.0.0, to review",
  unpriced: "not priced yet, so not sold",
};

function costs(product: Pick<AdminProduct, "price">): string {
  return product.price > 0 ? tokens(product.price) : "Not priced";
}

function changedBy(
  at: string | null | undefined,
  by: string | null | undefined,
) {
  return at ? `${when(at)} · ${by ?? "the system"}` : "—";
}

function when(value: string | null | undefined) {
  return value
    ? new Date(value).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "—";
}

function took(run: BoosterRun) {
  if (!run.finished_at) return "—";
  const seconds = Math.round(
    (new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()) /
      1000,
  );
  return seconds < 120 ? `${seconds} s` : `${Math.round(seconds / 60)} min`;
}

function runDetails(run: BoosterRun): string {
  if (run.error_code)
    return `${run.error_code}: ${run.error_message ?? ""}${run.next_attempt_at ? ` · retries ${when(run.next_attempt_at)}` : ""}`;
  const stats = run.stats as Record<string, unknown>;
  const count = (name: string) =>
    typeof stats[name] === "number" ? (stats[name] as number) : 0;
  const downloaded = Array.isArray(stats.downloaded)
    ? stats.downloaded.length
    : 0;
  return [
    `${count("ready")} ready`,
    `${count("unresolved")} unresolved`,
    `${count("missing")} without data`,
    `${count("revisions")} new revisions`,
    `${downloaded} files downloaded, ${count("unchanged")} unchanged`,
    stats.mtgjson_version ? `MTGJSON ${String(stats.mtgjson_version)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

function shownBy(product: AdminProduct, show: Show): boolean {
  switch (show) {
    case "selling":
      return product.selling;
    case "problems":
      return (
        product.data_status === "unresolved" ||
        product.data_status === "missing"
      );
    case "unopenable":
      return heldBack(product);
    case "off":
      return !product.on_sale;
    case "manual":
      return product.price_basis === "manual";
    case "review":
      return product.needs_review;
    case "differs":
      return (
        product.calculated_price !== null &&
        product.calculated_price !== product.price
      );
    default:
      return true;
  }
}

/** A product whose own data is read, and which is off the shelves all the same (v1.1.3): a
 * purchase of it would put a pack in the inventory that cannot be opened (a box or a kit a pack
 * of which has no booster data), or nothing at all (a deck list drawn among several). */
function heldBack(product: AdminProduct): boolean {
  return product.data_status === "ready" && !product.opens;
}

function statusOf(product: AdminProduct): { text: string; problem: boolean } {
  if (product.selling) return { text: "On sale", problem: false };
  if (!product.on_sale) return { text: "Off sale", problem: true };
  if (product.price_basis === "unpriced")
    return { text: "Needs a price", problem: true };
  if (product.data_status !== "ready")
    return { text: dataNames[product.data_status], problem: true };
  if (heldBack(product))
    return { text: "Contents cannot be opened", problem: true };
  return { text: "Not released yet", problem: true };
}

export function ShopAdmin({
  me,
  onCounts,
}: {
  me: Me;
  /** Asks for Administration's counts again: a product priced no longer waits for a price. */
  onCounts?: () => void;
}) {
  const [view, setView] = useState<AdminView>();
  const [runs, setRuns] = useState<BoosterRun[]>([]);
  const [message, setMessage] = useState("");
  const [q, setQ] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [chosen, setChosen] = useState<string | null>(null);
  const [price, setPrice] = useState("");
  const [reference, setReference] = useState("");
  const [record, setRecord] = useState<PriceRecord[]>([]);
  const [rate, setRate] = useState<number>();
  const [reason, setReason] = useState("");
  const [editError, setEditError] = useState("");
  const [busy, setBusy] = useState(false);
  const gives = me.permissions.includes("economy.grant");

  const load = useCallback(async () => {
    const [shop, recent] = await Promise.all([
      client.GET("/api/v1/admin/shop"),
      client.GET("/api/v1/admin/shop/runs"),
    ]);
    if (shop.data) setView(shop.data);
    if (recent.data) setRuns(recent.data);
    const failed = [shop, recent].find((result) => !result.data);
    if (failed) setMessage(describe(failed.error));
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const rows = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return (view?.products ?? []).filter((product) => {
      const text =
        `${product.name} ${product.set_name} ${product.set_code} ${product.booster}`.toLowerCase();
      return (
        shownBy(product, show) && words.every((word) => text.includes(word))
      );
    });
  }, [view, q, show]);
  const product = view?.products.find((item) => item.id === chosen) ?? null;

  async function runNow() {
    const { data, error } = await client.POST("/api/v1/admin/shop/sync");
    setMessage(
      data
        ? "The booster data job is queued. The worker starts it within a minute; refresh to follow it."
        : describe(error),
    );
    if (data) void load();
  }

  const readRecord = useCallback(async (id: string) => {
    const { data } = await client.GET(
      "/api/v1/admin/shop/products/{product_id}/prices",
      { params: { path: { product_id: id } } },
    );
    setRecord(data ?? []);
  }, []);

  function edit(item: AdminProduct) {
    setChosen(item.id);
    setPrice(item.price > 0 ? String(item.price) : "");
    setReference("");
    setReason("");
    setEditError("");
    setRecord([]);
    void readRecord(item.id);
  }

  function replaced(item: AdminProduct) {
    setView((before) =>
      before
        ? {
            ...before,
            products: before.products.map((found) =>
              found.id === item.id ? item : found,
            ),
          }
        : before,
    );
  }

  async function change(kind: "price" | "rate" | "sale") {
    if (!product || busy) return;
    const why = reason.trim();
    if (why.length < 3 || why.length > 200)
      return setEditError("Give a reason of 3 to 200 characters.");
    let value: number | null = null;
    if (kind === "price") {
      value = Number(price.replace(/,/g, ""));
      if (!Number.isInteger(value) || value < 1 || value > 10_000_000_000)
        return setEditError("A price is a whole number of tokens, at least 1.");
    }
    // A value in US dollars of the administrator's own, such as the maker's suggested price.
    let usd: number | null = null;
    if (kind !== "sale" && reference.trim()) {
      usd = Number(reference.replace(/[$,\s]/g, ""));
      if (!Number.isFinite(usd) || usd <= 0 || usd > 10_000_000)
        return setEditError(
          "A value in US dollars is a number above 0, such as 6.99.",
        );
    }
    if (
      kind === "rate" &&
      usd === null &&
      product.usd === null &&
      product.price_usd === null
    )
      return setEditError(
        "This product has no market value: give a value in US dollars, or a price in tokens.",
      );
    setBusy(true);
    setEditError("");
    try {
      const path = { params: { path: { product_id: product.id } } };
      const result =
        kind === "sale"
          ? await client.PUT("/api/v1/admin/shop/products/{product_id}/sale", {
              ...path,
              body: { on_sale: !product.on_sale, reason: why },
            })
          : await client.PUT("/api/v1/admin/shop/products/{product_id}/price", {
              ...path,
              body: { tokens: value, reference_usd: usd, reason: why },
            });
      if (!result.data) return setEditError(describe(result.error));
      replaced(result.data);
      setReason("");
      setReference("");
      setPrice(result.data.price > 0 ? String(result.data.price) : "");
      if (kind !== "sale") void readRecord(result.data.id);
      onCounts?.();
      setMessage(
        kind === "sale"
          ? `${result.data.name} is ${result.data.on_sale ? "back on sale" : "off sale"}.`
          : `${result.data.name} now costs ${costs(result.data)} (${basisNames[result.data.price_basis]}).`,
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className={account.panel} aria-labelledby="booster-data-title">
        <h2 id="booster-data-title">Booster data</h2>
        <p className={account.fine}>
          Pull ratios come from MTGJSON's set files (MIT licence), read weekly
          and when asked. A product is sold only when every card in its booster
          is in the catalog.
          {view &&
            ` Last run: ${view.last_run ? `${when(view.last_run.started_at)} · ${runNames[view.last_run.status] ?? view.last_run.status}` : "never"} · next scheduled run ${when(view.next_run_at)}.`}
          {view && !view.enabled && " The job is turned off (CD_CATALOG_DIR)."}
        </p>
        <div className={account.actions}>
          <button className={shell.primary} onClick={() => void runNow()}>
            Run the booster data job now
          </button>
          <button className={account.secondary} onClick={() => void load()}>
            Refresh
          </button>
        </div>
        <p role="status" className={account.fine}>
          {message}
        </p>
        <div className={account.tableWrap}>
          <table
            className={account.audit}
            aria-label="Recent booster data runs"
          >
            <thead>
              <tr>
                <th scope="col">Started</th>
                <th scope="col">By</th>
                <th scope="col">Result</th>
                <th scope="col">Took</th>
                <th scope="col">Details</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id}>
                  <td>{when(run.started_at)}</td>
                  <td>{run.trigger === "manual" ? "Run now" : "Schedule"}</td>
                  <td>{runNames[run.status] ?? run.status}</td>
                  <td>{took(run)}</td>
                  <td>{runDetails(run)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <Pricing onRate={setRate} onRecalculated={() => void load()} />

      <section className={account.panel} aria-labelledby="price-list-title">
        <h2 id="price-list-title">The price list</h2>
        <p className={account.fine}>
          Each product's static price in tokens, beside its market value
          {view?.prices_as_of ? ` (read on ${view.prices_as_of})` : ""}, the
          value its price was worked out from, and what it would cost at the
          rate now. The market value is for information: it changes no price. A
          product with no price is not sold until it is given one. Every change
          needs a reason, is audited, and is added to the product's price
          record.
        </p>
        <div className={styles.adminFilters}>
          <label className={account.field}>
            <span>Search by name, set or code</span>
            <input
              type="search"
              value={q}
              maxLength={80}
              onChange={(event) => setQ(event.target.value)}
            />
          </label>
          <label className={account.field}>
            <span>Show</span>
            <select
              value={show}
              onChange={(event) => setShow(event.target.value as Show)}
            >
              {(Object.keys(shows) as Show[]).map((key) => (
                <option key={key} value={key}>
                  {shows[key]}
                </option>
              ))}
            </select>
          </label>
        </div>
        {product && (
          <div
            className={styles.editor}
            role="region"
            aria-label={`${product.name}: price and sale`}
          >
            <h3>{product.name}</h3>
            <dl className={styles.priceFacts}>
              <div>
                <dt>Product name</dt>
                <dd>{product.name}</dd>
              </div>
              <div>
                <dt>Set code</dt>
                <dd>{product.set_code}</dd>
              </div>
              <div>
                <dt>Product type</dt>
                <dd>{productKind(product)}</dd>
              </div>
              <div>
                <dt>Release date</dt>
                <dd>{product.released ?? "—"}</dd>
              </div>
              <div>
                <dt>Current market value</dt>
                <dd>
                  {product.usd !== null
                    ? `${dollars(product.usd)} (${product.usd_method ?? "—"})`
                    : "None"}
                  {product.usd_source && (
                    <>
                      {" · "}
                      <a
                        href={product.usd_source}
                        target="_blank"
                        rel="noreferrer"
                      >
                        source
                      </a>
                    </>
                  )}
                </dd>
              </div>
              <div>
                <dt>Pricing reference value</dt>
                <dd>
                  {product.price_usd !== null
                    ? dollars(product.price_usd)
                    : "None"}
                </dd>
              </div>
              <div>
                <dt>Static token price</dt>
                <dd>
                  {costs(product)}{" "}
                  <small>({basisNames[product.price_basis]})</small>
                </dd>
              </div>
              <div>
                <dt>Calculated token price at the current rate</dt>
                <dd>
                  {product.calculated_price !== null
                    ? tokens(product.calculated_price)
                    : "—"}
                </dd>
              </div>
              <div>
                <dt>Pricing mode</dt>
                <dd>Static</dd>
              </div>
              <div>
                <dt>Last price modification</dt>
                <dd>{when(product.priced_at)}</dd>
              </div>
              <div>
                <dt>Modified by</dt>
                <dd>
                  {product.priced_at
                    ? (product.priced_by ?? "The system")
                    : "—"}
                </dd>
              </div>
            </dl>
            <p className={account.fine}>
              {product.set_name}, MTGJSON booster “{product.booster}”
              {product.price_reason && ` · price: “${product.price_reason}”`}
              {product.sale_reason && ` · sale: “${product.sale_reason}”`}
              {` · booster data: ${dataNames[product.data_status]}`}
              {product.collation_revision !== null &&
                `, revision ${product.collation_revision} (MTGJSON ${product.mtgjson_version ?? "—"})`}
            </p>
            {product.unresolved_count > 0 && (
              <div className={styles.unresolved}>
                <p>
                  {product.unresolved_count} cards in its booster are not in the
                  catalog
                  {product.unresolved.length < product.unresolved_count
                    ? `; the first ${product.unresolved.length}`
                    : ""}
                  :
                </p>
                <ul aria-label="Cards not in the catalog">
                  {product.unresolved.map((card, index) => (
                    <li key={index}>
                      {card.name ?? "A card MTGJSON does not name"} (sheet{" "}
                      {card.sheet}, Scryfall {card.scryfall_id ?? "—"})
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <form
              onSubmit={(event: FormEvent) => {
                event.preventDefault();
                void change("price");
              }}
            >
              <label className={account.field}>
                <span>Static price in tokens</span>
                <input
                  inputMode="numeric"
                  value={price}
                  onChange={(event) => setPrice(event.target.value)}
                />
              </label>
              {product.kind !== "lands" && (
                <label className={account.field}>
                  <span>
                    A value in US dollars of your own (optional), such as the
                    maker's suggested price
                  </span>
                  <input
                    inputMode="decimal"
                    value={reference}
                    onChange={(event) => setReference(event.target.value)}
                  />
                </label>
              )}
              <label className={account.field}>
                <span>Reason (kept in the audit trail)</span>
                <input
                  value={reason}
                  maxLength={200}
                  onChange={(event) => setReason(event.target.value)}
                />
              </label>
              {editError && (
                <p className={account.error} role="alert">
                  {editError}
                </p>
              )}
              <div className={account.actions}>
                <button type="submit" className={shell.primary} disabled={busy}>
                  Save the price
                </button>
                {product.kind !== "lands" && (
                  <button
                    type="button"
                    className={account.secondary}
                    disabled={busy}
                    onClick={() => void change("rate")}
                  >
                    {rate
                      ? `Recalculate at ${tokens(rate)} a dollar`
                      : "Recalculate at the rate"}
                  </button>
                )}
                <button
                  type="button"
                  className={
                    product.on_sale ? account.danger : account.secondary
                  }
                  disabled={busy}
                  onClick={() => void change("sale")}
                >
                  {product.on_sale ? "Take off sale" : "Put back on sale"}
                </button>
                <button
                  type="button"
                  className={account.secondary}
                  onClick={() => setChosen(null)}
                >
                  Close
                </button>
              </div>
            </form>
            {record.length > 0 && (
              <div className={account.tableWrap}>
                <table
                  className={account.audit}
                  aria-label={`${product.name}: price record`}
                >
                  <thead>
                    <tr>
                      <th scope="col">Changed</th>
                      <th scope="col">Was</th>
                      <th scope="col">Became</th>
                      <th scope="col">From</th>
                      <th scope="col">Why</th>
                    </tr>
                  </thead>
                  <tbody>
                    {record.map((line, index) => (
                      <tr key={index}>
                        <td>{changedBy(line.changed_at, line.changed_by)}</td>
                        <td>{line.old_price ? tokens(line.old_price) : "—"}</td>
                        <td>{line.new_price ? tokens(line.new_price) : "—"}</td>
                        <td>
                          {line.reference_usd !== null &&
                          line.tokens_per_usd !== null
                            ? `${dollars(line.reference_usd)} at ${line.tokens_per_usd.toLocaleString("en-US")}`
                            : basisNames[line.basis]}
                        </td>
                        <td>{line.reason ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
        <p className={account.fine} aria-live="polite">
          {view
            ? `${rows.length} of ${view.products.length} products.`
            : "Loading…"}
        </p>
        <div className={account.tableWrap}>
          <table className={account.audit} aria-label="Products and prices">
            <thead>
              <tr>
                <th scope="col">Product</th>
                <th scope="col">Type</th>
                <th scope="col">Released</th>
                <th scope="col">Static price</th>
                <th scope="col">Market value</th>
                <th scope="col">Reference</th>
                <th scope="col">At the rate</th>
                <th scope="col">Price changed</th>
                <th scope="col">Status</th>
                <th scope="col">
                  <span className={styles.hidden}>Change</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => {
                const status = statusOf(item);
                return (
                  <tr key={item.id}>
                    <td>
                      {item.name} <small>({item.set_code})</small>
                    </td>
                    <td>{productKind(item)}</td>
                    <td>{item.released ?? "—"}</td>
                    <td>
                      {costs(item)}
                      {item.price_basis !== "rate" && (
                        <small> · {basisNames[item.price_basis]}</small>
                      )}
                    </td>
                    <td>{item.usd !== null ? dollars(item.usd) : "—"}</td>
                    <td>
                      {item.price_usd !== null ? dollars(item.price_usd) : "—"}
                    </td>
                    <td>
                      {item.calculated_price !== null
                        ? tokens(item.calculated_price)
                        : "—"}
                    </td>
                    <td>{changedBy(item.priced_at, item.priced_by)}</td>
                    <td>
                      <span
                        className={styles.status}
                        data-status={status.problem ? "problem" : "selling"}
                      >
                        {status.text}
                        {item.unresolved_count > 0 &&
                          ` (${item.unresolved_count})`}
                      </span>
                    </td>
                    <td>
                      <button
                        type="button"
                        className={account.secondary}
                        aria-label={`Change ${item.name}`}
                        onClick={() => edit(item)}
                      >
                        Change
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {gives && view && <GivePacks me={me} products={view.products} />}
    </>
  );
}

/** SysOp gives unopened packs to any account, its own included, with a reason (audited). */
function GivePacks({ me, products }: { me: Me; products: AdminProduct[] }) {
  const openable = products.filter((item) => item.collation_revision !== null);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<AdminUser[]>([]);
  const [target, setTarget] = useState<{ id: string; label: string } | null>(
    null,
  );
  const [productId, setProductId] = useState("");
  const [count, setCount] = useState("1");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  // The key of the grant last sent and what it asked for: sent again unchanged (a retry after
  // a lost answer), it grants once; anything else is a new grant with a new key.
  const pending = useRef<{ key: string; asked: string } | null>(null);

  useEffect(() => {
    const term = q.trim();
    if (!term) return setFound([]);
    let active = true;
    void client
      .GET("/api/v1/admin/users", { params: { query: { q: term, limit: 8 } } })
      .then(({ data }) => active && data && setFound(data.items));
    return () => {
      active = false;
    };
  }, [q]);

  async function give(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const amount = Number(count);
    if (!target) return setError("Choose an account first.");
    if (!productId) return setError("Choose a product.");
    if (!Number.isInteger(amount) || amount < 1 || amount > 100)
      return setError("Give 1 to 100 packs at a time.");
    const why = reason.trim();
    if (why.length < 3 || why.length > 200)
      return setError("Give a reason of 3 to 200 characters.");
    setBusy(true);
    setError("");
    setDone("");
    const asked = JSON.stringify([target.id, productId, amount, why]);
    if (pending.current?.asked !== asked)
      pending.current = { key: purchaseKey(), asked };
    try {
      const { data, error: refused } = await client.POST(
        "/api/v1/admin/users/{user_id}/packs",
        {
          params: { path: { user_id: target.id } },
          body: {
            product: productId,
            count: amount,
            reason: why,
            key: pending.current.key,
          },
        },
      );
      if (!data) return setError(describe(refused));
      pending.current = null;
      const name = openable.find((item) => item.id === productId)?.name ?? "";
      setDone(
        `${target.label} received ${data.granted} ${name} ${data.granted === 1 ? "pack" : "packs"}.`,
      );
      setReason("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={account.panel} aria-labelledby="give-packs-title">
      <h2 id="give-packs-title">Give packs</h2>
      <p className={account.fine}>
        SysOp gives unopened packs to any account, its own included. Each gift
        needs a reason and is audited.
      </p>
      <form onSubmit={give}>
        <label className={account.field}>
          <span>Find an account by handle or name</span>
          <input
            type="search"
            value={q}
            maxLength={64}
            onChange={(event) => setQ(event.target.value)}
          />
        </label>
        <div className={account.actions} role="group" aria-label="Accounts">
          <button
            type="button"
            className={account.secondary}
            aria-pressed={target?.id === me.id}
            onClick={() => setTarget({ id: me.id, label: "Your account" })}
          >
            My own account
          </button>
          {found.map((user) => (
            <button
              key={user.id}
              type="button"
              className={account.secondary}
              aria-pressed={target?.id === user.id}
              onClick={() =>
                setTarget({
                  id: user.id,
                  label: user.handle ?? user.display_name,
                })
              }
            >
              {user.handle ?? user.display_name}
            </button>
          ))}
        </div>
        <p className={account.fine}>
          {target ? `Giving to: ${target.label}` : "No account chosen."}
        </p>
        <label className={account.field}>
          <span>Product</span>
          <select
            value={productId}
            onChange={(event) => setProductId(event.target.value)}
          >
            <option value="">Choose a product</option>
            {openable.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name} ({item.set_code})
              </option>
            ))}
          </select>
        </label>
        <label className={account.field}>
          <span>Packs (1 to 100)</span>
          <input
            inputMode="numeric"
            value={count}
            onChange={(event) => setCount(event.target.value)}
          />
        </label>
        <label className={account.field}>
          <span>Reason (kept in the audit trail)</span>
          <input
            value={reason}
            maxLength={200}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        {error && (
          <p className={account.error} role="alert">
            {error}
          </p>
        )}
        <p className={account.fine} role="status">
          {done}
        </p>
        <button type="submit" className={shell.primary} disabled={busy}>
          Give packs
        </button>
      </form>
    </section>
  );
}
