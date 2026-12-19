import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { client } from "../api";
import { batchGroups } from "./batch";
import { REPEAT_MEANS, repeatLabel } from "./repeat";
import { CardButton, CardRow, useGameContext } from "./Board";
import type { GameState } from "./connection";
import {
  controllerOf,
  objectName,
  optionText,
  playerName,
  primaryOption,
  teamNote,
  words,
} from "./model";
import { duelsLabel } from "./table/diamonds";
import { Icon } from "./table/Icon";
import { useTableContext } from "./table/TableContext";
import { timerLive } from "./table/timer";
import type { PromptTimerProps } from "./table/types";
import { useTableUi } from "./table/uiStore";
import type { Prompt, PromptOption } from "./types";
import { guideHref, PROMPT_TOPICS, topicById } from "../howToPlay/guide";
import styles from "./game.module.css";
import screenStyles from "./table/screen.module.css";

// The open prompt (UI04, UI08): every option the engine offers, and nothing it does not. Options
// tied to a card or a player are also answered on the board; this panel lists them all, so the
// keyboard reaches every one. Since v0.3.0 (design §10), the moment's main choices
// lead as big diamonds with an icon and a word: the primary (Continue, Attack, Keep Hand…),
// Attack With All when it is offered, and Stop Timer while the response timer runs.

const groups: { title: string; actions: PromptOption["action"][] }[] = [
  { title: "Play and cast", actions: ["play_land", "cast"] },
  { title: "Abilities", actions: ["activate", "activate_mana", "use_ability"] },
  // Mana already in the pool leads (v0.8.0, the owner's word): the first choice when paying.
  { title: "Mana", actions: ["use_pool", "tap_source", "special_payment"] },
  {
    title: "Combat",
    actions: ["toggle_attacker", "all_attack", "toggle_blocker"],
  },
  {
    // UI07: the engine passes for the seat until the chosen point, or until something stops it.
    title: "Keep passing",
    actions: [
      "pass_until_stack_resolved",
      "pass_until_next_main",
      "pass_until_end_of_turn",
      "pass_until_next_turn",
      "pass_until_end_step_before_my_turn",
      "pass_until_my_turn",
      // A yield to the source on top of the stack (v0.9.12), and the one that outlasts the turn
      // (v1.0.0, the owner's decision 52).
      "yield",
      "yield_always",
    ],
  },
];

/** Lists with more choices than this get a filter box: a creature type is one of about 300. */
const FILTER_FROM = 12;

// The choices keep their place (v1.1.2, the owner's report of 2026-12-19: paying a spell from his
// mana pool, the question's text went from two lines to one as the cost shrank, the choices slid up
// under his resting pointer, and the next press sacrificed his Black Lotus).
//
// Two things hold them. The first choice never moves up while questions of one kind follow each
// other: the room the question's own lines took is kept until another kind of question is asked.
// And a choice that has just come under a pointer that has not moved, and is not the same again
// (a second Swamp after a Swamp is, a Black Lotus is not), cannot be pressed for a moment: a
// press already on its way does nothing. The keyboard is never held, nor a pointer that has moved.
// A held choice takes no pointer events (game.module.css), so a press falls through to the list
// behind it; the panel also refuses one that reaches it all the same.

/** How long a choice that slid under a resting pointer cannot be pressed, in milliseconds. */
export const SETTLE_MS = 400;
/** How far a pointer may drift, in CSS pixels, and still be the one that pressed. */
const SETTLE_DRIFT = 6;

/** The option that is held for a moment, by its id; null when none is. */
const Settling = createContext<string | null>(null);

const labelOf = (control: Element): string =>
  (control.textContent ?? "").trim();

/**
 * The choice drawn at a place on the screen, by its box: a choice that is held takes no pointer
 * events, so the browser's own answer (elementFromPoint) would look through it. Nothing where
 * the place is outside the column that scrolls the choices.
 */
