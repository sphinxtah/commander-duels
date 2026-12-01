import type { Prompt, PromptOption } from "./types";

/**
 * One answer for the rest of a group (v1.0.0, the specification's section 27; the owner's
 * decisions 50 and 51). Identical triggers and copies ask the same question one after another:
 * which target, yes or no, which of them goes on the stack first. Where the engine says the
 * question waits again (`prompt.repeat`), the player may tick one box and answer once: the engine
 * gives the same answer to the rest (docs/engine/large-boards.md).
 *
 * The engine keeps to the group at hand. A repeat ends when none of the group waits, when its
 * answer is not offered, when the player has priority with anything else on top of the stack or
 * does anything there but pass, at the end of the turn, and on Escape.
 */

/** Whether the engine would take this option of this prompt as an answer to repeat. */
export function repeatable(prompt: Prompt, option: PromptOption): boolean {
  if (prompt.kind === "order_triggers") return option.action === "put_first";
  if (prompt.kind === "yes_no")
    return option.action === "yes" || option.action === "no";
  if (prompt.kind === "choose_target")
    return (
      option.action === "choose" &&
      !option.selected &&
      (option.object_id !== null || option.seat !== null)
    );
  return false;
}

/** The box's label: what ticking it does, in the question's own terms. */
export function repeatLabel(prompt: Prompt): string {
  const more = prompt.repeat?.more ?? null;
  const rest =
    more === null
      ? "the rest of these"
      : more === 1
        ? "the other one"
        : `the other ${more.toLocaleString("en-US")}`;
  switch (prompt.kind) {
    case "order_triggers":
      return "Put every trigger with the same words first";
    case "yes_no":
      return `The same answer for ${rest}`;
    default:
      return `The same target for ${rest}`;
  }
}

/** What the box means and when it ends, read with it. */
export const REPEAT_MEANS =
  "The game gives your answer again each time it asks this same question for the same card. " +
  "It stops when the answer is no longer possible, when anything else goes on the stack, " +
  "when the turn ends, or when you press Escape.";
