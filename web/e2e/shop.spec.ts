import { test, expect, type Page } from "@playwright/test";

// Leng's card shop (v0.4.0) as SysOp: a pack bought with tokens, opened at the counter (torn
// open, a card turned over with Space, the rest revealed), its summary and a card's details, the
// history, and the Card shop tab in Administration; since v0.4.3 the pack's own picture on the
// shelf and at the counter. It needs the test catalog and the test
// collation, which scripts/load_fixture_catalog.py loads: a Zendikar Rising draft booster drawn
// from the test catalog's cards. MTGJSON is never fetched.
const sysopPassword = process.env.CD_E2E_SYSOP_PASSWORD;
const PRODUCT = "Zendikar Rising Draft Booster";

async function signInSysop(page: Page) {
  await page.goto("/#sysop");
  await page.getByLabel("Password").fill(sysopPassword!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/#admin$/);
}

test.describe("Leng's card shop", () => {
  test.skip(!sysopPassword, "Needs SysOp: set CD_E2E_SYSOP_PASSWORD.");

  test.beforeEach(async ({ page }) => {
    await signInSysop(page);
    const ready = await page.evaluate(async (name) => {
      const response = await fetch("/api/v1/shop");
      const shop = (await response.json()) as { products: { name: string }[] };
      return shop.products.some((product) => product.name === name);
    }, PRODUCT);
    test.skip(
      !ready,
      "Needs the test collation: run scripts/load_fixture_catalog.py.",
    );
    // SysOp gives itself the tokens for a pack, so the journey runs again and again.
    const given = await page.evaluate(async () => {
      const me = (await (await fetch("/api/v1/me")).json()) as {
        id: string;
        csrf_token: string;
      };
      const response = await fetch(`/api/v1/admin/users/${me.id}/tokens`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": me.csrf_token,
        },
        body: JSON.stringify({ amount: 5000, reason: "The shop's journey" }),
      });
      return response.status;
    });
    expect(given).toBe(200);
  });

  test("a pack bought, opened at the counter and summed up", async ({
    page,
  }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto("/#shop");
    await expect(
      page.getByRole("heading", { level: 1, name: "Leng's card shop" }),
    ).toBeVisible();
    await expect(
      page.getByRole("img", { name: /Leng, an old shopkeeper/ }),
    ).toBeVisible();
    const shelves = page.getByRole("region", { name: "On the shelves" });
    // The five shelves of v1.0.2, and House Starter Decks after them: a tab each, so the whole
    // catalogue is not one list. Packs is the shelf the page opens on.
    const tabs = page.getByRole("tablist", { name: "Leng sells" });
    // Exactly, or "Decks" also matches the "House Starter Decks" tab beside the five shelves.
    for (const name of ["Packs", "Decks", "Boxes", "Bundles", "Specials"])
      await expect(tabs.getByRole("tab", { name, exact: true })).toBeVisible();
    await expect(
      tabs.getByRole("tab", { name: "Packs", exact: true }),
    ).toHaveAttribute("aria-selected", "true");
    // Each tab reads its own shelf (v1.0.4: until then only Packs and Starter decks ever showed
    // their products). The test booster is a pack: Decks does not list it, and Packs does again.
    const booster = shelves.getByRole("listitem", { name: PRODUCT });
    await expect(booster).toBeVisible();
    const decksTab = tabs.getByRole("tab", { name: "Decks", exact: true });
    await decksTab.click();
    await expect(decksTab).toHaveAttribute("aria-selected", "true");
    await expect(
      shelves.getByText(/^\d+ of \d+ products? for sale\.$/),
    ).toBeVisible();
    await expect(booster).toHaveCount(0);
    await tabs.getByRole("tab", { name: "Packs", exact: true }).click();
    await expect(booster).toBeVisible();

    await shelves.getByLabel("Search by set name or code").fill("znr");
    const product = shelves.getByRole("listitem", { name: PRODUCT });
    // Its static price: $4.97 at 150 tokens a dollar (v1.0.1; 2,485 tokens at v1.0.0's 500).
    await expect(product).toContainText("746 tokens");
    // Its pack's picture (v0.4.3), from this site's own copy, loaded and shown.
    const picture = product.locator('[data-pack-art="picture"]');
    await expect(picture).toBeVisible();
    await expect(picture).toHaveAttribute(
      "src",
      /^\/packs\/znr-draft-160\.webp$/,
    );
    await expect
      .poll(() =>
        picture.evaluate((image) => (image as HTMLImageElement).naturalWidth),
      )
      .toBeGreaterThan(0);
    await expect(
      shelves.getByRole("region", { name: "Set and Collector Boosters" }),
    ).toBeVisible();
    // Players see tokens only, never dollars.
    expect(await page.locator("main").innerText()).not.toMatch(/\$|USD/);
    await page.screenshot({
      path: testInfo.outputPath("shop.png"),
      fullPage: true,
    });

    // The weekly sale (v0.4.3): the test catalog's one product on the shelf is always among the
    // week's five, at 20% off, at the counter and on the shelf alike.
    const sale = page.getByRole("region", { name: /This week's sale/ });
    await expect(sale.getByRole("listitem", { name: PRODUCT })).toContainText(
      "746 tokens 597 tokens",
    );
    await expect(page.getByText(/Wins earn tokens/)).toHaveCount(0);
    await expect(product).toContainText("Weekly sale");

    await product.getByRole("button", { name: `Buy ${PRODUCT}` }).click();
    const dialog = page.getByRole("dialog", { name: `Buy a ${PRODUCT}?` });
    await expect(dialog).toContainText(
      "It costs 597 tokens in this week's sale (746 tokens otherwise).",
    );
    await dialog.getByRole("button", { name: "Buy for 597 tokens" }).click();
    await expect(
      page.getByText(new RegExp(`You bought a ${PRODUCT} for 597 tokens`)),
    ).toBeVisible();

    await page
      .getByRole("button", { name: `Open a pack of ${PRODUCT}` })
      .click();
    const sealed = page.getByRole("button", {
      name: `Tear open the ${PRODUCT}`,
    });
    // The pack at the counter is the product's own picture: the strip that tears off, and the
    // rest of it.
    await expect(sealed.locator("[data-pack-art]")).toHaveCount(2);
    await page.screenshot({ path: testInfo.outputPath("shop-sealed.png") });
    await sealed.click();
    const board = page.getByRole("group", { name: "The pack's cards" });
    await expect(board.getByRole("button", { name: /face down/ })).toHaveCount(
      15,
    );
    await expect(board).toBeFocused();
    await page.keyboard.press("Space");
    await expect(board.getByRole("button", { name: /face down/ })).toHaveCount(
      14,
    );
    await page.screenshot({ path: testInfo.outputPath("shop-revealing.png") });
    await page.getByRole("button", { name: "Reveal all" }).click();
    const summary = page.getByRole("list", { name: "Cards in the pack" });
    await expect(summary.getByRole("listitem")).toHaveCount(15);
    await expect(
      page.getByText(/15 cards · \d+ new to your library/),
    ).toBeVisible();
    // The pack's window is the screen (v0.9.9): the page under it is not part of the picture.
    await page.screenshot({ path: testInfo.outputPath("shop-opened.png") });
    const first = summary.getByRole("listitem").first();
    // The last name in the item is the summary's; the first is the card frame's, under its image.
    const name = (await first.locator("strong").last().innerText()).trim();
    await first.getByRole("button", { name: `Details of ${name}` }).click();
    const details = page.getByRole("dialog", { name: `${name}, card details` });
    await expect(details.getByRole("heading", { level: 2 })).toContainText(
      name,
    );
    // Only the edition the pack held (v0.5.0), not every printing of the card.
    await expect(
      details.getByRole("heading", { name: "Edition (1)" }),
    ).toBeVisible();
    await details
      .getByRole("button", { name: "Close the card's details" })
      .click();

    await page.getByRole("button", { name: "Back to the shop" }).click();
    const history = page.getByRole("list", { name: "Packs you opened" });
    await expect(history.getByRole("listitem").first()).toContainText(PRODUCT);
    await expect(history.getByRole("listitem").first()).toContainText(
      "15 cards",
    );
    // A phone: nothing scrolls sideways, the opened pack's summary included.
    await page.setViewportSize({ width: 390, height: 844 });
    const fits = () =>
      page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    expect(await fits()).toBe(true);
    await history
      .getByRole("button", { name: /See its cards/ })
      .first()
      .click();
    await expect(summary.getByRole("listitem")).toHaveCount(15);
    expect(await fits()).toBe(true);
    await page.screenshot({
      path: testInfo.outputPath("shop-summary-390.png"),
    });
    expect(errors).toEqual([]);
  });

  test("the Card shop tab lists the prices and the booster data", async ({
    page,
  }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto("/#admin");
    await page.getByRole("tab", { name: /^Card shop/ }).click();
    await page
      .getByLabel("Search by name, set or code")
      .fill("zendikar rising draft");
    const prices = page.getByRole("table", { name: "Products and prices" });
    // The pack's own row, by its whole first cell: since v1.0.3 the sealed catalogue is in the
    // shop, and the search finds the Draft Booster Box and its case too.
    const row = prices.getByRole("row").filter({
      has: page.getByRole("cell", { name: `${PRODUCT} (ZNR)`, exact: true }),
    });
    // The static price beside the market value it was worked out from (v1.0.0).
    await expect(row).toContainText("746 tokens");
    await expect(row).toContainText("$4.97");
    await expect(row).toContainText("On sale");

    // The shop's one rate, and what recalculating every price at it would change: shown before
    // anything is applied, and nothing is applied here.
    const pricing = page.getByRole("region", { name: "Pricing" });
    await expect(pricing).toContainText("The rate: 150 tokens for a US dollar");
    await pricing
      .getByRole("button", { name: "Preview recalculating every price" })
      .click();
    const preview = pricing.getByRole("region", {
      name: "What recalculating would change",
    });
    await expect(preview).toContainText("already cost what the rate gives");
    await expect(
      preview.getByRole("heading", {
        name: "Recalculating at 150 tokens for a US dollar",
      }),
    ).toBeVisible();

    await row.getByRole("button", { name: `Change ${PRODUCT}` }).click();
    const editor = page.getByRole("region", {
      name: `${PRODUCT}: price and sale`,
    });
    await expect(editor).toContainText("revision 1");
    // Each field the owner's pricing scope names.
    for (const field of [
      "Product name",
      "Set code",
      "Product type",
      "Release date",
      "Current market value",
      "Pricing reference value",
      "Static token price",
      "Calculated token price at the current rate",
      "Pricing mode",
      "Last price modification",
      "Modified by",
    ])
      await expect(editor.getByText(field, { exact: true })).toBeVisible();
    await expect(
      editor.getByRole("table", { name: `${PRODUCT}: price record` }),
    ).toBeVisible();
    // A price set by hand, then worked out again at the rate: static either way, each change
    // with its reason, and the product left as the journey found it.
    const reason = editor.getByLabel("Reason (kept in the audit trail)");
    await editor.getByLabel("Static price in tokens").fill("2,500");
    await reason.fill("The shop's journey");
    await editor.getByRole("button", { name: "Save the price" }).click();
    await expect(
      page.getByText(/now costs 2,500 tokens \(set by staff\)/),
    ).toBeVisible();
    await expect(row).toContainText("2,500 tokens · set by staff");
    await reason.fill("The shop's journey, back at the rate");
    await editor
      .getByRole("button", { name: "Recalculate at 150 tokens a dollar" })
      .click();
    await expect(
      page.getByText(/now costs 746 tokens \(from its value at the rate\)/),
    ).toBeVisible();
    await expect(row).toContainText("746 tokens");
    await expect(row).not.toContainText("set by staff");
    await expect(
      page.getByRole("heading", { name: "Give packs" }),
    ).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath("shop-admin.png"),
      fullPage: true,
    });

    // A phone: the pricing panel with its preview, the editor and the list, with nothing
    // scrolling the page sideways.
    await page.setViewportSize({ width: 390, height: 844 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await expect(preview).toBeVisible();
    await expect(
      editor.getByRole("button", { name: "Save the price" }),
    ).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath("shop-admin-390.png"),
      fullPage: true,
    });
    await preview.getByRole("button", { name: /^(Close|Cancel)$/ }).click();
    await expect(preview).toHaveCount(0);
    expect(errors).toEqual([]);
  });
});
