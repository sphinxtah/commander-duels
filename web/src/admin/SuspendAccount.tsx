import { useRef, useState, useEffect } from "react";
import { client, describe, type AdminUser } from "../api";
import styles from "../Account.module.css";
import shell from "../App.module.css";

// Suspending an account (v1.0.2, the owner's request of 2026-12-01): SysOp and administrators
// bar a player for a time or for good. The dialog asks for both, since a suspension with no end
// is the heavier one and should be chosen on purpose.

const SPANS: { id: string; name: string; days: number | null }[] = [
  { id: "1", name: "1 day", days: 1 },
  { id: "3", name: "3 days", days: 3 },
  { id: "7", name: "7 days", days: 7 },
  { id: "30", name: "30 days", days: 30 },
  { id: "forever", name: "No end", days: null },
];

/** When a suspension of this many days ends, as the API wants it. */
export function until(days: number | null, from = new Date()): string | null {
  if (days === null) return null;
  const end = new Date(from);
  end.setDate(end.getDate() + days);
  return end.toISOString();
}

export function SuspendAccount({
  user,
  onSuspended,
  onClose,
}: {
  user: AdminUser;
  onSuspended: (banned: AdminUser) => void;
  onClose: () => void;
}) {
  const name = user.handle ?? user.display_name;
  const dialog = useRef<HTMLDialogElement>(null);
  const [span, setSpan] = useState("7");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    dialog.current?.showModal?.();
  }, []);

  async function suspend() {
    if (!reason.trim()) return setError("Say why, for the audit trail.");
    setBusy(true);
    const days = SPANS.find((item) => item.id === span)?.days ?? null;
    const { data, error: failed } = await client.POST(
      "/api/v1/admin/users/{user_id}/ban",
      {
        params: { path: { user_id: user.id } },
        body: { until: until(days), reason: reason.trim() },
      },
    );
    setBusy(false);
    if (data) {
      onSuspended(data);
      onClose();
    } else setError(describe(failed));
  }

  return (
    <dialog
      ref={dialog}
      className={styles.dialog}
      aria-label={`Suspend ${name}`}
      onClose={onClose}
    >
      <h2>Suspend {name}</h2>
      <p className={styles.fine}>
        They are signed out everywhere, their seat in a running game concedes,
        and their live auctions end with the cards back and every bid returned.
        Their library, decks and tokens are untouched.
      </p>
      <label className={styles.field}>
        <span>How long</span>
        <select value={span} onChange={(event) => setSpan(event.target.value)}>
          {SPANS.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </label>
      <label className={styles.field}>
        <span>Reason (kept in the audit trail, and shown to them)</span>
        <input
          value={reason}
          maxLength={200}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
      <div className={styles.actions}>
        <button
          className={shell.primary}
          aria-disabled={busy}
          onClick={() => void suspend()}
        >
          Suspend {name}
        </button>
        <button className={styles.secondary} onClick={onClose}>
          Cancel
        </button>
      </div>
    </dialog>
  );
}
