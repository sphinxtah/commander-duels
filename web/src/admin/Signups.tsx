import { useCallback, useEffect, useState } from "react";
import { client, describe } from "../api";
import styles from "../Account.module.css";
import shell from "../App.module.css";
import type { components } from "../generated/api";

// The doors (v1.0.2, the owner's request of 2026-12-01): Commander Duels is open to everyone,
// and one switch closes it when the server cannot carry any more. Closing turns away a first
// sign-in only; everyone who already has an account signs in as before.

type Settings = components["schemas"]["SignupSettings"];

export function Signups({ onChanged }: { onChanged?: () => void }) {
  const [settings, setSettings] = useState<Settings>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const { data, error } = await client.GET("/api/v1/admin/signups");
    if (data) setSettings(data);
    else setMessage(describe(error));
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function set(open: boolean) {
    setBusy(true);
    const { data, error } = await client.PUT("/api/v1/admin/signups", {
      body: {
        open,
        reason: open
          ? "Opened from Administration"
          : "Closed from Administration",
      },
    });
    setBusy(false);
    if (data) {
      setSettings(data);
      setMessage(
        open
          ? "New players can sign up again."
          : "New signups are off. Players who already have an account sign in as before.",
      );
      onChanged?.();
    } else setMessage(describe(error));
  }

  const open = settings?.open ?? true;
  return (
    <section className={styles.panel} aria-label="New signups">
      <h3>New signups</h3>
      <p className={styles.fine}>
        {open
          ? "Commander Duels is taking new players. A first Google sign-in creates an account at once."
          : "New signups are off. A first Google sign-in is turned away; everyone who already has an account signs in as before."}
      </p>
      {settings?.updated_at && (
        <p className={styles.fine}>
          Last changed {new Date(settings.updated_at).toLocaleString()}
          {settings.updated_by ? ` by ${settings.updated_by}` : ""}.
        </p>
      )}
      {message && (
        <p role="status" className={styles.fine}>
          {message}
        </p>
      )}
      <div className={styles.actions}>
        <button
          className={open ? styles.danger : shell.primary}
          aria-disabled={busy}
          onClick={() => void set(!open)}
        >
          {open ? "Disable new signups" : "Enable new signups"}
        </button>
      </div>
    </section>
  );
}

// Drain mode (v1.0.3, the owner's request of 2026-12-01): the second switch, apart from the one
// above. While it is on nobody signs in at all, an account that exists too, but SysOp and
// administrators; every session already open stays live until it signs out or expires. Turning
// it off opens the server again and leaves new signups as they were set. While it is on the panel
// asks again every half minute, so staff watch the server drain.

type Drain = components["schemas"]["DrainSettings"];

export const DRAIN_REFRESH_MS = 30_000;

function accounts(count: number) {
  return `${count.toLocaleString()} ${count === 1 ? "account" : "accounts"}`;
}

export function DrainMode() {
  const [settings, setSettings] = useState<Drain>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const { data, error } = await client.GET("/api/v1/admin/drain");
    if (data) setSettings(data);
    else setMessage(describe(error));
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  const draining = settings?.draining ?? false;
  useEffect(() => {
    if (!draining) return;
    const timer = window.setInterval(() => void load(), DRAIN_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [draining, load]);

  async function set(on: boolean) {
    if (busy) return;
    setBusy(true);
    const { data, error } = await client.PUT("/api/v1/admin/drain", {
      body: {
        draining: on,
        reason: on
          ? "Turned on from Administration"
          : "Turned off from Administration",
      },
    });
    setBusy(false);
    if (data) {
      setSettings(data);
      setMessage(
        on
          ? "Drain mode is on. Nobody but SysOp and administrators can sign in; everyone signed in keeps playing."
          : "Drain mode is off. Everyone with an account can sign in again.",
      );
    } else setMessage(describe(error));
  }

  return (
    <section className={styles.panel} aria-label="Drain mode">
      <h3>Drain mode</h3>
      <p className={styles.fine}>
        {draining
          ? "On. Nobody but SysOp and administrators can sign in, not even a player with an account. Everyone already signed in keeps playing until they sign out or their session ends."
          : "Off. Turn it on to stop every sign-in but SysOp's and administrators', while everyone already signed in keeps playing. New signups stay as they are set above."}
      </p>
      {settings && (
        <p className={styles.fine} data-drain-counts="">
          {accounts(settings.signed_in)} signed in,{" "}
          {settings.online.toLocaleString()} with the app open now.
        </p>
      )}
      {settings?.updated_at && (
        <p className={styles.fine}>
          Last changed {new Date(settings.updated_at).toLocaleString()}
          {settings.updated_by ? ` by ${settings.updated_by}` : ""}.
        </p>
      )}
      {message && (
        <p role="status" className={styles.fine}>
          {message}
        </p>
      )}
      <div className={styles.actions}>
        <button
          className={draining ? shell.primary : styles.danger}
          aria-disabled={busy}
          onClick={() => void set(!draining)}
        >
          {draining ? "Turn off drain mode" : "Turn on drain mode"}
        </button>
      </div>
    </section>
  );
}
