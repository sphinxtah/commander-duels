import { useEffect, useRef, useState } from "react";
import { cardImageUrl } from "./images";
import type { Located } from "./model";
import { manaSymbols, manaWords, readableRule } from "./model";
import { useImageRetry } from "./RetryingImage";
import { OFFICIAL_BACK, useCardBack } from "./cardBack";
import { useTableContext } from "./table/TableContext";
import type { CardImageSize } from "./table/types";
import type { CardView, PermanentView } from "./types";
import styles from "./game.module.css";

// Card faces: the printed image from our own server's cache (Scryfall's, fetched once), drawn
// over a text frame built from the engine's view. The frame is always underneath, so a missing
// or slow image never hides the rules text or blocks a choice (UI03). Images are never cropped,
// covered or altered; the current state sits in a strip below the card. Which images exist, and
// how a failure is retried, live in images.ts, which the table's textures share, and in
// RetryingImage.tsx, which every card picture shares.

export { cardImageUrl };

export function ManaCost({ cost }: { cost: string | null }) {
  const symbols = manaSymbols(cost);
  if (symbols.length === 0) return null;
  return (
    <span className={styles.mana} aria-label={manaWords(cost)} role="img">
      {symbols.map((symbol, index) => (
        <span
          key={index}
          data-symbol={symbol.replace("/", "")}
          aria-hidden="true"
        >
          {symbol.replace("/P", "ᴾ").replace("/", "")}
        </span>
      ))}
    </span>
  );
}

function TextFrame({ card }: { card: CardView }) {
  return (
    <div className={styles.frame} aria-hidden="true">
      <div className={styles.frameName}>
        <span>{card.name}</span>
        <ManaCost cost={card.mana_cost} />
      </div>
      <div className={styles.frameType}>{card.type_line}</div>
      <div className={styles.frameRules}>
        {card.rules.map((line, index) => (
          <p key={index}>{readableRule(line)}</p>
        ))}
      </div>
      {card.power !== null && (
        <div className={styles.framePt}>
          {card.power}/{card.toughness}
        </div>
      )}
    </div>
  );
}

/** `seat`: whose card it is, so a face-down card wears its owner's card sleeve (v0.9.0), as the
 * canvas draws it; absent or null, the viewer's own back. `under` (v1.0.7): a smaller size drawn
 * beneath, the one the board already shows and the browser already holds, with `size` laid over
 * it once it has loaded; until then, or if it never loads, the smaller picture stays. */
export function CardFace({
  card,
  size = "normal",
  seat = null,
  under,
}: {
  card: CardView;
  size?: CardImageSize;
  seat?: number | null;
  under?: CardImageSize;
}) {
  if (card.hidden || !card.name) return <CardBack seat={seat} />;
  // A new name is a new image: remount rather than reset, so a cached image that loads at once
  // is never marked loading again afterwards.
  const face = (
    <Face
      key={`${card.name}/${size}`}
      card={card}
      name={card.name}
      size={size}
    />
  );
  if (!under || under === size) return face;
  return (
    <>
      <Face
        key={`${card.name}/${under}`}
        card={card}
        name={card.name}
        size={under}
      />
      <div className={styles.over} data-over={size}>
        {face}
      </div>
    </>
  );
}

/** A face-down card: its owner's card sleeve at a table (v0.9.0), from the game's summary, where
 * a seat with none shows the official back; with no seat, the campaign's back the viewer chose
 * (v0.8.8) or the official back. */
function CardBack({ seat }: { seat: number | null }) {
  const own = useCardBack();
  const { model } = useTableContext();
  const back =
    seat === null || !model ? own : (model.backs?.get(seat) ?? OFFICIAL_BACK);
  return (
    <div className={styles.cardBack} aria-hidden="true">
      <img src={back} alt="" />
    </div>
  );
}

function Face({
  card,
  name,
  size,
}: {
  card: CardView;
  name: string;
  size: CardImageSize;
}) {
  const src = cardImageUrl(name, size);
  // Remembered by name: the server's answer for a name holds in every size.
  const image = useImageRetry(src, name);
  return (
    <div className={styles.face} data-image={image.state}>
      <TextFrame card={card} />
      {image.state !== "failed" && (
        <img
          key={image.attempt}
          src={src}
          alt=""
          decoding="async"
          draggable={false}
          ref={image.ref}
          onLoad={image.onLoad}
          onError={image.onError}
        />
      )}
    </div>
  );
}

