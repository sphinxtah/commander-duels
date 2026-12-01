import { useEffect, useRef } from "react";
import { clock, spoken, usePace, type PaceState } from "./pace";
import type { Seat } from "./types";
import screen from "./table/screen.module.css";
import styles from "./game.module.css";

// The table's pace among its notices (v1.0.0, docs/tables.md; the owner's decisions 45 and 46):
// once the table has waited for a player past its pace's first time it says so, with how long;
// past the second each other player may nudge them, once. To the player waited for it says that
// the table is waiting for them, and who nudged. Every plate says who is deciding from the
// start (PlayerPlate). Nothing here passes, concedes or moves for anyone.

/** How long another player's nudge stays among the notices. */
export const NUDGE_SHOWN_MS = 12_000;

export function PaceNotices({
  pace,
  me,
  playing,
  seatName,
  nudged,
  nudgeRefusal,
  onNudge,
  onNudgeSeen,
  say,
}: {
  pace: PaceState | null;
  /** This tab's seat; null for one that only watches. */
  me: Seat | null;
  /** This tab's player is in the game and may nudge: not a coach, nor SysOp looking on. */
  playing: boolean;
  seatName: (seat: Seat) => string;
  /** Another player's nudge of this seat, while it is shown. */
  nudged: { by: Seat; at: number } | null;
  nudgeRefusal: string | null;
  onNudge: (seat: Seat) => void;
  onNudgeSeen: () => void;
  /** The table's one polite voice. */
  say: (text: string) => void;
}) {
  const waited = usePace(pace, me);
  // Said once as the table starts to say it waits for a player, not every second after.
  const noticed = waited.filter((each) => each.noticed);
  const told = useRef(new Set<Seat>());
  useEffect(() => {
    const now = new Set(noticed.map((each) => each.seat));
    for (const each of noticed)
      if (!told.current.has(each.seat))
        say(
          each.seat === me
            ? "The table is waiting for you."
            : `The table is waiting for ${seatName(each.seat)}.`,
        );
    told.current = now;
    // By who is noticed, not by the list's identity, which is new every second.
  }, [noticed.map((each) => each.seat).join(","), me]); // eslint-disable-line react-hooks/exhaustive-deps

  const nudgedAt = nudged?.at ?? null;
  useEffect(() => {
    if (nudgedAt === null) return;
    const left = Math.max(0, NUDGE_SHOWN_MS - (Date.now() - nudgedAt));
    const timer = window.setTimeout(onNudgeSeen, left);
    return () => window.clearTimeout(timer);
  }, [nudgedAt, onNudgeSeen]);

  if (!pace) return null;
  return (
    <>
      {nudged && (
        <span role="status" className={screen.chip} data-nudged={nudged.by}>
          {seatName(nudged.by)} nudged you: the table is waiting for you
        </span>
      )}
      {noticed.map((each) => {
        const mine = each.seat === me;
        const name = seatName(each.seat);
        return (
          <span key={each.seat} className={screen.chip} data-waited={each.seat}>
            {mine ? "The table is waiting for you" : `Waiting for ${name}`} ·{" "}
            <span aria-hidden="true">{clock(each.seconds)}</span>
            <span className={styles.visuallyHidden}>
              {spoken(each.seconds)}
            </span>
            {each.moreTime && " · has more time"}
            {!mine &&
              playing &&
              each.nudgeable &&
              (each.nudgedByMe ? (
                " · nudged"
              ) : (
                <>
                  {" "}
                  <button
                    type="button"
                    className={`${screen.chip} ${screen.chipButton}`}
                    onClick={() => onNudge(each.seat)}
                  >
                    Nudge {name}
                  </button>
                </>
              ))}
          </span>
        );
      })}
      {nudgeRefusal && (
        <span role="status" className={screen.chip}>
          {nudgeRefusal}
        </span>
      )}
    </>
  );
}
