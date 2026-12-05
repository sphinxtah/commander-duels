import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { createRef } from "react";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import { client } from "../api";
import { lockScrollUnderModals, MODAL_ATTRIBUTE } from "../app/scrollLock";
import {
  card,
  deckOffer,
  history,
  opening,
  player,
  shopView,
} from "./fixtures";
import { ShopPage } from "./ShopPage";

vi.mock("../game/sound/engine", () => ({
  getSoundEngine: () => ({
    unlock: vi.fn(),
    play: vi.fn(),
    setVolume: vi.fn(),
    setMuted: vi.fn(),
  }),
}));

// The API, answered route by route; each route keeps its last answer.
type Answer = (init?: { params?: { query?: { shelf?: string } } }) => unknown;
const queues = new Map<string, Answer[]>();
function on(route: string, ...answers: Answer[]) {
  queues.set(route, answers);
}
function reply(status: number, body?: unknown) {
  const response = new Response(null, { status });
  return response.ok ? { data: body, response } : { error: body, response };
}
function serve(method: string) {
  return (async (path: string, init?: Parameters<Answer>[0]) => {
    const queue = queues.get(`${method} ${path}`);
    if (!queue?.length) throw new Error(`No answer for ${method} ${path}`);
    return (queue.length > 1 ? queue.shift()! : queue[0])(init);
  }) as never;
}

beforeAll(() => {
  const dialog = HTMLDialogElement.prototype;
  dialog.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  dialog.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
});
beforeEach(() => {
  queues.clear();
  for (const method of ["GET", "POST"] as const)
    vi.spyOn(client, method).mockImplementation(serve(method));
  on("GET /api/v1/shop", () => reply(200, shopView));
  on("GET /api/v1/shop/openings", () => reply(200, history));
});
afterEach(() => {
  vi.restoreAllMocks();
  delete document.documentElement.dataset.reducedMotion;
});

function shelf(name: string) {
  return within(
    screen.getByRole("region", { name: "On the shelves" }),
  ).getByRole("listitem", { name });
}

