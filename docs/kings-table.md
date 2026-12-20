# King's Table (v0.8.7)

King's Table is the owner's six-player mode: Magic's Emperor variant (rule 809) with the owner's settings and one house rule, which since v1.1.0 always guards the Kings (v0.9.7's guard, a setting of its own until then). Two teams of three each have a **King**, the variant's emperor, and two **Generals**. A team wins when the other team's King is out. "King" and "General" are player roles, apart from commanders and the monarch: losing a commander changes neither.

It is played at [tables](tables.md#kings-table-v087), with humans in any seats and bots filling the rest, and on the practice table, one player and five bots. It isn't in the public queues. The owner asked for it on 2026-11-03 as "Emperor", renamed King's Table the same day.

## The settings

The host picks them before the game. Every combination plays. The table shows them before anyone readies, changing a setting or a seat clears every seat's readiness, and they lock when the game starts.

| Setting | Choices | Default |
| --- | --- | --- |
| Deck format, for all six players | Legacy or Commander | Commander |
| Starting life | Everyone 20, everyone 40, or Generals 20 and Kings 40 | Everyone 40 |
| House rule: "King can attack anyone", guarding the Kings | Off or on | Off at a table; on in a practice game (v0.9.1) and at [the campaign's court](campaign.md) |

- **Legacy decks.** They use the format's own legality and banned list: at least 60 cards and four copies at most. There are no commanders, no commander tax and no commander damage. Single games have no sideboard.
- **Commander decks.** They use the format's own legality and banned list: 100 cards with a commander or a legal pair, singleton and colour identity. Every player has their own commander, Generals included, with the command zone, commander tax and 21 combat damage from one commander (903.10a). That 21 holds at any starting life and counts across control and zone changes. Noncombat damage doesn't count.
- **No King's Table banned list.** There is none of its own.
- **Starting life.** It overrides the deck format's. Each player's own is kept: cards that read "your starting life total" read the player's own (XMage patch 0011, below).

## Seats and teams

The six seats go around the table in this order, and every distance and every neighbour is counted around it, whatever the screen draws:

| Seat | 0 | 1 | 2 | 3 | 4 | 5 |
| --- | --- | --- | --- | --- | --- | --- |
| Team A | Left General | **King** | Right General | | | |
| Team B | | | | Right General | **King** | Left General |

Seat 5 sits beside seat 0, so the Generals face each other in pairs: seat 0 against seat 5, and seat 2 against seat 3.

- **Own resources.** Each player has their own life total, library, hand, mana, permanents, graveyard and counters, and controls their own things.
- **Teammates.** They are allies, not opponents. They may look at each other's hands, and an effect that says "player" may reach a teammate when its words and range allow.
- **Blocking.** Nobody blocks for a teammate.

## Turns

- **Order.** Each player takes their own turns in seat order, skipping players who are out. There is one stack and normal multiplayer priority.
- **First turn.** A King chosen at random takes it, and draws in it.
- **Mulligans.** London mulligans, and the first one is free (103.5c).
- **Attacking several players.** A player may split their attackers among the players they may attack (802).

## Range of influence

A General reaches one seat each way and a King two (809.4a). A player is always in their own range.

- **When range is set.** As each turn begins, every player's range is set again, around the players still in the game (801.2c). It then holds for the turn.
- **What range limits.** Spells, abilities, targets and effects keep to it, "each player" and "each opponent" included.
- **What the screen shows.** It shows the whole table: what a player may see is the same as anywhere else. The game marks which players are in your range and which you may attack.

## Attacking

**Practice games default it on (v0.9.1).** With it off a King has no one to attack while both of its Generals stand, and a practice table of bots could stall for dozens of turns (v0.9.0's 37 turns at 40 life). The practice options and a practice request without settings take it on; a table's host still chooses, off by default.

**With the house rule off (809.4b).** A player may attack only an opponent beside them who is also in their range, and that player's planeswalkers and the battles they protect.

- **At the start.** Each General faces the opposing General beside them, and neither King can attack.
- **After eliminations.** A player leaving opens new neighbours at once, and new range at the next turn. Eliminating a General never opens the whole table.

**With the house rule on.** Either King's creatures may attack either opposing General, whatever the range, and the planeswalkers and battles they defend, but not the other King while both of that King's Generals are still in the game (the guard). The King's attackers may be split among those it may attack. Every other attack requirement, restriction and cost still applies.

- **The owner's rule.** "Kings can attack anyone, except other kings, unless a general is defeated" (2026-11-10, for the campaign's court, where it was a setting of its own, "Generals guard their King"). Since v1.1.0 it is the house rule itself, at every table (the owner, 2026-12-18: "kings can attack any opposing general, but not the opposing king. The kings cannot attack each other, though, until one of the generals on the opposing side is taken out"). Until then the house rule alone let a King attack the other King from the first turn.
- **Once a General is out.** A King may attack the other King as soon as one of *that* King's Generals is out of the game: defeated, conceded or removed. Which of the two doesn't matter. The guard is each King's own: beating one of team B's Generals opens team B's King to team A's King, and team A's King stays guarded while both of its Generals stand.
- **The Generals.** They keep the usual restriction: the opponent beside them and in range, which is the opposing King once the General facing them is out.
- **Who the permission follows.** It goes with the attacking player, the creatures' controller: a King's creature that a General controls attacks as the General's.
- **With the house rule off** the guard has nothing to add: by 809.4b the two Kings sit beside each other only once the Generals on one side of the table are both out, one of each King's.
- **Settings from before v1.1.0.** `guarded_kings` stays in the settings as the house rule's mirror: a table, a saved Play setup or a request that asked the guard off with the house rule on plays guarded, and one that asked it on with the house rule off plays as the house rule off. The forms offer the house rule alone.
- **In the engine** the guard is one more test in the single attack hook (`KingsTable.attackable`, `KingsTable.guarded`), so the seat views' `attackable` flags, the bots' attack plans and combat across range follow it.

**Choosing whom to attack (fixed in v0.9.8).** When an attacker has more than one thing it may attack, the player is asked which: every player the rules above let them attack, with the planeswalkers and battles those players defend, whatever the range.

- **The owner's report.** At the campaign's court, Liliana's Contract made both of The Sphinx's Generals lose at the player's upkeep, and in that turn's combat neither The Sphinx nor his planeswalker could be chosen. The guard had fallen and the combat named both, but the choice kept to the attacking player's range, which is set as a turn begins, so it offered nothing.
- **Who else it reached.** Any King the house rule let a human King attack across range, whenever there was a second thing to attack: the faraway King beside the Generals (before v1.1.0, without the guard), or a King with a planeswalker or a battle. With one thing to attack nothing is asked, which hid it.
- **What stays.** Range still holds for spells, abilities and effects until the next turn begins: only the attack reaches across it.

**Combat across range.** An attack that the house rule sends out of range is a whole combat:

- The defender blocks with their own creatures.
- Both sides deal and are dealt combat damage.
- Unblocked attackers damage the player or permanent they attack.
- Combat keywords and combat-only restrictions work.
- Both players' abilities see that combat's attacks, blocks and damage, and commander damage counts.

Outside that combat, range holds. The King still can't aim a burn spell at the faraway King, and the defender can't aim removal back. A trigger the combat sets off keeps to range in what it targets and does.

## Deploying creatures (804)

Each creature has "{T}: Target teammate in your range gains control of this creature. Activate only as a sorcery."

- **What it changes.** Control, not ownership. The creature stays tapped, and the usual rules for a creature that has just changed control apply.
- **Afterwards.** The creature plays by its new controller's role and range.
- **Commanders.** A deployed commander stays a commander.
- **When it works.** In both deck formats, with the house rule on or off.
- **Where it shows.** On each creature, as its own ability ("Deploy — {T}: …"), and among a creature's abilities when it is chosen. Nowhere else since v1.1.3: the engine gives the ability through an emblem in each player's command zone (`KingsTable.DeployEmblem`), which the seat views listed until then, and the table drew it as a card behind the commander, under the picture of a real card called Deploy. The owner, 2026-12-19: "In Kings Table matches, that random card behind the Commander can go. As far as I can tell it serves no purpose, but to confuse players." The emblem stays where XMage needs it; `SeatViews` leaves it out of every view, a spectator's and the inspection drawer's included, so a Legacy table's command zones are empty and a Commander table's hold the commanders alone.
- **The bots.** They never deploy, by the owner's choice, but they may be given creatures.

## A General assists its King (v1.0.8)

The owner's rule, after a bot General destroyed one of his creatures with a spell and, in another game, countered his spell (2026-12-14): "Generals need to ONLY assist their kings, never inconvenience them or attack them."

- **A bot never aims anything harmful at a teammate.** Not at the player, a permanent they control, a spell or ability of theirs on the stack, or a card they own. Harmful is any effect that destroys, exiles, damages, counters, taps, returns to hand, takes control, makes them discard, sacrifice or lose life, and the like (XMage's outcome of the effect).
- **Harmful is what leaves the teammate with less, whatever the effect is called (v1.0.9).** The owner's report of 2026-12-18: his bot General cast Oko, Thief of Crowns and aimed the +1 at his Voltaic Key, which lost its ability and became a 3/3 Elk: "That's not the kind of moves an ally makes." XMage calls that effect a benefit, and v1.0.8 went by what XMage calls an effect. Since v1.0.9 an aim at a teammate is read three ways, and any one of them stops it:
  - **what XMage calls it**, as in v1.0.8;
  - **what the card says**: words that take away or bind (destroy, exile, sacrifice, loses, becomes, tap, exchange, new targets, "if able", a sacrifice at end of turn…);
  - **what it does**: the effect is tried on a copy of the game, and everything the teammates had before is compared with what they have after. A permanent gone, tapped, phased out, of another type, without an ability, smaller, damaged, short of a counter or of something attached to it, or newly held from attacking or blocking; a spell of theirs gone or aimed elsewhere; a card out of their graveyard other than to their hand or their battlefield; less life, a smaller hand, a library milled: any of it stops the aim.
- **Help is welcome.** A pump, a +1/+1 counter, a regeneration, protection, life, an untap: a bot may aim those at a teammate as before. What is not plainly help it aims at an opponent, or keeps: Oko's +1 goes to the other team's best creature or artifact, or he makes a Food.
- **Attacks.** A teammate is never a player a bot may attack (809.4b): that was already so.
- **Both ways.** A bot King never hinders its Generals either, and the rule holds for both teams and at the campaign's court.
- **When the only legal target is a teammate's.** A bot does not cast that spell or activate that ability. Its triggered ability that must target, with no legal target but a teammate's or the teammate, does nothing: a house rule over 603.3d. Where its own object is a legal target too, it takes its own.
- **Nor anything that sweeps its own team (v1.1.2).** The owner's report of 2026-12-19: his bot General cast Balance. He lost three Swamps, his commander Varragoth, Sheoldred and three cards from his hand: "He did more damage to me than he did to the opponents." Balance is aimed at nobody, and until v1.1.2 the rule read only what was aimed. Now a bot's spell or ability is judged whatever it is aimed at:
  - **What resolves and is done** (an instant, a sorcery, an activated ability, a planeswalker's) is tried on a copy of the game, as an aim is. A teammate left with less in any of the ways above, and the bot keeps the card: Balance, Wrath of God while a teammate has a creature, Armageddon, Earthquake, Wheel of Fortune, Timetwister, Plague Wind ("creatures you don't control" are a teammate's too), Nevinyrral's Disk.
  - **What takes nothing from its team is cast as ever**: the same Wrath of God when no teammate has a creature, Flashfires when none has a Plains, Prosperity, an Overrun. What the bot itself loses is its own business.
  - **A hand is the cards in it.** A hand discarded or shuffled away and drawn again is a loss, even when as many cards come back.
  - **A permanent that says it takes from everyone is not cast**: "each player sacrifices", "all creatures get -1/-1", "players can't untap more than one land", "nonbasic lands are Mountains", "noncreature spells cost {1} more". Grave Pact, Smokestack, Winter Orb, Stasis, Blood Moon, Humility, Moat stay in a bot's hand. This one goes by the card's words alone, so it holds even where a teammate has nothing to lose to it; what a permanent does only to opponents ("each opponent", "creatures your opponents control") is cast.
  - **What is already on the battlefield does what it must.** A triggered ability is never stopped for this.
- **What it does not cover.** Human players decide for themselves: nothing limits what a human aims at a teammate, or sweeps. A permanent whose harm to everyone is not in such words (Torpor Orb, Aether Flash) is still cast.

## Winning and losing (809.5)

- **Losing.** Every usual way of losing applies: life, poison, drawing from an empty library, commander damage in Commander, and cards.
- **A General who loses.** They leave the game (800.4). Their permanents and everything else leave with them, nothing passes to the King, and their team plays on.
- **A King who loses or concedes.** Their whole team loses, and the other team wins. Both Kings at once is a draw.
- **Simultaneous losses.** They are seen together, as state-based actions see them.
- **"Can't lose" and "can't win" effects.** They apply to each player as usual.
- **"You win the game" effects.** A player who wins by an effect makes their opponents in range lose (801.16), and wins only if that leaves no opponent. So a faraway King still has to be beaten.
- **The team's result.** It counts for all three of its players, a General who left earlier included: the win or loss, the record and the pay ([tables](tables.md#kings-table-v087)).

## In the engine

- **Game classes.** `KingsTableGame` (Legacy decks) and `KingsTableCommanderGame` (Commander decks) share `KingsTable`'s rules. `KingsTableRules` holds the settings and the seats.
- **The request.** `"format": "kings_table"`, six seats, and `"kings_table": {"deck_format", "life", "king_attacks_anyone"}` (each left out takes its default; `guarded_kings`, from v0.9.7, is still accepted and since v1.1.0 ignored, and the settings echo it as the house rule). A starting seat must be a King's. Without one, a King drawn at random starts. A request without a `turn_cap` takes 240 turns, 40 for each of the six players (v0.9.7).
- **The seat views.** Each player carries `team`, `role`, `starting_life`, `in_range` and `attackable`. The settings echo `kings_table` ([the seat-view contract](../contracts/engine-seat-view.schema.json)).
- **XMage patch 0011** ([the patches](../engine/xmage/patches/README.md)):
  - **Allies.** Players of a team who keep their own turns, apart from patch 0001's shared-turn teammates.
  - **Attack hooks.** The game's own attack rules, and combat across range.
  - **Starting life.** Each player's own, read by the 17 cards and the one condition that name it.
  - **Bots.** They spare allies, score allies' permanents with their own, and plan attacks only at players the game lets them attack.

  Every default keeps other formats as they were.
- **The teammates' guard** (v1.0.8, `AllyGuard`): the bots' search leaves out every option that would hinder a teammate (`FairBot.optimize`); a bot's own choice of targets puts back a teammate's object XMage chose for a harmful effect and takes another (`FairBot.chooseTarget`, `choose`, `chooseTargetAmount`); and both game classes refuse a computer player's targets that would hinder a teammate when XMage asks whether they are valid (`replaceEvent`, `TARGETS_VALID`), which it does after every choice of targets, its own automatic choice of a single legal target too ([fair bots](engine/fair-bots.md#teammates-spared-at-kings-table-v108)). Since v1.0.9 "would hinder" is `AllyGuard.hindrance`: XMage's label of the effect, then the wording (`AllyGuard.TAKES`), then a trial on a copy of the game (`AllyTrial`), for all three guards alike ([fair bots](engine/fair-bots.md#judged-by-what-it-does-v109)). Since v1.1.2 `AllyGuard.sweeps` judges what is aimed at no teammate: both game classes refuse a computer player's spell as it is cast (`replaceEvent`, `CAST_SPELL_LATE`, asked once modes, X and targets are chosen and before anything is paid), the search leaves a sweeping activated ability out of its options, and `FairBot.activateAbility` stops one in the real game ([fair bots](engine/fair-bots.md#what-sweeps-v112)).
- **XMage patch 0016** (v0.9.8): the choice of a defender (`TargetDefender`) offers every defender the combat names that is still there, in place of those among them in the attacking player's range. Other games name only defenders in range, so their choice is unchanged.
- **`KingsTableTest`.** It covers the owner's acceptance checks:
  - every setting combination, each seat's starting life, team and range;
  - the Kings' attacks with the house rule off and on;
  - the guard (v0.9.7; the house rule's own since v1.1.0): a King attacking the opposing Generals from the start and the other King only once one of that King's Generals is out, each King by its own Generals; a request's `guarded_kings` read and ignored;
  - a General's exit opening neighbours at once and range at the next turn;
  - a King's loss ending the game for the whole team, a General out earlier included, and both Kings at once as a draw;
  - a King's attack across range: blocks, and no new targets or "each opponent";
  - a deployed King's creature attacking by the General's rules;
  - six bots playing whole games in both deck formats, every attack checked against the rules;
  - a human King with five bots under every leak check.
- **`KingsTableAlliesTest`** (v1.0.8). The owner's two reports at a table: a bot General holding Counterspell lets its human King's Pyroclasm resolve though it kills the General's own Bears, and a General that plays what comes to hand does not cast Doom Blade at its King's Bears, the only creature in its range. Both failed before v1.0.8. A third reads the guards directly: the General's choice for its Doom Blade is its own Serra Angel, not the King's Bears; Giant Growth on the King's Bears helps; the game refuses the bot's Doom Blade at the King's Bears and not at its own Angel, and never the human King's. **v1.0.9** adds the owner's third report: a General with Oko, Thief of Crowns, its King's Voltaic Key the only artifact or creature in its range, leaves the Key alone and makes a Food (it failed on v1.0.8: the Key was an Elk in the first main phase). And the guard read aim by aim: seven spells that help are let through, by the wording and by the trial (Giant Growth, Burst of Strength, Death Ward, Mending Hands, Stave Off and Rancor on the King's Bears, Natural Spring for the King himself), and ten that XMage calls good or bad are stopped (Oko's +1, Turn to Frog, Snakeform, Otherworldly Journey, Berserk, Twiddle, Unsummon, Doom Blade, Pacifism, Sign in Blood); the bot's own choice for Oko's +1 is the opposing General's Hill Giant; the trials leave the game itself as it was.
- **`KingsTableSweepsTest`** (v1.1.2). The owner's report at a table: a General holding Balance with two Plains, its King with three Swamps, two creatures and seven cards, the opposing General with more of everything. Both a General that plays what comes to hand and one that searches at skill 6 keep Balance, and the King keeps his board and his hand (both failed on v1.1.1: the King was left two Swamps, no creature and no card in the first main phase). A General with Wrath of God whose King has only lands casts it, and the opposing General's creatures die. And the guard read spell by spell: seven that sweep are kept by the trial, with what the King would lose (Balance, Wrath of God, Armageddon, Wheel of Fortune, Plague Wind, Timetwister, Pyroclasm), five that take nothing from him are cast (Flashfires, Glorious Charge, Howling Mine, Serra Angel, Divination), three permanents are held by their wording (Grave Pact, Winter Orb, Fleshbag Marauder); Earthquake is kept for two and not for nothing, Prosperity cast; Nevinyrral's Disk is not activated; Grave Pact's own trigger is never stopped; the game refuses the bot's Balance, not its Flashfires, and never the human King's Wrath of God; the trials leave the game as it was. The wording is read against twenty-three texts that sweep and twenty-one that do not.
- **`KingsTableAttackChoiceTest`** (v0.9.8). It plays the owner's report through a human seat: the Contract and four Demons beat both opposing Generals at the upkeep, and in that turn the other King and his planeswalker are both offered and the attack lands. `KingsTableTest` checks the choice itself, with and without the guard. Both fail without patch 0016.

## Not built, or to watch in play

- **Bots and the house rule.** The bots plan attacks at every player they may attack: under the house rule a bot King's choices are the two opposing Generals until one of them is out, and only then the other King (v1.1.0; before it, the faraway King from the start, which they seldom chose).
- **Effects that make a player win or stop a player losing.** Cards rarely do this, and these edge cases follow XMage's own range rules (801.14 to 801.16). If a General of a beaten team "can't lose", the game still ends and their team still loses.
- **XMage's range of influence.** Range is XMage's own for every card. A few cards' code may not follow limited range (XMage's own note on `getPlayersInRange`). Watch for any card that reaches a player out of range.
