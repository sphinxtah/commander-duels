import { describe, expect, it } from "vitest";
import { readPreferences, savePreferences } from "./preferences";

describe("device preferences", () => {
  it("recovers from corrupted or unexpected browser data", () => {
    for (const value of ["{broken", "null", "42", '{"largeText":"false"}']) {
      localStorage.setItem("cd.preferences.v1", value);
      expect(readPreferences()).toEqual({
        largeText: false,
        reducedMotion: false,
        moreTime: false,
      });
    }
  });
  it("persists user choices", () => {
    const chosen = { largeText: true, reducedMotion: true, moreTime: true };
    expect(savePreferences(chosen)).toBe(true);
    expect(readPreferences()).toEqual(chosen);
    // What an earlier version stored has no "I need more time" (v1.0.0): it is off.
    localStorage.setItem(
      "cd.preferences.v1",
      JSON.stringify({ largeText: true, reducedMotion: false }),
    );
    expect(readPreferences()).toEqual({
      largeText: true,
      reducedMotion: false,
      moreTime: false,
    });
  });
});