function choiceAt(
  panel: HTMLElement,
  x: number,
  y: number,
): HTMLElement | null {
  const inside = (box: DOMRect) =>
    box.width > 0 &&
    box.height > 0 &&
    x >= box.left &&
    x < box.right &&
    y >= box.top &&
    y < box.bottom;
  const column = panel.closest<HTMLElement>("[data-column]");
  if (column && !inside(column.getBoundingClientRect())) return null;
  for (const control of panel.querySelectorAll<HTMLElement>("[data-option]"))
    if (inside(control.getBoundingClientRect())) return control;
  return null;
}

/** A long list of choices, narrowed by what the player types; Enter takes the only match. */
function LongChoice({
  options,
  disabled,
}: {
  options: PromptOption[];
  disabled: boolean;
}) {
  const game = useGameContext();
  const [filter, setFilter] = useState("");
  const needle = filter.trim().toLowerCase();
  const choices = options.filter((option) => option.action === "choose");
  const matches = needle
    ? choices.filter((option) =>
        (option.label ?? "").toLowerCase().includes(needle),
      )
    : choices;
  // Cancel and the like stay in reach whatever the filter.
  const shown = options.filter(
    (option) => option.action !== "choose" || matches.includes(option),
  );
  return (
    <div className={styles.longChoice}>
      <label className={styles.filter}>
        <span>Filter {choices.length.toLocaleString()} choices</span>
        <input
          type="search"
          value={filter}
          autoComplete="off"
          spellCheck={false}
          data-filter
          disabled={disabled}
          onChange={(event) => setFilter(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && matches.length === 1) {
              event.preventDefault();
              game.choose(matches[0]);
            }
          }}
        />
      </label>
      <p className={styles.hint} aria-live="polite">
        {needle &&
          (matches.length === 1
            ? "1 match: press Enter to choose it."
            : `${matches.length.toLocaleString()} matches.`)}
      </p>
      <div className={styles.choiceScroll}>
        <OptionList options={shown} disabled={disabled} />
      </div>
    </div>
  );
}

