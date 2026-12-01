import { passingText } from "../PriorityPanel";
import type { PriorityControls } from "../types";
import gameStyles from "../game.module.css";
import styles from "./screen.module.css";

/** A pass in progress, at the top of the prompt column (UI07): what the engine passes until,
 * and Stop passing, which Escape also does from anywhere on the table. Since v0.9.12 also what
 * the seat yields to, when it is in no pass, and since v1.0.0 the answers it has given for the
 * rest of a group (repeat.ts), which the same press and the same key stop. */
export function PassingNotice({
  passing,
  yields = [],
  repeats = [],
  disabled,
  onStop,
}: {
  passing: PriorityControls["passing"];
  yields?: string[];
  repeats?: string[];
  disabled: boolean;
  onStop(): void;
}) {
  if (!passing && yields.length === 0 && repeats.length === 0) return null;
  const passes = passing
    ? passingText(passing)
    : yields.length > 0
      ? `Passing for ${yields.join(", ")}.`
      : null;
  return (
    <p className={styles.passingNotice} role="status">
      <span>
        {passes}
        {passes && repeats.length > 0 && " "}
        {repeats.length > 0 && `Repeating: ${repeats.join("; ")}.`}
      </span>
      <button
        type="button"
        className={gameStyles.primaryButton}
        disabled={disabled}
        aria-keyshortcuts="Escape"
        onClick={onStop}
      >
        {passes ? "Stop passing" : "Stop repeating"}
      </button>
    </p>
  );
}
