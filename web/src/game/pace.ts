import { useEffect, useState } from "react";
import type { Pace, Seat } from "./types";

// Pace at a table (v1.0.0, docs/tables.md; the owner's decisions 45 and 46). The server says who
// the table waits for and since when, with the two times its pace sets; this says what a tab
// shows of it at a moment: who is deciding, for whom the table has waited long enough to say so,
// and whom this tab's player may nudge. It names and it nudges: nothing here, and nothing on the
// server, ever passes, concedes or moves for anyone.

/** What the server sent, with when this tab received it (Date.now()). */
export type PaceState = Pace & { received: number };

/** A player the table waits for, at a moment. */
export interface Waited {
  seat: Seat;
  /** Whole seconds the table has waited for them. */
  seconds: number;
  /** Their player asked for more time: both of the pace's times are doubled for them. */
  moreTime: boolean;
  /** The table has waited past the pace's first time: it says for how long. */
  noticed: boolean;
  /** Past the second: the other players may nudge them. */
  nudgeable: boolean;
  /** This tab's player nudged them during this wait already. */
  nudgedByMe: boolean;
  /** Seconds until the next of the two times, so a clock knows when to look again; null when
   * neither is still to come. */
  next: number | null;
}

/** The seats' times for a player: the pace's, doubled for one who asked for more time. */
export function thresholds(
  pace: Pick<Pace, "notice_seconds" | "nudge_seconds" | "extended_factor">,
  moreTime: boolean,
): { notice: number | null; nudge: number | null } {
  const times = moreTime ? pace.extended_factor : 1;
  return {
    notice: pace.notice_seconds === null ? null : pace.notice_seconds * times,
    nudge: pace.nudge_seconds === null ? null : pace.nudge_seconds * times,
  };
}

/** Who the table waits for at `now` (Date.now()), lowest seat first. */
export function waitedAt(
  pace: PaceState | null,
  me: Seat | null,
  now: number,
): Waited[] {
  if (!pace) return [];
  const since = Math.max(0, now - pace.received);
  return pace.waiting.map((wait) => {
    const seconds = Math.floor((wait.for_ms + since) / 1000);
    const moreTime = pace.more_time.includes(wait.seat);
    const { notice, nudge } = thresholds(pace, moreTime);
    const ahead = [notice, nudge].filter(
      (time): time is number => time !== null && time > seconds,
    );
    return {
      seat: wait.seat,
      seconds,
      moreTime,
      noticed: notice !== null && seconds >= notice,
      nudgeable: nudge !== null && seconds >= nudge,
      nudgedByMe: me !== null && wait.nudged_by.includes(me),
      next: ahead.length > 0 ? Math.min(...ahead) - seconds : null,
    };
  });
}

/** "1:05", and from an hour "1:02:03". */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const pad = (n: number) => String(n).padStart(2, "0");
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  return hours > 0
    ? `${hours}:${pad(minutes)}:${pad(s % 60)}`
    : `${minutes}:${pad(s % 60)}`;
}

/** The same in words, for a screen reader: "1 minute 5 seconds". */
export function spoken(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(s / 60);
  const rest = s % 60;
  const unit = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
  if (minutes === 0) return unit(rest, "second");
  return rest === 0
    ? unit(minutes, "minute")
    : `${unit(minutes, "minute")} ${unit(rest, "second")}`;
}

/**
 * Who the table waits for, now, counting on by itself. It looks again every second only while
 * a wait is being shown with its time (past the pace's first time); before that it sleeps until
 * the first time comes, and a table whose pace sets no times never ticks.
 */
export function usePace(pace: PaceState | null, me: Seat | null): Waited[] {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    if (!pace || pace.waiting.length === 0) return;
    let timer: number | undefined;
    const look = () => {
      const at = Date.now();
      setNow(at);
      const waited = waitedAt(pace, me, at);
      if (waited.some((each) => each.noticed))
        timer = window.setTimeout(look, 1000);
      else {
        const next = Math.min(
          ...waited.map((each) => each.next ?? Number.POSITIVE_INFINITY),
        );
        if (Number.isFinite(next))
          timer = window.setTimeout(look, next * 1000 + 50);
      }
    };
    look();
    return () => window.clearTimeout(timer);
  }, [pace, me]);
  return waitedAt(pace, me, now);
}
