# The activity report (v1.0.5)

Administration's **Activity** tab, the owner's request of 2026-12-03: "I want a page in Administration that shows me historical signup data, game result data, etc. I want the page to be a full report page with filters so I can investigate any user activity. I also want to be able to track current user account counts, last signins, when they joined, etc."

Asked before the work, he chose who reads it (SysOp and administrators), how much it covers (everything on record), its name (Activity; the Reports tab stays the players' problem reports), and that it ships as v1.0.4 did.

## Who reads it

Whoever reads the audit log: **SysOp and administrators** (`admin.audit.read`). A moderator does not have the tab, and the routes answer them `403`.

**Nothing new is kept for it.** Every number and every line is read from what the site already holds: the accounts, their sessions, the audit trail, the games' results, the token ledger, the shop's packs and the auction house. The only thing the report writes is one audit line for each download.

**SysOp stays hidden from administrators**, as everywhere ([identity](identity.md)): its account is in no list and no count, its games, tokens and sign-ins are on no timeline, and what it did to a player's account is the site administrator's, with no id to follow and no address. SysOp sees its own, by its name.

**Private conversations are not in it.** Reading one stays the Chats tab's own act, audited each time ([chat](chat.md)).

## The page, from the top

### The accounts now

A number each: accounts (every one that is not deleted), active, suspended, disabled, deleted, online now (the app checked in within 90 seconds), signed in (holding a session that has not ended), never played (active, with no finished game), administrators and moderators. Under them, for the last 24 hours, 7 days and 30 days: the accounts that joined, the accounts seen, and the games finished. "Read again" asks for them anew.

### Over time

One measure at a time, as bars from a common baseline: **sign-ups, sign-ins, the accounts that signed in, the games finished, the accounts that played**. One at a time because each has its own scale. The range is the last 30 days, the last 90, the last 12 months, since the first account, or two dates of the reader's own; it is counted by the day, the week (from Sunday, as the site's weeks start) or the month.

- **Days are the reader's own.** The browser says its time zone and the server counts in it, so a sign-up at ten in the evening in Arizona is that day's and not the next day's, as it would be in UTC.
- **Accounts are counted once.** The accounts that signed in or played over a range are different accounts, not the sum of the days.
- **The chart** answers the pointer with each bar's day and count, and "Show as a table" gives the same numbers as a table.
- A sign-up is an account made (deleted ones included: they did join); a sign-in is a Google sign-in on the audit trail; a game is one that finished; a player is an account with a result in one.
- At most 400 points: a longer range of days is asked for in weeks or months (`422 range_too_long`).

### Every account

Each account with when it **joined**, its **last sign-in**, when it was **last seen** (its latest request of any kind), its **sign-ins**, its **games** (won, lost, drawn) and its **tokens**; its email for those who see emails on the Accounts tab.

| Filter | Choices |
| --- | --- |
| Name or email | Part of a handle, a display name or an email address |
| Status | All but deleted, active, suspended, disabled, deleted |
| Role | Anyone, administrators, moderators, players only |
| Last seen | In the last 24 hours, 7 days or 30 days; not for 30 or 90 days; never |
| Games | Has finished a game, or never has |
| Joined | From a day, to a day (the reader's days) |
| Sort | When they joined, last seen, last sign-in, sign-ins, games, wins, tokens, handle; either way |

Fifty to a page, with the whole count. **Activity**, on an account's row, opens its timeline.

### The timeline

Everything on record, newest first, for one account or for all of them:

| Group | What is in it | From |
| --- | --- | --- |
| Sign-ins | Joined, signed in, signed out (here or everywhere), a session ended, a sign-in refused or failed, with the network address | The audit trail |
| Games | Each result: won, lost, drawn or none; the format, the players and bots, the turns, how long, and the mode | `player_results` |
| Tokens | Every line of the ledger, with its amount and its reason | `token_ledger` |
| Card shop | A product bought (a box is one purchase, not its packs), a pack opened, a starter deck bought at a table | `packs`, `pack_openings`, `starter_purchases` |
| Auctions | A card listed, a bid, a sale, a purchase, an auction that ended with no sale, was withdrawn or was cancelled | `auctions`, `auction_bids` |
| Account and staff actions | Every other audited action that names the account: what staff did to it (a suspension, a reset, tokens or packs given, a role) and what it did itself (its profile, its alliance, its starter decks) | The audit trail |

- **Filters:** the groups (tick or untick), one kind alone (games won, tokens spent at the shop, accounts suspended…), and a range of days.
- **One account:** its summary stands over its timeline: status, roles, email, when it joined, its first and last sign-in, its sessions open now, its games by outcome and format, its tokens gained and spent, what it bought and opened, its auctions. A line's account, clicked, opens that account.
- **Tokens** are shown on the ledger's own lines only (a purchase's price is in its words), so a column of them adds up.
- What happened at one moment comes in the order of its sources: a sign-in, what staff did, a game, its tokens, the shop, the auction house.

### As a file

**Download these accounts (CSV)** and **Download this timeline (CSV)** give what the filters show, all of it and not only the page: every account, and up to 20,000 lines of a timeline, with times in the reader's zone. A cell that a spreadsheet would run as a formula is made plain text. Each download is written to the audit trail (`admin.activity_exported`: who, which report, how many rows, and the account when it is one's), and so appears in the report itself.

## The routes

All under `/api/v1/admin/activity`, `GET`, for `admin.audit.read` (`api/activity.py`):

| Route | Answers |
| --- | --- |
| `/overview` | The accounts now, and the windows |
| `/trends?from&to&bucket&tz` | Each point's sign-ups, sign-ins, accounts signed in, games and players, and the range's totals |
| `/accounts?q&status&role&seen&played&joined_from&joined_to&sort&order&tz&limit&offset` | A page of accounts and the count |
| `/accounts/{id}` | One account's summary |
| `/events?user&from&to&group&kind&tz&limit&cursor` | A page of the timeline and the cursor of the next |
| `/accounts.csv`, `/events.csv` | The same answers as files |

## How it is counted

- **The trends** are counted by PostgreSQL in the zone's own days, summer time included, a row a day (and account); SQLite, which knows no zone, has each row read and its day worked out in the API. The tests hold the two to the same answers.
- **The timeline** asks each source for its newest rows after the cursor, one more than the page holds, and the newest of them all are the page. The cursor holds the moment, the source and the row, so two events of one row at one moment (an auction sold and bought) are neither lost nor repeated at a page's edge.
- **Measured** on PostgreSQL 16 with 300,000 sign-ins, 200,000 game results and 300,000 ledger lines: the overview 0.14 s, thirty days of trends 0.17 s and a whole year 1.2 s, a page of accounts 0.14 s, a page of the timeline 0.07 to 0.21 s, a timeline's file of about 3,000 lines 1.4 s. The accounts' list counts every account's sign-ins, results and tokens on each request: on a much larger site that is the first thing to give an index or a kept total.

## Tests

`tests/test_activity.py` builds one small site's history row by row, at moments chosen so that the day depends on the zone, and reads it back through every route on SQLite and PostgreSQL: who may read it, the counts, the trends in Arizona's days and UTC's, every filter and sort of the accounts, one account's summary and whole timeline, the timeline of everyone a page of one, two, three and seven at a time, what SysOp and an administrator each see, and both files with their audit lines. `web/src/admin/Activity.test.tsx` and `activity.test.ts` cover the page; the SysOp journey of `web/e2e/identity.spec.ts` opens it in a browser, at a desktop's width and a phone's.
