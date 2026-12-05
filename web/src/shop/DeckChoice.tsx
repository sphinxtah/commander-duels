import { useState, type CSSProperties } from "react";
import shell from "../App.module.css";
import { printingImage } from "../catalog/catalog";
import { RetryingImage } from "../game/RetryingImage";
import type { DeckOffer } from "./shop";
import styles from "./shop.module.css";

// A pack that is a deck (v0.9.8, the owner's request): once its cards are revealed, the summary
// asks whether to keep them together as a deck or as individual cards. They are in the library
// either way. A Starter Deck or a Tournament Pack is saved as a Legacy deck; one of Leng's ten
// starter decks is built into a Commander deck. Since v0.9.13 the question is asked above the
// cards and answered on the window's foot, beside "Back to the shop" (the owner's request).
// Since v1.0.6 every deck on Leng's Decks tab asks it (the owner's request): a Commander deck is
// built as one, any other as a Legacy deck, a deck short of its format's least saved all the same
// with a warning, and a product of several decks offers each apart, one row a deck.

export type SavedDeck = { id: string; title: string };

export type DeckChoice = {
  /** The deck's name, where a product holds several (v1.0.6). */
  name?: string;
  /** Cards towards the format's least (main deck and commander), where known (v1.0.6). */
  cards?: number | null;
  /** The format's least: 60 for Legacy, 100 for Commander. */
  minimum?: number;
  /** The format of the deck the cards may be kept as. */
  format: "legacy" | "commander";
  /** The deck already made from them. */
  saved: SavedDeck | null;
  /** Makes the deck: answers with it, or with what went wrong. */
  save: () => Promise<SavedDeck | string>;
  /** How the deck can still be made later, said once the cards are kept loose. */
  later: string;
};

const formats = { legacy: "Legacy", commander: "Commander" };

/** A deck short of its format's least (v1.0.6, the owner's request): saved all the same, and
it cannot start a game until it is finished. None for a deck that is not short. */
export function shortWarning(choice: DeckChoice): string | null {
  const minimum = choice.minimum ?? (choice.format === "commander" ? 100 : 60);
  if (choice.cards == null || choice.cards >= minimum) return null;
  const format = formats[choice.format];
  return `${choice.cards} ${choice.cards === 1 ? "card" : "cards"}: a ${format} deck needs ${minimum}. It is saved as an incomplete deck, and cannot start a game until you finish it.`;
}

/** Where the choice stands: the panel says it, and the buttons on the window's foot make it. */
export type DeckChoiceState = {
  choice: DeckChoice;
  saved: SavedDeck | null;
  loose: boolean;
  busy: boolean;
  error: string;
  save: () => void;
  keepLoose: () => void;
};

/** The choice's state, kept by the window that shows both its halves; none for a pack that is
no deck. */
export function useDeckChoice(choice?: DeckChoice): DeckChoiceState | null {
  const [saved, setSaved] = useState(choice?.saved ?? null);
  const [loose, setLoose] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!choice) return null;
  const made = choice;

  async function save() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const deck = await made.save();
      if (typeof deck === "string") setError(deck);
      else setSaved(deck);
    } catch {
      setError("That did not go through. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return {
    choice,
    saved,
    loose,
    busy,
    error,
    save: () => void save(),
    keepLoose: () => setLoose(true),
  };
}