/** Card names from the catalog that contain what the player typed, a moment after the last key. */
function useNameSuggestions(text: string): string[] {
  const [names, setNames] = useState<string[]>([]);
  const wanted = text.trim().replace(/"/g, "");
  useEffect(() => {
    if (wanted.length < 2) {
      setNames([]);
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      void client
        .GET("/api/v1/cards", {
          params: { query: { q: `"${wanted}"`, page_size: 8 } as never },
        })
        .then(({ data }) => {
          if (active) setNames(data ? data.items.map((card) => card.name) : []);
        });
    }, 250);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [wanted]);
  return names;
}

/** Naming a card (choose_name): any name the rules allow, typed, which the engine checks. */
function NameForm({
  prompt,
  disabled,
  onSubmit,
}: {
  prompt: Prompt;
  disabled: boolean;
  onSubmit: (text: string) => void;
}) {
  const [name, setName] = useState("");
  const suggestions = useNameSuggestions(name);
  const listId = `names-${prompt.id}`;
  return (
    <form
      className={styles.nameForm}
      onSubmit={(event) => {
        event.preventDefault();
        if (name.trim()) onSubmit(name.trim());
      }}
    >
      <label>
        <span>Card name</span>
        <input
          value={name}
          list={listId}
          maxLength={200}
          autoComplete="off"
          spellCheck={false}
          data-name
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <datalist id={listId}>
        {suggestions.map((suggestion) => (
          <option key={suggestion} value={suggestion} />
        ))}
      </datalist>
      <button
        type="submit"
        data-name-submit
        className={styles.primaryButton}
        disabled={disabled || !name.trim()}
      >
        Name this card
      </button>
    </form>
  );
}

function AmountForm({
  prompt,
  disabled,
  onSubmit,
}: {
  prompt: Prompt;
  disabled: boolean;
  onSubmit: (amounts: number[]) => void;
}) {
  const amounts = prompt.amounts!;
  // The form is keyed by the prompt's ID, so each prompt starts from its own suggestion, and a new
  // revision of the same prompt keeps what the player typed.
  const [values, setValues] = useState(() =>
    amounts.entries.map((entry) => entry.suggested),
  );
  // The checks walk the prompt's entries, never the values, so a mismatch cannot read past them.
  const total = amounts.entries.reduce(
    (sum, _, i) => sum + (values[i] ?? Number.NaN),
    0,
  );
  const outOfRange =
    values.length !== amounts.entries.length ||
    amounts.entries.some((entry, i) => {
      const value = values[i];
      return !Number.isInteger(value) || value < entry.min || value > entry.max;
    });
  const totalWrong = total < amounts.total_min || total > amounts.total_max;
  return (
    <form
      className={styles.amounts}
      onSubmit={(event) => {
        event.preventDefault();
        if (!outOfRange && !totalWrong) onSubmit(values);
      }}
    >
      {amounts.entries.map((entry, i) => (
        <label key={i}>
          <span>
            {entry.label}{" "}
            <small>
              {entry.min}–{entry.max}
            </small>
          </span>
          <input
            type="number"
            inputMode="numeric"
            min={entry.min}
            max={entry.max}
            value={Number.isNaN(values[i]) ? "" : values[i]}
            onChange={(event) =>
              setValues((current) =>
                current.map((value, j) =>
                  j === i ? event.target.valueAsNumber : value,
                ),
              )
            }
          />
        </label>
      ))}
      <p className={styles.hint} aria-live="polite">
        Total {Number.isNaN(total) ? "—" : total}
        {amounts.entries.length > 1 &&
          ` (between ${amounts.total_min} and ${amounts.total_max})`}
        {totalWrong && !Number.isNaN(total) && " — adjust the amounts."}
      </p>
      <button
        type="submit"
        data-amounts
        className={styles.primaryButton}
        disabled={disabled || outOfRange || totalWrong}
      >
        Confirm amounts
      </button>
    </form>
  );
}

export function PromptPanel({
  state,
  onAnswer,
  onTakeControl,
  onConcede,
  timer = null,
  onStopTimer,
}: {
  state: GameState;
  onAnswer: (
    payload: { option_id: string } | { amounts: number[] } | { text: string },
  ) => void;
  onTakeControl: () => void;
  onConcede: () => void;
} & Partial<PromptTimerProps>) {
  const game = useGameContext();
  const panel = useRef<HTMLElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const snapshot = state.snapshot;
  const prompt = snapshot?.prompt ?? null;
  const view = snapshot?.view ?? null;
  const busy = state.pending !== null;
  const disabled = !game.canAnswer;
  const primary = primaryOption(prompt);
  const promptId = prompt?.id;
  const timing = Boolean(timer && timerLive(timer.phase) && onStopTimer);
  // Turn control (rule 723, v0.5.1): a decision made for the player whose turn this seat
  // controls, and the seat whose turn another player controls.
  const forSeat = prompt?.for_seat ?? null;
  const forName =
    forSeat === null ? null : playerName(view, forSeat, game.observing);
  const controller = controllerOf(view, view?.seat ?? null);
  // Two-Headed Giant (v0.6.1): the prompt's part in the team's decision.
  const team = teamNote(
    prompt,
    forName ??
      (game.observing ? playerName(view, view?.seat ?? null, true) : null),
  );

  // Stopping the timer takes its button away: focus that was on it goes to the first diamond.
  const onStop = useRef(false);
  useLayoutEffect(() => {
    if (timing || !onStop.current) return;
    onStop.current = false;
    const active = document.activeElement;
    if (!active || active === document.body)
      panel.current?.querySelector<HTMLElement>("[data-first]")?.focus();
  }, [timing]);

  // Keyboard players keep their place: when a new prompt opens while they work in this panel,
  // focus moves to its first control. Where focus is when it opens cannot tell: answering disables
  // the focused button and the waiting state removes it, so focus has already dropped to the page.
  // So the panel remembers that the player was here until focus or a press goes elsewhere.
  const working = useRef(false);
  const last = useRef<{ prompt: string; option: string | null } | null>(null);
  useEffect(() => {
    const press = (event: PointerEvent) => {
      if (!panel.current?.contains(event.target as Node))
        working.current = false;
    };
    document.addEventListener("pointerdown", press);
    return () => document.removeEventListener("pointerdown", press);
  }, []);
  useEffect(() => {
    const element = panel.current;
    if (!element || !working.current) return;
    const active = document.activeElement;
    if (!promptId || disabled) {
      // Sending, or waiting: focus rests on the panel's heading instead of the page.
      if (!element.contains(active))
        title.current?.focus({ preventScroll: true });
      return;
    }
    const same = last.current?.prompt === promptId;
    if (same && active !== title.current && element.contains(active)) return;
    // The same prompt again (after a refusal): back to the control the player was on.
    const option = same ? last.current?.option : null;
    const previous = Array.from(
      element.querySelectorAll<HTMLElement>("[data-option]:not(:disabled)"),
    ).find((control) => option && control.dataset.option === option);
    (
      previous ??
      element.querySelector<HTMLElement>(
        "[data-first]:not(:disabled), button:not(:disabled), input:not(:disabled)",
      )
    )?.focus();
  }, [promptId, disabled]);

  // The first choice keeps its place while one kind of question is asked again (see above). The
  // spacer before it is sized here, before the browser paints: its height is what the choices
  // would otherwise have moved up by.
  const steady = useRef<HTMLDivElement>(null);
  const held = useRef<{ kind: string; top: number } | null>(null);
  const kind = prompt?.kind ?? null;
  useLayoutEffect(() => {
    const spacer = steady.current;
    const first = spacer?.nextElementSibling;
    if (!kind || !spacer || !(first instanceof HTMLElement)) return;
    spacer.style.height = "";
    const natural = first.offsetTop;
    const top =
      held.current?.kind === kind
        ? Math.max(held.current.top, natural)
        : natural;
    held.current = { kind, top };
    if (top <= natural) return;
    spacer.style.height = `${top - natural}px`;
    // A spacer with a height keeps the margins around it apart: what that adds is taken back.
    const over = first.offsetTop - top;
    if (over !== 0)
      spacer.style.height = `${Math.max(0, top - natural - over)}px`;
  });
  useEffect(() => {
    // Another window size is another layout: the place is found again.
    const forget = () => {
      held.current = null;
    };
    window.addEventListener("resize", forget);
    return () => window.removeEventListener("resize", forget);
  }, []);

  // A choice that slid under a resting pointer waits a moment (see above).
  const rested = useRef<{ x: number; y: number; label: string } | null>(null);
  const [settling, setSettling] = useState<string | null>(null);
  const revision = snapshot?.revision;
  useLayoutEffect(() => {
    const press = rested.current;
    const under =
      press && promptId && panel.current
        ? choiceAt(panel.current, press.x, press.y)
        : null;
    const id =
      press && under && labelOf(under) !== press.label
        ? (under.dataset.option ?? null)
        : null;
    setSettling(id);
    if (id === null) return;
    const timer = window.setTimeout(() => setSettling(null), SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [promptId, revision]);

  let body: ReactNode;
  if (!snapshot) body = <p role="status">Connecting to the table…</p>;
  else if (snapshot.result) body = <p>The game is over.</p>;
  else if (snapshot.status === "eliminated")
    body = game.observing ? (
      <p>
        {playerName(view, view?.seat ?? null, true)} is out of this game. The
        others play on.
      </p>
    ) : (
      <p>You are out of this game. The others play on.</p>
    );
  else if (
    snapshot.status === "unsupported_prompt" ||
    prompt?.kind === "unsupported"
  )
    body = (
      <>
        <p>
          The rules engine asked for a choice the table cannot show yet (
          {prompt?.xmage_query ?? "unknown"}). The game waits here.
        </p>
        <button
          type="button"
          className={styles.secondaryButton}
          onClick={onConcede}
        >
          Concede this game
        </button>
      </>
    );
  else if (!prompt)
    body = (
      <p role="status" className={styles.waiting}>
        {snapshot.status === "starting"
          ? "Shuffling up…"
          : controller !== null
            ? game.observing
              ? `${playerName(view, controller, true)} controls ${playerName(view, view?.seat ?? null, true)}’s turn and makes their choices.`
              : `${playerName(view, controller)} controls your turn and makes your choices while the control lasts.`
            : `Waiting for ${playerName(view, view?.priority_seat ?? view?.active_seat ?? null, game.observing)}…`}
      </p>
    );
  else {
    const allAttack = prompt.options.find(
      (option) => option.action === "all_attack",
    );
    const others = prompt.options.filter(
      (option) => option !== primary && option !== allAttack,
    );
    const grouped = groups
      .map((group) => ({
        ...group,
        options: others
          .filter((option) => group.actions.includes(option.action))
          // The pool's mana first, whatever order the engine listed it in (v0.8.0).
          .sort((a, b) =>
            group.title === "Mana"
              ? Number(b.action === "use_pool") -
                Number(a.action === "use_pool")
              : 0,
          ),
      }))
      .filter((group) => group.options.length > 0);
    const rest = others.filter(
      (option) =>
        !groups.some((group) => group.actions.includes(option.action)),
    );
    const piles = prompt.piles;
    body = (
      <>
        {forName && (
          <p className={styles.forSeat} data-for-seat={forSeat}>
            {game.observing
              ? `${playerName(view, view?.seat ?? null, true)} makes this choice for ${forName}, whose turn they control.`
              : `You make this choice for ${forName}: you control ${forName}’s turn.`}
          </p>
        )}
        <p className={styles.promptMessage} id="prompt-message">
          {prompt.message}
        </p>
        <WhatsThis kind={prompt.kind} />
        {team && (
          <p className={styles.promptDetail} data-team-note>
            {team}
          </p>
        )}
        {prompt.detail && (
          <p className={styles.promptDetail}>{prompt.detail}</p>
        )}
        {game.repeat && (
          // One answer for the rest of a group (v1.0.0, repeat.ts): ticked, the answer pressed
          // next, here or on the table, is given to the like questions that follow.
          <div className={styles.repeat} data-repeat>
            <label className={styles.switch}>
              <input
                type="checkbox"
                checked={game.repeat.on}
                disabled={disabled}
                aria-describedby="repeat-means"
                onChange={(event) => game.repeat?.set(event.target.checked)}
              />
              <span>{repeatLabel(prompt)}</span>
            </label>
            <p id="repeat-means" className={styles.repeatMeans}>
              {REPEAT_MEANS}
            </p>
          </div>
        )}
        {piles && (
          <div className={styles.piles}>
            {piles.map((pile, i) => (
              <div key={i}>
                <strong>Pile {i + 1}</strong>
                <span>
                  {pile.length === 0
                    ? "empty"
                    : pile
                        .map((id) => objectName(game.index.get(id)) ?? "a card")
                        .join(", ")}
                </span>
              </div>
            ))}
          </div>
        )}
        {/* Sized by the panel so that what follows never moves up within one kind of question. */}
        <div ref={steady} data-steady aria-hidden="true" />
        {prompt.amounts &&
          (prompt.kind === "assign_amounts" ||
            prompt.kind === "choose_amount") && (
            <AmountForm
              key={prompt.id}
              prompt={prompt}
              disabled={disabled}
              onSubmit={(amounts) => onAnswer({ amounts })}
            />
          )}
        {(primary || allAttack || timing) && (
          <div className={screenStyles.leads}>
            {primary && (
              <Lead
                option={primary}
                prompt={prompt}
                first
                disabled={disabled}
                ring={timing && primary.action === "pass"}
              />
            )}
            {allAttack && (
              <Lead option={allAttack} prompt={prompt} disabled={disabled} />
            )}
            {timing && (
              <button
                type="button"
                className={screenStyles.lead}
                data-timer-stop
                aria-keyshortcuts="Space T"
                onFocus={() => {
                  onStop.current = true;
                }}
                onBlur={(event) => {
                  if (event.relatedTarget) onStop.current = false;
                }}
                onClick={() => {
                  onStop.current = true;
                  onStopTimer?.();
                }}
              >
                <span className={screenStyles.leadDiamond} aria-hidden="true">
                  <Icon name="hourglass" />
                </span>
                <span className={screenStyles.leadLabel}>Stop Timer</span>
                <kbd aria-hidden="true">T</kbd>
              </button>
            )}
          </div>
        )}
        {prompt.kind === "choose_name" && (
          <NameForm
            key={prompt.id}
            prompt={prompt}
            disabled={disabled}
            onSubmit={(text) => onAnswer({ text })}
          />
        )}
        <BatchDeclare prompt={prompt} disabled={disabled} />
        {grouped.map((group) => (
          <div key={group.title} className={styles.optionGroup}>
            <h3>{group.title}</h3>
            <OptionList options={group.options} disabled={disabled} />
          </div>
        ))}
        {prompt.kind === "choose_name" &&
          rest.some((option) => option.action === "choose") && (
            <h3 className={styles.seenNames}>Cards you can see</h3>
          )}
        {rest.filter((option) => option.action === "choose").length >
        FILTER_FROM ? (
          <LongChoice key={prompt.id} options={rest} disabled={disabled} />
        ) : (
          rest.length > 0 && <OptionList options={rest} disabled={disabled} />
        )}
      </>
    );
  }

  return (
    <section
      ref={panel}
      className={styles.prompt}
      aria-labelledby="prompt-title"
      aria-busy={busy || undefined}
      data-yours={(prompt && !state.takenOver && !game.observing) || undefined}
      // The prompt and revision on screen: an answer is only sent for these, so the browser tests
      // wait for them before they act.
      data-prompt={promptId}
      data-revision={snapshot?.revision}
      onFocus={(event) => {
        working.current = true;
        if (promptId && event.target !== title.current)
          last.current = {
            prompt: promptId,
            option: event.target.getAttribute("data-option"),
          };
      }}
      onBlur={(event) => {
        // Focus that goes nowhere (a control disabled or removed) still counts as here.
        const next = event.relatedTarget;
        if (next && !panel.current?.contains(next)) working.current = false;
      }}
      onPointerMove={(event) => {
        // A pointer that moves is aimed again: nothing is held for it.
        const press = rested.current;
        if (
          press &&
          Math.hypot(event.clientX - press.x, event.clientY - press.y) >
            SETTLE_DRIFT
        ) {
          rested.current = null;
          setSettling(null);
        }
      }}
      onClickCapture={(event) => {
        const control = (event.target as Element).closest<HTMLElement>(
          "[data-option]",
        );
        if (!control) return;
        // A press from the keyboard has no place on the screen, and is never held.
        if (event.detail === 0) {
          rested.current = null;
          return;
        }
        if (settling !== null && control.dataset.option === settling) {
          event.preventDefault();
          event.stopPropagation();
          return;
        }
        rested.current = {
          x: event.clientX,
          y: event.clientY,
          label: labelOf(control),
        };
      }}
    >
      <h2 id="prompt-title" ref={title} tabIndex={-1}>
        {prompt ? words(prompt.kind) : "Table"}
        {forName && ` for ${forName}`}
        {view && (
          <span>
            Turn {view.turn} · {words(view.step ?? view.phase)}
          </span>
        )}
      </h2>
      {state.role !== "controller" &&
        state.seat !== null &&
        state.phase === "open" && (
          <div className={styles.lease} role="status">
            <span>
              {state.controlled
                ? "Another tab is playing this seat."
                : "This tab is watching."}
            </span>
            <button
              type="button"
              className={styles.secondaryButton}
              onClick={onTakeControl}
            >
              Play here
            </button>
          </div>
        )}
      {state.seat === null && state.phase === "open" && (
        <p className={styles.hint}>
          {state.spectating
            ? "You are watching this game as a spectator."
            : state.coaching !== null
              ? "You are coaching: only the player answers."
              : "You are observing this game."}
        </p>
      )}
      <Settling.Provider value={settling}>{body}</Settling.Provider>
      {busy && (
        <p role="status" className={styles.hint}>
          Sending…
        </p>
      )}
      {state.refusal && (
        <p role="alert" className={styles.refusal}>
          {state.refusal}
        </p>
      )}
      {view && view.messages.length > 0 && (
        <ul className={styles.messages}>
          {view.messages.map((message, i) => (
            <li key={i}>{message}</li>
          ))}
        </ul>
      )}
      {view &&
        [
          ...view.revealed.map((g) => ({ ...g, kind: "Revealed" })),
          ...view.looked_at.map((g) => ({ ...g, kind: "Looking at" })),
        ]
          // The top of a library a card shows (v0.9.14) is listed by the library itself, which
          // is a button on the table while it is shown. It stays here too while a choice other
          // than priority is asked of its cards, so that the choice cannot be missed.
          .filter(
            (group) =>
              group.library_seat === null ||
              group.library_seat === undefined ||
              (prompt !== null &&
                prompt.kind !== "priority" &&
                group.cards.some((card) =>
                  prompt.options.some((option) => option.object_id === card.id),
                )),
          )
          .map(
            (group, i) =>
              group.cards.length > 0 && (
                <div key={i} className={styles.revealed}>
                  <h3>
                    {group.kind}: {group.name}
                  </h3>
                  <CardRow label={`${group.kind}: ${group.name}`}>
                    {group.cards.map((card) => (
                      <CardButton
                        key={card.id}
                        card={card}
                        located={game.index.get(card.id)}
                        small
                      />
                    ))}
                  </CardRow>
                </div>
              ),
          )}
    </section>
  );
}

/** A lead diamond: a big black diamond with a white icon, its word beside it. */
function Lead({
  option,
  prompt,
  first = false,
  disabled,
  ring = false,
}: {
  option: PromptOption;
  prompt: Prompt;
  first?: boolean;
  disabled: boolean;
  ring?: boolean;
}) {
  const game = useGameContext();
  const settling = useContext(Settling);
  const text = optionText(option, game.index, game.view, game.observing);
  const { label, icon, hidden } = duelsLabel(option, prompt, text);
  return (
    <button
      type="button"
      className={screenStyles.lead}
      data-first={first || undefined}
      data-option={option.id}
      data-action={option.action}
      data-settling={settling === option.id || undefined}
      disabled={disabled}
      aria-keyshortcuts={first ? "P" : undefined}
      onClick={() => game.choose(option)}
    >
      <span className={screenStyles.leadDiamond} aria-hidden="true">
        <Icon name={icon} />
        {ring && <TimerRing />}
      </span>
      <span className={screenStyles.leadLabel}>
        {label}
        {/* The space stays outside the hidden words, so the name reads "Continue (Pass priority)". */}
        {hidden && " "}
        {hidden && <span className={styles.visuallyHidden}>({hidden})</span>}
      </span>
      {first && <kbd aria-hidden="true">P</kbd>}
    </button>
  );
}

/** The countdown around Continue: the share of the response timer left, read from the table's
 * store ten times a second without drawing the panel again. With reduced motion, the seconds. */
function TimerRing() {
  const { ui } = useTableContext();
  const timer = useTableUi(ui, (s) => s.timer);
  if (!timer || !timerLive(timer.phase) || timer.totalMs <= 0) return null;
  const left =
    timer.phase === "arming"
      ? 1
      : Math.max(0, Math.min(1, timer.remainingMs / timer.totalMs));
  return (
    <span
      className={screenStyles.ring}
      style={{ "--timer-progress": left } as CSSProperties}
      data-phase={timer.phase}
    >
      <svg viewBox="0 0 100 100" focusable="false">
        <polygon
          points="50,3 97,50 50,97 3,50"
          pathLength={100}
          strokeDasharray="100"
          strokeDashoffset={100 * (1 - left)}
        />
      </svg>
      <span className={screenStyles.ringSeconds}>
        {Math.ceil(timer.remainingMs / 1000)}
      </span>
    </span>
  );
}

/**
 * Several attackers or blockers at once (v0.9.12): one button for each name the declaration
 * offers two or more of, the declared apart from the undeclared. Each declares, or withdraws,
 * its creatures with one command; Done stays the player's own, so nothing is confirmed here.
 */
function BatchDeclare({
  prompt,
  disabled,
}: {
  prompt: Prompt;
  disabled: boolean;
}) {
  const game = useGameContext();
  const send = game.chooseBatch;
  const aim = game.defender;
  const groups = send ? batchGroups(prompt, aim?.chosen ?? null) : [];
  if (!send || groups.length === 0) return null;
  return (
    <div className={styles.optionGroup} data-batch>
      <h3>Several at once</h3>
      {/* Where several players may be attacked (v1.0.0): the defender first, here or on their
          plate; every batch of attackers is then aimed at them. */}
      {aim && (
        <div
          className={styles.aim}
          role="radiogroup"
          aria-label="Aim several attackers at"
        >
          <span aria-hidden="true">Aim at</span>
          {[...aim.seats, null].map((each) => (
            <button
              key={each?.seat ?? "ask"}
              type="button"
              role="radio"
              disabled={disabled}
              aria-checked={(aim.chosen?.seat ?? null) === (each?.seat ?? null)}
              data-defender={each?.seat ?? "ask"}
              onClick={() => aim.choose(each?.seat ?? null)}
            >
              {each === null ? "Ask me" : each.name}
            </button>
          ))}
        </div>
      )}
      <ul className={styles.options}>
        {groups.map((group) => (
          <li key={group.key}>
            <button
              type="button"
              disabled={disabled}
              data-batch={group.key}
              onClick={() => send(group.batch)}
            >
              {group.text}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function OptionList({
  options,
  disabled,
}: {
  options: PromptOption[];
  disabled: boolean;
}) {
  const game = useGameContext();
  const settling = useContext(Settling);
  return (
    <ul className={styles.options}>
      {options.map((option) => (
        <li key={option.id}>
          <button
            type="button"
            disabled={disabled}
            aria-pressed={
              option.action.startsWith("toggle_") ? option.selected : undefined
            }
            data-selected={option.selected || undefined}
            data-option={option.id}
            data-action={option.action}
            data-settling={settling === option.id || undefined}
            onClick={() => game.choose(option)}
            onMouseEnter={() => {
              const located = option.object_id
                ? game.index.get(option.object_id)
                : undefined;
              if (located?.card) game.preview(located.card, located);
            }}
          >
            {option.selected && !option.action.startsWith("toggle_") && (
              <span aria-hidden="true">✓ </span>
            )}
            {optionText(option, game.index, game.view, game.observing)}
            {option.selected && !option.action.startsWith("toggle_") && (
              <span className={styles.visuallyHidden}> (chosen)</span>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}

/**
 * "What's this?" (v0.8.6): the How to play topic that explains this kind of choice, in a tab of its
 * own, so the game goes on where it is.
 */
export function WhatsThis({ kind }: { kind: string }) {
  const topic = topicById(PROMPT_TOPICS[kind] ?? "");
  if (!topic) return null;
  return (
    <a
      className={styles.whatsThis}
      href={`/${guideHref(topic.id)}`}
      target="_blank"
      rel="noopener"
      aria-label={`What's this? ${topic.title}, in How to play (opens a new tab)`}
    >
      What’s this?
    </a>
  );
}
