import { useEffect, useMemo, useRef, type ReactNode } from "react";
import { pileBatch, type PileBatch } from "../batch";
import {
  boxStyle,
  CardButton,
  CardRow,
  CombatPanel,
  MoreButton,
  placementOf,
  StackPanel,
  useGameContext,
} from "../Board";
import { PlayerPlate } from "./PlayerPlate";
import { useTablePointer } from "./pointer";
import { TableContext, useTableContext } from "./TableContext";
import type {
  DomLayerProps,
  Rect,
  RowLayout,
  TableContextValue,
  TablePlayer,
} from "./types";
import gameStyles from "../game.module.css";
import styles from "./table.module.css";

// The table's DOM layer (design §9.1): every card, stack item, player, zone tile and "+N" as a
// real, named button at its layout hit, in this order (which is the Tab order): the opponents,
// each in an article with their plate and battlefield rows (and a Two-Headed Giant teammate's
// hand, v0.5.1); the stack on the band and the combat in words; then your side with your plate,
// rows, command zone and hand. Sections, rows and articles take no pointer events and hold no
// layout of their own: their buttons are placed on the stage.

/** A pile's batch button, in stage units: as wide as its pile, at least a pointer's target
 * high, lying a little over the pile's top edge. Under `w` it says "All 12" for want of room
 * for "Attack Ada with all 12", which its name still says; under `least` there is none. */
const PILE_BATCH = { w: 232, h: 34, over: 8, least: 64 };

/**
 * A pile's own batch buttons (v1.0.0, the owner's decision 47; docs/engine/large-boards.md): at
 * a declaration, a pile of like creatures the prompt offers to declare has one button where it
 * stands, for all of them, aimed at the defender chosen first. It lies over the top edge of the
 * pile, which stays in reach under and beside it, and is DOM in both painters, as the Alliance
 * button is. Done stays the player's own: nothing here confirms a declaration.
 */
function PileBatches({ player }: { player: TablePlayer }) {
  const game = useGameContext();
  const { layout, model } = useTableContext();
  const send = game.chooseBatch;
  const prompt = game.prompt;
  if (
    !send ||
    !game.canAnswer ||
    !layout ||
    !model ||
    (prompt?.kind !== "declare_attackers" &&
      prompt?.kind !== "declare_blockers")
  )
    return null;
  const found: { key: string; batch: PileBatch; short: boolean; at: Rect }[] =
    [];
  for (const unit of player.units) {
    if (unit.kind !== "tokens" && unit.kind !== "lands") continue;
    const cards = unit.cards.map((key) => model.cards.get(key));
    const first = cards[0];
    if (!first || cards.some((card) => !card)) continue;
    const batch = pileBatch(
      prompt,
      first.card.name ?? "creatures",
      cards.map((card) => card!.offered),
      game.defender?.chosen ?? null,
    );
    if (!batch) continue;
    // Where the pile stands: around every member the layout drew.
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -Infinity;
    for (const key of unit.cards) {
      const node = layout.nodes.get(key);
      if (!node || node.kind !== "card") continue;
      x0 = Math.min(x0, node.footprint.x);
      y0 = Math.min(y0, node.footprint.y);
      x1 = Math.max(x1, node.footprint.x + node.footprint.w);
    }
    if (!Number.isFinite(x0)) continue;
    // The pile's count, which opens every member, stays in reach beside the button.
    const more = layout.nodes.get(`more:${unit.key}`);
    const y = y0 - PILE_BATCH.over;
    if (
      more?.kind === "more" &&
      more.hit.y < y + PILE_BATCH.h &&
      more.hit.y + more.hit.h > y
    ) {
      if (more.hit.x + more.hit.w / 2 > (x0 + x1) / 2)
        x1 = Math.min(x1, more.hit.x - 4);
      else x0 = Math.max(x0, more.hit.x + more.hit.w + 4);
    }
    // Never wider than its pile: beside it stand other cards, with buttons of their own.
    const w = x1 - x0;
    if (w < PILE_BATCH.least) continue;
    found.push({
      key: unit.key,
      batch,
      short: w < PILE_BATCH.w,
      at: { x: x0, y, w, h: PILE_BATCH.h },
    });
  }
  if (found.length === 0) return null;
  return (
    <>
      {found.map(({ key, batch, short, at }) => (
        <div
          key={key}
          className={styles.slot}
          data-pile-batch
          style={boxStyle(at, 990)}
        >
          <button
            type="button"
            className={styles.pileBatch}
            data-pile={key}
            aria-label={batch.label}
            title={batch.label}
            onClick={() => send(batch.batch)}
          >
            {short ? batch.short : batch.text}
          </button>
        </div>
      ))}
    </>
  );
}