/** What is asked, and what came of it: at the top of the summary's cards. */
export function DeckChoicePanel({ state }: { state: DeckChoiceState }) {
  const { choice, saved, loose, error } = state;
  const format = formats[choice.format];
  const commander = choice.format === "commander";
  return (
    <section className={styles.deckChoice} aria-labelledby="deck-choice-title">
      <h3 id="deck-choice-title">
        {saved
          ? `Kept together as a ${format} deck`
          : loose
            ? "Kept as individual cards"
            : "Keep this deck together?"}
      </h3>
      {saved ? (
        <p role="status">
          {commander ? "Built" : "Saved"} as “{saved.title}”, among your decks.{" "}
          {shortWarning(choice) &&
            "It is incomplete: finish it in the deck editor to play it. "}
          <a href={`#deck/${saved.id}`}>Open the deck</a>
        </p>
      ) : loose ? (
        <p role="status">
          The cards are in your library, and no deck was made. {choice.later}
        </p>
      ) : (
        <p>
          Its cards are in your library either way.{" "}
          {commander
            ? "Build them into a Commander deck to play it as it came"
            : `Save them as a ${format} deck to play it as it came`}
          , or keep them as individual cards for decks of your own.
        </p>
      )}
      {!saved && !loose && shortWarning(choice) && (
        <p className={styles.deckShort} data-short-deck="true">
          {shortWarning(choice)}
        </p>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

/** The choice's buttons, on the window's foot beside its way out (v0.9.13, the owner's request):
they stay in reach however far the cards are scrolled. Named as the panel is. None once the deck
is made. */
export function DeckChoiceButtons({ state }: { state: DeckChoiceState }) {
  const { choice, saved, loose, busy } = state;
  if (saved) return null;
  const make =
    choice.format === "commander"
      ? "Build it into a Commander deck"
      : `Save as a ${formats[choice.format]} deck`;
  return (
    <div
      className={styles.deckActions}
      role="group"
      aria-labelledby="deck-choice-title"
    >
      <button
        type="button"
        className={loose ? styles.secondary : shell.primary}
        disabled={busy}
        onClick={state.save}
      >
        {busy ? "Making the deck…" : loose ? `${make} after all` : make}
      </button>
      {!loose && (
        <button
          type="button"
          className={styles.secondary}
          disabled={busy}
          onClick={state.keepLoose}
        >
          Keep as individual cards
        </button>
      )}
    </div>
  );
}

/** A product of several decks (v1.0.6, the owner's request: each saved apart): one row a deck,
each with its own button, above the cards. */
export function DeckChoiceList({ choices }: { choices: DeckChoice[] }) {
  return (
    <section className={styles.deckChoice} aria-labelledby="deck-choices-title">
      <h3 id="deck-choices-title">Keep these decks together?</h3>
      <p>
        It holds {choices.length} decks, and every card is in your library
        either way. Save any of them as a deck of its own to play it as it came,
        or leave the cards loose for decks of your own.
      </p>
      <ul className={styles.deckChoices}>
        {choices.map((choice, index) => (
          <DeckChoiceRow
            key={choice.name ?? index}
            choice={choice}
            index={index}
          />
        ))}
      </ul>
    </section>
  );
}

function DeckChoiceRow({
  choice,
  index,
}: {
  choice: DeckChoice;
  index: number;
}) {
  const state = useDeckChoice(choice);
  if (!state) return null;
  const { saved, busy, error } = state;
  const format = formats[choice.format];
  const commander = choice.format === "commander";
  const id = `deck-choice-${index}`;
  const warning = shortWarning(choice);
  return (
    <li className={styles.deckChoiceRow} aria-labelledby={id}>
      <h4 id={id}>{choice.name ?? `Deck ${index + 1}`}</h4>
      <p>
        {format} deck
        {choice.cards != null ? ` · ${choice.cards} cards` : ""}
      </p>
      {warning && !saved && (
        <p className={styles.deckShort} data-short-deck="true">
          {warning}
        </p>
      )}
      {saved ? (
        <p role="status">
          {commander ? "Built" : "Saved"} as “{saved.title}”.{" "}
          {warning &&
            "It is incomplete: finish it in the deck editor to play it. "}
          <a href={`#deck/${saved.id}`}>Open the deck</a>
        </p>
      ) : (
        <button
          type="button"
          className={shell.primary}
          disabled={busy}
          onClick={state.save}
        >
          {busy
            ? "Making the deck…"
            : commander
              ? "Build it into a Commander deck"
              : `Save as a ${format} deck`}
        </button>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </li>
  );
}

/** A starter deck's box (v0.9.8): its commander's card over a fanned deck, torn open as a pack. */
export function StarterBox({ deck }: { deck: DeckOffer }) {
  const frame = <span className={styles.deckBoxName}>{deck.commander}</span>;
  return (
    <span className={styles.deckBox}>
      {[0, 1, 2].map((card) => (
        <span
          key={card}
          className={styles.deckBoxCard}
          style={{ "--card": card } as CSSProperties}
        />
      ))}
      <span className={styles.deckBoxFace}>
        {deck.commander_printing_id ? (
          <RetryingImage
            src={printingImage(deck.commander_printing_id)}
            width={244}
            height={340}
            fallback={frame}
          />
        ) : (
          frame
        )}
      </span>
    </span>
  );
}
