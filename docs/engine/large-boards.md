# Large boards (v0.9.12)

A Commander game can hold hundreds of permanents: thirty tokens to attack with, thirty triggers of one enchantment. This is the foundation for playing such a board without thirty answers a step: the specification's section 14. The finished player-facing workflow (section 27) is v1.0.0's, and is here too: batches on the table, pace held to, repeats, and yields that outlast the turn. Everything here is in the game, and each part is exercised by a test.

| Part | Where | Tested by |
| --- | --- | --- |
| [What a pile may hide](#what-a-pile-may-hide) | `web/src/game/table/groups.ts` | `groups.test.ts` |
| [Batch declarations](#batch-declarations) | `engine/…/Automation.java`, `api/games.py`, `web/src/game/batch.ts` | `AutomationTest`, `LargeBoardsTest`, `tests/test_games.py`, `batch.test.ts`, `PromptPanel.test.tsx` |
| [Yields](#yields) | `engine/…/Automation.java`, `Prompts.java` | `AutomationTest`, `LargeBoardsTest`, `PromptPanel.test.tsx`, `PriorityPanel.test.tsx` |
| [Repeats](#repeats-v100) (v1.0.0) | `engine/…/Automation.java`, `SeatCommand.java`, `api/games.py`, `web/src/game/repeat.ts` | `AutomationTest`, `LargeBoardsTest`, `tests/test_games.py`, `repeat.test.ts`, `PromptPanel.test.tsx`, `GameScreen.test.tsx` |
| [Animation speed and reduced clutter](#animation-speed-and-reduced-clutter) | `web/src/game/table/types.ts`, `layout.ts` | `layout.test.ts`, `tableSettings.test.ts` |
| [Pace policies](#pace-policies) | `api/table_profiles.py` | `tests/test_table_profiles.py` |
| [Performance fixtures and baselines](#performance-fixtures-and-baselines) | `LargeBoardsTest`, `largeBoard.test.ts` | themselves |

## What a pile may hide

The table stacks identical lands into a pile and identical tokens into a group (since v0.3.0). The rule for "identical" is now one definition, checked against the engine's contract:

- **Every field is classified.** Each field of a permanent and of its card in the seat's view (`contracts/engine-seat-view.schema.json`) is one of:
  - **which**: says which object it is, never what it is like (`id`). It is no part of a pile's key.
  - **alike**: two permanents in one pile have the same value: controller, owner, name, mana cost, type line, power, toughness, rules text, tapped, summoning sick, damage, counters.
  - **alone**: a permanent with it set stands on its own: attacking, blocking, attached to something, hidden from the seat.
- **And what the prompt offers.** Two permanents share a pile only when the open prompt offers the same choices for both, in the same words. One chosen in the prompt stands alone.
- **A new field cannot slip through.** `PERMANENT_FIELDS` and `CARD_FIELDS` must name every field of the TypeScript types (the build fails otherwise), and `groups.test.ts` reads the contract and fails when it holds a field they do not. So nothing a player could tell two permanents apart by is left out of a pile's key by oversight.
- **Fixed with it.** A land's pile was keyed by its name, its controller, whether it is tapped and its choices. A land an effect had turned into another type, or given an ability, hid among its namesakes. Lands are now held to every "alike" field, as tokens were.
- **Identity is kept.** A pile is drawing only. Every member is still its own card, with its own button and its own choices; a pile past its cap opens to all its members ("Show all 7 Soldier Token"). Commanders, attackers, blockers and anything with something attached are never piled.

## Batch declarations

At a `declare_attackers` or `declare_blockers` prompt a seat may name several of the creatures the prompt offers in one command, instead of one command a creature:

```json
{"type": "submit_choice", "prompt_id": "…", "payload": {"batch": {"objects": ["o41", "o42", "o43"], "then": {"seat": 2}}}}
```

- **Checked whole, first.** Every object must be one the open prompt offers to declare (or, with `"declare": false`, one already declared), and none twice. A batch that fails is refused whole (`422 invalid_batch`, naming the object) and declares nothing: the prompt and its revision are as they were.
- **Declared as one alone is.** The first object is the command's own answer. The rest follow as the prompt opens again, each answered by the engine with the option the prompt itself offers. XMage declares each attacker or blocker exactly as it does one given by hand, so a batch cannot make a declaration the rules do not allow.
- **Never confirmed for the player.** A batch does not press Done. The prompt comes back with the creatures declared, and Done stays the seat's own: XMage checks the whole declaration then, as it always has.
- **The question after a declaration.** XMage may ask which player, planeswalker or battle an attacker attacks, or which attacker a blocker blocks. A batch may carry the answer (`then`: an `object_id` or a `seat`). One that does not leaves the first such question to the seat, and gives the seat's answer to the questions that follow for the rest of the batch: the seat is asked once.
- **When it ends early.** With what it has declared left declared, and a line in the seat's messages saying how far it got and why: when the game asks anything else (a cost to pay), when the answer it carries is not offered, when one of its creatures can no longer be declared, or when the seat answers the declaration itself.
- **At most 250** objects a batch.
- **In the journal** each step is an ordinary answer (marked `"automatic": "batch"`), so a game taken up again plays them as it plays any other. The batch itself is not kept: a recovery in the middle of one leaves the seat its prompt, with what was declared.
- **In the web** the prompt panel offers one button for each name the declaration offers two or more of, the declared apart from the undeclared: "Attack with all 12 Goblin", "Stop attacking with all 8 Goblin", "Block with all 5 Saproling". They are ordinary buttons in the panel, in the tab order with every other choice.

### On the table (v1.0.0)

The owner's decision 47 (2026-11-30): the defender first, then the whole pile.

- **A pile's own button.** At a declaration, a pile of like creatures that the prompt offers to declare, every one of them, has one button where it stands: "Attack with all 12", or "Block with all 5". It lies over the pile's top edge, never wider than the pile and clear of the pile's count, which still opens every member; on a pile drawn as one card (reduced clutter) it says "All 12". Its name for a screen reader says the whole of it ("Attack Bob with all 12 Goblin Token"). It sends the same batch the panel's button does, for that pile's members.
- **The defender first.** Where the seat may attack two or more players, and has several like creatures to declare, the defender is chosen before the attackers: by pressing a player's portrait on their plate (pressed again, nobody is chosen), or in the prompt panel's "Aim at" group, a radio group with each of those players and "Ask me". The chosen player's plate says **Defender**. Every batch of attackers, a pile's and the panel's, then says whom it attacks ("Attack Bob with all 12") and carries the answer (`then: {"seat": n}`), so the game does not ask. With nobody chosen the game asks once, as before. Only the players the seat may attack now are offered: never a teammate, and at King's Table only those in reach. A planeswalker or a battle is attacked creature by creature, and the game asks.
- **Nothing is confirmed.** A pile's button declares; **Done** stays the player's own, and the choice of defender is forgotten when the declaration ends.
- **Both painters, pointer and keyboard.** The pile's button and the plate's pill are drawn by the DOM whichever painter draws the table, as the Alliance button is. Each is an ordinary button; the chooser is an ordinary radio group.
- `web/src/game/batch.ts` (`defendersOf`, `pileBatch`), `table/DomLayer.tsx`, `table/PlayerPlate.tsx`, `PromptPanel.tsx`. Tests: `batch.test.ts`, `DomLayer.test.tsx`, `PlayerPlate.test.tsx`, `PromptPanel.test.tsx`, `GameScreen.test.tsx`; a journey in `e2e/table.spec.ts`, in the scene and on the plain table.

## Yields

A priority prompt with an object on top of the stack offers **yield**: "Pass, and keep passing for Impact Tremors". It passes now, and the engine passes again for the seat each time priority comes with an object of the same source, the same words and the same controller on top.

A yield ends:

- **when what the seat can do has changed** since it yielded: the prompt's choices other than its passes are not the ones it had then (a card drawn, a land untapped, a new ability). The prompt is then the seat's to answer, with a line saying why;
- **at the end of the turn** it was made in;
- **when the seat cancels its passes** (`set_priority` with `cancel_passes`, the panel's "Stop yielding", or Escape).

And it never does more than it says:

- Anything else on top of the stack is the seat's to answer, and leaves the yield as it is.
- It never answers for a player whose turn the seat controls, and never anything but a priority prompt.
- It is a choice of the prompt, not of the stack object: a click on the stack cannot pass.
- It is named by what the seat reads on the stack. A spell or a source hidden from the seat is "this spell" or "this ability".
- The seat's view says what it yields to (`priority.yields`).
- In the journal each pass is an ordinary answer (`"automatic": "yield"`). Yields are not kept across a recovery.

XMage's own pass modes ("pass until the stack resolves" and the rest, UI07) are unchanged. They pass for everything until a point in the turn; a yield passes for one source only, and stops as soon as the seat has something new to do.

### Until the player stops it (v1.0.0)

The owner's decision 52 (2026-11-30): a second yield beside the first, for any source. The priority prompt offers **"Pass, and keep passing for Impact Tremors until you stop it"** (the option's action is `yield_always`). It is the same yield, with two differences:

- **It outlasts the turn.** Nothing about a turn ending ends it.
- **It ends when the seat gains a response it did not have when it yielded**: a spell it can now cast, an ability it can now use, a card it did not hold. Having *less* to do never ends it (lands tapped, a spell no longer castable), since a turn later what a seat can do always differs. Mana abilities are left out of the comparison: mana alone is not a response, and what it would pay for is a choice of its own. The prompt is then the seat's, with a line saying why.

"Stop yielding" and Escape end it as they end any yield (`cancel_passes`). The seat's view lists it in `priority.yields` and again in `priority.lasting_yields`; in the journal each pass is an ordinary answer (`"automatic": "yield"`), and choosing it is kept apart from the turn's yield (code `yl:`).

## Repeats (v1.0.0)

The owner's decisions 50 and 51 (2026-11-30). Identical triggers and copies ask the same question one after another: twenty tokens each asking which target, twelve "you may" triggers each asking yes or no, ten of one trigger and ten of another asking nineteen times which goes on the stack first. (XMage orders like triggers itself, without asking, only when *all* that wait are alike.) A seat may give its answer **for the rest of them too**:

```json
{"type": "submit_choice", "prompt_id": "…", "payload": {"repeat": {"option_id": "3"}}}
```

- **Which answers.** A target of a `choose_target` prompt (a player or an object, not yet chosen; never Done or Cancel), the yes or the no of a `yes_no` prompt, and a trigger put first at an `order_triggers` prompt. A target and a yes or no only where the question is asked for an object on the stack. Anything else is refused (`422 invalid_repeat`) and answers nothing.
- **What it answers.** The command answers the open prompt as the option alone would. After it the engine answers each prompt that is **the same question**: the same kind and the same words, asked for an object of the same source, the same words and the same controller on top of the stack (as a yield names its object), with **the same answer** (the same player or object, the same yes or no). An order is repeated by its words: at each later `order_triggers` prompt a trigger of the same words goes first.
- **Only that question.** Anything else the game asks is the seat's, and does not end the repeat: a group's order and its targets are asked in turn, and each may have its own repeat (at most 32 a seat).
- **Once an object.** A repeat answers once for each object of the stack. A question the same object asks again (an effect that offers to repeat itself) is the seat's, so a repeated yes cannot run for ever.
- **When the prompt says so.** A prompt whose answer is worth repeating says it (`prompt.repeat`): `more` is how many more of the like wait, counted from the stack under the top and the asked player's triggers yet to be put there, or null where the engine cannot count them (the like question was just answered: copies made one at a time) and for an order, whose group is the options of one label. The engine takes a repeat whether or not the prompt offered one.
- **It ends**, being for the group at hand:
  - when none of the group waits any more: nothing of that source and words is on the stack or yet to be put there; for an order, when no trigger of those words is left to order, or the seat has priority (everything is on the stack);
  - when its answer is not offered: the target left, or is already chosen. The seat is asked, and told why ("No longer repeating "Bob for Warstorm Surge": that answer is not offered here.");
  - when the seat has priority with **anything else on top of the stack**, which is a response made since, or does anything there but pass (mana abilities aside);
  - at the end of the turn, and when the seat cancels its passes (`set_priority` with `cancel_passes`, "Stop repeating", Escape).
- **Never** for a player whose turn the seat controls, and never part of a choice of several (a prompt with something already chosen).
- The seat's view says what is repeated, as the seat reads it (`priority.repeats`: "Bob for Warstorm Surge", "Whenever … first").
- In the journal the command is an ordinary answer, and each answer the engine gives is one too (`"automatic": "repeat"`). Repeats are not kept across a recovery.

**What the owner was told, and where the build differs.** The question put to him said a repeat ends "when the game asks you anything else". It does not: the order of a group and the targets of its triggers are asked alternately, so a repeat that ended at any other question would never outlive the second trigger. What stands in its place is the rule above: it answers *only* its own question, and ends at the seat's priority with anything else on top of the stack. The specification's test, that a newly available response interrupts automation, is that rule.

**In the web** (`web/src/game/repeat.ts`): a prompt that says its answer may be repeated has one box above its choices, "The same target for the other 11" ("The same answer for…", "Put every trigger with the same words first"), with what it does and when it ends read beside it. Ticked, the answer pressed next, in the prompt column or on the table, is sent as a repeat. A new prompt starts unticked. The priority panel and the notice at the top of the prompt column say what is repeated, with **Stop repeating**; Escape stops repeats with passes and yields.

`Automation.java` (`repeat`, `repeatStep`, `offered`, `Table`), `SeatCommand.repeat`, `PromptView.repeat`. Tests: `AutomationTest` (the rules, on prompts made by hand), `LargeBoardsTest` (`oneAnswerIsRepeatedForTheRestOfAGroup`, `aLastingYieldPassesInLaterTurnsToo`: real games); `repeat.test.ts`, `PromptPanel.test.tsx`, `PriorityPanel.test.tsx`, `GameScreen.test.tsx`.

## Animation speed and reduced clutter

Both are the table's device settings (`cd.table.v1`, Settings › Display & accessibility and the Game menu):

- **Animation speed**: Normal, Fast or Faster (since v0.3.0). Reduce motion stills the table whatever it says.
- **Reduced clutter** (v0.9.12): a pile of like lands or tokens is drawn as one card with its count, instead of a fan of up to five. Nothing is hidden: the count opens every member, and each is still chosen by itself.

## Pace policies

A table's pace is a word its players agreed to (the [Rule Zero profile](../tables.md#rule-zero-table-profiles-v0912)'s `pace`). A **pace policy** says what the word means in numbers (`GET /api/v1/me/table-presets`, `paces`):

| Pace | The table says who it waits for after | The others may nudge after |
| --- | --- | --- |
| Relaxed | never | never |
| Steady | 60 s | 120 s |
| Brisk | 30 s | 60 s |

- **More time for a player who asks.** Each threshold is doubled (`extended_factor`).
- **Defined, not enforced, in v0.9.12.** Nothing measured a decision against them then (`enforced` was false).
- **Held to since v1.0.0, by naming and nudging alone** ([pace at the table](../tables.md#pace-at-the-table-v100); the owner's decisions 45 and 46). A table's game says who it waits for, says for how long past the first time, and lets each other player nudge once past the second. "I need more time" is an account setting, and the player's plate says so. `enforced` is true for Steady and Brisk.
- **Apart from the response timer.** The response timer is a player's own device passing for its own player when it has nothing to answer, by that player's setting ([the game screen](../game-screen.md#the-response-timer-v030)). A pace policy belongs to the table, and never passes, concedes or moves for anyone.

## Performance fixtures and baselines

Three fixtures build a board of 600 permanents and measure what it costs. Each prints its numbers and fails only above a ceiling several times what was measured, so that a real regression fails it and a slow machine does not.

| Fixture | Board | Measured | Ceiling |
| --- | --- | --- | --- |
| `LargeBoardsTest.aBoardOfHundredsOfTokensIsBuiltAndSentWithinBudget` | Duel, 300 Goblin tokens a seat | A seat's snapshot built and serialized: median 2.8 to 3.7 ms, worst 10.6 to 20.1 ms over three runs; 264,295 bytes of JSON; `declare_attackers` offers 302 choices | 250 ms median, 2 MB |
| `LargeBoardsTest.sixSeatsOfTokensAreBuiltAndSentWithinBudget` | King's Table, six seats, 100 Goblin tokens each | 137 snapshots: median 2.7 ms, worst 24.3 ms; 310,905 bytes; `declare_attackers` offers 102 choices | 250 ms median, 2 MB |
| `largeBoard.test.ts` | The table's model and layout of 300 tokens a seat, one in ten unlike every other | 600 permanents in 68 units; model and layout median 22.3 ms, worst 33.0 ms | 1.5 s median |

Measured on the development machine on 2026-11-13 (the engine on Java 21, the table in Node). The hosted checks print the same lines in the engine job's and the web job's logs.

What the numbers say:

- **The engine is not the limit.** A view of 600 permanents costs a few milliseconds to build and is about 300 kB of JSON before any compression.
- **The choices were.** Declaring 300 attackers by hand is 300 commands; a batch is one, and Done.
- **The table stays readable.** 600 permanents are 68 units on the table, because like tokens pile.

## Keyboard

Every part is reached without a pointer:

- Each member of a pile keeps its own button, and a pile's count is a button that opens all of them.
- The batch buttons and the yield are ordinary buttons in the prompt panel, which lists every choice of the open prompt ([the game screen](../game-screen.md#keyboard-ui04)).
- "Stop yielding" and "Stop repeating" are buttons in the priority panel, and Escape cancels passes, yields and repeats alike.
- The repeat is an ordinary checkbox above the prompt's choices, described by what it does; ticked, it holds for a choice made on the table too.
- Reduced clutter and animation speed are ordinary form controls.

## Not yet

Everything section 27 asks is built in v1.0.0: the defender chosen before a batch on the table itself, a pile's own batch button where it stands ([on the table](#on-the-table-v100)), pace policies shown and held to, with the accommodation as an account setting ([pace policies](#pace-policies)), repeated targets, answers and trigger orders given once for a group ([repeats](#repeats-v100)), and yields that outlast the turn ([until the player stops it](#until-the-player-stops-it-v100)).

Still open:

- A repeat does not cover a choice of several targets (two target creatures), a mode, an amount or a payment: each of those is asked every time.
- A team's triggers (Two-Headed Giant) are counted for the asked player only, so `more` may say fewer than wait; the repeat itself answers them all the same.
- Neither a yield nor a repeat is kept across a recovery or a save: the seat is asked again from where the journal's answers stop.
