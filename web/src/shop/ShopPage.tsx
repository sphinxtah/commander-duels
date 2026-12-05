import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import { client, describe, type Me } from "../api";
import shell from "../App.module.css";
import { hudChanged } from "../shell/hud";
import { StarterBox, type DeckChoice } from "./DeckChoice";
import { DeckShelf } from "./DeckShelf";
import { Leng } from "./Leng";
import { PackArt } from "./PackArt";
import { OpeningWindow } from "./OpeningWindow";
import { PackOpening } from "./PackOpening";
import { WeeklySale } from "./WeeklySale";
import {
  byEra,
  filtered,
  kindLabels,
  productKind,
  kindsOf,
  landsLine,
  noFilters,
  type Shelf,
  priceToPay,
  purchaseKey,
  rarityLabels,
  shortDecks,
  sortLabels,
  tokens,
  yearsOf,
  type DeckOffer,
  type DeckPurchase,
  type Filters,
  type Opening,
  type OpeningSummary,
  type Product,
  type ShopView,
  type Sort,
} from "./shop";
import styles from "./shop.module.css";

// Leng's card shop (v0.4.0): booster packs from Alpha to the current set, bought with the tokens
// wins earn, and opened at Leng's counter. The server prices, sells and draws every pack; the page
// shows what it says and keeps one client key per purchase, so a retried request buys once. Since
// v0.4.2 a second tab sells the starter decks (DeckShelf). Since v0.4.3 every pack shows its
// picture (PackArt) on the shelves, among the packs held and in the history, Leng's counter is
// the owner's painting, and the counter shows the weekly sale (WeeklySale). Since v0.9.8 (the
// owner's request) a pack that is a deck asks, once its cards are revealed, whether to keep them
// together: a Starter Deck or a Tournament Pack as a Legacy deck, one of the ten starter decks,
// revealed as a pack is, as a Commander deck (DeckChoice).

/** A tab of the shop: one of the shelves the API counts (v1.0.2), or Leng's own ten starter
 * decks, which are the game's and not MTGJSON's. */
type Tab = Shelf | "starters";

/** A shelf's name as its tab says it, for a sentence ("Reading the Decks shelf…"). */
function shelfName(view: ShopView, shelf: Shelf): string {
  return view.shelves?.find((item) => item.id === shelf)?.name ?? shelf;
}

function day(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(`${value.slice(0, 10)}T12:00:00Z`).toLocaleDateString(
    "en-US",
    { year: "numeric", month: "short", day: "numeric" },
  );
}

/** A starter deck just bought, as the opening the reveal shows: the deck as its product. */
export function starterOpening(
  deck: DeckOffer,
  purchase: DeckPurchase,
): Opening {
  return {
    id: `starter-${deck.id}`,
    pack: `starter-${deck.id}`,
    product: {
      id: deck.id,
      set_code: "",
      set_name: deck.color_names,
      name: deck.title,
      kind: "starter",
      shelf: "deck",
      released: null,
      booster: "starter-deck",
      era: "play",
      art: null,
      symbol: null,
    },
    collation_revision: 0,
    mtgjson_version: "",
    opened_at: new Date().toISOString(),
    cards: purchase.cards ?? [],
    deck: null,
  };
}

/** The choices an opened deck offers (v0.9.8; every deck on the Decks tab since v1.0.6): one
for a deck, one per list for a product of several, each saved apart. */
function packChoices(opening: Opening): DeckChoice[] {
  const decks = opening.decks?.length
    ? opening.decks
    : opening.deck
      ? [opening.deck]
      : [];
  return decks.map((deck) => ({
    name: deck.name || undefined,
    cards: deck.cards,
    minimum: deck.minimum,
    format: deck.format,
    saved:
      deck.deck && deck.deck_title
        ? { id: deck.deck, title: deck.deck_title }
        : null,
    later:
      "You can still save the deck later: see its cards again under Packs you opened.",
    save: async () => {
      const { data, error } = await client.POST(
        "/api/v1/shop/openings/{opening_id}/deck",
        {
          // The list is named only for a product of several decks (v1.0.6).
          params: deck.list
            ? { path: { opening_id: opening.id }, query: { list: deck.list } }
            : { path: { opening_id: opening.id } },
        },
      );
      return data ? { id: data.deck, title: data.title } : describe(error);
    },
  }));
}

