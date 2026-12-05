import {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type RefObject,
} from "react";
import { client, describe, type Me } from "../api";
import { formatLabels } from "../catalog/catalog";
import { useWorkflow } from "../app/rollout";
import { BorrowedDecks, LendDialog, LoanLine } from "./DeckLoans";
import { DeckFilterBar, Organizer, ShelfLine } from "./DeckShelves";
import { GuidedDialog } from "./GuidedDialog";
import { ImportDialog } from "./ImportDialog";
import { LockIcon, NeedsTags } from "./ProblemList";
import {
  type DeckEntry,
  type DeckFormat,
  type DeckSummary,
  type StarterDeck,
} from "./decks";
import {
  NO_FILTERS,
  filtering,
  foldersOf,
  shownDecks,
  type DeckFilters,
  type Organize,
} from "./workshop";
import { DECK_LENDING, loanOf, useLoans } from "./loans";
import { SandboxDialog } from "./SandboxDialog";
import {
  convertDeck,
  NOTHING_EARNED,
  SANDBOX,
  SANDBOX_DECK_WORDS,
} from "./sandbox";
import styles from "./decks.module.css";

// Since v1.0.0 (the deck workshop, docs/decks.md) the list has a filter bar (a search, a
// folder, tags, an order) and a batch organizer: several decks ticked are filed in one request,
// all of them or none (DeckShelves.tsx); and each deck leads to its Workshop page.

type View = "active" | "archived" | "trash";
type DeckState = "playable" | "sandbox" | "locked" | "legal" | "draft";

const stateWords: Record<DeckState, string> = {
  playable: "Ready to play",
  sandbox: "Ready for the sandbox",
  locked: "Needs cards you don't own",
  legal: "Legal, not playable yet",
  draft: "Draft",
};

/** The copies a deck switched to the editions its owner's library holds (v0.5.0), in words. */
function switchedWords(
  switched: NonNullable<DeckSummary["switched_editions"]>,
): string {
  const copies = switched.reduce((sum, item) => sum + item.quantity, 0);
  return `${copies} ${copies === 1 ? "copy" : "copies"} switched to your editions`;
}

/** A deck's state in the list, with a padlock when the player's library holds it back. */
function StateBadge({ state }: { state: DeckState }) {
  return (
    <span className={styles.badge} data-state={state}>
      {state === "locked" && <LockIcon />}
      {stateWords[state]}
    </span>
  );
}

export function IdentityPips({ identity }: { identity: string }) {
  if (!identity)
    return (
      <span className={styles.pips} aria-label="Colorless">
        ◇
      </span>
    );
  return (
    <span
      className={styles.pips}
      aria-label={`Colors ${identity.split("").join(" ")}`}
    >
      {identity.split("").map((color) => (
        <span key={color} data-color={color} aria-hidden="true">
          {color}
        </span>
      ))}
    </span>
  );
}

export function DecksPage({
  me,
  heading,
}: {
  me: Me | null | undefined;
  heading: RefObject<HTMLHeadingElement | null>;
}) {
  if (me === undefined) return null;
  if (!me || me.status !== "active" || !me.permissions.includes("decks.edit"))
    return (
      <>
        <h1 ref={heading} tabIndex={-1}>
          A strategy to call your own.
        </h1>
        <p className={styles.lead}>
          {me
            ? "Your account is waiting for approval."
            : "Sign in to build and save decks."}
        </p>
        {!me && (
          <a className={styles.primary} href="#profile">
            Sign in
          </a>
        )}
      </>
    );
  return (
    <Decks
      heading={heading}
      library={!me.permissions.includes("library.unlimited")}
    />
  );
}

/** Creates a deck and opens it. */
export async function createDeck(body: {
  title: string;
  format: DeckFormat;
  /** A sandbox deck (v1.0.0), where the sandbox is open to the account. */
  sandbox?: boolean;
  entries?: DeckEntry[];
  source?: {
    kind: "empty" | "starter" | "duplicate" | "imported" | "guided";
    starter?: string;
    deck_id?: string;
  };
}): Promise<string | undefined> {
  const { data, error } = await client.POST("/api/v1/decks", {
    body: {
      entries: [],
      notes: "",
      source: { kind: "empty" },
      ...body,
    } as never,
  });
  if (data) {
    window.location.hash = `#deck/${data.id}`;
    return undefined;
  }
  return describe(error);
}

