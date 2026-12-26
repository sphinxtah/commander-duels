# Commander Duels

**v0.2.0: your own decks and priority controls.** A runnable foundation for the Commander Duels development scope: React/TypeScript interface, Python/FastAPI application, PostgreSQL migrations, a durable worker, and a Java 21 engine service built on XMage from a pinned commit.

The engine loads XMage's card database and plays complete games: Legacy between two seats, and Commander at two, three or four seats, with any mix of human seats and XMage computer players. Human seats run through XMage's own human player: every choice becomes a typed prompt, stale answers are refused, and each seat sees only its own authorized view, including commander tax and commander damage. Players sign in with Google and play at once; the account keeps a handle, an avatar and its accessibility preferences. Administrators close and open sign-ups, suspend accounts, assign roles and read an append-only audit log. SysOp, the local root account, signs in with a password only from the operator's network.

A signed-in player starts a practice game against bots on the Play page and plays it to the end in the browser, by mouse or by keyboard: Legacy against one bot, or Commander at a table of up to four ([the game screen](docs/game-screen.md)). Cards show their printed images, which the API fetches from Scryfall once and serves itself. The API holds the engine's seat tokens, one tab at a time controls the seat, and resent commands run once. SysOp also inspects every hand and library, observes any game and plays deck lists of any card in the game. The site runs live at https://duels.thesphinx.co ([the live site](docs/deployment.md)).

Since v0.2.0 the worker imports Scryfall's card catalog every day and maps it to the cards the engine implements; a card plays only when the engine's implementation passed automatic checks ([the card catalog](docs/catalog.md)). Players search it on the Cards page, and build Legacy and Commander decks that the server validates, versions and shares by link, with guided creation, statistics and import and export; their playable decks go to the practice table ([decks](docs/decks.md)). The game screen adds the priority controls: passes until a chosen point, stops and full control ([release notes](docs/releases/0.2.0.md)). The application shows unavailable features and their milestones. The source scope remains the full product backlog.

