import { describe, expect, it } from "vitest";
import {
  NO_ACCOUNT_FILTERS,
  NO_EVENT_FILTERS,
  accountQuery,
  ago,
  axisSteps,
  bucketLabel,
  counted,
  detailWords,
  eventQuery,
  fileHref,
  isoDay,
  rangeOf,
  signed,
} from "./activity";

// What the Activity tab asks and says (v1.0.5).

describe("the trends' ranges", () => {
  const today = new Date(2026, 11, 3, 18, 47);

  it("end today, in the reader's own calendar", () => {
    expect(isoDay(today)).toBe("2026-12-03");
    expect(rangeOf("30d", today, null)).toEqual({
      from: "2026-11-04",
      to: "2026-12-03",
      bucket: "day",
    });
    expect(rangeOf("90d", today, null).from).toBe("2026-09-05");
    // Twelve calendar months, this one included.
    expect(rangeOf("12m", today, null)).toEqual({
      from: "2026-01-01",
      to: "2026-12-03",
      bucket: "month",
    });
  });

  it("start at the first account, in days while they fit the chart", () => {
    const local = (year: number, month: number, day: number) =>
      new Date(year, month - 1, day, 12).toISOString();
    expect(rangeOf("all", today, local(2026, 10, 20))).toEqual({
      from: "2026-10-20",
      to: "2026-12-03",
      bucket: "day",
    });
    expect(rangeOf("all", today, local(2026, 3, 1)).bucket).toBe("week");
    expect(rangeOf("all", today, local(2023, 3, 1)).bucket).toBe("month");
    // A site with no account yet has today alone.
    expect(rangeOf("all", today, null).from).toBe("2026-12-03");
  });

  it("name a point by its day, its week or its month", () => {
    expect(bucketLabel("2026-11-10", "day")).toBe("Nov 10");
    expect(bucketLabel("2026-11-08", "week")).toBe("Week of Nov 8");
    expect(bucketLabel("2026-11-01", "month")).toBe("Nov 2026");
  });

  it("count in the measure's own words", () => {
    expect(counted("signups", 1)).toBe("1 sign-up");
    expect(counted("signups", 1234)).toBe("1,234 sign-ups");
    expect(counted("players", 2)).toBe("2 accounts played");
  });

  it("draw an axis of at most four round steps above nothing", () => {
    expect(axisSteps(0)).toEqual([0, 1]);
    expect(axisSteps(1)).toEqual([0, 1]);
    expect(axisSteps(3)).toEqual([0, 1, 2, 3]);
    expect(axisSteps(18)).toEqual([0, 5, 10, 15, 20]);
    expect(axisSteps(350)).toEqual([0, 100, 200, 300, 400]);
    expect(axisSteps(1001)).toEqual([0, 500, 1000, 1500]);
  });
});

describe("what the reports ask", () => {
  it("sends nothing for a filter left open", () => {
    expect(accountQuery(NO_ACCOUNT_FILTERS, "America/Phoenix")).toEqual({
      sort: "joined",
      order: "desc",
      tz: "America/Phoenix",
    });
    expect(
      accountQuery(
        {
          ...NO_ACCOUNT_FILTERS,
          q: "  ada ",
          status: "banned",
          role: "player",
          seen: "older_month",
          played: "no",
          joinedFrom: "2026-11-01",
          joinedTo: "2026-11-30",
          sort: "tokens",
          order: "asc",
        },
        "UTC",
      ),
    ).toEqual({
      q: "ada",
      status: "banned",
      role: "player",
      seen: "older_month",
      played: "no",
      joined_from: "2026-11-01",
      joined_to: "2026-11-30",
      sort: "tokens",
      order: "asc",
      tz: "UTC",
    });
  });

  it("names the groups only when some are left out, and one kind in their place", () => {
    expect(eventQuery(NO_EVENT_FILTERS, "UTC")).toEqual({ tz: "UTC" });
    expect(
      eventQuery(
        { ...NO_EVENT_FILTERS, groups: ["games", "tokens"], user: "u1" },
        "UTC",
      ),
    ).toEqual({ user: "u1", group: ["games", "tokens"], tz: "UTC" });
    expect(
      eventQuery(
        {
          ...NO_EVENT_FILTERS,
          groups: ["games"],
          kind: "signed_up",
          from: "2026-11-01",
          to: "2026-11-30",
        },
        "UTC",
      ),
    ).toEqual({
      kind: ["signed_up"],
      from: "2026-11-01",
      to: "2026-11-30",
      tz: "UTC",
    });
  });

  it("addresses a report's file with the same filters", () => {
    expect(
      fileHref(
        "events",
        eventQuery(
          { ...NO_EVENT_FILTERS, groups: ["games", "tokens"], user: "u1" },
          "America/Phoenix",
        ),
      ),
    ).toBe(
      "/api/v1/admin/activity/events.csv?user=u1&group=games&group=tokens&tz=America%2FPhoenix",
    );
    expect(fileHref("accounts", accountQuery(NO_ACCOUNT_FILTERS, "UTC"))).toBe(
      "/api/v1/admin/activity/accounts.csv?sort=joined&order=desc&tz=UTC",
    );
  });
});

describe("what a line says", () => {
  it("says tokens with their sign", () => {
    expect(signed(50)).toBe("+50");
    expect(signed(-746)).toBe("−746");
    expect(signed(5000)).toBe("+5,000");
  });

  it("writes details as the audit log does, without the empty ones", () => {
    expect(
      detailWords({
        amount: 100,
        reason: "Thanks",
        until: null,
        roles: ["a", "b"],
        note: "",
      }),
    ).toBe("amount: 100 · reason: Thanks · roles: a, b");
    expect(detailWords({})).toBe("");
  });

  it("says how long ago in the largest unit that fits", () => {
    const now = new Date("2026-12-04T02:00:00Z");
    expect(ago(null, now)).toBe("Never");
    expect(ago("2026-12-04T01:59:50Z", now)).toBe("Just now");
    expect(ago("2026-12-04T01:20:00Z", now)).toBe("40 minutes ago");
    expect(ago("2026-12-03T23:00:00Z", now)).toBe("3 hours ago");
    expect(ago("2026-12-02T02:00:00Z", now)).toBe("2 days ago");
    expect(ago("2026-08-04T02:00:00Z", now)).toBe("4 months ago");
    expect(ago("2024-08-04T02:00:00Z", now)).toBe("2 years ago");
  });
});
