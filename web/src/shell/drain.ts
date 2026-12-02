import type { Me } from "../api";

// Drain mode (v1.0.3, the owner's request of 2026-12-01): nobody signs in, not even an account
// that already exists, but SysOp and administrators, who must always be able to get back in to
// turn it off. Every session already open stays live until it signs out or expires. The server
// says whether it drains in the bootstrap (for the sign-in page) and in every check-in (for the
// pages of an account that is signed in), so a page learns of it within half a minute.

/** Whether this account still signs in while the server drains. */
export function drainExempt(me: Me): boolean {
  return me.kind === "sysop" || me.roles.includes("administrator");
}

/** Under the sign-in button while the server drains. */
export const DRAIN_SIGN_IN =
  "Commander Duels is not taking sign-ins just now. Players already signed in keep playing. Try again later.";

/** The notice over every page of a signed-in player while the server drains. */
export const DRAIN_NOTICE =
  "Sign-ins are paused while the server catches up. You stay signed in and can keep playing, but if you sign out you cannot sign back in until they reopen.";

/** The same notice for SysOp and administrators, who still sign in. */
export const DRAIN_STAFF_NOTICE =
  "Drain mode is on: nobody but SysOp and administrators can sign in. Players already signed in keep playing.";

/** What a first press of Sign out says while the server drains, before the second signs out. */
export const DRAIN_SIGN_OUT =
  "Sign-ins are paused: if you sign out now, you cannot sign back in until they reopen. Press it again to sign out anyway.";
