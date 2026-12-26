# Human seat and per-seat views (v0.0.3)

> **Since v0.0.6** the API's own games use the same seats on the engine's service routes; see [games through the API](../games.md). The development endpoints below stay for scripts.
>
> **Since v0.0.4** a game seats two to four players, any mix of human and bot, in Legacy or Commander. Each human seat has its own token, prompt and view. The prompt mechanics and view rules below still hold; the endpoint shapes, results and seat rules are updated here for v0.0.4. The Commander tables, new prompt kinds and commander fields are in [Commander tables](commander-tables.md).

v0.0.3 is the second slice of milestone M0. A human seat plays a Legacy Two Player Duel against an XMage computer player through XMage's own `HumanPlayer`. Each blocking choice becomes a typed prompt with an ID, stale answers are refused, and the seat receives only an authorized view. Development endpoints on the internal engine carry it; FastAPI still refuses game actions, and there is no game UI. [The engine spike](xmage-spike.md) records how XMage's human player waits for answers; this document records what was built on that.

What it proves:
- XMage's unmodified `HumanPlayer` can be driven headless through its query events and response setters.
- Every request the two fixture decks produce has a typed prompt.
- Per-seat views can be built field by field without disclosing concealed cards. Scripted games check this against XMage's own state at every published view.

What it does not prove:
- Anything about a browser client, sign-in or seat ownership.
- Recovery, timers, multiplayer, or prompt families the fixture decks never reach.
- That the bot plays fairly. The bot still searched a full copy of the game state, including the human's hand (AI02; fixed in v0.3.1, see [fair bots](fair-bots.md)).

## How a prompt works

1. **XMage asks.** On the game thread, `HumanPlayer` fires a `PlayerQueryEvent` and then blocks in `waitForResponse`.
2. **The engine publishes.** A listener on the same thread builds the typed prompt and the seat's view. It publishes both at a new revision with a fresh prompt ID (a UUID). XMage's own server builds its views on the game thread too, because the state is only consistent there.
3. **The seat answers.** The answer names the prompt ID, the expected revision and one option ID. The engine checks it under a lock in this order:
   - a repeated action ID returns its first result, or `action_id_reused` if the body differs;
   - a finished game returns `game_over`;
   - a prompt that is not the open one returns `stale_prompt`;
   - a wrong revision returns `stale_revision`;
   - an unsupported prompt returns `unsupported_prompt`;
   - an unknown option returns `invalid_option` (or `invalid_amounts`).
   Refusals leave the prompt open. An accepted answer closes it and bumps the revision.
4. **XMage receives.** Outside the lock, the option's mapped answer goes to XMage through one of `setResponseUUID`, `setResponseBoolean`, `setResponseString` or `setResponseManaType`. XMage validates it again and, if it disagrees, asks again, which publishes a new prompt.

The seat never sends XMage identifiers. Option IDs are numbers scoped to one prompt, and each maps to the exact value `HumanPlayer` expects.

