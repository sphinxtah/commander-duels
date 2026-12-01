export type Preferences = {
  reducedMotion: boolean;
  largeText: boolean;
  /** "I need more time" (v1.0.0): at a table with a pace, twice as long before the table says
   * how long it has waited for this player and before the others may nudge them. The account's
   * own, told to the tables it plays at. */
  moreTime: boolean;
};
export const defaultPreferences: Preferences = {
  reducedMotion: false,
  largeText: false,
  moreTime: false,
};
export function readPreferences(): Preferences {
  try {
    const value: unknown = JSON.parse(
      localStorage.getItem("cd.preferences.v1") ?? "null",
    );
    if (typeof value !== "object" || value === null) return defaultPreferences;
    const record = value as Record<string, unknown>;
    return {
      reducedMotion: record.reducedMotion === true,
      largeText: record.largeText === true,
      moreTime: record.moreTime === true,
    };
  } catch {
    return defaultPreferences;
  }
}
export function savePreferences(value: Preferences): boolean {
  try {
    localStorage.setItem("cd.preferences.v1", JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}