describe("Leng's card shop", () => {
  it("shows the balance, the packs held, the shelves by era and where the data comes from", async () => {
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    expect(
      await screen.findByRole("heading", { name: "Leng's card shop" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("1,000")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Leng, an old shopkeeper/ }),
    ).toBeInTheDocument();
    const packs = screen.getByRole("list", { name: "Unopened packs" });
    expect(within(packs).getByText(/× 2/)).toBeInTheDocument();
    for (const era of [
      "Play Boosters",
      "Set and Collector Boosters",
      "The first years",
    ])
      expect(screen.getByRole("region", { name: era })).toBeInTheDocument();
    expect(
      within(shelf("Reality Fracture Play Booster")).getByText("500 tokens"),
    ).toBeInTheDocument();
    expect(screen.getByText(/3 of 3 products for sale/)).toBeInTheDocument();
    expect(screen.getByText(/version 5\.3\.0\+20261021/)).toBeInTheDocument();
    // Prices are static since v1.0.0: the page says so, and names no market date or rate.
    expect(
      screen.getByText(/Prices are fixed\..*does not move with the market/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/read on Oct 21, 2026/)).toBeNull();
    expect(
      within(screen.getByRole("list", { name: "Packs you opened" })).getByText(
        /15 cards · 9 new · best: Mythic rare/,
      ),
    ).toBeInTheDocument();
    // Prices are tokens only.
    expect(document.body.textContent).not.toMatch(/\$|USD|dollar/);
  });

  it("shows each pack's picture on the shelves, among the packs held and in the history", async () => {
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    await screen.findByText("1,000");
    // Leng's counter is the owner's painting, in three sizes.
    const leng = screen.getByRole("img", { name: /Leng, an old shopkeeper/ });
    expect(leng.tagName).toBe("IMG");
    expect(leng.getAttribute("srcset")).toContain("/shop/leng-1448.webp 1448w");
    // The real pack beside its name is decorative: the item is named already.
    const picture = (item: HTMLElement) =>
      item.querySelector("[data-pack-art]");
    expect(picture(shelf("Zendikar Rising Draft Booster"))).toHaveAttribute(
      "src",
      "/packs/znr-draft-160.webp",
    );
    expect(picture(shelf("Zendikar Rising Draft Booster"))).toHaveAttribute(
      "alt",
      "",
    );
    // A product with no picture (a set after the price list) is drawn from its set.
    const drawn = picture(shelf("Reality Fracture Play Booster"));
    expect(drawn).toHaveAttribute("data-pack-art", "drawn");
    expect(drawn).toHaveTextContent("PLAY BOOSTER");
    const held = within(
      screen.getByRole("list", { name: "Unopened packs" }),
    ).getByRole("listitem", { name: "Zendikar Rising Draft Booster" });
    expect(picture(held)).toHaveAttribute("src", "/packs/znr-draft-160.webp");
    const opened = within(
      screen.getByRole("list", { name: "Packs you opened" }),
    ).getAllByRole("listitem")[0];
    expect(picture(opened)).toHaveAttribute("data-pack-art", "picture");
  });

  it("filters and sorts the shelves", async () => {
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    await screen.findByText("1,000");
    fireEvent.change(screen.getByLabelText("Search by set name or code"), {
      target: { value: "znr" },
    });
    expect(screen.getByText(/1 of 3 products/)).toBeInTheDocument();
    expect(shelf("Zendikar Rising Draft Booster")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search by set name or code"), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByLabelText("Year"), {
      target: { value: "1994" },
    });
    expect(screen.getByText(/1 of 3 products/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Year"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Booster type"), {
      target: { value: "play" },
    });
    expect(screen.getByText(/1 of 3 products/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Booster type"), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByLabelText("Sort"), {
      target: { value: "cheapest" },
    });
    // By price, the shelves are one list, cheapest first.
    const region = screen.getByRole("region", { name: "Every product" });
    expect(
      within(region)
        .getAllByRole("listitem")
        .map((item) => item.getAttribute("aria-label")),
    ).toEqual([
      "Zendikar Rising Draft Booster",
      "Reality Fracture Play Booster",
      "Revised Edition Booster Pack",
    ]);
  });

  it("buys a pack after a confirmation, retrying with the same key", async () => {
    let posted: { product: string; key: string }[] = [];
    vi.mocked(client.POST).mockImplementation((async (
      path: string,
      init: { body: { product: string; key: string } },
    ) => {
      if (path !== "/api/v1/shop/purchases") throw new Error(path);
      posted = [...posted, init.body];
      return posted.length === 1
        ? reply(503, {
            code: "service_unavailable",
            message: "The application service is unavailable. Try again.",
          })
        : reply(201, {
            pack: "pack-9",
            product: shopView.inventory[0].product,
            tokens: 380,
            balance: 620,
            repeated: false,
          });
    }) as never);
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    await screen.findByText("1,000");
    // Revised costs more than the balance: its button says why it waits.
    const revised = shelf("Revised Edition Booster Pack");
    expect(
      within(revised).getByRole("button", {
        name: "Buy Revised Edition Booster Pack",
      }),
    ).toHaveAttribute("aria-disabled", "true");
    expect(
      within(revised).getByText("You need 149,000 tokens more."),
    ).toBeInTheDocument();
    fireEvent.click(
      within(shelf("Zendikar Rising Draft Booster")).getByRole("button", {
        name: "Buy Zendikar Rising Draft Booster",
      }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "Buy a Zendikar Rising Draft Booster?",
    });
    expect(dialog).toHaveTextContent(
      "It costs 380 tokens. You have 1,000 tokens, and will have 620 tokens left.",
    );
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Buy for 380 tokens" }),
    );
    expect(
      await within(dialog).findByText(
        "The application service is unavailable. Try again.",
      ),
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByText(
        /You bought a Zendikar Rising Draft Booster for 380 tokens/,
      ),
    ).toBeInTheDocument();
    expect(posted).toHaveLength(2);
    expect(posted[0].key).toMatch(/^[0-9a-f]{32}$/);
    expect(posted[1]).toEqual(posted[0]);
    expect(posted[0].product).toBe("product-znr-draft");
  });

  it("reads each shelf as its tab is chosen, and drops an answer a later click overtook (v1.0.4)", async () => {
    const deck = {
      ...shopView.products[0]!,
      id: "product-deck",
      name: "Zendikar Welcome Deck",
      shelf: "deck" as const,
    };
    const box = {
      ...shopView.products[0]!,
      id: "product-box",
      name: "Zendikar Rising Draft Booster Box",
      shelf: "box" as const,
    };
    const shelves: Record<string, typeof shopView.products> = {
      pack: shopView.products,
      deck: [deck],
      box: [box],
    };
    // The Decks shelf answers late the second time it is asked, after Boxes has answered.
    let slowDecks: ((value: unknown) => void) | undefined;
    let decksAsked = 0;
    const asked: string[] = [];
    on("GET /api/v1/shop", (init) => {
      const wanted = init?.params?.query?.shelf ?? "pack";
      asked.push(wanted);
      const answer = reply(200, {
        ...shopView,
        shelf: wanted,
        products: shelves[wanted] ?? [],
      });
      if (wanted === "deck" && ++decksAsked === 2)
        return new Promise((resolve) => (slowDecks = () => resolve(answer)));
      return answer;
    });
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    expect(await screen.findByText(/3 of 3 products for sale/)).toBeVisible();
    const tab = (name: string) => screen.getByRole("tab", { name });

    fireEvent.click(tab("Decks"));
    expect(await screen.findByText("1 of 1 product for sale.")).toBeVisible();
    expect(shelf("Zendikar Welcome Deck")).toBeInTheDocument();
    expect(screen.queryByText("Reality Fracture Play Booster")).toBeNull();
    expect(tab("Decks")).toHaveAttribute("aria-selected", "true");
    expect(asked.at(-1)).toBe("deck");

    fireEvent.click(tab("Packs"));
    expect(await screen.findByText(/3 of 3 products for sale/)).toBeVisible();

    // Decks, then Boxes before Decks answers: the late answer for Decks is dropped.
    fireEvent.click(tab("Decks"));
    expect(await screen.findByText("Reading the Decks shelf…")).toBeVisible();
    // The shelf left is not shown under the new tab's name.
    expect(screen.queryByText("Reality Fracture Play Booster")).toBeNull();
    fireEvent.click(tab("Boxes"));
    expect(
      await screen.findByRole("listitem", {
        name: "Zendikar Rising Draft Booster Box",
      }),
    ).toBeInTheDocument();
    await act(async () => slowDecks?.(undefined));
    expect(shelf("Zendikar Rising Draft Booster Box")).toBeInTheDocument();
    expect(screen.queryByText("Zendikar Welcome Deck")).toBeNull();
    expect(tab("Boxes")).toHaveAttribute("aria-selected", "true");
  });

  it("keeps the week's sale at the counter whatever the tab (v1.0.4)", async () => {
    const deck = {
      ...shopView.products[0]!,
      id: "product-deck",
      name: "Zendikar Welcome Deck",
      shelf: "deck" as const,
      sale_price: 304,
    };
    on("GET /api/v1/shop", () =>
      reply(200, {
        ...shopView,
        sale: {
          percent: 20,
          starts_at: "2026-10-18T07:00:00Z",
          ends_at: "2026-10-25T07:00:00Z",
          products: ["product-deck"],
        },
        sale_products: [deck],
      }),
    );
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    const sale = await screen.findByRole("region", {
      name: "This week's sale 20% off",
    });
    // On the Packs tab, a deck on the week's sale is at the counter all the same.
    expect(
      within(sale).getByRole("listitem", { name: "Zendikar Welcome Deck" }),
    ).toBeInTheDocument();
    expect(within(sale).queryByText(/Nothing on sale this week/)).toBeNull();
  });

  it("shows the weekly sale at the counter, and sells its packs for less (v0.4.3)", async () => {
    const onSale = shopView.products.map((product) =>
      product.id === "product-znr-draft"
        ? { ...product, sale_price: 304 }
        : product,
    );
    on("GET /api/v1/shop", () =>
      reply(200, {
        ...shopView,
        products: onSale,
        sale: {
          percent: 20,
          starts_at: "2026-10-18T07:00:00Z",
          ends_at: "2026-10-25T07:00:00Z",
          products: ["product-znr-draft"],
        },
        sale_products: onSale.filter(
          (product) => product.id === "product-znr-draft",
        ),
      }),
    );
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    const sale = await screen.findByRole("region", {
      name: "This week's sale 20% off",
    });
    // The note on earning tokens is gone from the counter.
    expect(document.body.textContent).not.toMatch(/Wins earn tokens/);
    expect(within(sale).getByText(/^Until Sunday, Oct 25/)).toBeInTheDocument();
    const item = within(sale).getByRole("listitem", {
      name: "Zendikar Rising Draft Booster",
    });
    expect(item).toHaveTextContent("380 tokens 304 tokens");
    expect(
      within(shelf("Zendikar Rising Draft Booster")).getByText("Weekly sale"),
    ).toBeInTheDocument();
    expect(
      within(shelf("Reality Fracture Play Booster")).queryByText("Weekly sale"),
    ).toBeNull();
    fireEvent.click(
      within(item).getByRole("button", {
        name: "Buy Zendikar Rising Draft Booster for 304 tokens",
      }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "Buy a Zendikar Rising Draft Booster?",
    });
    expect(dialog).toHaveTextContent(
      "It costs 304 tokens in this week's sale (380 tokens otherwise). You have 1,000 tokens, and will have 696 tokens left.",
    );
    expect(
      within(dialog).getByRole("button", { name: "Buy for 304 tokens" }),
    ).toBeInTheDocument();
  });

  it("opens a pack from the inventory, and shows one opened before", async () => {
    document.documentElement.dataset.reducedMotion = "true";
    on("POST /api/v1/shop/packs/{pack_id}/open", () => reply(200, opening));
    on("GET /api/v1/shop/openings/{opening_id}", () => reply(200, opening));
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Open a pack of Zendikar Rising Draft Booster",
      }),
    );
    expect(
      await screen.findByRole("button", {
        name: "Tear open the Zendikar Rising Draft Booster",
      }),
    ).toBeInTheDocument();
    expect(client.POST).toHaveBeenCalledWith(
      "/api/v1/shop/packs/{pack_id}/open",
      { params: { path: { pack_id: "pack-1" } } },
    );
    // With reduced motion every step is immediate: through to the summary and back.
    fireEvent.click(screen.getByRole("button", { name: /Tear open the/ }));
    fireEvent.click(screen.getByRole("button", { name: "Reveal all" }));
    fireEvent.click(screen.getByRole("button", { name: "Back to the shop" }));
    fireEvent.click(
      await screen.findByRole("button", { name: /See its cards/ }),
    );
    expect(
      await screen.findByRole("list", { name: "Cards in the pack" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(client.GET).toHaveBeenCalledWith(
        "/api/v1/shop/openings/{opening_id}",
        { params: { path: { opening_id: "opening-0" } } },
      ),
    );
  });

  // v0.9.9, the owner: "it doesn't also scroll the Leng's shop area underneath … That layer
  // should lock while the new card view window is up."
  it("opens a pack in a window over the shop, which is locked under it", async () => {
    document.documentElement.dataset.reducedMotion = "true";
    const stop = lockScrollUnderModals();
    const html = document.documentElement;
    on("POST /api/v1/shop/packs/{pack_id}/open", () => reply(200, opening));
    const heading = createRef<HTMLHeadingElement>();
    render(<ShopPage me={player} heading={heading} onSetup={vi.fn()} />);
    const opener = await screen.findByRole("button", {
      name: "Open a pack of Zendikar Rising Draft Booster",
    });
    expect(html).not.toHaveAttribute(MODAL_ATTRIBUTE);
    fireEvent.click(opener);
    const window_ = await screen.findByRole("dialog", {
      name: "Zendikar Rising Draft Booster: your pack",
    });
    // The pack is in the window; the shop is still on the page, under it, and does not scroll.
    expect(window_).toContainElement(
      screen.getByRole("button", { name: /Tear open the/ }),
    );
    const shelves = screen.getByRole("heading", { name: "On the shelves" });
    expect(window_).not.toContainElement(shelves);
    await waitFor(() => expect(html).toHaveAttribute(MODAL_ATTRIBUTE));
    // Through to the summary: the same window all the way.
    fireEvent.click(screen.getByRole("button", { name: /Tear open the/ }));
    fireEvent.click(screen.getByRole("button", { name: "Reveal all" }));
    expect(window_).toContainElement(
      screen.getByRole("list", { name: "Cards in the pack" }),
    );
    expect(html).toHaveAttribute(MODAL_ATTRIBUTE);
    // Closing it gives the page back.
    fireEvent.click(screen.getByRole("button", { name: "Back to the shop" }));
    await waitFor(() => expect(html).not.toHaveAttribute(MODAL_ATTRIBUTE));
    expect(screen.queryByRole("dialog", { name: /your pack/ })).toBeNull();
    expect(shelves).toBeInTheDocument();
    stop();
  });

  it("closes the pack's window on Escape", async () => {
    document.documentElement.dataset.reducedMotion = "true";
    on("POST /api/v1/shop/packs/{pack_id}/open", () => reply(200, opening));
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Open a pack of Zendikar Rising Draft Booster",
      }),
    );
    const window_ = await screen.findByRole("dialog", { name: /your pack/ });
    fireEvent(window_, new Event("cancel", { cancelable: true }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: /your pack/ })).toBeNull(),
    );
    // The shop reads its packs again: the opened one has left the inventory.
    const reads = () =>
      (vi.mocked(client.GET).mock.calls as unknown as [string][]).filter(
        ([path]) => path === "/api/v1/shop",
      ).length;
    await waitFor(() => expect(reads()).toBeGreaterThan(1));
  });

  it("asks whether to keep a deck pack together as a Legacy deck (v0.9.8)", async () => {
    document.documentElement.dataset.reducedMotion = "true";
    const starter = {
      ...opening,
      id: "opening-9",
      product: {
        ...opening.product,
        name: "Tempest Starter Deck",
        kind: "starter" as const,
      },
      deck: { format: "legacy" as const, deck: null, deck_title: null },
    };
    on("POST /api/v1/shop/packs/{pack_id}/open", () => reply(200, starter));
    on("POST /api/v1/shop/openings/{opening_id}/deck", () =>
      reply(201, {
        deck: "deck-7",
        title: "Tempest Starter Deck",
        format: "legacy",
        repeated: false,
      }),
    );
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Open a pack of Zendikar Rising Draft Booster",
      }),
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Tear open the Tempest Starter Deck",
      }),
    );
    // Nothing is asked until the cards are revealed.
    expect(screen.queryByText("Keep this deck together?")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reveal all" }));
    const choice = screen.getByRole("region", {
      name: "Keep this deck together?",
    });
    expect(choice).toHaveTextContent(
      "Its cards are in your library either way. Save them as a Legacy deck to play it as it came, or keep them as individual cards for decks of your own.",
    );
    expect(
      screen.getByRole("button", { name: "Keep as individual cards" }),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Save as a Legacy deck" }),
    );
    const kept = await screen.findByRole("region", {
      name: "Kept together as a Legacy deck",
    });
    expect(kept).toHaveTextContent(
      "Saved as “Tempest Starter Deck”, among your decks.",
    );
    expect(
      within(kept).getByRole("link", { name: "Open the deck" }),
    ).toHaveAttribute("href", "#deck/deck-7");
    expect(client.POST).toHaveBeenCalledWith(
      "/api/v1/shop/openings/{opening_id}/deck",
      { params: { path: { opening_id: "opening-9" } } },
    );
    expect(within(kept).queryByRole("button")).toBeNull();
  });

  it("warns before a purchase that a deck short of its format's least saves incomplete (v1.0.6)", async () => {
    const short = {
      ...shopView.products[0]!,
      id: "product-theme",
      name: "Portal Second Age Theme Deck Goblin Fire",
      shelf: "deck" as const,
      decks: [
        {
          name: "Goblin Fire",
          format: "legacy" as const,
          cards: 40,
          minimum: 60,
        },
      ],
    };
    const full = {
      ...shopView.products[0]!,
      id: "product-commander",
      name: "Star Trek Commander Deck Klingon Fury",
      shelf: "deck" as const,
      decks: [
        {
          name: "Klingon Fury",
          format: "commander" as const,
          cards: 100,
          minimum: 100,
        },
      ],
    };
    const kit = {
      ...shopView.products[0]!,
      id: "product-kit",
      name: "Ninth Edition Fast Track Two Player Starter",
      shelf: "deck" as const,
      decks: [
        { name: "Red", format: "legacy" as const, cards: 11, minimum: 60 },
        { name: "Blue", format: "legacy" as const, cards: 11, minimum: 60 },
      ],
    };
    on("GET /api/v1/shop", () =>
      // Read as the first tab is: the card is the same on any.
      reply(200, { ...shopView, products: [short, full, kit] }),
    );
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    await screen.findByText(/3 of 3 products for sale/);
    expect(
      within(shelf("Portal Second Age Theme Deck Goblin Fire")).getByText(
        "40 cards: it saves as an incomplete Legacy deck (Legacy needs 60), which cannot start a game until you finish it.",
      ),
    ).toBeInTheDocument();
    expect(
      within(shelf("Ninth Edition Fast Track Two Player Starter")).getByText(
        "Red (11 cards), Blue (11 cards): each saves as an incomplete deck (Legacy needs 60), which cannot start a game until you finish it.",
      ),
    ).toBeInTheDocument();
    // A full deck says nothing of the kind.
    expect(
      shelf("Star Trek Commander Deck Klingon Fury").querySelector(
        "[data-short-deck]",
      ),
    ).toBeNull();
  });

  it("builds a Commander deck from the Decks tab, and warns when one is short (v1.0.6)", async () => {
    document.documentElement.dataset.reducedMotion = "true";
    const offer = {
      list: null,
      name: "Star Trek Commander Deck Klingon Fury",
      format: "commander" as const,
      cards: 90,
      minimum: 100,
      deck: null,
      deck_title: null,
    };
    const trek = {
      ...opening,
      id: "opening-trek",
      product: { ...opening.product, name: "Star Trek Commander Deck" },
      deck: offer,
      decks: [offer],
    };
    on("POST /api/v1/shop/packs/{pack_id}/open", () => reply(200, trek));
    on("POST /api/v1/shop/openings/{opening_id}/deck", () =>
      reply(201, {
        deck: "deck-trek",
        title: "Star Trek Commander Deck Klingon Fury",
        format: "commander",
        repeated: false,
      }),
    );
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Open a pack of Zendikar Rising Draft Booster",
      }),
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Tear open the Star Trek Commander Deck",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Reveal all" }));
    const choice = screen.getByRole("region", {
      name: "Keep this deck together?",
    });
    expect(choice).toHaveTextContent(
      "90 cards: a Commander deck needs 100. It is saved as an incomplete deck, and cannot start a game until you finish it.",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Build it into a Commander deck" }),
    );
    const kept = await screen.findByRole("region", {
      name: "Kept together as a Commander deck",
    });
    expect(kept).toHaveTextContent(
      "Built as “Star Trek Commander Deck Klingon Fury”, among your decks. It is incomplete: finish it in the deck editor to play it. Open the deck",
    );
    expect(client.POST).toHaveBeenCalledWith(
      "/api/v1/shop/openings/{opening_id}/deck",
      { params: { path: { opening_id: "opening-trek" } } },
    );
  });

  it("offers each deck of a product of several apart, by its list (v1.0.6)", async () => {
    document.documentElement.dataset.reducedMotion = "true";
    const red = {
      list: "Red-White Deck",
      name: "Red-White Deck",
      format: "legacy" as const,
      cards: 60,
      minimum: 60,
      deck: null,
      deck_title: null,
    };
    const green = {
      ...red,
      list: "Black-Green Deck",
      name: "Black-Green Deck",
      deck: "deck-green",
      deck_title: "Spellslinger: Black-Green Deck",
    };
    const kit = {
      ...opening,
      id: "opening-kit",
      product: { ...opening.product, name: "Spellslinger Starter Kit" },
      deck: green,
      decks: [green, red],
    };
    on("POST /api/v1/shop/packs/{pack_id}/open", () => reply(200, kit));
    on("POST /api/v1/shop/openings/{opening_id}/deck", () =>
      reply(201, {
        deck: "deck-red",
        title: "Spellslinger: Red-White Deck",
        format: "legacy",
        repeated: false,
      }),
    );
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Open a pack of Zendikar Rising Draft Booster",
      }),
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Tear open the Spellslinger Starter Kit",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Reveal all" }));
    const choices = screen.getByRole("region", {
      name: "Keep these decks together?",
    });
    // The single deck's question is not asked, nor its buttons on the foot.
    expect(
      screen.queryByRole("region", { name: "Keep this deck together?" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Keep as individual cards" }),
    ).toBeNull();
    const saved = within(choices).getByRole("listitem", {
      name: "Black-Green Deck",
    });
    expect(saved).toHaveTextContent(
      "Saved as “Spellslinger: Black-Green Deck”.",
    );
    expect(within(saved).queryByRole("button")).toBeNull();
    const row = within(choices).getByRole("listitem", {
      name: "Red-White Deck",
    });
    expect(row).toHaveTextContent("Legacy deck · 60 cards");
    fireEvent.click(
      within(row).getByRole("button", { name: "Save as a Legacy deck" }),
    );
    expect(
      await within(row).findByRole("link", { name: "Open the deck" }),
    ).toHaveAttribute("href", "#deck/deck-red");
    expect(client.POST).toHaveBeenCalledWith(
      "/api/v1/shop/openings/{opening_id}/deck",
      {
        params: {
          path: { opening_id: "opening-kit" },
          query: { list: "Red-White Deck" },
        },
      },
    );
  });

  it("shows the deck a pack opened before was saved as", async () => {
    on("GET /api/v1/shop/openings/{opening_id}", () =>
      reply(200, {
        ...opening,
        deck: { format: "legacy", deck: "deck-7", deck_title: "My Tempest" },
      }),
    );
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("button", { name: /See its cards/ }),
    );
    const kept = await screen.findByRole("region", {
      name: "Kept together as a Legacy deck",
    });
    expect(kept).toHaveTextContent("Saved as “My Tempest”, among your decks.");
    // A booster asks nothing.
    on("GET /api/v1/shop/openings/{opening_id}", () => reply(200, opening));
    fireEvent.click(screen.getByRole("button", { name: "Back to the shop" }));
    fireEvent.click(
      await screen.findByRole("button", { name: /See its cards/ }),
    );
    expect(
      await screen.findByRole("list", { name: "Cards in the pack" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /deck/i })).toBeNull();
  });
});

