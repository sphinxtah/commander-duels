import { describe, expect, it } from "vitest";
import { repeatable, repeatLabel } from "./repeat";
import type { Prompt, PromptOption } from "./types";

function option(
  id: string,
  action: PromptOption["action"],
  fields: Partial<PromptOption> = {},
): PromptOption {
  return {
    id,
    action,
    label: null,
    object_id: null,
    seat: null,
    selected: false,
    ...fields,
  };
}

function prompt(
  kind: Prompt["kind"],
  options: PromptOption[],
  more: number | null = null,
): Prompt {
  return {
    id: "p",
    kind,
    message: "",
    detail: null,
    options,
    amounts: null,
    piles: null,
    xmage_query: null,
    repeat: { more },
  };
}

describe("one answer for the rest of a group (v1.0.0)", () => {
  it("repeats a target not yet chosen, a yes or a no, and a trigger put first", () => {
    const target = prompt("choose_target", []);
    expect(repeatable(target, option("1", "choose", { seat: 1 }))).toBe(true);
    expect(repeatable(target, option("2", "choose", { object_id: "o7" }))).toBe(
      true,
    );
    // Not one already chosen (pressing it again takes it back), nor Done or Cancel.
    expect(
      repeatable(
        target,
        option("3", "choose", { object_id: "o8", selected: true }),
      ),
    ).toBe(false);
    expect(repeatable(target, option("4", "done"))).toBe(false);
    expect(repeatable(target, option("5", "cancel"))).toBe(false);

    const may = prompt("yes_no", []);
    expect(repeatable(may, option("1", "yes"))).toBe(true);
    expect(repeatable(may, option("2", "no"))).toBe(true);

    const order = prompt("order_triggers", []);
    expect(repeatable(order, option("1", "put_first"))).toBe(true);

    // Nothing else: a pass, a mode, a payment.
    expect(repeatable(prompt("priority", []), option("1", "pass"))).toBe(false);
    expect(
      repeatable(prompt("choose_mode", []), option("1", "choose_mode")),
    ).toBe(false);
    expect(repeatable(prompt("pay_mana", []), option("1", "tap_source"))).toBe(
      false,
    );
  });

  it("says in the question's own terms what ticking the box does", () => {
    expect(repeatLabel(prompt("choose_target", [], 11))).toBe(
      "The same target for the other 11",
    );
    expect(repeatLabel(prompt("choose_target", [], 1))).toBe(
      "The same target for the other one",
    );
    expect(repeatLabel(prompt("choose_target", [], 1200))).toBe(
      "The same target for the other 1,200",
    );
    // The engine could not count them: the like question was just answered.
    expect(repeatLabel(prompt("yes_no", [], null))).toBe(
      "The same answer for the rest of these",
    );
    expect(repeatLabel(prompt("yes_no", [], 3))).toBe(
      "The same answer for the other 3",
    );
    expect(repeatLabel(prompt("order_triggers", []))).toBe(
      "Put every trigger with the same words first",
    );
  });
});