/** The permanent's current state in words, for the strip and for screen readers. */
export function permanentState(permanent: PermanentView | undefined): string[] {
  if (!permanent) return [];
  const parts: string[] = [];
  if (permanent.tapped) parts.push("Tapped");
  if (permanent.attacking) parts.push("Attacking");
  if (permanent.blocking) parts.push("Blocking");
  if (permanent.summoning_sick) parts.push("Summoning sick");
  if (permanent.damage > 0) parts.push(`${permanent.damage} damage`);
  for (const [counter, count] of Object.entries(permanent.counters))
    parts.push(`${count} ${counter.replace(/_/g, " ")}`);
  return parts;
}

/**
 * A card's accessible name: its name, type, power and toughness and state. `owner` is the
 * owner's name as the screen says it (model.ts's playerName); given, a permanent controlled by
 * someone else says whose it is, ", owned by Bot 2" (design §3.2).
 */
export function cardLabel(
  card: CardView,
  located?: Located,
  owner?: string | null,
): string {
  if (card.hidden || !card.name) return "A face-down card";
  const parts = [card.name];
  if (card.type_line) parts.push(card.type_line);
  if (card.power !== null) parts.push(`${card.power}/${card.toughness}`);
  const permanent = located?.permanent;
  parts.push(...permanentState(permanent));
  if (owner && permanent && permanent.owner_seat !== permanent.controller_seat)
    parts.push(`owned by ${owner}`);
  return parts.join(", ");
}

interface ImageInfo {
  artist: string | null;
  status: string;
}

/** Card zoom (UI04): the large image beside every current characteristic and the credits. */
export function CardZoom({
  card,
  located,
  onClose,
}: {
  card: CardView | null;
  located?: Located;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [info, setInfo] = useState<ImageInfo | null>(null);
  useEffect(() => {
    if (card) dialog.current?.showModal();
    else dialog.current?.close();
  }, [card]);
  useEffect(() => {
    setInfo(null);
    if (!card?.name || card.hidden) return;
    const controller = new AbortController();
    fetch(`/api/v1/card-images/info?name=${encodeURIComponent(card.name)}`, {
      signal: controller.signal,
    })
      .then((response) => (response.ok ? response.json() : null))
      .then((body: ImageInfo | null) => setInfo(body))
      .catch(() => undefined);
    return () => controller.abort();
  }, [card]);
  const state = permanentState(located?.permanent);
  return (
    <dialog
      ref={dialog}
      className={styles.zoom}
      onClose={onClose}
      aria-labelledby="zoom-title"
    >
      {card && (
        <>
          <button
            className={styles.zoomClose}
            aria-label="Close card details"
            onClick={() => dialog.current?.close()}
          >
            ×
          </button>
          <div className={styles.zoomCard}>
            <CardFace card={card} size="large" under="normal" />
          </div>
          <div className={styles.zoomText}>
            <h2 id="zoom-title">
              {card.hidden ? "A face-down card" : card.name}{" "}
              <ManaCost cost={card.mana_cost} />
            </h2>
            {!card.hidden && (
              <>
                <p className={styles.zoomType}>{card.type_line}</p>
                {card.rules.map((line, index) => (
                  <p key={index}>{readableRule(line)}</p>
                ))}
                {card.power !== null && (
                  <p className={styles.zoomPt}>
                    Power and toughness now: {card.power}/{card.toughness}
                  </p>
                )}
              </>
            )}
            {state.length > 0 && (
              <ul className={styles.zoomState}>
                {state.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            )}
            {info?.status === "found" && (
              <p className={styles.credit}>
                {info.artist ? `Illustrated by ${info.artist}. ` : ""}Card image
                from Scryfall. Magic: The Gathering © Wizards of the Coast.
              </p>
            )}
          </div>
        </>
      )}
    </dialog>
  );
}