function Decks({
  heading,
  library,
}: {
  heading: RefObject<HTMLHeadingElement | null>;
  /** The account builds from a library of its own (v0.3.1), not the whole catalog. */
  library: boolean;
}) {
  const [view, setView] = useState<View>("active");
  const [decks, setDecks] = useState<DeckSummary[]>();
  const [starters, setStarters] = useState<StarterDeck[]>([]);
  const [message, setMessage] = useState("");
  const [title, setTitle] = useState("");
  const [format, setFormat] = useState<DeckFormat>("commander");
  const create = useRef<HTMLDialogElement>(null);
  const [importing, setImporting] = useState(false);
  const [guiding, setGuiding] = useState(false);
  const deleting = useRef<HTMLDialogElement>(null);
  const [doomed, setDoomed] = useState<DeckSummary | null>(null);
  // Deleting from the trash for good (v0.9.3): one deck, or the whole trash.
  const purging = useRef<HTMLDialogElement>(null);
  const [purged, setPurged] = useState<DeckSummary | "all" | null>(null);
  const lists = useRef(0);
  // The shelves (v1.0.0): what the list is narrowed to, and the decks ticked for the organizer
  // (null while none are being chosen).
  const [filters, setFilters] = useState<DeckFilters>(NO_FILTERS);
  const [chosen, setChosen] = useState<string[] | null>(null);
  const [organizing, setOrganizing] = useState(false);
  const [organizeError, setOrganizeError] = useState("");
  // Friend deck lending (v1.0.0), where it is open to the account: a deck is lent from its
  // row, and the decks lent to the account are listed under its own.
  const lending = useWorkflow(DECK_LENDING);
  const book = useLoans(lending);
  const [lent, setLent] = useState<DeckSummary | null>(null);
  // The sandbox (v1.0.0), where it is open to the account: sandbox decks are made here, listed
  // apart, played from their own Sandbox button, and made normal decks once their cards are owned.
  const sandbox = useWorkflow(SANDBOX);
  const [sandboxNew, setSandboxNew] = useState(false);
  const [played, setPlayed] = useState<DeckSummary | null>(null);

  const refresh = useCallback(async () => {
    // Only the newest list may show: an older answer landing last (the list asked for after
    // an archive, once the player has moved to another tab) would put the wrong decks under it.
    const ticket = ++lists.current;
    const { data } = await client.GET("/api/v1/decks", {
      params: { query: { view } },
    });
    if (ticket === lists.current) setDecks(data ?? []);
  }, [view]);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  // An action's answer may land after the player moved to another tab; the list it asks for
  // then must be that tab's, so it reaches the refresh of the render on screen, not its own.
  const latestRefresh = useRef(refresh);
  useLayoutEffect(() => {
    latestRefresh.current = refresh;
  });
  useEffect(() => {
    void client
      .GET("/api/v1/decks/starters")
      .then(({ data }) => data && setStarters(data));
  }, []);

  async function act(
    deck: DeckSummary,
    action: "archive" | "unarchive" | "restore" | "delete" | "duplicate",
  ) {
    setMessage("");
    const path = { params: { path: { deck_id: deck.id } } };
    if (action === "duplicate") {
      const failure = await createDeck({
        title: `${deck.title.slice(0, 73)} (copy)`,
        format: deck.format,
        source: { kind: "duplicate", deck_id: deck.id },
      });
      if (failure) setMessage(failure);
      return;
    }
    const result =
      action === "delete"
        ? await client.DELETE("/api/v1/decks/{deck_id}", path)
        : action === "archive"
          ? await client.POST("/api/v1/decks/{deck_id}/archive", path)
          : action === "unarchive"
            ? await client.POST("/api/v1/decks/{deck_id}/unarchive", path)
            : await client.POST("/api/v1/decks/{deck_id}/restore", path);
    if (result.error) setMessage(describe(result.error));
    else
      setMessage(
        {
          delete: `${deck.title} is in the trash. Restore it from there.`,
          archive: `${deck.title} is archived.`,
          unarchive: `${deck.title} is back with your decks.`,
          restore: `${deck.title} is restored.`,
        }[action],
      );
    void latestRefresh.current();
  }

  async function purge(target: DeckSummary | "all") {
    setMessage("");
    if (target === "all") {
      const { data, error } = await client.POST("/api/v1/decks/trash/empty");
      if (error) setMessage(describe(error));
      else if (data && decks && data.purged < decks.length)
        setMessage(
          `${data.purged} ${data.purged === 1 ? "deck was" : "decks were"} deleted for good. The rest are chosen at a table or in a queue.`,
        );
      else setMessage("The trash is empty.");
    } else {
      const { error } = await client.DELETE("/api/v1/decks/{deck_id}/forever", {
        params: { path: { deck_id: target.id } },
      });
      setMessage(
        error ? describe(error) : `${target.title} is deleted for good.`,
      );
    }
    void latestRefresh.current();
  }

  /** Files the decks ticked: all of them, or none and the reason. */
  async function organize(request: Organize) {
    setOrganizing(true);
    setOrganizeError("");
    setMessage("");
    const { data, error } = await client
      .POST("/api/v1/decks/organize", { body: request })
      .catch(() => ({ data: undefined, error: undefined }));
    setOrganizing(false);
    if (!data) return setOrganizeError(describe(error));
    const count = request.deck_ids.length;
    setMessage(`${count} ${count === 1 ? "deck" : "decks"} organized.`);
    setChosen(null);
    void latestRefresh.current();
  }

  // The decks the filters leave; the trash is listed whole.
  const shelved = view !== "trash";
  const shown = decks && shelved ? shownDecks(decks, filters) : decks;
  const ticked = (decks ?? []).filter((deck) => chosen?.includes(deck.id));

  async function submit(event: FormEvent) {
    event.preventDefault();
    const failure = await createDeck({
      title: title.trim() || (sandboxNew ? "New sandbox deck" : "New deck"),
      format,
      ...(sandboxNew ? { sandbox: true } : {}),
    });
    if (failure) setMessage(failure);
  }

  async function convert(deck: DeckSummary) {
    const failure = await convertDeck(deck.id);
    setMessage(
      failure ??
        `${deck.title} is a normal deck now: it is played wherever your decks are, and its games count.`,
    );
    if (!failure) void latestRefresh.current();
  }

  // The list in its parts: the account's decks, then its sandbox decks, apart.
  const parts = [
    { sandbox: false, decks: (shown ?? []).filter((deck) => !deck.sandbox) },
    { sandbox: true, decks: (shown ?? []).filter((deck) => deck.sandbox) },
  ].filter((part) => !part.sandbox || part.decks.length > 0);

  return (
    <>
      <span className={styles.eyebrow}>YOUR DECKS</span>
      <h1 ref={heading} tabIndex={-1}>
        A strategy to call your own.
      </h1>
      <p className={styles.lead}>
        {library ? (
          <>
            Build Commander and Legacy decks from your card library (see it
            under <a href="#cards">Cards</a>, My library), check them against
            the format's rules, and take them to the practice table.
          </>
        ) : (
          "Build Commander and Legacy decks from the whole card catalog, check them against the format's rules, and take them to the practice table."
        )}
      </p>
      <div className={styles.actions}>
        <button
          type="button"
          className={styles.primary}
          onClick={() => {
            setSandboxNew(false);
            create.current?.showModal();
          }}
        >
          New deck
        </button>
        {sandbox && (
          <button
            type="button"
            className={styles.secondary}
            onClick={() => {
              setSandboxNew(true);
              create.current?.showModal();
            }}
          >
            New sandbox deck
          </button>
        )}
        <button
          type="button"
          className={styles.secondary}
          onClick={() => setGuiding(true)}
        >
          Build one with help
        </button>
        <button
          type="button"
          className={styles.secondary}
          onClick={() => setImporting(true)}
        >
          Import a list
        </button>
      </div>
      {message && (
        <p role="status" className={styles.message}>
          {message}
        </p>
      )}
      <div className={styles.tabs} role="tablist" aria-label="Which decks">
        {(["active", "archived", "trash"] as View[]).map((item) => (
          <button
            key={item}
            role="tab"
            type="button"
            aria-selected={view === item}
            onClick={() => {
              setView(item);
              // Each view has its own decks, folders and tags.
              setFilters(NO_FILTERS);
              setChosen(null);
              setOrganizeError("");
            }}
          >
            {
              { active: "Your decks", archived: "Archived", trash: "Trash" }[
                item
              ]
            }
          </button>
        ))}
      </div>
      {!decks ? (
        <p role="status">Loading your decks…</p>
      ) : decks.length === 0 ? (
        <p className={styles.hint}>
          {view === "active"
            ? "No decks yet. Start one, copy a House Starter Deck below, or import a list."
            : view === "archived"
              ? "No archived decks."
              : "The trash is empty."}
        </p>
      ) : (
        <>
          {view === "trash" && (
            <div className={styles.actions}>
              <button
                type="button"
                className={styles.secondary}
                onClick={() => {
                  setPurged("all");
                  purging.current?.showModal();
                }}
              >
                Empty trash
              </button>
            </div>
          )}
          {shelved && (
            <>
              <DeckFilterBar
                decks={decks}
                filters={filters}
                onChange={setFilters}
              />
              <div className={styles.shelfActions}>
                <p role="status" className={styles.shown}>
                  {filtering(filters)
                    ? `${shown!.length} of ${decks.length} ${decks.length === 1 ? "deck" : "decks"}`
                    : `${decks.length} ${decks.length === 1 ? "deck" : "decks"}`}
                </p>
                {filtering(filters) && (
                  <button
                    type="button"
                    className={styles.secondary}
                    onClick={() =>
                      setFilters({ ...NO_FILTERS, sort: filters.sort })
                    }
                  >
                    Show every deck
                  </button>
                )}
                <button
                  type="button"
                  className={styles.secondary}
                  aria-pressed={chosen !== null}
                  onClick={() => {
                    setChosen(chosen === null ? [] : null);
                    setOrganizeError("");
                  }}
                >
                  {chosen === null ? "Organize decks" : "Stop organizing"}
                </button>
                {chosen !== null && shown!.length > 0 && (
                  <button
                    type="button"
                    className={styles.secondary}
                    onClick={() => setChosen(shown!.map((deck) => deck.id))}
                  >
                    Tick all {shown!.length} shown
                  </button>
                )}
              </div>
              {chosen !== null &&
                (ticked.length > 0 ? (
                  <Organizer
                    chosen={ticked}
                    folders={foldersOf(decks).map((folder) => folder.name)}
                    busy={organizing}
                    error={organizeError}
                    onOrganize={(request) => void organize(request)}
                    onCancel={() => setChosen(null)}
                  />
                ) : (
                  <p className={styles.hint}>
                    Tick the decks to organize: they are moved into a folder or
                    tagged together.
                  </p>
                ))}
              {shown!.length === 0 && (
                <p className={styles.hint}>
                  No deck matches. Clear the search, the folder or the tags.
                </p>
              )}
            </>
          )}
          {parts.map((part) => (
            <Fragment key={part.sandbox ? "sandbox" : "decks"}>
              {part.sandbox && (
                <>
                  <h2 className={styles.sandboxTitle}>Sandbox decks</h2>
                  <p className={styles.hint}>
                    {SANDBOX_DECK_WORDS} {NOTHING_EARNED}
                  </p>
                </>
              )}
              <ul
                className={styles.deckList}
                aria-label={part.sandbox ? "Sandbox decks" : undefined}
              >
                {part.decks.map((deck) => (
                  <li key={deck.id} data-chosen={chosen?.includes(deck.id)}>
                    <div>
                      {chosen !== null && (
                        <input
                          type="checkbox"
                          className={styles.pick}
                          aria-label={`Organize ${deck.title}`}
                          checked={chosen.includes(deck.id)}
                          onChange={(event) =>
                            setChosen(
                              event.target.checked
                                ? [...chosen, deck.id]
                                : chosen.filter((id) => id !== deck.id),
                            )
                          }
                        />
                      )}
                      <a
                        href={view === "trash" ? undefined : `#deck/${deck.id}`}
                        className={styles.deckTitle}
                      >
                        {deck.title}
                      </a>
                      {deck.sandbox && (
                        <span className={styles.sandboxMark}>Sandbox deck</span>
                      )}
                      <span className={styles.deckMeta}>
                        {formatLabels[deck.format]} ·{" "}
                        <IdentityPips identity={deck.identity} /> ·{" "}
                        {deck.card_count} cards
                        {deck.commanders.length > 0 &&
                          ` · ${deck.commanders.join(" & ")}`}
                        {/* v0.4.5: the editor's note says which, and why. */}
                        {deck.removed_cards.length > 0 &&
                          ` · ${deck.removed_cards.length} ${deck.removed_cards.length === 1 ? "card" : "cards"} left the game`}
                        {/* v0.5.0: copies switched to the editions the library holds. */}
                        {(deck.switched_editions?.length ?? 0) > 0 &&
                          ` · ${switchedWords(deck.switched_editions ?? [])}`}
                      </span>
                      <NeedsTags needs={deck.needs} format={deck.format} />
                      {shelved && <ShelfLine deck={deck} />}
                      {loanOf(book.loans, deck.id) && (
                        <LoanLine
                          loan={loanOf(book.loans, deck.id)!}
                          book={book}
                        />
                      )}
                    </div>
                    <StateBadge
                      state={
                        deck.playable
                          ? deck.sandbox
                            ? "sandbox"
                            : "playable"
                          : deck.collection_locked
                            ? "locked"
                            : deck.legal
                              ? "legal"
                              : "draft"
                      }
                    />
                    <div className={styles.rowActions}>
                      {view === "trash" ? (
                        <>
                          <button
                            type="button"
                            className={styles.secondary}
                            onClick={() => void act(deck, "restore")}
                          >
                            Restore
                          </button>
                          <button
                            type="button"
                            className={styles.secondary}
                            onClick={() => {
                              setPurged(deck);
                              purging.current?.showModal();
                            }}
                          >
                            Delete for good
                          </button>
                        </>
                      ) : (
                        <>
                          <a
                            className={styles.secondary}
                            href={`#deck/${deck.id}`}
                          >
                            Open
                          </a>
                          {/* Its versions, its results and what it lacks (v1.0.0). */}
                          <a
                            className={styles.secondary}
                            href={`#deck/${deck.id}/workshop`}
                          >
                            Workshop
                          </a>
                          {/* Lent as it stands (v1.0.0): a playable deck that is not out already. */}
                          {/* A deck that needs cards its owner lacks is copied as a sandbox deck,
                          to try it as it is (v1.0.0). */}
                          {sandbox &&
                            view === "active" &&
                            !deck.sandbox &&
                            deck.collection_locked && (
                              <button
                                type="button"
                                className={styles.secondary}
                                aria-label={`Copy as a sandbox deck: ${deck.title}`}
                                onClick={() =>
                                  void createDeck({
                                    title: `${deck.title} (sandbox)`.slice(
                                      0,
                                      80,
                                    ),
                                    format: deck.format,
                                    sandbox: true,
                                    source: {
                                      kind: "duplicate",
                                      deck_id: deck.id,
                                    },
                                  }).then(
                                    (failure) => failure && setMessage(failure),
                                  )
                                }
                              >
                                Copy as a sandbox deck
                              </button>
                            )}
                          {/* A sandbox deck's game is started from the deck (v1.0.0). */}
                          {sandbox && view === "active" && deck.sandbox && (
                            <button
                              type="button"
                              className={styles.secondary}
                              disabled={!deck.playable}
                              title={
                                deck.playable
                                  ? undefined
                                  : "Fix the deck's problems in the builder first"
                              }
                              aria-label={`Sandbox: ${deck.title}`}
                              onClick={() => setPlayed(deck)}
                            >
                              Sandbox
                            </button>
                          )}
                          {sandbox &&
                            view === "active" &&
                            deck.sandbox &&
                            deck.convertible && (
                              <button
                                type="button"
                                className={styles.secondary}
                                aria-label={`Convert to a normal deck: ${deck.title}`}
                                onClick={() => void convert(deck)}
                              >
                                Convert to a normal deck
                              </button>
                            )}
                          {lending &&
                            view === "active" &&
                            deck.playable &&
                            !deck.sandbox &&
                            !loanOf(book.loans, deck.id) && (
                              <button
                                type="button"
                                className={styles.secondary}
                                onClick={() => setLent(deck)}
                              >
                                Lend
                              </button>
                            )}
                          <button
                            type="button"
                            className={styles.secondary}
                            onClick={() => void act(deck, "duplicate")}
                          >
                            Duplicate
                          </button>
                          <button
                            type="button"
                            className={styles.secondary}
                            onClick={() =>
                              void act(
                                deck,
                                view === "archived" ? "unarchive" : "archive",
                              )
                            }
                          >
                            {view === "archived" ? "Unarchive" : "Archive"}
                          </button>
                          <button
                            type="button"
                            className={styles.secondary}
                            onClick={() => {
                              setDoomed(deck);
                              deleting.current?.showModal();
                            }}
                          >
                            Delete
                          </button>
                        </>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </Fragment>
          ))}
        </>
      )}
      {played && (
        <SandboxDialog
          deck={played}
          decks={(decks ?? []).filter((deck) => !loanOf(book.loans, deck.id))}
          onClose={() => setPlayed(null)}
        />
      )}
      {lending && view === "active" && <BorrowedDecks book={book} />}
      {lent && (
        <LendDialog
          deck={lent}
          book={book}
          onClose={() => setLent(null)}
          onLent={(handle) =>
            setMessage(
              `${lent.title} is offered to ${handle}. It is theirs to play once they accept.`,
            )
          }
        />
      )}
      {starters.length > 0 && view === "active" && (
        <section className={styles.starters} aria-labelledby="starters-title">
          <h2 id="starters-title">House Starter Decks</h2>
          <p className={styles.hint}>
            {library
              ? "The ten House Starter Decks, all Commander decks. The two you chose are among your decks already, and every copy of their cards is in your library for good. Any of them can be copied; a copy of one you did not choose holds cards you don't own, so it cannot start a game."
              : "The ten House Starter Decks, all Commander decks. Copy one to make it yours, then change anything."}
          </p>
          <ul>
            {/* The player's own two first, then the rest in their order. */}
            {[...starters]
              .sort((a, b) => Number(b.chosen) - Number(a.chosen))
              .map((starter) => (
                <li key={starter.name}>
                  <div>
                    <strong className={styles.deckTitle}>
                      {starter.title}
                    </strong>
                    <span className={styles.deckMeta}>
                      {formatLabels[starter.format]} ·{" "}
                      <IdentityPips identity={starter.colors} /> {starter.guild}{" "}
                      ({starter.color_names}) · {starter.commanders.join(" & ")}{" "}
                      · {starter.card_count} cards
                    </span>
                    <p className={styles.starterAbout}>{starter.description}</p>
                    <details className={styles.starterMore}>
                      <summary>How to play it</summary>
                      <p>{starter.how_to_play}</p>
                      <p>
                        <strong>It teaches:</strong> {starter.teaches}
                      </p>
                    </details>
                  </div>
                  {starter.chosen && (
                    <span className={styles.badge} data-state="chosen">
                      One of your two
                    </span>
                  )}
                  {!starter.playable && (
                    <StateBadge state={starter.chosen ? "legal" : "locked"} />
                  )}
                  {/* Ten buttons that say Copy: each names its deck to a screen reader. */}
                  <button
                    type="button"
                    className={styles.secondary}
                    aria-label={`Copy ${starter.title}`}
                    onClick={() =>
                      void createDeck({
                        title: starter.title,
                        format: starter.format,
                        source: { kind: "starter", starter: starter.name },
                      }).then((failure) => failure && setMessage(failure))
                    }
                  >
                    Copy
                  </button>
                </li>
              ))}
          </ul>
        </section>
      )}
      <dialog
        ref={create}
        className={styles.dialog}
        aria-labelledby="new-deck-title"
      >
        <form onSubmit={submit} method="dialog">
          <h2 id="new-deck-title">
            {sandboxNew ? "A new sandbox deck" : "A new deck"}
          </h2>
          {sandboxNew && (
            <p className={styles.hint}>
              {SANDBOX_DECK_WORDS} Once you own every card in it, you can make
              it a normal deck.
            </p>
          )}
          <label className={styles.field}>
            <span>Name</span>
            <input
              value={title}
              maxLength={80}
              placeholder={sandboxNew ? "New sandbox deck" : "New deck"}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <fieldset className={styles.formats}>
            <legend>Format</legend>
            {(["commander", "legacy"] as DeckFormat[]).map((item) => (
              <label key={item}>
                <input
                  type="radio"
                  name="new-format"
                  checked={format === item}
                  onChange={() => setFormat(item)}
                />
                <span>
                  <strong>{formatLabels[item]}</strong>
                  <small>
                    {item === "commander"
                      ? "A commander and 99 cards, one of each"
                      : "60 cards or more, up to four of each"}
                  </small>
                </span>
              </label>
            ))}
          </fieldset>
          <div className={styles.actions}>
            <button type="submit" className={styles.primary}>
              Create
            </button>
            <button
              type="button"
              className={styles.secondary}
              onClick={() => create.current?.close()}
            >
              Cancel
            </button>
          </div>
        </form>
      </dialog>
      {/* Deleting asks first (v0.6.1, the owner's report), as conceding a match does. */}
      <dialog
        ref={deleting}
        className={styles.dialog}
        aria-labelledby="delete-deck-title"
        onClose={() => setDoomed(null)}
      >
        <form method="dialog">
          <h2 id="delete-deck-title">Delete {doomed?.title}?</h2>
          <p className={styles.hint}>
            It goes to the trash, where you can restore it.
          </p>
          <div className={styles.actions}>
            <button type="submit" className={styles.secondary} autoFocus>
              Keep it
            </button>
            <button
              type="submit"
              className={styles.primary}
              onClick={() => doomed && void act(doomed, "delete")}
            >
              Delete
            </button>
          </div>
        </form>
      </dialog>
      {/* Deleting for good asks too (v0.9.3): it cannot be undone. */}
      <dialog
        ref={purging}
        className={styles.dialog}
        aria-labelledby="purge-deck-title"
        onClose={() => setPurged(null)}
      >
        <form method="dialog">
          <h2 id="purge-deck-title">
            {purged === "all"
              ? "Empty the trash?"
              : `Delete ${purged?.title ?? "this deck"} for good?`}
          </h2>
          <p className={styles.hint}>
            {purged === "all"
              ? "Every deck in the trash is deleted for good. This can't be undone."
              : "It can't be restored afterwards."}{" "}
            Games already played keep their copy, and the cards stay in your
            library.
          </p>
          <div className={styles.actions}>
            <button type="submit" className={styles.secondary} autoFocus>
              Keep {purged === "all" ? "them" : "it"}
            </button>
            <button
              type="submit"
              className={styles.primary}
              onClick={() => purged && void purge(purged)}
            >
              Delete for good
            </button>
          </div>
        </form>
      </dialog>
      {importing && <ImportDialog onClose={() => setImporting(false)} />}
      {guiding && <GuidedDialog onClose={() => setGuiding(false)} />}
    </>
  );
}
