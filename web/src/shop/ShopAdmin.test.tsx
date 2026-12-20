import { fireEvent, render, screen, within } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Admin } from "../Admin";
import { client, type Me } from "../api";
import { adminProduct, player } from "./fixtures";

// The API, answered route by route; each route keeps its last answer.
type Answer = (init?: unknown) => unknown;
const queues = new Map<string, Answer[]>();
function on(route: string, ...answers: Answer[]) {
  queues.set(route, answers);
}
function reply(status: number, body?: unknown) {
  const response = new Response(null, { status });
  return response.ok ? { data: body, response } : { error: body, response };
}
function serve(method: string) {
  return (async (path: string, init?: unknown) => {
    const queue = queues.get(`${method} ${path}`);
    if (!queue?.length) throw new Error(`No answer for ${method} ${path}`);
    return (queue.length > 1 ? queue.shift()! : queue[0])(init);
  }) as never;
}

const administrator: Me = {
  ...player,
  roles: ["player", "administrator"],
  permissions: [...player.permissions, "shop.manage"],
};
const sysop: Me = {
  ...player,
  id: "sysop-id",
  kind: "sysop",
  handle: "sysop",
  roles: ["sysop"],
  permissions: [
    ...player.permissions,
    "shop.manage",
    "economy.manage",
    "economy.grant",
  ],
};
const draft = adminProduct();
const unresolved = adminProduct({
  id: "product-znr-set",
  name: "Zendikar Rising Set Booster",
  booster: "set",
  kind: "set",
  usd: 7.94,
  selling: false,
  data_status: "unresolved",
  collation_revision: null,
  unresolved_count: 2,
  unresolved: [
    {
      sheet: "rare",
      name: "A Card From Tomorrow",
      scryfall_id: "sf-1",
      mtgjson_uuid: "u-1",
    },
  ],
});
// A product the booster data job added after the price list was made: nothing prices it.
const newcomer = adminProduct({
  id: "product-trk-play",
  set_code: "TRK",
  set_name: "Star Trek",
  name: "Star Trek Play Booster",
  booster: "play",
  kind: "play",
  released: "2026-11-20",
  price: 0,
  price_basis: "unpriced",
  usd: null,
  usd_method: null,
  usd_source: null,
  price_usd: null,
  calculated_price: null,
  needs_review: true,
  priced_at: null,
  selling: false,
  origin: "mtgjson",
});
const view = {
  enabled: true,
  products: [draft, unresolved],
  last_run: {
    id: "run-1",
    trigger: "manual",
    status: "succeeded",
    started_at: "2026-10-21T10:00:00Z",
    finished_at: "2026-10-21T10:04:00Z",
    error_code: null,
    error_message: null,
    next_attempt_at: null,
    stats: {
      ready: 380,
      unresolved: 1,
      missing: 11,
      revisions: 380,
      downloaded: ["ZNR", "FRA"],
      unchanged: 0,
      mtgjson_version: "5.3.0+20261021",
    },
  },
  next_run_at: "2026-10-26T11:00:00Z",
  prices_as_of: "2026-10-21",
};

const pricing = {
  tokens_per_usd: 500,
  default: 500,
  updated_at: null,
  updated_by: null,
};
const record = [
  {
    changed_at: "2026-11-30T12:00:00Z",
    changed_by: null,
    old_price: 380,
    new_price: 2485,
    reference_usd: 4.97,
    tokens_per_usd: 500,
    basis: "rate",
    reason: "The upgrade to static prices (v1.0.0): 500 tokens a US dollar.",
  },
];

beforeEach(() => {
  queues.clear();
  for (const method of ["GET", "POST", "PUT"] as const)
    vi.spyOn(client, method).mockImplementation(serve(method));
  on("GET /api/v1/admin/shop", () => reply(200, view));
  on("GET /api/v1/admin/shop/runs", () => reply(200, [view.last_run]));
  on("GET /api/v1/admin/shop/pricing", () => reply(200, pricing));
  on("GET /api/v1/admin/shop/products/{product_id}/prices", () =>
    reply(200, record),
  );
});
afterEach(() => {
  vi.restoreAllMocks();
});

