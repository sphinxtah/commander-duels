import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NUDGE_SHOWN_MS, PaceNotices } from "./Pace";
import type { PaceState } from "./pace";

// The table's pace among its notices (v1.0.0): who it has waited for, for how long, and the
// nudge. It names and it nudges, and nothing else.

const names = ["Ada", "Bob", "Cara"];
const seatName = (seat: number) => names[seat] ?? `Seat ${seat}`;
const T0 = 1_700_000_000_000;

function pace(fields: Partial<PaceState> = {}): PaceState {
  return {
    pace: "steady",
    notice_seconds: 60,
    nudge_seconds: 120,
    extended_factor: 2,
    more_time: [],
    waiting: [{ seat: 1, for_ms: 0, nudged_by: [] }],
    received: T0,
    ...fields,
  };
}

function shown(props: Partial<Parameters<typeof PaceNotices>[0]> = {}) {
  const calls = {
    onNudge: vi.fn(),
    onNudgeSeen: vi.fn(),
    say: vi.fn(),
  };
  const all = {
    pace: pace(),
    me: 0,
    playing: true,
    seatName,
    nudged: null,
    nudgeRefusal: null,
    ...calls,
    ...props,
  };
  const view = render(<PaceNotices {...all} />);
  return {
    ...calls,
    again: (next: Partial<Parameters<typeof PaceNotices>[0]>) =>
      view.rerender(<PaceNotices {...all} {...next} />),
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(T0);
});
afterEach(() => {
  vi.useRealTimers();
});

describe("the table's pace among its notices", () => {
  it("says nothing until the pace's first time, then who it waits for and for how long", () => {
    const { say } = shown();
    expect(screen.queryByText(/Waiting for Bob/)).toBeNull();
    act(() => void vi.advanceTimersByTime(59_000));
    expect(screen.queryByText(/Waiting for Bob/)).toBeNull();
    expect(say).not.toHaveBeenCalled();
    act(() => void vi.advanceTimersByTime(1_100));
    const notice = screen.getByText(/Waiting for Bob/);
    expect(notice).toHaveTextContent("Waiting for Bob · 1:00");
    // In words for a screen reader, and said once, not every second.
    expect(notice).toHaveTextContent("1 minute");
    expect(say).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenCalledWith("The table is waiting for Bob.");
    act(() => void vi.advanceTimersByTime(5_000));
    expect(notice).toHaveTextContent("Waiting for Bob · 1:05");
    expect(say).toHaveBeenCalledTimes(1);
    // Not yet to be nudged.
    expect(screen.queryByRole("button", { name: "Nudge Bob" })).toBeNull();
  });

  it("offers each other player one nudge past the second time", () => {
    const { onNudge, again } = shown({
      pace: pace({ waiting: [{ seat: 1, for_ms: 121_000, nudged_by: [] }] }),
    });
    fireEvent.click(screen.getByRole("button", { name: "Nudge Bob" }));
    expect(onNudge).toHaveBeenCalledWith(1);
    // The server tells the table who nudged: this player's nudge is used for this wait.
    again({
      pace: pace({ waiting: [{ seat: 1, for_ms: 122_000, nudged_by: [0] }] }),
    });
    expect(screen.queryByRole("button", { name: "Nudge Bob" })).toBeNull();
    expect(screen.getByText(/Waiting for Bob/)).toHaveTextContent("· nudged");
    // Bob acts: the table waits for him from now, and the notice goes.
    again({
      pace: pace({ waiting: [{ seat: 1, for_ms: 0, nudged_by: [] }] }),
    });
    expect(screen.queryByText(/Waiting for Bob/)).toBeNull();
  });

  it("tells the player waited for, who cannot nudge themselves, and shows who nudged them", () => {
    const { say, onNudgeSeen } = shown({
      me: 1,
      pace: pace({ waiting: [{ seat: 1, for_ms: 130_000, nudged_by: [0] }] }),
      nudged: { by: 0, at: T0 },
    });
    expect(screen.getByText(/The table is waiting for you/)).toHaveTextContent(
      "The table is waiting for you · 2:10",
    );
    expect(say).toHaveBeenCalledWith("The table is waiting for you.");
    expect(screen.queryByRole("button", { name: /^Nudge/ })).toBeNull();
    expect(
      screen.getByText("Ada nudged you: the table is waiting for you"),
    ).toHaveAttribute("role", "status");
    // The nudge's notice goes by itself.
    act(() => void vi.advanceTimersByTime(NUDGE_SHOWN_MS + 10));
    expect(onNudgeSeen).toHaveBeenCalledTimes(1);
  });

  it("gives a player with more time twice as long, and says so", () => {
    shown({
      pace: pace({
        more_time: [1],
        waiting: [{ seat: 1, for_ms: 100_000, nudged_by: [] }],
      }),
    });
    // 100 seconds in: Steady would say so after 60, but Bob has 120.
    expect(screen.queryByText(/Waiting for Bob/)).toBeNull();
    act(() => void vi.advanceTimersByTime(21_000));
    expect(screen.getByText(/Waiting for Bob/)).toHaveTextContent(
      /^Waiting for Bob · 2:00\s*2 minutes · has more time$/,
    );
    expect(screen.queryByRole("button", { name: "Nudge Bob" })).toBeNull();
  });

  it("offers no nudge to one who only watches, and none at a table without times", () => {
    const late = [{ seat: 1, for_ms: 500_000, nudged_by: [] }];
    const { again } = shown({
      me: null,
      playing: false,
      pace: pace({ waiting: late }),
    });
    expect(screen.getByText(/Waiting for Bob/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nudge Bob" })).toBeNull();
    again({
      me: 0,
      playing: true,
      pace: pace({
        pace: "relaxed",
        notice_seconds: null,
        nudge_seconds: null,
        waiting: late,
      }),
    });
    expect(screen.queryByText(/Waiting for Bob/)).toBeNull();
    again({ pace: null });
    expect(screen.queryByText(/Waiting/)).toBeNull();
  });

  it("says why a nudge was refused", () => {
    shown({ nudgeRefusal: "You have nudged that player already." });
    expect(
      screen.getByText("You have nudged that player already."),
    ).toHaveAttribute("role", "status");
  });
});
