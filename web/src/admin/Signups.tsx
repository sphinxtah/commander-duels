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