describe("Leng's starter decks (v0.4.2)", () => {
  const decks = [
    deckOffer("one", { owned: true, price: 42_000 }),
    deckOffer("two", { price: 900 }),
    deckOffer("three", { price: 94_000 }),
    deckOffer("four", { price: null }),
  ];

  it("are free until the two free ones are chosen, which the setup wizard does", async () => {
    on("GET /api/v1/shop", () =>
      reply(200, {
        ...shopView,
        decks: decks.map((deck) => ({ ...deck, owned: false, price: null })),
        free_decks: true,
      }),
    );
    const setup = vi.fn();
    render(<ShopPage me={player} heading={createRef()} onSetup={setup} />);
    fireEvent.click(
      await screen.findByRole("tab", { name: "House Starter Decks" }),
    );
    const shelf = screen.getByRole("list", { name: "House Starter Decks" });
    expect(within(shelf).getAllByText("Free")).toHaveLength(4);
    expect(within(shelf).queryByRole("button", { name: /^Buy/ })).toBeNull();
    // The commander's card is each deck's picture.
    expect(
      within(shelf)
        .getByRole("listitem", { name: "Stand-in one" })
        .querySelector("img"),
    ).toHaveAttribute(
      "src",
      "/api/v1/card-images/printings/printing-one?size=normal",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Claim your two free decks" }),
    );
    expect(setup).toHaveBeenCalledOnce();
  });

  it("then sell each of the others once, at its price in tokens", async () => {
    on("GET /api/v1/shop", () =>
      reply(200, { ...shopView, decks, free_decks: false }),
    );
    // Unbuilt since v0.9.8: the purchase answers with the deck's cards, the commander last.
    on("POST /api/v1/shop/decks", () =>
      reply(201, {
        deck: null,
        starter: "two",
        tokens: 900,
        balance: 100,
        repeated: false,
        cards: [
          card(0, { name: "Island", new: false }),
          card(1, { name: "Counterspell", new: true }),
          { ...card(2, { name: "two Leader", new: true }), commander: true },
        ],
      }),
    );
    on("POST /api/v1/decks", () =>
      reply(201, { id: "deck-9", title: "Stand-in two" }),
    );
    document.documentElement.dataset.reducedMotion = "true";
    render(<ShopPage me={player} heading={createRef()} onSetup={vi.fn()} />);
    fireEvent.click(
      await screen.findByRole("tab", { name: "House Starter Decks" }),
    );
    const item = (name: string) =>
      within(
        screen.getByRole("list", { name: "House Starter Decks" }),
      ).getByRole("listitem", { name });
    expect(item("Stand-in one")).toHaveTextContent("Yours");
    expect(item("Stand-in four")).toHaveTextContent("Not for sale yet");
    expect(item("Stand-in three")).toHaveTextContent(
      "You need 93,000 tokens more.",
    );
    expect(
      within(item("Stand-in three")).getByRole("button", {
        name: "Buy Stand-in three",
      }),
    ).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(
      within(item("Stand-in two")).getByRole("button", {
        name: "Buy Stand-in two",
      }),
    );
    const dialog = screen.getByRole("dialog", { name: "Buy Stand-in two?" });
    expect(dialog).toHaveTextContent(
      "It costs 900 tokens. You have 1,000 tokens, and will have 100 tokens left. Its cards join your library for good; once you have seen them, you choose whether to build them into a Commander deck.",
    );
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Buy for 900 tokens" }),
    );
    // Its box tears open as a pack does (v0.9.8): the commander's card is on it.
    const box = await screen.findByRole("button", {
      name: "Tear open the Stand-in two",
    });
    expect(box.querySelector("img")).toHaveAttribute(
      "src",
      "/api/v1/card-images/printings/printing-two?size=normal",
    );
    expect(client.POST).toHaveBeenCalledWith("/api/v1/shop/decks", {
      body: { deck: "two", build: false },
    });
    fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Reveal all" }));
    expect(
      screen.getByText(/3 cards · 2 new to your library/),
    ).toBeInTheDocument();
    // Then it asks: build it into a Commander deck, or keep its cards loose.
    expect(
      screen.getByRole("region", { name: "Keep this deck together?" }),
    ).toHaveTextContent("Build them into a Commander deck");
    fireEvent.click(
      screen.getByRole("button", { name: "Keep as individual cards" }),
    );
    const loose = screen.getByRole("region", {
      name: "Kept as individual cards",
    });
    expect(loose).toHaveTextContent(
      "The cards are in your library, and no deck was made. You can still build it later: on the Decks page, under House Starter Decks, choose Copy.",
    );
    expect(client.POST).not.toHaveBeenCalledWith(
      "/api/v1/decks",
      expect.anything(),
    );
    // A change of mind, there and then.
    fireEvent.click(
      screen.getByRole("button", {
        name: "Build it into a Commander deck after all",
      }),
    );
    const built = await screen.findByRole("region", {
      name: "Kept together as a Commander deck",
    });
    expect(built).toHaveTextContent(
      "Built as “Stand-in two”, among your decks.",
    );
    expect(
      within(built).getByRole("link", { name: "Open the deck" }),
    ).toHaveAttribute("href", "#deck/deck-9");
    expect(client.POST).toHaveBeenCalledWith("/api/v1/decks", {
      body: {
        title: "Stand-in two",
        format: "commander",
        notes: "",
        source: { kind: "starter", starter: "two" },
        sandbox: false,
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "Back to the shop" }));
    expect(
      await screen.findByText(
        "You bought Stand-in two for 900 tokens. Its cards are in your library.",
      ),
    ).toBeInTheDocument();
  });
});