Since v0.9.12 the engine itself may answer a prompt as it opens, on the seat's standing instruction: the rest of a **batch** of attackers or blockers (`payload.batch` instead of `option_id`; a batch that fails its check is `422 invalid_batch`), a **yield** to a source's repeated triggers (the priority prompt's `yield` option, and since v1.0.0 `yield_always`, which outlasts the turn), and since v1.0.0 a **repeat** of one answer for the rest of a group of like questions (`payload.repeat` instead of `option_id`; one that cannot be repeated is `422 invalid_repeat`; a prompt whose answer is worth repeating says so in `repeat`). Each such answer is one the prompt itself offers, reaches XMage as the seat's own would, and is kept in the journal as an ordinary answer. The seat is then shown no prompt for that question ([large boards](large-boards.md)).

### Prompt kinds

| Kind | XMage request | Options | Answer sent to XMage |
| --- | --- | --- | --- |
| `priority` | `SELECT` from `firePriorityEvent` | `pass`; one option per playable object (`play_land`, `cast`, `activate`, `activate_mana`), from `getPlayable`; since v0.2.0 the pass modes (`pass_until_stack_resolved` with a non-empty stack, `pass_until_next_main`, `pass_until_end_of_turn`, `pass_until_next_turn`, `pass_until_end_step_before_my_turn`, `pass_until_my_turn`) | boolean; object UUID; a pass mode is XMage's matching `PlayerAction`, sent as its client does |
| `mulligan` | `ASK` with Mulligan/Keep buttons | `mulligan`, `keep` | boolean |
| `yes_no` | `ASK` (optional effects, "mana will be lost" confirmations) | `yes`, `no`, with XMage's button labels | boolean |
| `choose_target` | `PICK_TARGET` (targets, the starting player, the attacker to block, cards to put on the bottom or discard) | `choose` per candidate (players by seat, objects by opaque ID, already chosen ones marked `selected`); `done` when not required | UUID; boolean |
| `pay_mana` | `PLAY_MANA` | Since v0.1.1 only sources and pool mana that can pay part of the unpaid cost (read from XMage's message, "Pay {R}{R}…"; when it cannot be read, or an effect lets mana be spent as another type, nothing is left out). With nothing that can pay, the detail says "Nothing you control can pay {R}{R}." and only `cancel` is offered. Options, in this order: `use_pool` per mana type in the pool (first since v0.8.0, the owner's word: mana added on purpose before casting is the first choice); `tap_source` per permanent with a usable mana ability, and (since v0.1.1) per hand card whose mana ability works from the hand, labelled with that ability ("Exile Simian Spirit Guide from your hand: Add {R}."); `special_payment` ("Special payment (convoke, delve, improvise)") whenever XMage's own condition for its Special button holds, that is, the seat controls mana special actions during the payment; `cancel` | UUID; mana type; "special"; boolean |
| `declare_attackers` | `SELECT` with possible attackers | `toggle_attacker` per creature; `all_attack`; `done` | UUID; "special"; boolean |
| `declare_blockers` | `SELECT` with possible blockers | `toggle_blocker` per creature that can block one of the attackers now (since v0.6.3), and per creature already blocking; `done` | UUID; boolean |
| `assign_amounts` | `MULTI_AMOUNT` (combat damage among blockers, with or without trample) | `suggested` (XMage's default split); `cancel` when allowed; or a payload of one amount per entry | space-separated amounts; boolean |
| `choose_defender`, `choose_ability`, `choose_choice`, `choose_mode`, `choose_amount`, `order_triggers`, `choose_pile` | Added in v0.0.4; see [Commander tables](commander-tables.md#prompts) | | |
| `choose_name` | Added in v0.4.0; see [Commander tables](commander-tables.md#prompts) | | |
| `unsupported` | `CHOOSE_CHOICE` key choices longer than 1,000 entries, and `PLAY_X_MANA`, which XMage's human player never sends at the pin | none | The game waits until the seat concedes or the game is closed |

None of the unsupported families occurred in the scripted games: the fixture decks have no modal spells, X costs, named choices, piles or simultaneous triggers that need ordering. XMage's `PERSONAL_MESSAGE` events ("You have to attack with...") become the view's `messages`, not prompts.

**Paying beyond the battlefield** (since v0.1.1). XMage lists a spell as castable when mana from the hand (Simian Spirit Guide) or a special payment (convoke, delve, improvise) could pay for it. Before v0.1.1 the payment prompt offered neither, so such a cast could end at a payment whose only option was cancel. After `special_payment`, XMage asks with `choose_ability` which special payment to use, then with `choose_target` which creatures, cards or artifacts it uses, and for convoke sometimes with `choose_choice` for the colour. Pay with mana abilities first: once a special payment is used, XMage refuses further mana abilities for that spell, as its own client does.

## Priority controls

Since v0.2.0 (UI07), on XMage's own human player, so XMage's rules for when a pass ends are the engine's:
- **Pass modes** are options of the priority prompt (above). Choosing one sends XMage the player action its client sends, which passes now and keeps passing until its end. XMage ends a pass early when an object is put on the stack (if the seat stops for new stack objects), and at the declare attackers and declare blockers steps (if it stops there). Choices the seat must make, such as blockers, are still asked.
- **`set_priority`** changes the seat's settings, in the command envelope with no `prompt_id`, so it works while the engine is passing. Its payload holds at least one of:
  - `your_turn` and `opponent_turn`: the steps where an empty stack gives the seat priority, from `upkeep`, `draw`, `main1`, `before_combat`, `end_of_combat`, `main2` and `end_of_turn` (XMage's default: `main1` and `main2` in every turn);
  - `stop_on_new_stack_objects`, `stop_on_attackers`, `stop_on_blockers`: what ends a pass;
  - `pass_after_casting`: false (the default) holds priority after the seat casts or activates;
  - `full_control`: true stops at every step and every new object and holds priority after casting; false restores XMage's defaults;
  - `cancel_passes`: true ends a pass in progress, since v0.9.12 the seat's yields and any batch, and since v1.0.0 its lasting yields and its repeats.
- **The reply** (200) carries the seat's controls as `priority`, the same object as the view's `priority`: the settings above plus `passing`, the pass in progress (`until_my_turn` and the like) or null. A finished game refuses with 409 `game_over`; an unknown step or setting is a 400 `invalid_command`. A repeated action ID returns its first result, as for every command.
- **Views.** Each seat's view has `priority`; a spectator's view has null. The settings live in the seat's XMage `UserData` and last for the game.

`PriorityControlsTest` holds priority with a spell on the stack and with a nested stack, passes until the next turn and checks no prompt follows in that turn, turns full control on (the seat is then asked in its upkeep) and off again, cancels a payment, and checks the command's validation.

## Authorized views

`SeatView` is built field by field from the game state; nothing is a filtered copy of a full snapshot. [The contract](../../contracts/engine-seat-view.schema.json) closes every object, so it cannot carry these:

- another player's hand (but a Two-Headed Giant teammate's since v0.5.0, and since v0.5.1 that of a player whose turn the seat controls, while the control lasts), or any library: each player shows counts only;
- the shuffle seed;
- XMage identifiers.

| Shown | Rule |
| --- | --- |
| Your hand | Full cards |
| Battlefield, stack, graveyards | Public, except face-down objects, which only their controller sees (none in the fixture decks), and since v0.5.1 the player controlling that player's turn |
| Exile | Face-up cards; face-down exiled cards are hidden, except (since v0.8.5) from a player XMage lets look at one: the owner of a foretold card, the controller of a hidden-away card, any "you may look at it" exile |
| Revealed cards | Everyone, while XMage keeps them revealed (it clears them at each human priority prompt). Since v0.8.3 only while the card is in a hand, a library or outside the game: a revealed card that has since been exiled, turned or cast face down follows the face-down rules above, in every exile list, target, prompt and the revealed group itself, where it is shown hidden |
| Looked-at cards | Only the player who looked, and since v0.5.1 the player controlling their turn; since v0.8.3 face-down objects as for revealed cards |
| Players | Life, counters, library and hand counts, mana pool, lost/won; since v0.5.1 `controlled_by`, the seat controlling the player's turn, for everyone to see |
| Combat | Attackers, the defender and blockers |
| Log | XMage's public log, with HTML and XMage's short object IDs removed, up to the entries that existed when the seat's current view was built (since v0.1.1), so it does not arrive with an older view. In the browser a line can still name a bot's card one view before the board shows it (CI run #30), which the browser check allows as the engine's does. The finished game's snapshot carries the whole log. Engine error lines stay in the engine's own log, because their details are not seat-safe. XMage's own recovery lines ("Auto-restored to … due game error: …" and "Game stopped due critical error …") are replaced by "The rules engine hit an internal error and rolled the game back" and "The rules engine stopped the game after an internal error"; the details stay in the engine's ERROR entries and in XMage's console log |

### Whose decision it is (v1.1.6)

`priority_seat` is the player the table waits for, as `active_seat` is the player whose turn it is. The owner's report of 2026-12-25, with a picture of King's Table in Bot 1's turn: Bot 6, the seat before it, "is showing to be thinking". XMage announces a round of priority (`fireUpdatePlayersEvent` in `GameImpl.playPriority`) before it gives anyone priority, and announces nothing as priority passes from one bot to the next. So every step opened with the last player to have passed in the step before, as a rule the seat before the turn's player, and went on naming them for as long as the next bot searched. A human seat's own prompt was always right: its view is built as XMage asks.

- **A round opens with whom it starts with.** While a view is built for XMage's announcement it names the player at XMage's own player list, which is set to the round's first player before the announcement and is the player with priority all through the round (`HumanGame.announced`, `SeatViews.receiving`).
- **A decision that lasts is shown.** A bot whose search has run for 200 ms (`FairBot.SHOW_MILLIS`), or waits that long for a search thread, tells the table once, and the views then name it (`FairBot.showDecision`). A sooner decision shows nothing: there are some dozens a turn at a full table, and nobody could read them.

`ThinkingSeatTest`: at a Commander table of three bots and a King's Table of five, every search is made to last and the table's newest view is read while it runs. It names the bot that searches, each time, and every step opens with the turn's player. On v1.1.5's engine 27 looks of 27 found another player named.

Objects get opaque IDs (`o` and 16 hex digits) from `SecureRandom`. The key is the XMage UUID plus its zone-change counter, so a card that changes zones becomes a new object (rule 400.7) and gets a new ID. IDs are minted only when an object is first shown.

Two deliberate differences from XMage's own client views:

- XMage's `PlayerView` shows a computer opponent's sideboard to the human. The seat view never shows a sideboard.
- XMage's `GameView` carries raw object UUIDs. The seat view never does.

## Turn control (v0.5.1)

Some cards let a player control another player's turn (rule 723): Mindslaver, Emrakul, the Promised End, Sorin Markov's −7, Cruel Entertainment, Word of Command for one spell, and the like. Until v0.5.1 such a game hung: XMage asks the controlling player to decide (its server hands a controlled player's requests to the controller's client), but the engine sent each prompt to the seat the request named and gave the answer to that seat's player, so nobody answered. The owner's decision (2026-10-23): show the controller what the controlled player sees, as the rules allow, and route the prompts to the controller so the game never hangs.

**Who decides.** While a human seat controls a player's turn, XMage's every request for that player opens a prompt on the controlling seat (`HumanGame.onQuery`):
- **The asked player.** XMage names the asked player in its requests, but names a controlled player's priority request after the controller; before every human player's request it makes the asked player the priority player, which is how the engine tells them apart. Without turn control every request goes to the seat it names, as before.
- **The prompt** is the controlled player's: built from what they may see (their cards, their library when they search it, their choices), with `for_seat` naming their seat and XMage's " (as …)" hint removed from its text. Its priority prompts offer no pass modes: XMage asks a controlled player at every priority, and a pass mode would stay with that player after the control ends.
- **The answer** goes to the controlled player's object (`HumanGame.submit`): a human seat's own player, or for a bot the stand-in below. The controlling seat's revision, the stale-answer refusals and the action ids work as for its own prompts, and so does the API's controller lease.
- **A bot's turn.** XMage's bot hands each decision of a controlled turn to a human stand-in that its controller makes. XMage's stand-in is a copy of the bot, so what it records on itself is lost: a land it plays was never counted, and the controller could play one at every priority (`TurnControlTest` sees the second land offered with it). The human seat's player (`HumanSeatPlayer`) copies XMage's stand-in into its own, which keeps the bot's hand, library, graveyard, mana pool, life and land count on the bot itself. Like XMage's it shares the seat's answer channel: XMage clears a concession it has handled only on its players' channels, and a first version with a channel of its own spun forever after its controller conceded (seen once under load, in `TurnControlTest`).
- **The controller's own decisions** stay its own (723.8): its own prompts, with pass modes, come as ever.
- **Concession.** The controlled player still concedes for themselves (723.6): their concession closes the prompt their controller holds for them, and the game goes on without them.
- **When control ends.** XMage starts and ends control as turns begin (723.1); Word of Command's control ends with its resolution. Control also ends when its controller leaves the game (800.4a): XMage would keep asking a player who has left until the turn ends, so the engine hands the control back at once. A prompt the controller held then goes to the controlled player's own seat, or a bot's stand-in gets the answer that does the least (pass, keep, no, done, cancel, the suggestion), and the bot decides for itself from then on.
- **A bot controller.** Until v0.6.1 XMage let no computer player control a turn ("is AI and can't take control" in the log): the effect was lost, and the player played their own turn. Since v0.6.1 a bot takes the control and its AI decides for the controlled player ([below](#a-bot-in-control-v061)).

**What each seat sees** (723.4, `Visibility`, `SeatViews`). The controller sees what the controlled player may see, for exactly as long as the control lasts: their hand (`PlayerState.hand`, which the table draws face up by their board), their face-down permanents and spells, the cards they look at, their teammate's hand in Two-Headed Giant (805.8: the controller controls the whole team then), and their commander's zone in a hand or library. Information about cards outside the game stays the controlled player's: their deck's name is not in the controller's settings, and no view carries a sideboard. The controlled player keeps their own view, with `you.controlled_by` naming the controller, and is asked nothing while their turn is controlled. Every other seat, and every spectator, sees `controlled_by` and nothing more: no hand, ever.

**How it was checked.** `TurnControlTest` (JUnit, 8 games, each to its end, every view and prompt through the leak checks of `SeatChecks`, which allow the controller's view only while the control lasts and check `controlled_by` against XMage):
- A Legacy duel: seat 0 activates Mindslaver on the bot in turn 1 and plays the bot's turn 2 (a land, Llanowar Elves), with one land only; the bot's hand is shown to seat 0 in turn 2 and in no other.
- Two humans: seat 0 controls seat 1's turn 2. Seat 1 is asked nothing that turn and sees who controls it; its answer to seat 0's prompt is refused (`stale_prompt`), and so is seat 0's at an old revision; seat 1's hand is shown to seat 0 in turn 2 only, and seat 0's never to seat 1.
- The controlled player concedes while the controller holds their prompt, and the controller wins.
- Three players: the controller concedes while it holds the controlled human's prompt, which goes to that seat; and again holding a bot's, whose stand-in gets the least answer, and the bot plays on.
- A bot given control of a human's turn does not take it (replaced in v0.6.1, below).
- Two-Headed Giant: seat 0 controls team B's turn, answering for a human seat and a bot, seeing both hands and its teammate's that turn; its teammate and the other team see no more than before.
- A game without turn control shows no controller, no prompt for another seat and no hand.

The engine's suite then has 142 tests (one skipped, as before) and passes in the engine image's build; no test that predates turn control changed but for the leak checks' new rules and one comment. The scripted clients' checks (`scripts/engine_human_game.py`, which `scripts/api_practice_game.py` uses) allow another player's hand only while that player's entry names the seat in `controlled_by`, and a prompt for another seat only for such a player (`tests/test_turn_control.py`).

### A bot in control (v0.6.1)

The owner's decision at the start of v0.6.1 ([the plan](../plans/0.6.1.md#decisions-at-the-start-of-v061)): patch XMage so that a bot taking control of a turn, by Word of Command, Opposition Agent, Mindslaver or the like, makes the controlled player's decisions with its AI, in every format. Patch `0008-ai-turn-control` ([the patches](../../engine/xmage/patches/README.md)):
- **XMage gives the control.** A computer player that can make the controlled player's decisions is no longer refused (`Player.canControlOtherPlayers`): XMage's "Computer - mad" player, which the fair bot is. Any other computer player is refused as before.
- **The AI decides as the controlled player.** For each decision of the controlled player, the controlling bot makes a stand-in (`ComputerPlayerControllableProxy.prepareControllableProxy`): a copy of the controlled player that decides with the controlling bot's AI, skill and think time, and whose hand, library, graveyard, mana pool, life and land count are the controlled player's own, as the human stand-in's are (above). The fair bot's stand-ins are fair bots (`FairBot.makeStandIn`): the same budget, search threads and random source, and searches that deal again what the controlled player may not see. A human player hands every decision to the stand-in (`HumanPlayer`) and is asked nothing; a bot already handed its decisions to its controller's stand-in, which until the patch was the controller itself, deciding as itself.
- **For the controlled player, not against them.** The stand-in plays as XMage's AI plays for the player it stands in for: it judges the game and chooses targets from that player's side, so a bot's Mindslaver gives the human's turn to an AI that plays it for the human. Playing it against them would need XMage's search to score one player's moves for another, which it cannot.
- **What each seat sees.** The controlled human seat is asked nothing while the control lasts, and its view names the bot in `you.controlled_by`, as for a human controller; the game screen says that the bot makes its choices ([the game screen](../game-screen.md#turn-control-v051)). XMage's AI still fires a priority request for the controlled player; the engine opens no prompt for it (`HumanGame.controlledByBot`). A bot sees no views, so nothing hidden reaches any human seat: every other seat sees `controlled_by` and nothing more, as before.
- **Word of Command and Opposition Agent.** Word of Command's control lasts while it resolves, and while the chosen card, if cast, resolves; Opposition Agent's while the controlled player searches their library. XMage already let the Agent's controller choose what the search finds; with the patch the control around it is real too, so what the controlled player would decide during the search (casting Panglacial Wurm, say) is the bot's.

**How it was checked.** `TurnControlTest` (11 games, each to its end under `SeatChecks`, whose leak checks now refuse a prompt to a seat whose turn anyone controls, a bot included):
- a bot controls a human's turn 2 in a Legacy duel (a turn modification, as Mindslaver makes): the human is asked nothing that turn, sees `controlled_by` 0 that turn only, sees no other hand, and decides for itself again in turn 4; XMage's log says "taken turn control", never "can't take control";
- Word of Command: a bot (a fair bot scripted to cast it) targets the human, whose hand is a lone Llanowar Elves, with two Forests. The bot chooses the Elves, and under its control the human casts them, paying with a Forest; the human was asked for no payment, target or choice, and the Elves are the human's in turn 2;
- Opposition Agent: the human activates Evolving Wilds; the bot takes control for the search, chooses a Forest, which the Agent exiles, and the human chooses nothing in it;
- Two-Headed Giant: a bot controlling a human's next turn controls the human team's turn (805.8): neither human is asked anything that turn, both see the bot's seat as controlling them, and each still sees only its teammate's hand.

The human controller's tests above pass unchanged. The engine's suite has 154 tests (one skipped, as before).

## Engine endpoints

These exist only when `CD_ENGINE_DEV_ENDPOINTS=true`, which Compose sets. The engine publishes no port, and the web proxy forwards nothing to it.

| Request | Purpose | Responses |
| --- | --- | --- |
| `POST /v1/games` | Start a game: optional `format` (`legacy` or `commander`), `seats` (players in turn order, each `{"player": "human" or "bot", "deck"?}`), `seed`, `skill` (1–6), `turn_cap` (1–400; since v0.9.7 a request without one takes 40 turns for each player who takes turns, so 80 in a duel and in Two-Headed Giant, 120 or 160 at a table of three or four, 240 at King's Table; 1–200 and 60 before) and `idle_timeout_seconds` (5–3600); out-of-range numbers are clamped. Since v0.5.0 `starting_seat` names the seat that takes the first turn, and nobody is asked who starts; a seat outside the game is a 400 | 201 `game_id`, `seats` (each with its `seat_token`, returned once, or `null` for a bot) and `settings`; 400 for a malformed table; 429 `games_busy` with `Retry-After` |
| `GET /v1/games/{id}/view` | The seat's snapshot, or with the spectator token the public one (since v0.0.4). `since` and `wait_ms` (up to 30 s) long-poll for a newer revision; `log_from` pages the log (up to 200 lines) | 200 snapshot |
| `POST /v1/games/{id}/commands` | `submit_choice`, `concede` or (since v0.2.0) `set_priority`, in the [command envelope](../../contracts/engine-command.schema.json) | 200 accepted; 400 `invalid_command`; 409 or 422 refusals as listed above, plus 409 `eliminated` for a second concession |
| `POST /v1/games/{id}/close` | End the game for every seat: all seats concede, and the result records `closed`. Since v0.8.6 only the first human seat (the creator's, seat 0 at the default tables) may close the game; every other seat leaves by conceding | 200 `finished` or `closing`; 403 `forbidden` for another seat's token, 403 `read_only` for the spectator token |

Before v0.8.6 any seat's token could close the whole game for everyone (bug E5). The first human seat keeps that power because whoever creates a development game sits there; the other seats, which may belong to other people at a shared table, concede instead, and the game goes on without them while players remain. The API's close on the service route, `POST /v1/service/games/{id}/close`, is unchanged: it takes the service token, not a seat's.

Every game request needs `Authorization: Bearer <seat_token>`, and the token alone selects the seat: the view, prompt and commands are that seat's. No body field can choose one: the envelope rejects unknown fields such as `seat`. An unknown game and a wrong token both return 404 `not_found`.

Since v0.1.1, a number past JSON-number limits (`1e10000`, `1e99999999999`, more than 10,000 digits) is a 400 `invalid_request` or `invalid_command`, like any other bad number. An unexpected failure inside the engine answers 500 `{"code": "internal_error"}` instead of dropping the connection; the details go to the engine's log.

The seed is never returned. It decides every shuffle, so knowing it would reveal library order (SEC03). The seed input exists for reproducible development tests only.

A command:

```json
{"v": 1, "game_id": "…", "action_id": "…", "expected_revision": 184, "prompt_id": "…",
 "type": "submit_choice", "payload": {"option_id": "2"}}
```

The snapshot's `status` is one of `starting`, `your_prompt`, `unsupported_prompt`, `waiting` (another player is acting or XMage is processing), `eliminated` (this seat has lost and the game goes on) or `finished`. A finished game has a `result`:
- `kind` is `completed`, `turn_limit`, `closed`, `idle_timeout`, `humans_eliminated` or `error`;
- `conceded_seats` lists the seats that conceded, in order;
- for a completed game, also `winner_seat` and `draw`;
- for an `error`, `error` says what happened in plain words: "The engine stopped the game after an internal error" when the engine's game thread failed (since v0.1.1; the stack trace goes to the engine's log), or "XMage ended the game after an internal error".

### Service game ids (v0.8.3)

The API's create, `POST /v1/service/games` ([games through the API](../games.md)), may carry `game_id`, a UUID in lower-case 8-4-4-4-12 form that the API chooses, so a create it retries after a time-out, or gives up on, cannot leave a second game or an orphaned one holding a slot until its idle timeout:
- The game takes that id. Without `game_id` the engine chooses a random one, as before, and the 201 body, seat tokens, 429 `games_busy` and 400 `unknown_cards` are unchanged.
- An id in use, by a running game or a finished one still readable, answers 409 `game_exists`; no game starts.
- `POST /v1/service/games/{id}/close` for an id no game has still answers 404 `not_found`, and records the id as cancelled. A create naming a cancelled id answers 409 `game_cancelled`; no game starts. Only a `POST` to `close` cancels.
- Registering a game and cancelling an id take the same lock, so a close that reaches the engine before a slow create always wins, and one that arrives after it closes the game. Cancelled ids are kept 15 minutes, at most 1,024 of them, the oldest dropped first.
- Anything else in `game_id` (upper-case, braces, a number, null) is a 400 `invalid_request`. The development route `POST /v1/games` refuses the field as unknown.
- An id is only refused while its game is listed: a finished game is dropped after 10 minutes, after which its id could start a new game.

`ServiceGameHttpTest` covers each case: the requested id, a retry, a close before the create, malformed ids, the development route, and the bound on cancelled ids.

## Lifecycle and threads

- **Seats.** Seats are in turn order, as the request lists them (in v0.0.3 the human always sat in seat 0). A seeded coin decides who chooses the starting player. The human seat uses XMage's default user settings: it stops in both main phases, at declare attackers and blockers, and whenever something new is on the stack, and it confirms before passing with mana in the pool. Configurable stops (UI07) are later work.
- **Threads.** Each game runs on its own `GAME human_game <id>` platform thread, which blocks while it waits for the seat. Views are built on that thread; request threads only read the published snapshot.
- **Capacity.** At most `CD_ENGINE_MAX_GAMES` games run at once (default 2, at most 64 since v0.4.1). The bots share one search pool, one thread per processor since v0.4.1 ([fair bots](fair-bots.md#decision-budget-ai05)), and XMage's one random generator across games, and each game holds a thread. Bot matches keep their own single slot.
- **Watchdog.** It checks every second. A game with no activity for its idle timeout (default 15 minutes) is closed with `idle_timeout`. Finished games stay readable for 10 minutes (at most 16), then are dropped.
- **Concede and close.** These go through XMage's `setConcedingPlayer`, as its server does, and wake a waiting choice with `signalPlayerConcede`. If the game thread has not ended 5 seconds after a close, the engine ends the game and interrupts the thread until it exits, as bot matches do. Since v0.1.1, a seat that concedes before the game starts is never shown a prompt: at its first XMage request it leaves the game, and its status becomes `eliminated`. While a game is closing, no new prompt opens.
- **Memory only.** Games live in memory. There is no journal, snapshot or recovery yet, and a restart loses them.

## Verification

Leak checks run on the game thread for every published view, against XMage's own state, in the scripted JUnit games (`HumanGameTest`):

1. **No XMage UUIDs.** No UUID appears in a view or prompt other than the prompt's own ID.
2. **IDs by zone.** Every opaque ID in a payload resolves to an object visible to the human by an independent zone check. The opponent's hand and both libraries, minus revealed and looked-at cards, are concealed.
3. **Names.** A card name that only the opponent's deck contains appears in a payload only once a card of that name has been public. The fixture decks share no card names, so this catches a concealed card by name.
4. **Log lines.** Every log line naming an opponent-only card must name a card that is public by the next event. XMage logs a discard just before moving the card. Since v0.1.1, every log line served to a seat may also name only cards that seat's views have already shown, checked at every new log line and every published view.
5. **Counts.** Hand and library counts, and the human's hand contents, match XMage.
6. **Face-down objects** (since v0.8.3). A face-down permanent or spell is named only to its controller (or the player controlling their turn), and a face-down exiled card only to its owner, read from XMage apart from the engine's rules: by its real name in an exile list, a revealed or looked-at group, the battlefield, the stack, a target or a prompt option. Check 3 cannot see this, as a name once revealed stays public for the log. A revealed card counts as public only while it is not face down. `RevealedFaceDownTest` reveals a card, or lets a seat look at it, then exiles it or puts it onto the battlefield face down, and checks that no other seat or spectator is told its name, and that a card revealed from a hand or a library's top stays visible there.
7. **No hidden errors** (since v0.1.1). Any error XMage recovered from (a rollback) fails the checks, and so does a failure to build the final views. XMage plays on after most exceptions, so a game would otherwise still finish.

Results:
- **JUnit `HumanGameTest`:** 6 complete games, 3 with each deck, at AI skill 1. About 1,400 views checked per run, with no failures. Every fixture prompt family seen: `priority`, `mulligan`, `yes_no`, `choose_target`, `pay_mana`, `declare_attackers`, `declare_blockers` and `assign_amounts`, the last both suggested and custom. No unsupported request. The first answer of each game also probes a forged prompt, a stale revision, an unknown option, a repeated action ID and a reused action ID.
- **JUnit, other human-game tests:**
  - concede (the bot wins, `conceded` is true);
  - close while the seat is waiting;
  - idle timeout;
  - the game cap;
  - HTTP: tokens, 404s, envelope refusals including a `seat` field, long-polling, concede and close;
  - parsers.
- **Compose:**
  - `scripts/engine_human_game.py` played 6 games at the default skill 4, 3 with each deck. Every payload was validated against the seat-view contract plus client-side checks, with no problems.
  - The documented one-liner played a 13-turn game: 106 prompts and 300 payloads.
  - Afterwards the engine had no game threads, and the heap after GC was 57 MB, with 7 finished games retained.
- **CI:** the engine job now runs one scripted game with schema validation after the bot match.
- **Since v0.1.1:** `SpecialPaymentTest` pays for spells with convoke and with mana from the hand (Simian Spirit Guide). `CommanderGameTest` concedes a seat before the start, and `HumanGameTest` makes XMage recover from an error, which the checks must catch and the seat's log must report without its details. The engine's JUnit suite has 81 tests.

## Findings

- **XMage settings.** `HumanPlayer` needs `UserData`. XMage's server sets it when a user connects, and without it the first priority throws. The engine sets `UserData.getDefaultUserDataView()`.
- **Damage assignment.** It is reachable with simple decks: a trampler, or an attacker blocked by two creatures, makes XMage ask for a `MULTI_AMOUNT` split. It is typed as `assign_amounts`.
- **Pool mana.** XMage spends usable pool mana automatically. Answering a payment with pool mana that cannot pay the cost repeats the request indefinitely, and a source whose mana cannot pay is still tapped. Since v0.1.1 the payment prompt offers neither (see `pay_mana` above).
- **Optional costs are asked before they are checked.** Chain Lightning asks the player it hit "Pay {R}{R} to copy the spell?" whether or not they can pay. CI run #24's keyboard journey said yes with only Forests: it tapped a Forest, then answered with the green pool mana 600 times. A replay of the journey's table reproduced it in 11% of games (45 of 408); with the v0.1.1 payment prompt, 1,000 games had no payment loop.
- **XMage's token list fills lazily, without a lock.** Every game creates its helper emblems at the start, and games starting together on a freshly started engine could fail with a `ConcurrentModificationException` (2 of 6 fresh starts lost a game with two games at once). Since v0.1.1 the engine fills the list once, after loading the card database.
- **Cancelled casting.** `done` on a required target with nothing chosen cancels the spell. XMage treats it as cancelling the cast.
- **No active player before turn 1.** Seat lookups must tolerate nulls (`List.of` throws on `indexOf(null)`).
- **Revealed cards are cleared at each human priority prompt.** The view built for that prompt still shows them.
- **Reproducibility.** With the same seed, the scripted client replayed the same game twice: 13 turns and 106 prompts. That is consistent but not guaranteed; the AI's tie-breaks still depend on random UUIDs (see the spike's determinism section).

## Open items

- **AI hidden information (AI02).** The bot's search read the human's hand. Fixed in v0.3.1 ([fair bots](fair-bots.md)).
- **Recovery.** Journals, snapshots, reconnect and worker fencing (NET08–10). Recovery came in v0.9.9 ([recording and recovery](recovery.md)).
- **Seats.** The human is always seat 0, with no seat ownership, sign-in or controller lease. FastAPI does not route game actions yet.
- **Timers.** No timers or clocks (NET11–12). Configurable stops and pass modes arrived in v0.2.0 (UI07).
- **Prompt families.** The unsupported families above, plus multiplayer and watcher views.
- **Browser interface.** That is v0.1.0, the first version with a UI you can use.