async function openTab(
  me: Me,
  waits: { unpriced: number; onCounts: () => void } | null = null,
) {
  render(
    <Admin
      me={me}
      heading={createRef()}
      counts={
        waits && {
          pending_accounts: 0,
          unread_reports: 0,
          unpriced_products: waits.unpriced,
        }
      }
      onCounts={waits?.onCounts}
    />,
  );
  fireEvent.click(await screen.findByRole("tab", { name: /^Card shop/ }));
  return screen.findByRole("table", { name: "Products and prices" });
}

describe("the card shop in Administration", () => {
  it("shows the job's runs and the price list, and queues a run", async () => {
    on("POST /api/v1/admin/shop/sync", () =>
      reply(202, { job_id: "job-1", due_at: "2026-10-21T12:00:00Z" }),
    );
    const table = await openTab(administrator);
    const runs = screen.getByRole("table", {
      name: "Recent booster data runs",
    });
    expect(
      within(runs).getByText(/380 ready · 1 unresolved · 11 without data/),
    ).toBeInTheDocument();
    expect(within(runs).getByText("4 min")).toBeInTheDocument();
    // A row: the type, the static price, the market value, the reference value, the price at
    // the rate, and when and by whom the price was last changed.
    const row = within(table)
      .getByText("Zendikar Rising Draft Booster")
      .closest("tr")!;
    expect(
      [...row.querySelectorAll("td")]
        .slice(1, 7)
        .map((cell) => cell.textContent),
    ).toEqual([
      "Draft Booster",
      "2020-09-25",
      "2,485 tokens",
      "$4.97",
      "$4.97",
      "2,485 tokens",
    ]);
    expect(row.querySelectorAll("td")[7]).toHaveTextContent(
      /2026.* · the system/,
    );
    expect(
      within(table).getByText("Cards not in the catalog (2)"),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Show"), {
      target: { value: "problems" },
    });
    expect(within(table).queryByText("On sale")).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Run the booster data job now" }),
    );
    expect(
      await screen.findByText(/booster data job is queued/),
    ).toBeInTheDocument();
    // Giving packs is SysOp's alone.
    expect(screen.queryByRole("heading", { name: "Give packs" })).toBeNull();
  });

  it("changes a price and takes a product off sale, each with a reason", async () => {
    const sent: unknown[] = [];
    on("PUT /api/v1/admin/shop/products/{product_id}/price", (init) => {
      sent.push(init);
      return reply(
        200,
        adminProduct({
          price: 1234,
          price_basis: "manual",
          price_usd: null,
          priced_by: "sphinx",
        }),
      );
    });
    on("PUT /api/v1/admin/shop/products/{product_id}/sale", (init) => {
      sent.push(init);
      return reply(
        200,
        adminProduct({
          price: 1234,
          price_basis: "manual",
          price_usd: null,
          priced_by: "sphinx",
          on_sale: false,
          selling: false,
        }),
      );
    });
    await openTab(administrator);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Change Zendikar Rising Draft Booster",
      }),
    );
    const editor = screen.getByRole("region", {
      name: "Zendikar Rising Draft Booster: price and sale",
    });
    // The scope's fields, each with its value: the market value and the static price apart.
    const facts: Record<string, string> = {
      "Product name": "Zendikar Rising Draft Booster",
      "Set code": "ZNR",
      "Product type": "Draft Booster",
      "Release date": "2020-09-25",
      "Current market value": "$4.97 (pack) · source",
      "Pricing reference value": "$4.97",
      "Static token price": "2,485 tokens (from its value at the rate)",
      "Calculated token price at the current rate": "2,485 tokens",
      "Pricing mode": "Static",
      "Modified by": "The system",
    };
    for (const [name, value] of Object.entries(facts))
      expect(
        within(editor).getByText(name, { selector: "dt" }).nextElementSibling,
      ).toHaveTextContent(value);
    expect(
      within(editor).getByText("Last price modification", { selector: "dt" })
        .nextElementSibling?.textContent,
    ).toMatch(/2026/);
    // Its price record: what it cost before the upgrade, and what it was worked out from.
    const history = await within(editor).findByRole("table", {
      name: "Zendikar Rising Draft Booster: price record",
    });
    expect(history).toHaveTextContent("380 tokens");
    expect(history).toHaveTextContent("$4.97 at 500");
    expect(history).toHaveTextContent("the system");
    fireEvent.change(within(editor).getByLabelText("Static price in tokens"), {
      target: { value: "1,234" },
    });
    fireEvent.click(
      within(editor).getByRole("button", { name: "Save the price" }),
    );
    expect(
      await within(editor).findByText("Give a reason of 3 to 200 characters."),
    ).toBeInTheDocument();
    fireEvent.change(
      within(editor).getByLabelText("Reason (kept in the audit trail)"),
      { target: { value: "A test price" } },
    );
    fireEvent.click(
      within(editor).getByRole("button", { name: "Save the price" }),
    );
    expect(
      await screen.findByText(/now costs 1,234 tokens \(set by staff\)/),
    ).toBeInTheDocument();
    fireEvent.change(
      within(editor).getByLabelText("Reason (kept in the audit trail)"),
      { target: { value: "Testing a stop" } },
    );
    fireEvent.click(
      within(editor).getByRole("button", { name: "Take off sale" }),
    );
    expect(await screen.findByText(/is off sale/)).toBeInTheDocument();
    expect(sent).toEqual([
      {
        params: { path: { product_id: draft.id } },
        body: { tokens: 1234, reference_usd: null, reason: "A test price" },
      },
      {
        params: { path: { product_id: draft.id } },
        body: { on_sale: false, reason: "Testing a stop" },
      },
    ]);
  });

  it("recalculates one product at the rate, from a value of the administrator's own", async () => {
    const sent: unknown[] = [];
    on("PUT /api/v1/admin/shop/products/{product_id}/price", (init) => {
      sent.push(init);
      return reply(
        200,
        adminProduct({
          ...newcomer,
          price: 3495,
          price_basis: "rate",
          price_usd: 6.99,
          calculated_price: 3495,
          needs_review: false,
          selling: true,
        }),
      );
    });
    on("GET /api/v1/admin/shop", () =>
      reply(200, { ...view, products: [draft, newcomer] }),
    );
    // Administration counts the product that needs a price, on the shop's tab.
    const asked = vi.fn();
    const table = await openTab(administrator, {
      unpriced: 1,
      onCounts: asked,
    });
    expect(
      screen.getByRole("tab", {
        name: "Card shop, 1 product needs a price",
      }),
    ).toBeInTheDocument();
    // A product the booster data job added: no market value, no price, so not sold.
    const row = within(table)
      .getByText("Star Trek Play Booster")
      .closest("tr")!;
    expect(row).toHaveTextContent("Not priced · not priced yet, so not sold");
    expect(row).toHaveTextContent("Needs a price");
    fireEvent.change(screen.getByLabelText("Show"), {
      target: { value: "review" },
    });
    expect(within(table).queryByText(/Zendikar Rising/)).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Change Star Trek Play Booster" }),
    );
    const editor = screen.getByRole("region", {
      name: "Star Trek Play Booster: price and sale",
    });
    fireEvent.change(
      within(editor).getByLabelText("Reason (kept in the audit trail)"),
      { target: { value: "The maker's suggested price" } },
    );
    const recalculate = await within(editor).findByRole("button", {
      name: "Recalculate at 500 tokens a dollar",
    });
    // Nothing to work a price out from yet: it is never priced at zero.
    fireEvent.click(recalculate);
    expect(
      await within(editor).findByText(
        "This product has no market value: give a value in US dollars, or a price in tokens.",
      ),
    ).toBeInTheDocument();
    expect(sent).toEqual([]);
    fireEvent.change(within(editor).getByLabelText(/A value in US dollars/), {
      target: { value: "$6.99" },
    });
    fireEvent.click(recalculate);
    expect(
      await screen.findByText(
        /now costs 3,495 tokens \(from its value at the rate\)/,
      ),
    ).toBeInTheDocument();
    expect(sent).toEqual([
      {
        params: { path: { product_id: newcomer.id } },
        body: {
          tokens: null,
          reference_usd: 6.99,
          reason: "The maker's suggested price",
        },
      },
    ]);
    // Priced, it waits no more: the counts are asked for again.
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it("changes the rate, and recalculates every price only after a preview and a confirmation", async () => {
    const sent: unknown[] = [];
    const preview = {
      tokens_per_usd: 600,
      digest: "d1",
      changes: [
        {
          product: draft.id,
          set_code: "ZNR",
          name: "Zendikar Rising Draft Booster",
          reference_usd: 4.97,
          price: 2485,
          calculated: 2982,
        },
      ],
      unchanged: 0,
      no_reference: 1,
    };
    on("PUT /api/v1/admin/shop/pricing", (init) => {
      sent.push(init);
      return reply(200, {
        ...pricing,
        tokens_per_usd: 600,
        updated_at: "2026-11-30T13:00:00Z",
        updated_by: "sphinx",
      });
    });
    on("GET /api/v1/admin/shop/pricing/preview", () => reply(200, preview));
    on(
      "POST /api/v1/admin/shop/pricing/recalculate",
      (init) => {
        sent.push(init);
        return reply(409, {
          code: "preview_stale",
          message:
            "The prices or the rate changed since that preview: look at it again.",
        });
      },
      (init) => {
        sent.push(init);
        return reply(200, { changed: 1, tokens_per_usd: 600 });
      },
    );
    await openTab(administrator);
    const panel = screen
      .getByRole("heading", { name: "Pricing" })
      .closest("section")!;
    expect(
      await within(panel).findByText(/The rate: 500 tokens for a US dollar\./),
    ).toBeInTheDocument();
    fireEvent.change(within(panel).getByLabelText("Tokens for a US dollar"), {
      target: { value: "600" },
    });
    fireEvent.change(within(panel).getByLabelText("Reason for a new rate"), {
      target: { value: "A dearer shop" },
    });
    fireEvent.click(
      within(panel).getByRole("button", { name: "Save the rate" }),
    );
    // A new rate changes no price by itself.
    expect(
      await within(panel).findByText(
        "The rate is 600 tokens for a US dollar. No price changed: recalculate to apply it.",
      ),
    ).toBeInTheDocument();
    expect(
      within(panel).getByText(/set .*2026.* by sphinx\./),
    ).toBeInTheDocument();
    fireEvent.click(
      within(panel).getByRole("button", {
        name: "Preview recalculating every price",
      }),
    );
    const region = await within(panel).findByRole("region", {
      name: "What recalculating would change",
    });
    expect(region).toHaveTextContent("1 price would change.");
    expect(region).toHaveTextContent("1 have no value in US dollars");
    const changes = within(region).getByRole("table", {
      name: "Prices that would change",
    });
    expect(changes).toHaveTextContent("$4.97");
    expect(changes).toHaveTextContent("2,485 tokens");
    expect(changes).toHaveTextContent("2,982 tokens");
    const apply = within(region).getByRole("button", {
      name: "Recalculate 1 price",
    });
    fireEvent.change(
      within(region).getByLabelText("Reason (kept in the audit trail)"),
      { target: { value: "The new rate" } },
    );
    // Not without the confirmation.
    fireEvent.click(apply);
    expect(
      await within(region).findByText(
        "Confirm that you have read the changes first.",
      ),
    ).toBeInTheDocument();
    expect(sent).toHaveLength(1);
    const confirm = within(region).getByRole("checkbox", {
      name: "I have read these 1 change and want them applied.",
    });
    fireEvent.click(confirm);
    fireEvent.click(apply);
    // Something changed since the preview: nothing is applied, and the confirmation is asked
    // for again over the preview read again.
    expect(
      await within(region).findByText(
        "The prices or the rate changed since that preview: look at it again.",
      ),
    ).toBeInTheDocument();
    expect(confirm).not.toBeChecked();
    fireEvent.click(confirm);
    fireEvent.click(apply);
    expect(
      await within(panel).findByText(
        "1 price recalculated at 600 tokens for a US dollar.",
      ),
    ).toBeInTheDocument();
    expect(
      within(panel).queryByRole("region", {
        name: "What recalculating would change",
      }),
    ).toBeNull();
    expect(sent).toEqual([
      { body: { tokens_per_usd: 600, reason: "A dearer shop" } },
      { body: { digest: "d1", confirm: true, reason: "The new rate" } },
      { body: { digest: "d1", confirm: true, reason: "The new rate" } },
    ]);
  });

  it("says which products are off the shelves because their contents cannot be opened (v1.1.3)", async () => {
    // A box whose own data is read, and one of whose packs has no booster data: on sale by
    // the staff's setting, priced and released, and not sold.
    const box = adminProduct({
      id: "product-znr-set-box",
      name: "Zendikar Rising Set Booster Box",
      booster: null,
      kind: null,
      shelf: "box",
      selling: false,
      opens: false,
      origin: "sealed",
      collation_revision: null,
    });
    on("GET /api/v1/admin/shop", () =>
      reply(200, { ...view, products: [draft, unresolved, box] }),
    );
    const table = await openTab(administrator);
    const row = within(table)
      .getAllByRole("row")
      .find((found) =>
        found.textContent?.includes("Zendikar Rising Set Booster Box"),
      )!;
    // Not "Not released yet", which is what was left to say before.
    expect(row).toHaveTextContent("Contents cannot be opened");
    fireEvent.change(screen.getByRole("combobox", { name: "Show" }), {
      target: { value: "unopenable" },
    });
    const listed = within(table).getAllByRole("row").slice(1);
    expect(listed).toHaveLength(1);
    expect(listed[0]).toHaveTextContent("Zendikar Rising Set Booster Box");
    // A product whose own data is missing is the other filter's, not this one's.
    expect(
      screen.getByRole("option", { name: "Contents that cannot be opened" }),
    ).toBeInTheDocument();
  });

  it("lists a product's unresolved cards", async () => {
    await openTab(administrator);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Change Zendikar Rising Set Booster",
      }),
    );
    const missing = screen.getByRole("list", {
      name: "Cards not in the catalog",
    });
    expect(missing).toHaveTextContent(
      "A Card From Tomorrow (sheet rare, Scryfall sf-1)",
    );
  });

  it("lets SysOp give packs to an account", async () => {
    let sent: unknown;
    on("GET /api/v1/admin/users", () =>
      reply(200, {
        items: [
          {
            id: "ada-id",
            handle: "ada",
            display_name: "Ada",
            email: null,
            status: "active",
            roles: ["player"],
            created_at: "2026-10-19T10:00:00Z",
            last_seen_at: null,
            wins: 0,
            tier: "bronze",
            alliance: null,
            tokens: 0,
          },
        ],
        next_cursor: null,
      }),
    );
    on("GET /api/v1/admin/audit", () =>
      reply(200, { items: [], next_cursor: null }),
    );
    on("GET /api/v1/planeswalkers", () => reply(200, []));
    on("POST /api/v1/admin/users/{user_id}/packs", (init) => {
      sent = init;
      return reply(201, { granted: 3, inventory: [] });
    });
    await openTab(sysop);
    const form = screen
      .getByRole("heading", { name: "Give packs" })
      .closest("section")!;
    fireEvent.change(
      within(form).getByLabelText("Find an account by handle or name"),
      { target: { value: "ada" } },
    );
    fireEvent.click(await within(form).findByRole("button", { name: "ada" }));
    fireEvent.change(within(form).getByLabelText("Product"), {
      target: { value: draft.id },
    });
    // The unresolved product has no collation: it cannot be given.
    expect(
      within(within(form).getByLabelText("Product")).queryByText(/Set Booster/),
    ).toBeNull();
    fireEvent.change(within(form).getByLabelText("Packs (1 to 100)"), {
      target: { value: "3" },
    });
    fireEvent.change(
      within(form).getByLabelText("Reason (kept in the audit trail)"),
      { target: { value: "Testing the shop" } },
    );
    fireEvent.click(within(form).getByRole("button", { name: "Give packs" }));
    expect(
      await within(form).findByText(
        "ada received 3 Zendikar Rising Draft Booster packs.",
      ),
    ).toBeInTheDocument();
    expect(sent).toEqual({
      params: { path: { user_id: "ada-id" } },
      body: {
        product: draft.id,
        count: 3,
        reason: "Testing the shop",
        key: expect.stringMatching(/^[0-9a-f]{32}$/),
      },
    });
  });
});