Since v0.7.0 the table has a layer of special effects for its notable moments, drawn by the browser from the same events as its animation and never from the log: a red X slashed over a creature slain in combat, bursts for commander casts and big spells, embers, shock rings, a shattering portrait, confetti ([the game screen](docs/game-screen.md#the-table), [release notes](docs/releases/0.7.0.md)); Settings › Special effects sets Full, Subtle or Off. Since v0.7.1 a low-skill bot plays like an amateur ([fair bots](docs/engine/fair-bots.md#skill-and-habits-v071)) and the auction house's transfer sections fold. Since v0.7.2 a game has music: the owner's track, streamed during games only, with its own volume and mute ([release notes](docs/releases/0.7.2.md)); it is not in this repository, so the public images are silent and the live site takes it from a private web image ([the live site](docs/deployment.md#the-web-image-with-the-music-v072)). Also since v0.7.2 the page no longer scrolls behind a pop-up. Since v0.7.3 the menus have music of their own: the owner's playlist of twenty songs, playing on every page but a game's from a small player in the lower left corner, with shuffle or order, each song's tick, its own volume and mute ([menus](docs/menus.md#the-music-v073), [release notes](docs/releases/0.7.3.md)); like the game's track it lives in the private web image, so the public images show no player.

Since v0.8.0 the game has its story campaign, **The Final Concordance**: fourteen one-on-one Commander duels through the wards of a stolen archive, against thirteen Planeswalker wardens and then The Sphinx, who at 15 life crosses into the duel himself ([the campaign](docs/campaign.md), [release notes](docs/releases/0.8.0.md)). A Campaign tile on the main menu leads to its map; cut scenes between the duels put the speakers' portraits on screen with their lines in speech bubbles, over painted, moving scenery with effects; the opponents speak during the duels, and Kaya teaches the first one. Its progress, seals and rewards are apart from wins and quests; beating a warden the first time wins their deck, every card of it, and tokens (1,000 for the first, doubling with each). The finale's own commander and incarnation are the Godlike tier's private cards, which only the owner's engine image carries; elsewhere the finale plays a public stand-in. The playlist has twenty-six songs since v0.8.1, and the cut scenes have their own music, from the private web image like the rest ([release notes](docs/releases/0.8.1.md)). Since v0.9.6 The Sphinx flees the duel at the moment he would lose it, and the campaign ends in a fifteenth ward, **The Unbound Court**: a King's Table game, the player as King with friends or bots as Generals, against The Sphinx and the Generals he recalled, Nicol Bolas and Liliana ([the campaign](docs/campaign.md#the-unbound-court-ward-15-v096), [release notes](docs/releases/0.9.6.md)).

Since v0.8.4 a new player chooses how to learn the game: **Beginner** watches a scripted Commander game between two bots on the real table, each move explained, **Novice** reads an overview of the site and a refresher on Magic's rules, and **Advanced** goes straight to the setup; Beginner and Novice then get tips through the setup and a tour with arrows to Leng's Card Shop for a first pack and Tivit's Auction House for a first listing. The tutorial's place is kept on the account, and Settings opens any part of it again ([the tutorial](docs/menus.md#the-tutorial-v084), [release notes](docs/releases/0.8.4.md)). The site no longer names the game its table was first modelled on.

Since v0.9.2 the Tables page is **Find a game**: every table waiting for players as a card, filtered live by format, rules, open seats, bots, best of three and friends' tables, 20, 50 or 100 a page. **Open a table** is a pop-up at the top where the host also picks friends to invite, each told in the bell, and **Quick match** beside it holds the public queues ([tables](docs/tables.md#finding-a-game-and-inviting-friends-v092), [release notes](docs/releases/0.9.2.md)).

Since v0.8.7 the game has **King's Table**, the owner's six-player version of Magic's Emperor variant. Two teams of three each have a King and two Generals, and a team wins when the other team's King is out. The host chooses Legacy or Commander decks, everyone at 20 or 40 life or Generals 20 and Kings 40, and the house rule "King can attack anyone". It's played at tables with humans and bots in any seats, and on the practice table against five bots ([King's Table](docs/kings-table.md), [release notes](docs/releases/0.8.7.md)). Play is now for games against the bots, and "Find a game" moved to Tables. Administrators may switch on passive bots as SysOp can.

Since v0.8.6 **How to play**, in the account's menu and open to anyone signed out, teaches Magic in plain words with real cards, screenshots of the real table and worked examples, and shows Wizards of the Coast's Comprehensive Rules beside them, searchable and linkable by rule number; the game's prompts link to their topic ("What's this?"), and so does the tutorial ([how to play](docs/how-to-play.md), [release notes](docs/releases/0.8.6.md)). The official text is not in this repository: the private web image serves it, a weekly check in the private repository keeps it current, and the public images show the guide alone. SysOp can switch the bots of its own practice games and campaign duels to passive, for testing cards and the campaign: they only draw, pass and discard; such a game paid nothing out until v0.9.7 and counts as any other since ([the game screen](docs/game-screen.md#sysops-passive-bots-v086)).

Since v0.8.5 the tutorial's tour goes on to Decks and the Play page, its bubbles fit a phone, and the guided game's lessons are paced by their length; the session cookie is `__Host-cd_session`, so every player signs in once more; the development stack is named `commander-duels-dev` ([the local stack, once](#start-with-docker)); and a version of lesser fixes covers games, the economy, identity, decks, the engine's random generator and the deploy kit ([release notes](docs/releases/0.8.5.md)).

Since v0.8.8 administrators and moderators play as any player does, from libraries of their own (only SysOp builds from the whole catalog), and the content editor role is gone ([identity](docs/identity.md)). SysOp gives itself, or any account, tokens, wins, packs, wins by format for testing quests and achievements, cards and campaign progress from its own row in Administration ([SysOp's grants for testing](docs/identity.md#sysops-grants-for-testing-v088)). My library adds a card to a deck in one step ([decks](docs/decks.md#add-to-deck-v088)), the campaign's card backs and titles show on the table and on profiles ([the campaign](docs/campaign.md#cosmetics-v088)), and a payment names what raised its cost ([release notes](docs/releases/0.8.8.md)).

Since v0.8.9 players sleeve their decks: up to 20 uploaded pictures, three default sleeves and the campaign's backs, each deck wearing one, seen by everyone at the table and reportable from a player's profile there ([card sleeves](docs/sleeves.md)). Administrators see the app as SysOp does but for the system-level powers, basic lands lead the mana payment, and the earliest sets' packs sell out at their real print runs ([release notes](docs/releases/0.8.9.md)).

Since v0.9.0 a deck's sleeve covers its library too, a removed sleeve can be restored, Weathered Sentinels plays as printed, unlimited auctions' prices change in place, basic land packs sum up by land and edition, and King's Table's bot Generals fight ([release notes](docs/releases/0.9.0.md)).

Since v1.0.2 Leng's card shop sells **everything Magic has ever sold sealed**: 4,661 products in 342 sets — Commander and starter decks, booster boxes, cases, bundles, prerelease kits, Secret Lair drops and the promo packs — on five shelves (Packs, Decks, Boxes, Bundles, Specials), each priced at 150 tokens a US dollar. A fixed deck opens card by card at Leng's counter like a pack; a box puts its packs in the inventory. The doors are open too: anyone signs in with Google and plays at once, and SysOp and administrators close new signups with one switch and suspend an account for a day, a week or for good ([the catalogue](docs/shop.md#the-whole-catalogue-v102), [the doors](docs/identity.md#the-doors-v102), [release notes](docs/releases/1.0.2.md)).

Since v1.0.3 the catalogue v1.0.2 promised is really on Leng's shelves: v1.0.2's image left it out, read it under the wrong name, could not store its longest booster names and could not list it in Administration, so the live shop had sold the price list's packs alone; a box whose packs cannot open yet is no longer sold ([why](docs/shop.md#why-the-shelves-stayed-empty-after-v102-fixed-in-v103)). And SysOp and administrators can put the server in **drain mode** when it is flooded: nobody signs in but them, while everyone already signed in keeps playing until they sign out, and turning it off opens the server again ([drain mode](docs/identity.md#drain-mode-v103), [release notes](docs/releases/1.0.3.md)).

Since v1.0.4 Leng's tabs show their own shelves (in v1.0.3 only Packs and Starter decks did), every deck is on the Decks tab, the classic Starter and Tournament Decks and every set or display of decks among them, and the Minimal Packaging, Sleeved and Hanger versions of a product are left out where they hold the same ([the shelves](docs/shop.md#what-is-on-the-shelves), [release notes](docs/releases/1.0.4.md)).

Since v1.0.5 Administration has an **Activity** tab for SysOp and administrators: the accounts in numbers, sign-ups, sign-ins and games over time, every account with when it joined, last signed in and was last seen, and one timeline of everything on record for an account (sign-ins, games, tokens, purchases, auctions, what staff did), filtered and downloaded as a file ([the activity report](docs/activity.md)). And 102 products the catalogue could not value have the owner's own prices, so 85 more of them reach Leng's shelves ([the estimates](docs/shop.md#the-owners-estimates-v105)). A stack of many triggers clears without the bots searching again for each one, and a bot that is deciding says Thinking on its plate ([a pass stood by](docs/engine/fair-bots.md#a-pass-stood-by-v105), [release notes](docs/releases/1.0.5.md)).

Since v1.0.6 every deck opened from Leng's Decks tab can be kept together as a deck, not only the classic Starter Decks and Tournament Packs: a Commander deck is built as a Commander deck with its commander, any other as a Legacy deck with its sideboard, each deck of a Clash Pack or a two-player starter set apart, and a deck short of its format's least (a 40-card theme deck) is saved with a warning that it cannot start a game until it is finished. Leng's ten Commander starter decks are called House Starter Decks ([every deck on the Decks tab](docs/shop.md#every-deck-on-the-decks-tab-v106), [release notes](docs/releases/1.0.6.md)).

Since v1.0.8 a bot at King's Table only assists its team: it never aims anything harmful at a teammate, their permanents, their spells on the stack or their cards (the owner's report: a General had destroyed its King's creature and countered his spell). The bots' search leaves such options out, a bot's own choice of targets takes an opponent's or its own object instead, and the game refuses a bot's targets that would hinder a teammate ([King's Table](docs/kings-table.md#a-general-assists-its-king-v108), [release notes](docs/releases/1.0.8.md)).

Since v1.0.9 what a bot aims at a teammate at King's Table is judged by what it does, not by what XMage calls it (the owner's report: his General's Oko, Thief of Crowns made a 3/3 Elk of his Voltaic Key, an effect XMage calls a benefit). An aim at a teammate is stopped by XMage's label, by the card's own words (loses, becomes, exile, tap, exchange…), or by trying the effect on a copy of the game and finding the teammate with less than before; plain help (a pump, a counter, a regeneration, protection, life) still goes through ([King's Table](docs/kings-table.md#a-general-assists-its-king-v108), [release notes](docs/releases/1.0.9.md)).

Since v1.1.0 the King's Table house rule "King can attack anyone" guards the Kings (the owner's request): a King's creatures may attack either opposing General from the start, and the other King only once one of that King's Generals is out. v0.9.7's separate "Generals guard their King" setting is now part of the house rule, so the forms offer the house rule alone, and settings from before play by the new rule ([King's Table](docs/kings-table.md#attacking), [release notes](docs/releases/1.1.0.md)).

Since v1.1.1 a deck of stand-ins the engine has never heard of starts its game (the owner's bug: his Star Trek deck We Are the Borg, fourteen such cards, answered "The rules engine is not answering"). The engine looked every name of a deck list up in XMage's card database, which reads the whole database for a name it lacks; it now reads the database's names once as it opens it and asks only for a name it holds, so the same game is created in about a second ([the card database](docs/engine/isolation.md#the-card-database), [release notes](docs/releases/1.1.1.md)).

Since v1.1.2 a bot at King's Table casts and activates nothing that would sweep its own team (the owner's report: his General's Balance took three of his lands, his commander, another creature and cards from his hand). A spell or an activated ability is tried on a copy of the game whatever it is aimed at, and kept when a teammate would be left with less; a permanent whose own words take from everyone is not cast ([King's Table](docs/kings-table.md#a-general-assists-its-king-v108)). And on the game screen the prompt's choices keep their place (his second report: the cost's line shrank as he paid, the choices slid up under his pointer, and the next press sacrificed his Black Lotus): the first choice never moves up within one kind of question, a choice that slides under a resting pointer waits a moment unless it is the same again, and the prompt column is taller, with a smaller portrait under it ([the game screen](docs/game-screen.md#answering-prompts-ui04-ui08), [release notes](docs/releases/1.1.2.md)).

Since v1.1.3 Leng sells nothing that cannot be opened (the owner's request, with a Prerelease Pack in his packs that said its booster data had not been read): a prerelease kit or a fat pack is opened out as it is bought, like a box, and its receipt is no longer shown as a pack; and a product is on the shelves only while a purchase of it would put at least one pack in the inventory whatever it draws, and nothing there that cannot be opened. A box whose packs have no booster data and a sample deck that hands nothing over come off, and come back when the data is read; Administration lists them ([the shop](docs/shop.md#what-cannot-be-opened-is-not-sold-v113)). And at King's Table the card behind the commander is gone (his second request): it was the engine's own Deploy emblem, drawn under the picture of a real card of that name, and no view lists it now ([King's Table](docs/kings-table.md#deploying-creatures-804), [release notes](docs/releases/1.1.3.md)).

Since v1.1.4 no choice in the prompt column ever waits (the owner's word, after a spell of 39 paid from his mana pool took far too long): v1.1.2's 0.4 seconds for a choice that had just come under a resting pointer are gone whole, since the pool's choice names what is left in it and so every press of such a payment had waited; the first choice still never moves up within one kind of question. And nothing on the site highlights under quick presses or a drag (his second request): no text is selected anywhere in the app but what is typed into and what is there to be copied, a code, an id or an e-mail address in Administration ([the game screen](docs/game-screen.md#answering-prompts-ui04-ui08), [release notes](docs/releases/1.1.4.md)).

Since v1.1.6 Thinking stands on the bot the table waits for, and is drawn once. Until then the engine's views named the last player to have had priority, so the badge stood on the seat before the one whose turn it was (the owner's report, with a picture of King's Table), and a pill said it a second time ([whose decision it is](docs/engine/human-seat.md#whose-decision-it-is-v116), [release notes](docs/releases/1.1.6.md)).

Since v1.1.5 a bot's Thinking stands in the middle of its player's block, in the blank space under the pills ("Can attack") and above its lands, and about twice as large at King's Table (the owner's request, with a picture of the small badge over a bot's portrait). It covers no card, pill or count, at every table size and with Larger text ([the game screen](docs/game-screen.md#a-bot-thinking-v105), [release notes](docs/releases/1.1.5.md)).

Since v1.0.7 a hovered card shows the picture the board drew while its large image loads or cannot be fetched: the magnifier and the card zoom draw the normal image beneath the large one, and the server answers a size it cannot fetch right now with another size it keeps. Administration's Numbers tab counts the card images Scryfall could not give and says when the server cannot reach Scryfall at all, and a deploy checks that the API resolves Scryfall's names ([card images](docs/game-screen.md#card-images-when-scryfall-cannot-be-reached-v107), [release notes](docs/releases/1.0.7.md)).

Since v1.0.1 every pack and deck in Leng's card shop costs three tenths of what v1.0.0 asked, at 150 tokens a US dollar where v1.0.0's rate was 500: a pack of 1,000 tokens costs 300, a current Play Booster about 900, the Basic Land Pack 60. No balance, pack or finished purchase changed ([the shop](docs/shop.md#the-cut-to-three-tenths-v101), [release notes](docs/releases/1.0.1.md)).

Since v1.0.0 the game is in its **first official beta** (every version to v1.9.9 is a beta; v2.0.0 is the stable release). A game interrupted by a restart is taken up again, and a game is saved and resumed; the timeline tells a game event by event with what explains each, and a finished game is read back as a replay shared with friends; a host lets friends or anyone watch a table, and a coach sees one seat; sandbox decks of any implemented card are played against the bots; a deck is lent to a friend; a table says what it is for, apart from what is checked; each deck has a workshop of versions, results and missing cards; large boards are played by saying a thing once (a pile's own attack button, one answer for a group of identical triggers, a yield that outlasts the turn, pace named at the table); one wizard starts every game; a starter deck is bought at the table; and Leng's shop sells each product at one static price. Seven of these open behind a gate that SysOp sets, a few players at a time ([the plan](docs/plans/1.0.0.md), [the gates](docs/operations.md#the-gates), [release notes](docs/releases/1.0.0.md)).

Since v0.9.14 the bots of a table answer within one six-second round between them, where late in a four-player game each had taken its whole thinking time for every priority; a library is a button while a card shows its top, and the card can be played or cast from its browser, Bolas's Citadel's among them ([fair bots](docs/engine/fair-bots.md#a-round-of-responses-v0914), [the game screen](docs/game-screen.md), [release notes](docs/releases/0.9.14.md)).

Since v0.9.13 the Preparation Framework is closed: the economy's foundations of v0.9.12 are removed (the owner: "I want to keep the game pure, as if it were real life"), each unfinished workflow of v1.0.0 is behind a gate that SysOp opens to staff or to everyone, SysOp and administrators read the site's operating numbers from one route, and the framework's release gate and the v1.0.0 backlog are written down ([operations](docs/operations.md), [the economy](docs/economy.md), [the gate](docs/plans/gate-0.9.13.md), [the v1.0.0 backlog](docs/plans/1.0.0.md), [release notes](docs/releases/0.9.13.md)).

Since v0.9.12 no campaign opponent plays a Power Nine or Reserved List card, Cryptic Spires plays as printed, and three more of the framework's foundations are in the game behind its screens: the deck workshop's, Rule Zero table profiles and large boards, where thirty attackers are one command and a yield passes for a source's repeated triggers ([decks](docs/decks.md#the-deck-workshops-foundations-v0912), [tables](docs/tables.md#rule-zero-table-profiles-v0912), [large boards](docs/engine/large-boards.md), [release notes](docs/releases/0.9.12.md)). Its fourth, the economy's, was removed in v0.9.13.

Since v0.9.11 a game starts in seconds again: a game's process reads its own copy of the card database, plays the next game of its size once its game is over, and warms up with the decks of a recent game, so a four-seat Commander table's first question comes 0.5 to 3 s after its create on two cores, against 8.6 to 10.5 s in v0.9.10, which on the live site kept a player 29 s from start to a dealt table ([a game's start](docs/engine/isolation.md#a-games-start-v0911), [release notes](docs/releases/0.9.11.md)).

Since v0.9.10 each game runs in a process of its own, sized for its format: a game that runs out of memory ends alone and is taken up again by a new process, and a full engine says so in words ([isolation](docs/engine/isolation.md)). Every game keeps a structured record of its events, shown to each reader only as their seat may see it ([events](docs/engine/events.md)); every game has a mode that decides what it earns, unchanged for the games that exist ([modes](docs/modes.md)); and one table of grants holds the access one account gives another ([access](docs/access.md)). An account's data is checked across every migration ([release notes](docs/releases/0.9.10.md)).

Since v0.9.9 a game survives a restart of the engine or the API: every game keeps a recording in the engine, and a game the engine lost is taken up again where it stood, each seat seeing what it saw ([recording and recovery](docs/engine/recovery.md)); an upgrade still ends running games. An opened pack shows its cards in a window, and the shop under it no longer scrolls. The Preparation Framework is staged: [the audit](docs/plans/audit-0.9.9.md) maps every v1.0.0 feature to its foundation, and [v0.9.10](docs/plans/0.9.10.md) and [v0.9.12](docs/plans/0.9.12.md) build the rest ([release notes](docs/releases/0.9.9.md)).

Since v0.9.8 a pack that is a deck asks, once its cards are revealed, whether to keep them together: a Starter Deck or a Tournament Pack as a Legacy deck, one of Leng's ten starter decks, now revealed as a pack is, as a Commander deck ([the shop](docs/shop.md#deck-packs-v098)). At the campaign's court a King with fallen Generals can be attacked beside his planeswalker, the player's bot Generals play decks won from wardens, and closing the court or leaving it idle loses it. A bot's search is bounded in memory and no longer feeds its board to a sacrifice outlet, and administrators reset players' accounts ([release notes](docs/releases/0.9.8.md)). The next two releases are planned: [v0.9.9](docs/plans/0.9.9.md) builds the foundations for [v1.0.0](docs/plans/1.0.0.md), the first official beta.

Since v0.9.7 the quest boards ask only for what a player can do with their own decks and the auction house as it stands, the day's five quests read "Quest 1" to "Quest 5" and complete in any order, and a game played with passive bots (SysOp's and administrators' testing switch) counts as any other. A game's turn limit is 40 turns for each player unless someone names one (80 in a duel, 160 at a table of four, 240 at King's Table; 60 for every game before), and the campaign's court plays the house rule with its guard: a King attacks any opposing General, and the other King once one of that King's Generals is defeated ([release notes](docs/releases/0.9.7.md)).

Since v0.9.5 every player has a daily board of five quests and a weekly board of twenty goals, mostly outside the games, with bonuses that grow with a streak ([quests](docs/quests.md#quest-boards-v095)); achievements pay four times as much; and a warden's first defeat opens their deck as a 100-card pack ([release notes](docs/releases/0.9.5.md)).

## Start with Docker

Install Docker with Compose and start its Linux engine, then run from this directory:

```sh
docker compose up --build
```

The first build compiles XMage from source inside the engine image (about 3–4 minutes on a fast machine; give Docker Desktop at least 6 GB of memory). Later builds reuse that layer until the XMage pin changes.

Open http://localhost:8080 and start a practice game from the Play page once you are signed in. API documentation is at http://localhost:8000/api/v1/docs. Card images need outbound HTTPS to Scryfall; without it, cards show their text frames.

**The stack's name (since v0.8.5).** This Compose project is `commander-duels-dev`; the live site's (`deploy/compose.yaml`) is `commander-duels`. Until v0.8.5 both were `commander-duels`, so a `docker compose up` or `down -v` here on the live site's VM would have replaced or deleted the live containers and database. The new name gives the local stack new volumes, so after updating it starts with an empty database. To keep your local data, copy the old volumes once, before the first `docker compose up` of v0.8.5, with Docker running, from this directory:

```sh
python scripts/copy_dev_volumes.py
```

It stops the old stack's containers (`docker compose -p commander-duels stop`), creates each new volume and copies the old one into it: `commander-duels_postgres_data` (the database) to `commander-duels-dev_postgres_data`, `commander-duels_card_images` (the card image cache, which would otherwise download again from Scryfall) and `commander-duels_catalog_data` (Scryfall's bulk files, about 115 MB, which the worker would otherwise download again). A new volume that already holds files is left alone, and so is every old one. Without Python, the same by hand (the same lines in PowerShell and in a Linux or macOS shell; each `docker run` copies one volume, and fails without copying if the new volume already holds files):

```sh
docker compose -p commander-duels stop
docker volume create --label com.docker.compose.project=commander-duels-dev --label com.docker.compose.volume=postgres_data commander-duels-dev_postgres_data
docker volume create --label com.docker.compose.project=commander-duels-dev --label com.docker.compose.volume=card_images commander-duels-dev_card_images
docker volume create --label com.docker.compose.project=commander-duels-dev --label com.docker.compose.volume=catalog_data commander-duels-dev_catalog_data
docker run --rm -v commander-duels_postgres_data:/from:ro -v commander-duels-dev_postgres_data:/to --entrypoint sh postgres:17.5-alpine -c '! ls -A /to | grep -q . && cp -a /from/. /to/'
docker run --rm -v commander-duels_card_images:/from:ro -v commander-duels-dev_card_images:/to --entrypoint sh postgres:17.5-alpine -c '! ls -A /to | grep -q . && cp -a /from/. /to/'
docker run --rm -v commander-duels_catalog_data:/from:ro -v commander-duels-dev_catalog_data:/to --entrypoint sh postgres:17.5-alpine -c '! ls -A /to | grep -q . && cp -a /from/. /to/'
```

(Skip a line whose old volume does not exist: `docker volume ls` lists them.) Then `docker compose up`. Once the stack works, remove the old project's containers and volumes: `docker compose -p commander-duels down`, then `docker volume rm commander-duels_postgres_data commander-duels_card_images commander-duels_catalog_data`. The engine's Maven cache, `commander-duels-m2`, is not the stack's and keeps its name. Never run any of this on the live site's VM, where `commander-duels` is the live project.

- **The campaign's handoff (v0.8.0).** The owner's campaign guide and deck builds sit in a gitignored `campaign/` folder beside `compose.yaml`: they name the Godlike tier's custom cards. The game reads `content/campaign.json` and `web/src/campaign/script.ts`, made from them ([the campaign](docs/campaign.md)).
- **The official rules (v0.8.6).** Wizards' Comprehensive Rules text is not in the repository either. Copy the plain-text release (from https://magic.wizards.com/en/rules, or the private repository's `rules/`) to `rules/comprehensive-rules.txt`, a gitignored folder beside `compose.yaml` that Compose mounts into the web container and the dev server serves too, and How to play shows it beside its guide ([how to play](docs/how-to-play.md)). Without it, How to play says the official rules are not in the build and links to Wizards' page.
- **Music (v0.7.2, the playlist v0.7.3).** The tracks are not in the repository. Copy the gameplay track to `music/game.mp3` (a gitignored folder beside `compose.yaml`; Compose mounts it into the web container, and the dev server serves it too) and the table plays it during games; put the menu playlist's songs beside it with `music/playlist.json` naming them (`{"tracks": [{"file", "title", "artist"}, …]}`, plain ASCII file names) and the menus play them. Without the track the table is quiet; without the manifest the menus show no player.

### Sign-in and SysOp

- **Google sign-in.** Off until you set a client ID.
  1. Create an OAuth client ID of type *Web application* in Google Cloud Console.
  2. Add `http://localhost` and `http://localhost:8080` as authorized JavaScript origins.
  3. Put the ID in `.env` as `CD_GOOGLE_CLIENT_ID=…`. It is public and needs no client secret.
  4. Run `docker compose up -d` again.

  Sign-up is open to everyone (v1.0.2); SysOp and administrators close and open it in Administration, bar an account with a suspension, and since v1.0.3 stop every sign-in but their own with drain mode.
- **SysOp.** Set its password from the console; the first run creates the account:

  ```sh
  docker compose exec api python -m api.cli sysop-password
  ```

  Then open http://localhost:8080/#sysop and sign in as `sysop`. In Compose, SysOp's entrance exists only for this computer's browser. Elsewhere it looks like any unknown page.

- **Games.** The API and the engine share a service token. Generate one into `.env`, then run `docker compose up -d` again:

  ```sh
  python -c "import secrets; print('CD_ENGINE_SERVICE_TOKEN=' + secrets.token_urlsafe(32))" >> .env
  ```

  Without it, practice games answer 503 `games_unavailable`.
- **PostgreSQL's port.** Compose publishes it on 127.0.0.1:5432. If Windows has reserved that port (`netsh interface ipv4 show excludedportrange protocol=tcp`), set `CD_DB_PORT` in `.env`, for example `CD_DB_PORT=15432`.

See [identity](docs/identity.md) for the flows, roles, sessions and the production network settings, and [games through the API](docs/games.md) for practice games, the WebSocket protocol and SysOp's inspection. Compose waits for PostgreSQL and applies migrations before starting the API and worker. Only localhost ports are published; the Java boundary is internal. Development credentials are intentionally public and must not be used for deployment. Database data persists in the named volume. `docker compose down` stops the stack without deleting data.

## Local development

Prerequisites: Python 3.12, Node 24.19, pnpm 11.25, and Docker for engine work (Maven and the JDK run inside the engine image build). PostgreSQL 17 is required for durable workers and integration tests. A UI/API preview can run without PostgreSQL; readiness correctly returns 503.

```sh
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.lock
pip install --no-deps -e .
pnpm install --frozen-lockfile
# Copy .env.example to .env if overriding the defaults.
docker compose up -d db
alembic upgrade head
python -m api.cli sysop-password   # optional: SysOp, from 127.0.0.1 with .env.example's networks
uvicorn api.main:create_app --factory --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

In a second terminal, run `pnpm dev` and open http://localhost:5173. Vite proxies `/api` to port 8000. Run `python -m catalog.worker` in a third activated terminal when testing jobs. With `CD_CATALOG_DIR` set it imports Scryfall's catalog (about 115 MB, two minutes); without it, `python scripts/load_fixture_catalog.py` loads the 70-card test slice instead, enough for the deck builder.

### Engine

`engine/` is a Maven project built in Docker. The image fetches exactly the XMage commit in `engine/xmage/pin.properties` (a shallow fetch of that one SHA), installs the XMage modules it needs into a Maven repository inside the image, builds XMage's card database, then compiles the engine and runs its JUnit suite, including real bot games. XMage source and build output never enter this repository. See [the spike findings](docs/engine/xmage-spike.md).

```sh
docker compose build engine
```

For faster engine iterations, build the XMage and card database stages once, then compile and test against them in a throwaway container. The source is copied inside, so build output stays out of the repository:

```sh
docker build -f engine/Dockerfile --target carddb -t commander-duels-carddb .
docker run --rm -v "$PWD/engine:/src:ro" -v commander-duels-m2:/root/.m2/repository commander-duels-carddb sh -c 'cp -r /src /build && cd /build && ln -s /xmage/carddb/db db && mvn -B -ntp -Dmaven.repo.local.tail=/xmage/m2 test'
```

Add `-Dtest=HumanGameTest` to run one test class. Rebuild the stage only when `engine/xmage/` changes.

With the stack running, play one development bot match (Legacy rules, two XMage "Computer - mad" players, fixture decks from `engine/decks`). The engine has no published port, so the request runs from the API container:

```sh
docker compose exec api python -c "import httpx, json, os; r = httpx.post(os.environ['CD_ENGINE_URL'] + '/v1/bot_match', json={'seed': 42}, timeout=700); print(json.dumps(r.json(), indent=2))"
```

Optional inputs: `seed`, `turn_cap` (1–400, default 80: 40 turns for each of the duel's two players, since v0.9.7), `time_budget_seconds` (1–600, default 120), `skill` (1–6, default 4) and `include_log`. Out-of-range values are clamped. One match runs at a time; others get 429. To run several in a row and summarize them:

```sh
docker compose exec -T api python - --count 10 < scripts/engine_bot_matches.py
```

Play one development game. A scripted player answers every prompt for every human seat through the seat API, each seat with its own token, prints the prompts, options and answers alongside the game log, and checks every payload for concealed information:

```sh
docker compose exec -T api python - < scripts/engine_human_game.py
```

A four-seat Commander game with two human seats and two bots:

```sh
docker compose exec -T api python - --format commander --seats human,human,bot,bot < scripts/engine_human_game.py
```

A spectator thread watches every game through the read-only spectator token. Options go after `-`: `--format` (`legacy` or `commander`), `--seats` (default `human,bot` for Legacy and `human,bot,bot,bot` for Commander), `--deck` (the first human seat's deck), `--seed`, `--skill` (default 1), `--turn-cap` (default 30), `--spectator-delay` (seconds, default 0) and `--quiet` (summary only). The last line is a JSON summary. See [the human seat](docs/engine/human-seat.md) for the endpoints, prompt kinds and view rules, and [Commander tables](docs/engine/commander-tables.md) for tables, seats and commander fields.

Both development endpoints exist only when `CD_ENGINE_DEV_ENDPOINTS=true`, which Compose sets. At most `CD_ENGINE_MAX_GAMES` games (default 2, development and API games together) run at once.

### Practice games through the API

`scripts/api_practice_game.py` plays a whole practice game through the API and its WebSocket as SysOp, the way the browser will. It checks every snapshot and inspection, and proves the controller lease and a resend along the way. It needs `websockets` (in `requirements.lock`), the service token in Compose, and SysOp's password in `CD_SYSOP_PASSWORD`. Run it from this computer, SysOp's network, through the web proxy:

```sh
python scripts/api_practice_game.py --url http://localhost:8080 --origin http://localhost:8080 --schemas contracts
```

Add `--format commander --bots 3` for a four-seat Commander game, `--deck-list FILE` for a SysOp deck list (one card per line, any card in the game), and `--quiet` for the summary only. The protocol and the routes are in [games through the API](docs/games.md).

### Deploying

CI publishes the images to GitHub's container registry. On the VM, `cd ~/commander-duels && git pull && bash deploy/upgrade.sh` deploys the newest version, and `deploy/push.sh <tag>` deploys one from the deploying computer over SSH: either backs up the database (checking that the dump reads back), migrates before replacing anything, restarts and checks the API and the worker. If the new tag does not start, is not ready or its worker keeps restarting, the version deployed before comes back when the database still allows it; otherwise `deploy.sh` prints the restore command for the dump taken before the migrations. On the VM, `restore.sh` restores a backup into an emptied database. The one-time setup of the VM and the TSH proxy, backups, restores, rolling back and the live checks are in [the live site](docs/deployment.md).

## Verify changes

```sh
ruff check api catalog tests scripts
ruff format --check api catalog tests scripts
mypy
pytest
# Optional PostgreSQL concurrency check: set CD_TEST_POSTGRES_URL to the development DB URL.
# If Windows temp-folder permissions block pytest, create .local and use
# pytest --basetemp=.local/pytest-run (pytest owns and clears that test directory).
alembic upgrade head
alembic check
python scripts/export_contracts.py
pnpm contracts
pnpm test
pnpm build
pnpm --dir web exec playwright install chromium
# Playwright starts the API (from the activated Python environment) and Vite, or reuses running ones.
# The SysOp journey runs when CD_E2E_SYSOP_PASSWORD holds SysOp's password in that database.
pnpm test:e2e
docker compose config --quiet
docker run --rm -v "$PWD:/mnt:ro" -w /mnt koalaman/shellcheck:v0.10.0 --severity=warning deploy/*.sh
```

Commit regenerated `contracts/openapi.json` and `web/src/generated/api.d.ts` together. The browser uses `openapi-fetch` against the generated types. API tests detect schema drift. CI also builds the engine image (Maven and JUnit), smoke-tests it in Compose with a bot match, a schema-checked Legacy human-seat game and a schema-checked four-seat Commander game, plays a Legacy and a Commander practice game through the API as SysOp, plays practice games in Chromium through the game screen (`web/e2e/game.spec.ts`, with `CD_E2E_GAMES=1`), runs migration checks against PostgreSQL and browser journeys, checks the deploy scripts with ShellCheck, and builds the other containers. On pushes to `main` and version tags it publishes the images.

To run browser tests against the built Compose app, set `CD_BROWSER_URL=http://127.0.0.1:8080` before `pnpm test:e2e`. Without this override, the tests start the API on port 8000 and Vite on port 5173.

## Versioning

Each development thread is one version, and `VERSION` is the only file that holds the number. Python packaging and the API read it directly; the web build injects it as `__APP_VERSION__`. To bump a release:

1. Edit `VERSION`.
2. Run `python scripts/export_contracts.py` and `pnpm contracts`. The OpenAPI document embeds the version, so the drift test fails until both are regenerated.
3. Run `pip install --no-deps -e .` so the installed package metadata matches.
4. Add `docs/releases/<version>.md`.

## Repository map

| Directory | Responsibility |
| --- | --- |
| `web` | Accessible shell, How to play and its official-rules parser (`web/src/howToPlay`), the menu music player (`web/src/shell/music`), the practice table and the game screen (`web/src/game`), the campaign and its cut scenes (`web/src/campaign`), the first-time tutorial (`web/src/tutorial`), the card catalog (`web/src/catalog`) and deck builder (`web/src/decks`), format details, preferences, Google sign-in, profile, administration and SysOp screens, API client, the owner's logo and banner |
| `api` | HTTP contracts, configuration, lifecycle, identity (sign-in, sessions, roles, audit, SysOp), administration, practice games and their WebSocket, the campaign's progress and duels, the card image cache, card search, deck validation, decks and guided creation, persistence models and Alembic migrations |
| `engine` | Java 21 XMage engine service: pinned build, card database, fixture decks, development bot matches, multi-seat Legacy and Commander games, King's Table (v0.8.7), the API's service games, SysOp's inspection view and deck lists, priority controls, the campaign finale's reserve rule, and the implementation list built with the image |
| `catalog` | The worker: PostgreSQL lease claim, generation fencing, and the daily Scryfall import with its revisions, statuses and the engine's implementation list |
| `contracts` | Generated public OpenAPI, the internal command envelope, the seat-view contract and SysOp's inspection contract |
| `content` | The roster, starter decks, pack data and prices, the campaign's encounters and decks (v0.8.0), How to play's example cards (v0.8.6), and the draft scenario schema and example |
| `tests` | API, migration, contract, catalog, validation, deck and job lifecycle regressions, with a slice of Scryfall's data (`tests/fixtures`) |
| `deploy` | The live site: production Compose file, VM bootstrap, deploy, backup and restore scripts, the TSH proxy's nginx site |
| `docs` | Architecture, scope ledger, reference inventory and release evidence |

See [architecture](docs/architecture.md), [identity](docs/identity.md), [games through the API](docs/games.md), [the game screen](docs/game-screen.md), [the card catalog](docs/catalog.md), [decks](docs/decks.md), [the live site](docs/deployment.md), [remaining work](docs/backlog.md), [the v0.1.0 plan](docs/plans/0.1.0.md), [the v0.1.1 plan](docs/plans/0.1.1.md), [the v0.2.0 plan](docs/plans/0.2.0.md), [the v0.3.0 plan](docs/plans/0.3.0.md), [the v0.7.0 plan](docs/plans/0.7.0.md), [the v0.7.1 plan](docs/plans/0.7.1.md), [the v0.7.2 plan](docs/plans/0.7.2.md), [the v0.7.3 plan](docs/plans/0.7.3.md), [the v0.8.9 plan](docs/plans/0.8.9.md), [the v0.9.1 plan](docs/plans/0.9.1.md), [the v0.9.2 plan](docs/plans/0.9.2.md), [the campaign](docs/campaign.md), [how to play](docs/how-to-play.md), [Two-Headed Giant feasibility](docs/engine/two-headed-giant.md), [King's Table](docs/kings-table.md), and release notes for [0.9.1](docs/releases/0.9.1.md), [0.9.0](docs/releases/0.9.0.md), [0.8.9](docs/releases/0.8.9.md), [0.8.8](docs/releases/0.8.8.md), [0.8.7](docs/releases/0.8.7.md), [0.8.6](docs/releases/0.8.6.md), [0.8.5](docs/releases/0.8.5.md), [0.8.4](docs/releases/0.8.4.md), [0.8.3](docs/releases/0.8.3.md), [0.8.0](docs/releases/0.8.0.md), [0.7.3](docs/releases/0.7.3.md), [0.7.2](docs/releases/0.7.2.md), [0.7.1](docs/releases/0.7.1.md), [0.7.0](docs/releases/0.7.0.md), [0.2.0](docs/releases/0.2.0.md), [0.1.1](docs/releases/0.1.1.md), [0.1.0](docs/releases/0.1.0.md), [0.0.6](docs/releases/0.0.6.md), [0.0.5](docs/releases/0.0.5.md), [0.0.4](docs/releases/0.0.4.md), [0.0.3](docs/releases/0.0.3.md), [0.0.2](docs/releases/0.0.2.md) and [0.0.1](docs/releases/0.0.1.md).
