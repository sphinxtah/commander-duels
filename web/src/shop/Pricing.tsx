import { useCallback, useEffect, useState, type FormEvent } from "react";
import { client, describe } from "../api";
import account from "../Account.module.css";
import shell from "../App.module.css";
import type { components } from "../generated/api";
import { tokens } from "./shop";
import styles from "./shop.module.css";

// The shop's rate in Administration (v1.0.0): how many tokens a US dollar of a product's value
// is worth, one setting for the whole shop. Every price is static: changing the rate changes
// none, and neither does a market value read again. An administrator recalculates one product
// in its editor, or every product here, after a preview of exactly what would change and a
// confirmation. Staff see dollars here; players never do.

type Settings = components["schemas"]["PricingSettings"];
type Preview = components["schemas"]["PricingPreview"];

function when(value: string | null | undefined) {
  return value
    ? new Date(value).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "";
}

/** $1,234.56 */
export function dollars(value: number): string {
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function Pricing({
  onRate,
  onRecalculated,
}: {
  /** The rate as it is now, whenever it is read or changed. */
  onRate: (rate: number) => void;
  /** Prices changed: the list is to be read again. */
  onRecalculated: () => void;
}) {
  const [settings, setSettings] = useState<Settings>();
  const [rate, setRate] = useState("");
  const [rateReason, setRateReason] = useState("");
  const [rateError, setRateError] = useState("");
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const took = useCallback(
    (found: Settings) => {
      setSettings(found);
      setRate(String(found.tokens_per_usd));
      onRate(found.tokens_per_usd);
    },
    [onRate],
  );
  useEffect(() => {
    let active = true;
    void client.GET("/api/v1/admin/shop/pricing").then(({ data, error }) => {
      if (!active) return;
      if (data) took(data);
      else setMessage(describe(error));
    });
    return () => {
      active = false;
    };
  }, [took]);

  async function saveRate(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const value = Number(rate);
    if (!Number.isInteger(value) || value < 1 || value > 100_000)
      return setRateError("The rate is a whole number from 1 to 100,000.");
    const why = rateReason.trim();
    if (why.length < 3 || why.length > 200)
      return setRateError("Give a reason of 3 to 200 characters.");
    setBusy(true);
    setRateError("");
    try {
      const { data, error: refused } = await client.PUT(
        "/api/v1/admin/shop/pricing",
        { body: { tokens_per_usd: value, reason: why } },
      );
      if (!data) return setRateError(describe(refused));
      took(data);
      setRateReason("");
      setPreview(undefined);
      setMessage(
        `The rate is ${tokens(data.tokens_per_usd)} for a US dollar. No price changed: recalculate to apply it.`,
      );
    } finally {
      setBusy(false);
    }
  }

  async function look() {
    if (busy) return;
    setBusy(true);
    setError("");
    setConfirmed(false);
    try {
      const { data, error: refused } = await client.GET(
        "/api/v1/admin/shop/pricing/preview",
      );
      if (!data) return setMessage(describe(refused));
      setPreview(data);
      setMessage("");
    } finally {
      setBusy(false);
    }
  }

  async function apply(event: FormEvent) {
    event.preventDefault();
    if (!preview || busy) return;
    const why = reason.trim();
    if (why.length < 3 || why.length > 200)
      return setError("Give a reason of 3 to 200 characters.");
    if (!confirmed)
      return setError("Confirm that you have read the changes first.");
    setBusy(true);
    setError("");
    try {
      const { data, error: refused } = await client.POST(
        "/api/v1/admin/shop/pricing/recalculate",
        { body: { digest: preview.digest, confirm: true, reason: why } },
      );
      if (!data) {
        // Something changed since the preview: nothing was applied, and it is shown again.
        setError(describe(refused));
        setConfirmed(false);
        const again = await client.GET("/api/v1/admin/shop/pricing/preview");
        if (again.data) setPreview(again.data);
        return;
      }
      setPreview(undefined);
      setReason("");
      setConfirmed(false);
      setMessage(
        `${data.changed.toLocaleString("en-US")} ${data.changed === 1 ? "price" : "prices"} recalculated at ${tokens(data.tokens_per_usd)} for a US dollar.`,
      );
      onRecalculated();
    } finally {
      setBusy(false);
    }
  }

  const count = preview?.changes.length ?? 0;
  return (
    <section className={account.panel} aria-labelledby="pricing-title">
      <h2 id="pricing-title">Pricing</h2>
      <p className={account.fine}>
        Every price is static: worked out once from a product's value in US
        dollars at the rate below, to the nearest token and never under one, and
        then kept. Changing the rate changes no price, and neither does a market
        value read again; prices change only when an administrator changes them,
        one product at a time or all of them here.
        {settings &&
          ` The rate: ${tokens(settings.tokens_per_usd)} for a US dollar${
            settings.updated_at
              ? `, set ${when(settings.updated_at)}${settings.updated_by ? ` by ${settings.updated_by}` : ""}`
              : ""
          }.`}
      </p>
      <form onSubmit={saveRate} className={styles.adminFilters}>
        <label className={account.field}>
          <span>Tokens for a US dollar</span>
          <input
            inputMode="numeric"
            value={rate}
            onChange={(event) => setRate(event.target.value)}
          />
        </label>
        <label className={account.field}>
          <span>Reason for a new rate</span>
          <input
            value={rateReason}
            maxLength={200}
            onChange={(event) => setRateReason(event.target.value)}
          />
        </label>
        <button
          type="submit"
          className={account.secondary}
          disabled={busy || !settings}
        >
          Save the rate
        </button>
        <button
          type="button"
          className={shell.primary}
          disabled={busy || !settings}
          onClick={() => void look()}
        >
          Preview recalculating every price
        </button>
      </form>
      {rateError && (
        <p className={account.error} role="alert">
          {rateError}
        </p>
      )}
      <p role="status" className={account.fine}>
        {message}
      </p>
      {preview && (
        <div
          className={styles.editor}
          role="region"
          aria-label="What recalculating would change"
        >
          <h3>
            Recalculating at {tokens(preview.tokens_per_usd)} for a US dollar
          </h3>
          <p className={account.fine}>
            {count === 0
              ? "No price would change."
              : `${count.toLocaleString("en-US")} ${count === 1 ? "price" : "prices"} would change.`}{" "}
            {preview.unchanged.toLocaleString("en-US")} already cost what the
            rate gives. {preview.no_reference.toLocaleString("en-US")} have no
            value in US dollars and stay as they are, as the basic land packs
            do. Nothing a player already holds or paid changes.
          </p>
          {count > 0 && (
            <>
              <div className={account.tableWrap}>
                <table
                  className={account.audit}
                  aria-label="Prices that would change"
                >
                  <thead>
                    <tr>
                      <th scope="col">Product</th>
                      <th scope="col">Value</th>
                      <th scope="col">Costs now</th>
                      <th scope="col">Would cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.changes.map((line) => (
                      <tr key={line.product}>
                        <td>
                          {line.name} <small>({line.set_code})</small>
                        </td>
                        <td>{dollars(line.reference_usd)}</td>
                        <td>
                          {line.price > 0 ? tokens(line.price) : "Not priced"}
                        </td>
                        <td>{tokens(line.calculated)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <form onSubmit={apply}>
                <label className={account.field}>
                  <span>Reason (kept in the audit trail)</span>
                  <input
                    value={reason}
                    maxLength={200}
                    onChange={(event) => setReason(event.target.value)}
                  />
                </label>
                <label className={styles.confirm}>
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(event) => setConfirmed(event.target.checked)}
                  />
                  <span>
                    I have read these {count.toLocaleString("en-US")}{" "}
                    {count === 1 ? "change" : "changes"} and want them applied.
                  </span>
                </label>
                {error && (
                  <p className={account.error} role="alert">
                    {error}
                  </p>
                )}
                <div className={account.actions}>
                  <button
                    type="submit"
                    className={account.danger}
                    disabled={busy}
                  >
                    Recalculate {count.toLocaleString("en-US")}{" "}
                    {count === 1 ? "price" : "prices"}
                  </button>
                  <button
                    type="button"
                    className={account.secondary}
                    onClick={() => setPreview(undefined)}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </>
          )}
          {count === 0 && (
            <div className={account.actions}>
              <button
                type="button"
                className={account.secondary}
                onClick={() => setPreview(undefined)}
              >
                Close
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