export function DomLayer({
  model,
  layout,
  painter,
  onBrowse,
  onExpand,
}: DomLayerProps) {
  const outer = useTableContext();
  const game = useGameContext();
  // What this layer is drawn from, for everything inside it.
  const scene = useMemo<TableContextValue>(
    () => ({ ...outer, painter, layout, model }),
    [outer, painter, layout, model],
  );
  const root = useRef<HTMLDivElement>(null);
  // Leaving every card for a moment clears the preview too, not only the magnifier (V4).
  const pointer = useTablePointer(outer.ui, layout, outer.fit, {
    onClear: () => game.preview(null),
  });

  // The wheel over a card magnifies it instead of scrolling. React listens to the wheel
  // passively, where preventDefault does nothing, so this listener is the element's own.
  useEffect(() => {
    const element = root.current;
    if (!element) return;
    const wheel = (event: WheelEvent) => {
      if (
        !event.ctrlKey &&
        event.target instanceof Element &&
        event.target.closest("[data-card][data-hover]")
      )
        event.preventDefault();
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, []);

  const node = (key: string): ReactNode => {
    const placed = layout.nodes.get(key);
    if (!placed) return null;
    if (placed.kind === "more")
      return <MoreButton key={key} node={placed} onBrowse={onBrowse} />;
    const card = model.cards.get(key);
    const place = placementOf(placed, layout);
    return (
      card &&
      place && (
        <CardButton
          key={key}
          card={card.card}
          located={card.located}
          table={card}
          place={place}
        />
      )
    );
  };
  const row = (r: RowLayout) => (
    <CardRow key={r.key} label={r.label} className={styles.region}>
      {r.nodes.map(node)}
    </CardRow>
  );
  const battlefieldRows = (seat: number) =>
    layout.rows.filter(
      (r) =>
        r.seat === seat &&
        r.key !== "hand" &&
        !r.key.startsWith("hand:") &&
        !r.key.startsWith("command:"),
    );

  /** A player's plate and battlefield rows, and a teammate's hand (v0.5.1) after them. */
  const side = (player: TablePlayer) => {
    const plate = layout.players.get(player.seat);
    const shownHand = layout.rows.find((r) => r.key === `hand:${player.seat}`);
    return (
      <>
        {plate && (
          <PlayerPlate
            player={player}
            node={plate}
            tiles={layout.zones.filter((tile) => tile.seat === player.seat)}
            onBrowse={onBrowse}
            onExpand={onExpand}
          />
        )}
        {battlefieldRows(player.seat).map(row)}
        {player.units.length === 0 && (
          <p className={gameStyles.visuallyHidden}>No permanents</p>
        )}
        <PileBatches player={player} />
        {shownHand && row(shownHand)}
      </>
    );
  };

  const anchored = model.anchored;
  const commandRow = layout.rows.find((r) => r.key.startsWith("command:"));
  const handRow = layout.rows.find((r) => r.key === "hand");
  const handCount = model.hand.length || model.handBacks;
  return (
    <TableContext.Provider value={scene}>
      <div
        ref={root}
        className={styles.layer}
        data-painter={painter}
        onPointerMove={pointer.onPointerMove}
        onClickCapture={pointer.onClickCapture}
        onWheel={pointer.onWheel}
      >
        <section className={styles.region} aria-label="Opponents">
          {model.opponents.map((player) => (
            <article
              key={player.seat}
              className={styles.region}
              aria-label={player.articleLabel ?? player.name}
              data-active={player.active || undefined}
              data-lost={player.lost || undefined}
            >
              {side(player)}
            </article>
          ))}
        </section>

        <StackPanel lane={layout.stackLane} onBrowse={onBrowse} />
        <CombatPanel />

        {anchored && (
          <section
            className={styles.region}
            aria-label={anchored.sideLabel ?? `${anchored.name}'s side`}
            data-active={anchored.active || undefined}
          >
            {side(anchored)}
            {commandRow && row(commandRow)}
            <h2 className={gameStyles.visuallyHidden}>
              {model.handTitle} <span>{handCount}</span>
            </h2>
            {handRow
              ? row(handRow)
              : handCount === 0 && (
                  <p className={gameStyles.visuallyHidden}>No cards in hand</p>
                )}
          </section>
        )}
      </div>
    </TableContext.Provider>
  );
}