/** The choice a starter deck offers once bought: built into a Commander deck, or not. */
function starterChoice(deck: DeckOffer, purchase: DeckPurchase): DeckChoice {
  return {
    format: "commander",
    // A purchase repeated finds the deck an earlier one built.
    saved: purchase.deck ? { id: purchase.deck, title: deck.title } : null,
    later:
      "You can still build it later: on the Decks page, under House Starter Decks, choose Copy.",
    save: async () => {
      const { data, error } = await client.POST("/api/v1/decks", {
        body: {
          title: deck.title,
          format: "commander",
          notes: "",
          source: { kind: "starter", starter: deck.id },
          sandbox: false,
        },
      });
      return data ? { id: data.id, title: data.title } : describe(error);
    },
  };
}

function speech(view: ShopView | undefined): string {
  if (!view) return "Come in, come in. Let me light the lamp…";
  if (!view.products.length)
    return "My shelves are still being stocked. Come back once the booster data has been read.";
  const cheapest = Math.min(...view.products.map(priceToPay));
  if (view.balance < cheapest)
    return "Short of tokens? Win a few games, then come back and see what the packs hold.";
  return "Welcome, traveller. Every pack on these shelves holds what the real ones held, rare for rare.";
}

export function ShopPage({
  me,
  heading,
  onSetup,
}: {
  me: Me;
  heading: RefObject<HTMLHeadingElement | null>;
  /** Opens the setup wizard, where the two free starter decks are chosen. */
  onSetup: () => void;
}) {
  const [view, setView] = useState<ShopView>();
  const [shelf, setShelf] = useState<Tab>("pack");
  const [history, setHistory] = useState<OpeningSummary[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [filters, setFilters] = useState<Filters>(noFilters);
  const [buying, setBuying] = useState<Product | null>(null);
  const [buyError, setBuyError] = useState("");
  const [busy, setBusy] = useState(false);
  const [opening, setOpening] = useState<{
    opening: Opening;
    startOpen: boolean;
    /** A starter deck just bought (v0.9.8): its box tears open, and it asks to be built. */
    starter?: { deck: DeckOffer; choice: DeckChoice };
  } | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  // The purchase being confirmed keeps its key until it succeeds, so "Try again" buys once.
  const key = useRef("");

  // Leng sells thousands of products since v1.0.2, so one tab is read at a time. Until v1.0.4
  // the reading kept the first tab it was made for, so a tab could be chosen and its shelf never
  // came: `load` is made again for each tab, and the effect below reads the new one.
  const asked: Shelf = shelf === "starters" ? "pack" : shelf;
  // The shelf asked for last. An answer for another, overtaken by a later click, is dropped.
  const wanted = useRef<Shelf>(asked);
  useEffect(() => {
    wanted.current = asked;
  }, [asked]);
  const load = useCallback(async () => {
    const [shop, opened] = await Promise.all([
      client.GET("/api/v1/shop", { params: { query: { shelf: asked } } }),
      client.GET("/api/v1/shop/openings"),
    ]);
    if (wanted.current !== asked) return;
    if (shop.data) {
      setView(shop.data);
      setError("");
    } else setError(describe(shop.error));
    if (opened.data) setHistory(opened.data);
  }, [asked]);
  // Choosing the free starter decks (in the setup wizard, over this page) prices the others.
  useEffect(() => {
    void load();
  }, [load, me.onboarding]);
  // Moving to another tab reads its shelf; the filters start again, since they are its own.
  useEffect(() => {
    setFilters(noFilters);
  }, [asked]);
  useEffect(() => {
    if (buying) dialog.current?.showModal?.();
  }, [buying]);

  // The shelf on show is the one asked for: while another tab's answer is still on the page, its
  // products are not shown under this tab's name.
  const current = view && view.shelf === asked ? view : undefined;
  const products = useMemo(() => current?.products ?? [], [current]);
  const shown = useMemo(() => filtered(products, filters), [products, filters]);
  const groups = byEra(shown, view?.eras ?? [], filters.sort);
  const years = useMemo(() => yearsOf(products), [products]);
  const kinds = useMemo(() => kindsOf(products), [products]);
  const balance = view?.balance ?? 0;

  function choose(product: Product) {
    key.current = purchaseKey();
    setBuyError("");
    setBuying(product);
  }

  async function confirm() {
    if (!buying || busy) return;
    setBusy(true);
    setBuyError("");
    try {
      const { data, error: refused } = await client.POST(
        "/api/v1/shop/purchases",
        { body: { product: buying.id, key: key.current } },
      );
      if (!data) return setBuyError(describe(refused));
      hudChanged();
      setMessage(
        `You bought a ${buying.name} for ${tokens(data.tokens)}. It waits in your packs below.`,
      );
      dialog.current?.close();
      setBuying(null);
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function open(packId: string) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      const { data, error: refused } = await client.POST(
        "/api/v1/shop/packs/{pack_id}/open",
        { params: { path: { pack_id: packId } } },
      );
      if (!data) return setMessage(describe(refused));
      // An achievement for packs opened may have paid (v0.5.0).
      hudChanged();
      setOpening({ opening: data, startOpen: false });
      void load();
    } finally {
      setBusy(false);
    }
  }

  async function show(summary: OpeningSummary) {
    const { data, error: refused } = await client.GET(
      "/api/v1/shop/openings/{opening_id}",
      { params: { path: { opening_id: summary.id } } },
    );
    if (!data) return setMessage(describe(refused));
    setOpening({ opening: data, startOpen: true });
  }

  function update<K extends keyof Filters>(field: K, value: Filters[K]) {
    setFilters((before) => ({ ...before, [field]: value }));
  }

  const intro = (
    <>
      <span className={shell.eyebrow}>LENG'S CARD SHOP</span>
      <h1 ref={heading} tabIndex={-1}>
        Leng's card shop
      </h1>
    </>
  );

  // A pack opens in a window over the shop (v0.9.9): the shop stays where it was under it,
  // locked, and is there again, at the same place, when the window closes.
  function closeOpening() {
    setOpening(null);
    void load();
    // The browser gives the focus back to the button that opened the pack; when that pack was
    // the last of its kind the button is gone, and the page's title takes it.
    requestAnimationFrame(() => {
      const active = document.activeElement;
      if (!active || active === document.body)
        heading.current?.focus({ preventScroll: true });
    });
  }
  const next =
    opening &&
    view?.inventory.find(
      (item) => item.product.id === opening.opening.product.id,
    );
  const openingWindow = opening && (
    <OpeningWindow
      label={`${opening.opening.product.name}: your ${opening.starter ? "deck" : "pack"}`}
      onClose={closeOpening}
    >
      <PackOpening
        key={opening.opening.id}
        opening={opening.opening}
        startOpen={opening.startOpen}
        remaining={next ? next.count : 0}
        onAnother={next ? () => void open(next.next_pack) : undefined}
        deck={opening.starter?.choice}
        decks={opening.starter ? undefined : packChoices(opening.opening)}
        art={
          opening.starter ? (
            <StarterBox deck={opening.starter.deck} />
          ) : undefined
        }
        noun={opening.starter ? "deck" : "pack"}
        // The tutorial's tour waits for a pack, not a deck.
        tutorial={!opening.starter}
        onDone={closeOpening}
      />
    </OpeningWindow>
  );

  return (
    <>
      {intro}
      {openingWindow}
      <p className={shell.lead}>
        Tokens from your wins buy booster packs, from Revised to the current
        set. Each pack opens here at the counter, and its cards join your
        library for good.
      </p>
      <div className={styles.counter}>
        <Leng />
        <div className={styles.welcome}>
          <p className={styles.speech}>“{speech(view)}”</p>
          <div className={styles.balance}>
            <span>Your tokens</span>
            <strong>{view ? balance.toLocaleString("en-US") : "…"}</strong>
          </div>
          {/* The weekly sale (v0.4.3), where a note on earning tokens was. */}
          <WeeklySale
            sale={view?.sale}
            products={view?.sale_products ?? []}
            balance={balance}
            onBuy={choose}
          />
        </div>
      </div>
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
      <p className={styles.note} role="status">
        {message}
      </p>

      <div className={styles.tabs} role="tablist" aria-label="Leng sells">
        {(view?.shelves ?? []).map((item) => (
          <button
            key={item.id}
            role="tab"
            type="button"
            aria-selected={shelf === item.id}
            aria-label={item.name}
            onClick={() => setShelf(item.id)}
          >
            {item.name}{" "}
            <small aria-hidden="true">
              {item.count.toLocaleString("en-US")}
            </small>
          </button>
        ))}
        <button
          role="tab"
          type="button"
          aria-selected={shelf === "starters"}
          aria-label="House Starter Decks"
          onClick={() => setShelf("starters")}
        >
          House Starter Decks{" "}
          <small aria-hidden="true">{view?.decks?.length ?? 0}</small>
        </button>
      </div>

      {shelf === "starters" ? (
        <DeckShelf
          decks={view?.decks ?? []}
          free={view?.free_decks ?? false}
          balance={balance}
          onSetup={onSetup}
          onBought={async (deck, purchase) => {
            hudChanged();
            setMessage(
              `You bought ${deck.title} for ${tokens(purchase.tokens)}. Its cards are in your library.`,
            );
            // Its box tears open like a pack (v0.9.8), then asks whether to build the deck.
            setOpening({
              opening: starterOpening(deck, purchase),
              startOpen: false,
              starter: { deck, choice: starterChoice(deck, purchase) },
            });
            await load();
          }}
        />
      ) : (
        <>
          <section className={styles.section} aria-labelledby="packs-title">
            <h2 id="packs-title">Your packs</h2>
            {view && view.inventory.length === 0 ? (
              <p className={styles.note}>
                No unopened packs. Packs you buy wait here until you open them.
              </p>
            ) : (
              <ul className={styles.inventory} aria-label="Unopened packs">
                {view?.inventory.map((item) => (
                  <li key={item.product.id} aria-label={item.product.name}>
                    <PackArt
                      product={item.product}
                      height={4.5}
                      className={styles.itemArt}
                    />
                    <div className={styles.itemText}>
                      <strong>{item.product.name}</strong>{" "}
                      <span>
                        × {item.count} · {productKind(item.product)}
                      </span>
                    </div>
                    {item.openable ? (
                      <button
                        type="button"
                        className={shell.primary}
                        disabled={busy}
                        aria-label={`Open a pack of ${item.product.name}`}
                        data-tour="open-pack"
                        onClick={() => void open(item.next_pack)}
                      >
                        Open a pack
                      </button>
                    ) : (
                      <span>Its booster data has not been read yet.</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className={styles.section} aria-labelledby="shelves-title">
            <h2 id="shelves-title">On the shelves</h2>
            <div className={styles.filters}>
              <label className={styles.field}>
                <span>Search by set name or code</span>
                <input
                  type="search"
                  value={filters.q}
                  maxLength={80}
                  onChange={(event) => update("q", event.target.value)}
                />
              </label>
              <label className={styles.field}>
                <span>Year</span>
                <select
                  value={filters.year}
                  onChange={(event) => update("year", event.target.value)}
                >
                  <option value="">Any year</option>
                  {years.map((year) => (
                    <option key={year} value={String(year)}>
                      {year}
                    </option>
                  ))}
                </select>
              </label>
              <label className={styles.field}>
                <span>Booster type</span>
                <select
                  value={filters.kind}
                  onChange={(event) =>
                    update("kind", event.target.value as Filters["kind"])
                  }
                >
                  <option value="">Any type</option>
                  {kinds.map((kind) => (
                    <option key={kind} value={kind}>
                      {kindLabels[kind]}
                    </option>
                  ))}
                </select>
              </label>
              <label className={styles.field}>
                <span>Sort</span>
                <select
                  value={filters.sort}
                  onChange={(event) =>
                    update("sort", event.target.value as Sort)
                  }
                >
                  {(Object.keys(sortLabels) as Sort[]).map((sort) => (
                    <option key={sort} value={sort}>
                      {sortLabels[sort]}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <p className={styles.note} aria-live="polite">
              {!view
                ? "Loading the shelves…"
                : !current
                  ? `Reading the ${shelfName(view, asked)} shelf…`
                  : `${shown.length} of ${products.length} ${products.length === 1 ? "product" : "products"} for sale.`}
            </p>
            {groups.map(({ era, products: group }) => (
              <section
                key={era?.id ?? "all"}
                className={styles.era}
                aria-label={era ? era.name : "Every product"}
              >
                {era && (
                  <h3>
                    {era.name} <small>since {era.since.slice(0, 4)}</small>
                  </h3>
                )}
                <ul className={styles.products}>
                  {group.map((product) => {
                    const price = priceToPay(product);
                    const short = price - balance;
                    // Sold out (v0.8.9): its set's print run is spent. Locked, with a banner.
                    const gone = product.sold_out ?? false;
                    return (
                      <li
                        key={product.id}
                        className={styles.product}
                        aria-label={
                          gone ? `${product.name}, sold out` : product.name
                        }
                        data-sold-out={gone || undefined}
                      >
                        <div className={styles.productArt}>
                          <PackArt product={product} height={9} />
                          {gone && (
                            <span className={styles.soldOut} aria-hidden="true">
                              Sold out
                            </span>
                          )}
                        </div>
                        <header>
                          <strong>{product.name}</strong>
                          <span className={styles.code}>
                            {product.set_code}
                          </span>
                        </header>
                        <p>
                          {product.kind === "lands"
                            ? landsLine(product)
                            : `${product.set_name} · ${day(product.released)}`}
                        </p>
                        <p>
                          {productKind(product)}
                          {product.pack_size
                            ? ` · ${product.pack_size} cards`
                            : ""}
                        </p>
                        {/* A box, a bundle or a case is opened out as it is bought (v1.0.2). */}
                        {(product.holds?.length ?? 0) > 0 && (
                          <p className={styles.note}>
                            Holds{" "}
                            {(product.holds ?? [])
                              .map(
                                (item) =>
                                  `${item.count.toLocaleString("en-US")} × ${item.name}`,
                              )
                              .join(", ")}
                            .
                          </p>
                        )}
                        {/* A fixed deck whose cards the engine cannot all play yet (v1.0.2):
                            the cards are still yours, and it cannot start a game. */}
                        {product.unplayable_count > 0 && (
                          <p className={styles.note} data-unplayable="true">
                            {product.unplayable_count.toLocaleString("en-US")}{" "}
                            {product.unplayable_count === 1 ? "card" : "cards"}{" "}
                            the game cannot play yet. The cards are yours; the
                            deck cannot start a game until they are supported.
                          </p>
                        )}
                        {/* A deck short of its format's least (v1.0.6, the owner's
                            request): said before it is bought. */}
                        {shortDecks(product) && (
                          <p
                            className={`${styles.note} ${styles.deckShort}`}
                            data-short-deck="true"
                          >
                            {shortDecks(product)}
                          </p>
                        )}
                        <div className={styles.price}>
                          {product.sale_price != null ? (
                            <span className={styles.salePrice}>
                              <s aria-label={`was ${tokens(product.price)}`}>
                                {tokens(product.price)}
                              </s>{" "}
                              <b>{tokens(price)}</b>{" "}
                              <span className={styles.saleTag}>
                                Weekly sale
                              </span>
                            </span>
                          ) : (
                            <b>{tokens(product.price)}</b>
                          )}
                          <button
                            type="button"
                            className={styles.secondary}
                            aria-disabled={gone || short > 0}
                            title={
                              gone
                                ? "Sold out: its print run is spent."
                                : short > 0
                                  ? `You need ${tokens(short)} more.`
                                  : undefined
                            }
                            aria-label={`Buy ${product.name}`}
                            data-tour={gone || short > 0 ? undefined : "buy"}
                            onClick={() =>
                              !gone && short <= 0 && choose(product)
                            }
                          >
                            {gone ? "Sold out" : "Buy"}
                          </button>
                        </div>
                        {gone ? (
                          <p className={styles.note}>
                            Every pack its print run held has been sold.
                          </p>
                        ) : (
                          short > 0 && (
                            <p className={styles.note}>
                              You need {tokens(short)} more.
                            </p>
                          )
                        )}
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
          </section>

          <section className={styles.section} aria-labelledby="history-title">
            <h2 id="history-title">Packs you opened</h2>
            {history.length === 0 ? (
              <p className={styles.note}>None yet.</p>
            ) : (
              <ul className={styles.history} aria-label="Packs you opened">
                {history.map((item) => (
                  <li key={item.id}>
                    <PackArt
                      product={item.product}
                      height={3.75}
                      className={styles.itemArt}
                    />
                    <div className={styles.itemText}>
                      <strong>{item.product.name}</strong>{" "}
                      <span>
                        {new Date(item.opened_at).toLocaleString("en-US", {
                          dateStyle: "medium",
                          timeStyle: "short",
                        })}{" "}
                        · {item.cards} cards · {item.new_cards} new · best:{" "}
                        {rarityLabels[item.best] ?? item.best}
                        {item.foils ? ` · ${item.foils} foil` : ""}
                      </span>
                    </div>
                    <button
                      type="button"
                      className={styles.secondary}
                      aria-label={`See its cards: the ${item.product.name} opened ${day(item.opened_at)}`}
                      onClick={() => void show(item)}
                    >
                      See its cards
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className={styles.section} aria-labelledby="about-title">
            <h2 id="about-title">About the packs</h2>
            <div className={styles.about}>
              <p>
                Pull ratios follow{" "}
                <a href="https://mtgjson.com" target="_blank" rel="noreferrer">
                  MTGJSON
                </a>
                's booster data (MIT licence)
                {view?.data.mtgjson_version
                  ? `, version ${view.data.mtgjson_version}`
                  : ""}
                : each pack is drawn from its set's own booster layouts and
                print sheets, slot by slot, foils included. They describe real
                packs as well as the community has recorded them, not a promise
                of any retail product's odds.
              </p>
              <p>
                Prices are fixed. Each was set once from what the real sealed
                pack sells for, the same way for every pack, and changes only
                when the shop's staff change it: it does not move with the
                market. Tokens are play money: wins earn them, and they cannot
                be bought, sold or cashed out. A card printed in a known number
                of copies, such as Alpha's and Beta's, is never dealt more often
                than it was printed.
              </p>
            </div>
          </section>
        </>
      )}

      <dialog
        ref={dialog}
        className={styles.dialog}
        aria-labelledby="buy-title"
        onClose={() => setBuying(null)}
      >
        {buying && (
          <>
            <h2 id="buy-title">Buy a {buying.name}?</h2>
            <p>
              It costs {tokens(priceToPay(buying))}
              {buying.sale_price != null &&
                ` in this week's sale (${tokens(buying.price)} otherwise)`}
              . You have {tokens(balance)}, and will have{" "}
              {tokens(balance - priceToPay(buying))} left.
            </p>
            {buyError && (
              <p className={styles.error} role="alert">
                {buyError}
              </p>
            )}
            <div className={styles.actions}>
              <button
                type="button"
                className={shell.primary}
                disabled={busy}
                onClick={() => void confirm()}
              >
                {buyError
                  ? "Try again"
                  : `Buy for ${tokens(priceToPay(buying))}`}
              </button>
              <button
                type="button"
                className={styles.secondary}
                onClick={() => dialog.current?.close()}
              >
                Cancel
              </button>
            </div>
          </>
        )}
      </dialog>
    </>
  );
}
