import { describe, expect, it } from "vitest";
import { clock, spoken, thresholds, waitedAt, type PaceState } from "./pace";

// Pace at a table (v1.0.0): what a tab shows of who the table waits for, at a moment.

const steady: PaceState = {
  pace: "steady",
  notice_seconds: 60,
  nudge_seconds: 120,
  extended_factor: 2,
  more_time: [2],
  waiting: [
    { seat: 1, for_ms: 10_000, nudged_by: [] },
    { seat: 2, for_ms: 100_000, nudged_by: [0] },
  ],
  received: 1_000_000,
};

describe("the pace at a table", () => {
  it("counts on from when the tab was told", () => {
    const at = (ms: number) => waitedAt(steady, 0, steady.received + ms);
    expect(at(0).map((each) => each.seconds)).toEqual([10, 100]);
    expect(at(5_400).map((each) => each.seconds)).toEqual([15, 105]);
    // A clock set back never counts backwards.
    expect(at(-9_000).map((each) => each.seconds)).toEqual([10, 100]);
    expect(waitedAt(null, 0, 0)).toEqual([]);
  });

  it("says how long past the first time, and lets the others nudge past the second", () => {
    const [bob] = waitedAt(steady, 0, steady.received);
    expect(bob).toMatchObject({
      seat: 1,
      moreTime: false,
      noticed: false,
      nudgeable: false,
      nudgedByMe: false,
      // 50 seconds to the first time.
      next: 50,
    });
    const [later] = waitedAt(steady, 0, steady.received + 50_000);
    expect(later).toMatchObject({ noticed: true, nudgeable: false, next: 60 });
    const [late] = waitedAt(steady, 0, steady.received + 110_000);
    expect(late).toMatchObject({ noticed: true, nudgeable: true, next: null });
  });

  it("gives a player who asked for more time twice as long", () => {
    expect(thresholds(steady, false)).toEqual({ notice: 60, nudge: 120 });
    expect(thresholds(steady, true)).toEqual({ notice: 120, nudge: 240 });
    // Cara has more time: 100 seconds in, the table does not yet say it waits for her.
    const [, cara] = waitedAt(steady, 0, steady.received);
    expect(cara).toMatchObject({
      seat: 2,
      moreTime: true,
      noticed: false,
      nudgeable: false,
      // This tab's player nudged her already, during this wait.
      nudgedByMe: true,
      next: 20,
    });
    expect(waitedAt(steady, 1, steady.received + 140_000)[1]).toMatchObject({
      noticed: true,
      nudgeable: true,
      nudgedByMe: false,
    });
  });

  it("names who is deciding at a table whose pace sets no times, and never more", () => {
    const relaxed: PaceState = {
      ...steady,
      pace: "relaxed",
      notice_seconds: null,
      nudge_seconds: null,
      more_time: [],
    };
    expect(thresholds(relaxed, true)).toEqual({ notice: null, nudge: null });
    for (const each of waitedAt(relaxed, 0, relaxed.received + 86_400_000))
      expect(each).toMatchObject({
        noticed: false,
        nudgeable: false,
        next: null,
      });
  });

  it("writes a wait as a clock, and says it in words", () => {
    expect(clock(0)).toBe("0:00");
    expect(clock(65)).toBe("1:05");
    expect(clock(3_723)).toBe("1:02:03");
    expect(clock(-4)).toBe("0:00");
    expect(spoken(1)).toBe("1 second");
    expect(spoken(59)).toBe("59 seconds");
    expect(spoken(60)).toBe("1 minute");
    expect(spoken(125)).toBe("2 minutes 5 seconds");
  });
});
