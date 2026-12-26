import {
  test,
  expect,
  type Browser,
  type Locator,
  type Page,
} from "@playwright/test";
import {
  tableFixture,
  type FixtureName,
  type TableFixture,
} from "../src/game/table/fixtures";
import { occluded, sizeChecks } from "./helpers/checks";
import {
  openTable,
  respondingFixture,
  type TimelineEvent,
} from "./helpers/fakeTable";

// The game screen on the fake table (design §24.2): Vite's dev server with no engine and no API.
// Each table is a fixture sent over a fake game socket. The sizes are the scope's: 1280 × 720 to
// 4K, at the display scales Windows uses, with the PixiJS scene (WebGL2 on SwiftShader in CI)
// and with the plain DOM table.

const SIZES = [
  { width: 1280, height: 720, dpr: 1 },
  { width: 1280, height: 720, dpr: 1.5 },
  { width: 1366, height: 768, dpr: 1 },
  { width: 1920, height: 1080, dpr: 1 },
  { width: 1920, height: 1080, dpr: 2 },
  { width: 2560, height: 1440, dpr: 1 },
  { width: 3840, height: 2160, dpr: 1 },
] as const;

async function tablePage(
  browser: Browser,
  size: { width: number; height: number; dpr: number },
): Promise<Page> {
  const context = await browser.newContext({
    viewport: { width: size.width, height: size.height },
    deviceScaleFactor: size.dpr,
  });
  return context.newPage();
}

test.describe("the table at every size", () => {
  test.setTimeout(120_000);

  for (const size of SIZES)
    test(`fits ${size.width} × ${size.height} at ${size.dpr}×, every control in reach`, async ({
      browser,
    }, testInfo) => {
      const page = await tablePage(browser, size);
      const table = await openTable(page, { fixture: "duel" });
      await sizeChecks(page, size);
      await page.screenshot({
        path: testInfo.outputPath(
          `table-${size.width}x${size.height}@${size.dpr}.jpg`,
        ),
        quality: 80,
      });
      expect(await occluded(page)).toEqual([]);
      // The chat bar (v0.5.1) waits folded away into its diamond on the band.
      await expect(
        page.getByRole("button", { name: /^Friends and messages/ }),
      ).toBeVisible();
      await expect(
        page.getByRole("complementary", { name: "Friends and messages" }),
      ).toHaveCount(0);
      expect(await table.problems()).toEqual([]);
      await page.context().close();
    });

  for (const fixture of [
    "three",
    "four",
    "stress",
    "stack",
    "hand25",
    "giant",
  ] as FixtureName[])
    test(`draws the ${fixture} table at 1920 × 1080 with every control in reach`, async ({
      browser,
    }, testInfo) => {
      const size = { width: 1920, height: 1080, dpr: 1 };
      const page = await tablePage(browser, size);
      const table = await openTable(page, { fixture });
      await sizeChecks(page, size);
      if (fixture === "four") {
        await expect(page.getByRole("article")).toHaveCount(3);
        // The manifest's install screenshot (scripts/brand_assets.py screenshots table.png).
        await page.screenshot({ path: testInfo.outputPath("table.png") });
      }
      await page.screenshot({
        path: testInfo.outputPath(`table-${fixture}.jpg`),
        quality: 80,
      });
      expect(await occluded(page)).toEqual([]);
      expect(await table.problems()).toEqual([]);
      await page.context().close();
    });

  for (const size of [SIZES[0], SIZES[3]])
    test(`draws the plain table without WebGL at ${size.width} × ${size.height}`, async ({
      browser,
    }, testInfo) => {
      const page = await tablePage(browser, size);
      const table = await openTable(page, {
        fixture: "duel",
        settings: { painter: "dom" },
      });
      await sizeChecks(page, size, "dom");
      await expect(page.locator("canvas[data-table-canvas]")).toHaveCount(0);
      await page.screenshot({
        path: testInfo.outputPath(`table-dom-${size.width}.jpg`),
        quality: 80,
      });
      expect(await occluded(page)).toEqual([]);
      expect(await table.problems()).toEqual([]);
      await page.context().close();
    });
});

test.describe("playing on the table", () => {
  test.use({ viewport: { width: 1920, height: 1080 } });

  test("P and a card's own option answer the prompt and revision on screen", async ({
    page,
  }, testInfo) => {
    const table = await openTable(page, { fixture: "duel" });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 });
    await page.screenshot({
      path: testInfo.outputPath("table-prompt.jpg"),
      quality: 80,
    });
    const revision = table.fixture.snapshot.revision;
    const prompt = table.fixture.snapshot.prompt!;
    await page.keyboard.press("p");
    await expect.poll(() => table.commands.length).toBe(1);
    expect(table.commands[0]).toMatchObject({
      type: "submit_choice",
      prompt_id: prompt.id,
      expected_revision: revision,
      payload: {
        option_id: prompt.options.find((o) => o.action === "pass")!.id,
      },
    });
    // The same prompt again, at a new revision: a land in hand plays from the table.
    const land = prompt.options.find((o) => o.action === "play_land")!;
    table.send({ ...table.fixture.snapshot, revision: revision + 1 });
    await expect(
      page.locator(`section[data-revision="${revision + 1}"]`),
    ).toHaveCount(1);
    await page.locator(`[data-card="${land.object_id}"]`).first().click();
    await expect.poll(() => table.commands.length).toBe(2);
    expect(table.commands[1]).toMatchObject({
      prompt_id: prompt.id,
      expected_revision: revision + 1,
      payload: { option_id: land.id },
    });
    expect(await table.problems()).toEqual([]);
  });

  test("the response timer passes once at the end, and Space stops it for good", async ({
    page,
  }, testInfo) => {
    const fixture = respondingFixture();
    const table = await openTable(page, {
      fixture,
      settings: { responseTimerSeconds: 5 },
    });
    const timer = page.locator("[data-timer]");
    await expect(timer).toHaveAttribute("data-timer", "running", {
      timeout: 10_000,
    });
    await expect(
      page.getByRole("button", { name: "Stop Timer" }),
    ).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath("table-timer.jpg"),
      quality: 80,
    });
    await expect.poll(() => table.commands.length, { timeout: 9_000 }).toBe(1);
    expect(table.commands[0]).toMatchObject({
      prompt_id: "p-respond",
      expected_revision: fixture.snapshot.revision,
      payload: { option_id: "1" },
    });

    // A new spell on top is a new moment: the timer starts again, and Space stops it.
    const next = structuredClone(fixture.snapshot);
    next.revision += 1;
    next.prompt!.id = "p-respond-2";
    next.view!.stack[0].id = "fake-bolt-2";
    table.send(next);
    await expect(timer).toHaveAttribute("data-timer", "running", {
      timeout: 10_000,
    });
    await page.locator("[data-first]").focus();
    await page.keyboard.press("Space");
    await expect(timer).toHaveAttribute("data-timer", "stopped");
    await page.waitForTimeout(6_000);
    expect(table.commands).toHaveLength(1);
    expect(await table.problems()).toEqual([]);
  });

  test("drawers and the Game menu close with Escape, one per press", async ({
    page,
  }) => {
    const table = await openTable(page, { fixture: "duel" });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 });
    const log = page.getByRole("button", { name: "Game log" });
    await log.click();
    await expect(page.locator('[data-drawer="log"]')).toHaveAttribute(
      "data-open",
      "true",
    );
    await page.getByRole("button", { name: "Game menu" }).click();
    await expect(page.getByRole("group", { name: "Game menu" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("group", { name: "Game menu" })).toBeHidden();
    await page.keyboard.press("Escape");
    await expect(page.locator('[data-drawer="log"]')).not.toHaveAttribute(
      "data-open",
    );
    await expect(log).toBeFocused();
    expect(table.commands).toEqual([]);
    expect(await table.problems()).toEqual([]);
  });

  test("the timeline explains a death by its rule, shows a card, and opens at What changed? from the chip", async ({
    page,
  }) => {
    // A game's events as the API shows them to seat 0 (v1.0.0, docs/timeline.md): a Lightning
    // Bolt that cost {1} more kills the Grizzly Bears.
    const bears = { ref: "o10", name: "Grizzly Bears", owner: 1 };
    const bolt = { ref: "o2", name: "Lightning Bolt", owner: 0 };
    const at = { v: 2, epoch: 0, turn: 1, step: "precombat_main" };
    const events: TimelineEvent[] = [
      { ...at, seq: 1, type: "step", active: 0 },
      {
        ...at,
        seq: 2,
        type: "cast",
        player: 0,
        object: { ...bolt, mana_cost: "{R}" },
        cost: {
          paid: "{1}{R}",
          changes: [
            {
              how: "more",
              by: { ref: "o3", name: "Sphere of Resistance", owner: 1 },
            },
          ],
        },
      },
      { ...at, seq: 3, type: "resolve", player: 0, object: bolt },
      { ...at, seq: 4, type: "damage", target: bears, amount: 3, cause: bolt },
      {
        ...at,
        seq: 5,
        type: "zone_change",
        from: "battlefield",
        to: "graveyard",
        player: 1,
        object: { ...bears, ref: "o11", was: "o10" },
        why: "lethal_damage",
      },
    ];
    const fixture = tableFixture("duel");
    await page.setViewportSize({ width: 1366, height: 768 });
    const table = await openTable(page, { fixture, timeline: events });
    await sizeChecks(page, { width: 1366, height: 768, dpr: 1 });

    // Its own diamond, beside the log's; the log stays what it was.
    const diamond = page.getByRole("button", { name: "Timeline" });
    const drawer = page.locator('[data-drawer="timeline"]');
    await expect(page.getByRole("button", { name: "Game log" })).toBeVisible();
    await diamond.click();
    await expect(drawer).toHaveAttribute("data-open", "true");
    await expect(
      drawer.getByRole("heading", { name: "Timeline", level: 2 }),
    ).toBeVisible();
    const cast = drawer.locator('li[data-seq="2"]');
    await expect(cast).toContainText("cast Lightning Bolt for");
    await expect(cast).toContainText(
      "Its cost was raised by Sphere of Resistance.",
    );
    const died = drawer.locator('li[data-seq="5"]');
    await expect(died).toContainText("Grizzly Bears died.");
    await expect(died).toContainText(
      "It had been dealt 3 damage this turn, by Lightning Bolt.",
    );
    // The rule opens How to play in a tab of its own: the game goes on where it is.
    const rule = died.getByRole("link", {
      name: /^Rule 704\.5g, in How to play/,
    });
    await expect(rule).toHaveAttribute("href", "/#how-to-play/rules/704.5g");
    await expect(rule).toHaveAttribute("target", "_blank");
    // A card's name shows its picture under the line, by the keyboard too.
    const name = died.getByRole("button", { name: "Grizzly Bears" });
    await name.focus();
    await page.keyboard.press("Enter");
    await expect(died.locator("figure img")).toBeVisible();
    await expect(name).toHaveAttribute("aria-expanded", "true");
    // Nothing of the drawer is wider than it: no sideways scrolling at 1366 wide.
    const overflow = await drawer.evaluate((element) => {
      const list = element.querySelector('[role="region"]') as HTMLElement;
      return list.scrollWidth - list.clientWidth;
    });
    expect(overflow).toBeLessThanOrEqual(1);
    await page.keyboard.press("Escape");
    await expect(drawer).not.toHaveAttribute("data-open");
    await expect(diamond).toBeFocused();

    // A board wipe resolves: the table offers "What changed?", and opens nothing by itself.
    const wrath = { ref: "o30", name: "Wrath of God", owner: 0 };
    events.push(
      { ...at, turn: 2, seq: 6, type: "step", active: 1 },
      { ...at, turn: 2, seq: 7, type: "resolve", player: 0, object: wrath },
      ...[
        "Runeclaw Bear",
        "Savannah Lions",
        "Elvish Mystic",
        "Llanowar Elves",
      ].map((creature, index) => ({
        ...at,
        turn: 2,
        seq: 8 + index,
        type: "zone_change",
        from: "battlefield",
        to: "graveyard",
        player: 1,
        object: { ref: `o4${index}`, name: creature, owner: 1 },
        why: "destroyed",
        cause: wrath,
      })),
    );
    const wiped = structuredClone(fixture.snapshot);
    wiped.revision += 1;
    expect(wiped.view!.battlefield.length).toBeGreaterThanOrEqual(3);
    wiped.view!.battlefield = [];
    table.send(wiped);
    const chip = page.getByRole("button", { name: /^What changed\?/ });
    await expect(chip).toBeVisible({ timeout: 8000 });
    await expect(drawer).not.toHaveAttribute("data-open");
    await chip.click();
    await expect(drawer).toHaveAttribute("data-open", "true");
    const summary = drawer.locator("details[data-changed]");
    await expect(summary).toHaveAttribute("open", "");
    await expect(summary).toContainText(
      "4 permanents went to the graveyard: Runeclaw Bear, Savannah Lions, Elvish Mystic, Llanowar Elves.",
    );
    await expect(chip).toBeHidden();
    expect(table.commands).toEqual([]);
    expect(await table.problems()).toEqual([]);
  });

  test("the magnifier shows a hovered card and never takes a click", async ({
    page,
  }) => {
    const table = await openTable(page, { fixture: "duel" });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 });
    const prompt = table.fixture.snapshot.prompt!;
    const mana = prompt.options.find((o) => o.action === "activate_mana")!;
    const permanent = page.locator(`[data-card="${mana.object_id}"]`).first();
    await permanent.hover();
    await expect(page.locator("[data-magnifier]").first()).toBeVisible();
    expect(await occluded(page)).toEqual([]);
    await permanent.click();
    await expect.poll(() => table.commands.length).toBe(1);
    expect(table.commands[0]).toMatchObject({
      payload: { option_id: mana.id },
    });
  });

  test("a lost WebGL context draws the plain table until it comes back", async ({
    page,
  }) => {
    const table = await openTable(page, { fixture: "duel" });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 });
    const lost = await page.evaluate(() => {
      const canvas = document.querySelector<HTMLCanvasElement>(
        "canvas[data-table-canvas]",
      );
      const gl = (canvas?.getContext("webgl2") ??
        canvas?.getContext("webgl")) as WebGLRenderingContext | null;
      const extension = gl?.getExtension("WEBGL_lose_context");
      if (!extension) return false;
      (window as unknown as { __lose: WEBGL_lose_context }).__lose = extension;
      extension.loseContext();
      return true;
    });
    test.skip(!lost, "This browser cannot lose a WebGL context on purpose.");
    const root = page.locator("[data-screen]");
    await expect(root).toHaveAttribute("data-renderer", "dom");
    await page.keyboard.press("p");
    await expect.poll(() => table.commands.length).toBe(1);
    await page.evaluate(() =>
      (
        window as unknown as { __lose: WEBGL_lose_context }
      ).__lose.restoreContext(),
    );
    await expect(root).toHaveAttribute("data-renderer", "webgl", {
      timeout: 15_000,
    });
  });
});

// The Planeswalker portraits (v0.3.1), the real files from web/public/portraits. The three-player
// table with both opponents human: Alice allied with Rowan (in colour, hers), Bob with Ugin
// (grey, an opponent's) and Carol with "ezra", an ID shaped like the roster's with no picture, who
// keeps the sigil.
test.describe("Planeswalker portraits", () => {
  test.use({ viewport: { width: 1920, height: 1080 } });

  const PORTRAITS = { 0: "rowan", 1: "ugin", 2: "ezra" };

  function allied(): TableFixture {
    const f = tableFixture("three");
    f.summarySeats[1] = { seat: 1, player: "human", handle: "bob", deck: null };
    f.summarySeats[2] = {
      seat: 2,
      player: "human",
      handle: "carol",
      deck: null,
    };
    return f;
  }

  /** The mean colour of the screen's (2r+1)-pixel square around (x, y), and its luminance and
   * chroma: read from a screenshot, so it is what the canvas showed. */
  async function colourAt(page: Page, x: number, y: number, r = 1) {
    const png = await page.screenshot({
      clip: { x: x - r, y: y - r, width: 2 * r + 1, height: 2 * r + 1 },
    });
    const [red, green, blue] = await page.evaluate(async (base64) => {
      const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
      const bitmap = await createImageBitmap(
        new Blob([bytes], { type: "image/png" }),
      );
      const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
      const ctx = canvas.getContext("2d")!;
      ctx.drawImage(bitmap, 0, 0);
      const data = ctx.getImageData(0, 0, bitmap.width, bitmap.height).data;
      const sum = [0, 0, 0];
      for (let i = 0; i < data.length; i += 4)
        for (let c = 0; c < 3; c++) sum[c] += data[i + c];
      const n = data.length / 4;
      return sum.map((s) => s / n);
    }, png.toString("base64"));
    return {
      red,
      green,
      blue,
      luminance: 0.2126 * red + 0.7152 * green + 0.0722 * blue,
      chroma: Math.max(red, green, blue) - Math.min(red, green, blue),
    };
  }

  test("stand in the players' diamonds on the canvas: yours in colour, an opponent's grey, a missing one the sigil", async ({
    page,
  }, testInfo) => {
    const rowan = page.waitForResponse("**/portraits/rowan-256.webp");
    const ugin = page.waitForResponse("**/portraits/ugin-256.webp");
    const table = await openTable(page, {
      fixture: allied(),
      portraits: PORTRAITS,
    });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 });
    for (const response of [await rowan, await ugin]) {
      expect(response.status()).toBe(200);
      expect(response.headers()["content-type"]).toBe("image/webp");
    }
    // Each is named for screen readers apart from the player and their life.
    for (const name of ["Rowan", "Ugin", "Ezra"])
      await expect(
        page.getByRole("img", { name: `${name} portrait` }),
      ).toHaveCount(1);
    await expect(page.getByRole("img", { name: /portrait/ })).toHaveCount(3);

    // Points where a portrait rises past its frame, which a sigil never does: Rowan's red cloak
    // at your right shoulder (your diamond ◇(118,932) 96 since v1.1.2), Ugin's glowing horn above Bob's
    // (◇(880,86) 100), and the same place above Carol's (◇(1840,86) 100), which shows the stone.
    await expect
      .poll(async () => {
        const cloak = await colourAt(page, 173, 958);
        return cloak.red > 120 && cloak.red > 2.5 * cloak.green;
      })
      .toBe(true);
    await expect
      .poll(async () => {
        const horn = await colourAt(page, 917, 34);
        return horn.luminance > 120 && horn.chroma < 16;
      })
      .toBe(true);
    const stone = await colourAt(page, 1877, 34);
    expect(stone.luminance).toBeLessThan(115);
    // Ezra has no picture: Carol's diamond shows her sigil, bright at its core.
    await expect
      .poll(async () => (await colourAt(page, 1840, 86)).luminance)
      .toBeGreaterThan(100);
    await page.screenshot({
      path: testInfo.outputPath("table-portraits.jpg"),
      quality: 80,
    });
    expect(await occluded(page)).toEqual([]);
    expect(await table.problems()).toEqual([]);
  });

  test("stand in the plain table too, grey for an opponent, and a missing one keeps the sigil", async ({
    page,
  }, testInfo) => {
    const table = await openTable(page, {
      fixture: allied(),
      portraits: PORTRAITS,
      settings: { painter: "dom" },
    });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 }, "dom");
    const loaded = (name: string) =>
      page
        .getByRole("img", { name: `${name} portrait` })
        .locator("img")
        .evaluate((image: HTMLImageElement) =>
          image.complete ? image.naturalWidth : 0,
        );
    await expect.poll(() => loaded("Rowan")).toBe(256);
    await expect.poll(() => loaded("Ugin")).toBe(256);
    const rowan = page
      .getByRole("img", { name: "Rowan portrait" })
      .locator("img");
    await expect(rowan).toHaveAttribute("src", "/portraits/rowan-256.webp");
    await expect(rowan).not.toHaveAttribute("data-grey");
    const ugin = page
      .getByRole("img", { name: "Ugin portrait" })
      .locator("img");
    await expect(ugin).toHaveAttribute("data-grey", "true");
    expect(await ugin.evaluate((image) => getComputedStyle(image).filter)).toBe(
      "grayscale(1)",
    );
    // Upright in front of the frame and fitted whole: nothing clips it to the diamond.
    expect(
      await rowan.evaluate((image) => [
        getComputedStyle(image).objectFit,
        getComputedStyle(image.parentElement!).clipPath,
      ]),
    ).toEqual(["contain", "none"]);
    const ezra = page.getByRole("img", { name: "Ezra portrait" });
    await expect(ezra.locator("img")).toHaveCount(0);
    await expect(ezra.locator('svg[data-sigil="grey"]')).toHaveCount(1);
    await page.screenshot({
      path: testInfo.outputPath("table-portraits-dom.jpg"),
      quality: 80,
    });
    expect(await occluded(page)).toEqual([]);
    expect(await table.problems()).toEqual([]);
  });
});

test.describe("a human table's chat (v0.4.4)", () => {
  test.use({ viewport: { width: 1920, height: 1080 } });

  /** Whether the element at a control's centre is that control. */
  const reachable = (control: Locator) =>
    control.evaluate((element) => {
      const box = element.getBoundingClientRect();
      const hit = document.elementFromPoint(
        box.left + box.width / 2,
        box.top + box.height / 2,
      );
      return hit === element || element.contains(hit);
    });

  test("folds behind the band's diamond, counts what arrives, sends, and offers alliances on the plates", async ({
    page,
  }, testInfo) => {
    const table = await openTable(page, {
      fixture: "three",
      humans: { 1: "bob", 2: "cara" },
    });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 });
    const toggle = page.getByRole("button", { name: /^Table chat/ });
    await expect(toggle).toHaveAccessibleName("Table chat");
    expect(await reachable(toggle)).toBe(true);

    // Each other player's Alliance button sits on their plate, clear of everything drawn there.
    for (const name of ["bob", "cara"]) {
      const button = page.getByRole("button", {
        name: `Alliance with ${name}`,
      });
      await expect(button).toBeVisible();
      expect(await reachable(button)).toBe(true);
    }
    await page.getByRole("button", { name: "Alliance with bob" }).click();
    await page.getByRole("menuitem", { name: "Offer an alliance" }).click();
    await expect.poll(() => table.chat.length).toBe(1);
    expect(table.chat[0]).toEqual({
      type: "alliance",
      action: "offer",
      seat: 1,
    });
    await expect(page.getByText("Offer sent")).toBeVisible();

    table.say(2, "Good luck, both of you");
    await expect(toggle).toHaveAccessibleName("Table chat, 1 unread");
    await expect(page.locator("[data-announcer]")).toHaveText(
      "cara: Good luck, both of you",
    );
    await page.screenshot({
      path: testInfo.outputPath("table-chat-folded.jpg"),
      quality: 80,
    });

    await toggle.click();
    await expect(page.locator('[data-drawer="chat"]')).toHaveAttribute(
      "data-open",
      "true",
    );
    await expect(toggle).toHaveAccessibleName("Table chat");
    const box = page.getByRole("textbox", { name: "Message to the table" });
    await expect(box).toBeFocused();
    // P and F typed in the box are letters, not a pass or full screen.
    await box.pressSequentially("Pass the salt, Frank");
    await box.press("Enter");
    await expect.poll(() => table.chat.length).toBe(2);
    expect(table.chat[1]).toMatchObject({
      type: "chat",
      channel: "table",
      text: "Pass the salt, Frank",
    });
    const list = page.getByRole("list", { name: "Messages to the table" });
    await expect(list).toContainText("You: Pass the salt, Frank");
    await expect(list.locator('[data-status="pending"]')).toHaveCount(0);
    await page.getByRole("button", { name: "Good game!" }).click();
    await expect(list).toContainText("You: Good game!");
    await expect(page.getByRole("region", { name: "Alliances" })).toContainText(
      "You offered bob an alliance.",
    );
    await page.screenshot({
      path: testInfo.outputPath("table-chat-open.jpg"),
      quality: 80,
    });

    // Escape folds it again, back to its diamond.
    await page.keyboard.press("Escape");
    await expect(page.locator('[data-drawer="chat"]')).not.toHaveAttribute(
      "data-open",
    );
    await expect(toggle).toBeFocused();
    expect(table.commands).toEqual([]);
    expect(await occluded(page)).toEqual([]);
    expect(await table.problems()).toEqual([]);
  });
});

// Two-Headed Giant at the table (v0.5.1): four humans in two teams, Alice's view. Her teammate
// bram's hand lies face up under his board (810.5); cara's and dave's are counts only.
test.describe("Two-Headed Giant at the table (v0.5.1)", () => {
  const HUMANS = { 1: "bram", 2: "cara", 3: "dave" };

  /** A copy of a snapshot one revision on, changed by `change`. */
  function after(
    snapshot: TableFixture["snapshot"],
    change: (view: NonNullable<TableFixture["snapshot"]["view"]>) => void,
  ): TableFixture["snapshot"] {
    const next = structuredClone(snapshot);
    next.revision += 1;
    change(next.view!);
    return next;
  }

  for (const [painter, size] of [
    ["webgl", { width: 1280, height: 720, dpr: 1 }],
    ["dom", { width: 1920, height: 1080, dpr: 1 }],
  ] as const)
    test(`shows the teammate's hand face up by their board, never to be played (${painter}, ${size.width} × ${size.height})`, async ({
      browser,
    }, testInfo) => {
      const page = await tablePage(browser, size);
      const table = await openTable(page, {
        fixture: "giant",
        humans: HUMANS,
        settings: { painter: painter === "dom" ? "dom" : "auto" },
      });
      await sizeChecks(page, size, painter);

      // The teams: bram is Alice's teammate, at the left; cara and dave the other team.
      const mate = page.getByRole("article", {
        name: "bram, seat 2, your teammate",
      });
      await expect(mate.getByText("Teammate", { exact: true })).toBeVisible();
      for (const name of ["cara, seat 3", "dave, seat 4"]) {
        const other = page.getByRole("article", {
          name: `${name}, the other team`,
        });
        await expect(other.getByText("Other team")).toBeVisible();
        await expect(other.getByText("7 team poison")).toBeVisible();
        await expect(other.getByRole("group", { name: /hand/ })).toHaveCount(0);
      }
      await expect(
        page.getByRole("img", { name: "24 team life" }).first(),
      ).toBeAttached();

      // bram's six cards, each a named button, painted face up, none offered.
      const hand = mate.getByRole("group", { name: "bram's hand" });
      const cards = hand.getByRole("button");
      await expect(cards).toHaveCount(6);
      await expect(cards.first()).toHaveAccessibleName(
        "Lightning Bolt, Instant",
      );
      await expect(page.locator('[data-role="teammate-hand"]')).toHaveCount(6);
      await expect(
        page.locator('[data-role="teammate-hand"][data-actionable]'),
      ).toHaveCount(0);
      if (painter === "dom")
        for (const card of await cards.all())
          await expect(card.locator("img")).toHaveCount(1);
      expect(await occluded(page)).toEqual([]);

      // Hovering one magnifies it, saying whose hand it is in.
      const guide = cards.nth(2);
      await expect(guide).toHaveAccessibleName(/^Goblin Guide/);
      await guide.hover();
      const magnifier = page.locator("[data-magnifier]").first();
      await expect(magnifier).toBeVisible();
      await expect(magnifier).toContainText("Goblin Guide");
      await expect(magnifier).toContainText("In bram’s hand");
      await page.screenshot({
        path: testInfo.outputPath(`table-giant-${painter}-${size.width}.jpg`),
        quality: 80,
      });

      // The keyboard reaches them as one zone: the arrow keys move along it.
      await page.keyboard.press("Shift");
      await cards.first().focus();
      await page.keyboard.press("ArrowRight");
      await expect(cards.nth(1)).toBeFocused();
      await expect(magnifier).toContainText("Mountain");

      // Pressing one shows its details and plays nothing.
      await cards.first().click();
      const zoom = page.getByRole("dialog", { name: /Lightning Bolt/ });
      await expect(zoom).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(zoom).toBeHidden();

      // bram draws a Swamp and plays his Mountain: the fan follows.
      const swamp = {
        id: "g-swamp",
        hidden: false,
        name: "Swamp",
        mana_cost: null,
        type_line: "Basic Land — Swamp",
        power: null,
        toughness: null,
        rules: ["({T}: Add {B}.)"],
      };
      const mountain = table.fixture.snapshot.view!.opponents[0].hand![1];
      table.send(
        after(table.fixture.snapshot, (view) => {
          const bram = view.opponents[0];
          bram.hand = [
            ...bram.hand!.filter((card) => card.id !== mountain.id),
            swamp,
          ];
          bram.library_count -= 1;
          view.battlefield.push({
            id: mountain.id,
            controller_seat: 1,
            owner_seat: 1,
            card: mountain,
            tapped: false,
            summoning_sick: false,
            damage: 0,
            counters: {},
            attacking: false,
            blocking: false,
            attached_to: null,
          });
        }),
      );
      await expect(hand.getByRole("button", { name: /^Swamp/ })).toHaveCount(1);
      await expect(hand.getByRole("button", { name: /^Mountain/ })).toHaveCount(
        0,
      );
      await expect(cards).toHaveCount(6);
      await expect(
        mate
          .getByRole("group", { name: "bram's battlefield: lands" })
          .getByRole("button", { name: /^Mountain/ }),
      ).toHaveCount(4);
      expect(await occluded(page)).toEqual([]);
      expect(table.commands).toEqual([]);
      expect(await table.problems()).toEqual([]);
      await page.context().close();
    });

  test("says whose turn it is by team, and names the winning team", async ({
    browser,
  }) => {
    const size = { width: 1920, height: 1080, dpr: 1 };
    const page = await tablePage(browser, size);
    const table = await openTable(page, { fixture: "giant", humans: HUMANS });
    await sizeChecks(page, size);
    const turn = page.locator("p[aria-live]").first();
    await expect(turn).toContainText("Turn 7 · Your turn");
    // bram holds the team's turn: it is Alice's too.
    let snapshot = after(table.fixture.snapshot, (view) => {
      view.turn = 8;
      view.active_seat = 1;
    });
    table.send(snapshot);
    await expect(turn).toContainText("Turn 8 · Your team’s turn");
    snapshot = after(snapshot, (view) => {
      view.turn = 9;
      view.active_seat = 2;
    });
    table.send(snapshot);
    await expect(turn).toContainText("Turn 9 · Other team’s turn");
    // The whole line shows: while connected the status chip's place is the line's too.
    expect(
      await turn
        .locator("span")
        .first()
        .evaluate((element) => element.scrollWidth <= element.clientWidth),
    ).toBe(true);
    table.send({
      ...after(snapshot, () => undefined),
      status: "finished",
      prompt: null,
      result: {
        kind: "completed",
        winner_seat: 0,
        winner_seats: [0, 1],
        draw: false,
        conceded_seats: [],
        turns: 9,
        error: null,
      },
    });
    await expect(
      page
        .getByRole("dialog", { name: "Victory" })
        .getByText("You and bram won in 9 turns."),
    ).toBeVisible();
    expect(await table.problems()).toEqual([]);
    await page.context().close();
  });

  test("keeps the turn line whole for SysOp seated at a human table, with every diamond on the band", async ({
    browser,
  }) => {
    const size = SIZES[0];
    const page = await tablePage(browser, size);
    const table = await openTable(page, {
      fixture: { ...tableFixture("giant"), sysop: true },
      humans: HUMANS,
    });
    await sizeChecks(page, size);
    // The inspection, the table chat and the chat bar's diamond all take a slot on the band.
    for (const name of [/^Inspection$/, /^Table chat/, /^Friends and messages/])
      await expect(page.getByRole("button", { name })).toBeVisible();
    table.send(
      after(table.fixture.snapshot, (view) => {
        view.turn = 12;
        view.active_seat = 2;
      }),
    );
    const turn = page.locator("p[aria-live]").first();
    await expect(turn).toContainText("Turn 12 · Other team’s turn");
    const line = turn.locator("span").first();
    await expect
      .poll(() =>
        line.evaluate((element) => element.scrollWidth <= element.clientWidth),
      )
      .toBe(true);
    expect(await occluded(page)).toEqual([]);
    expect(await table.problems()).toEqual([]);
    await page.context().close();
  });

  test("numbers each team for SysOp observing, who sees the watched seat's teammate's hand", async ({
    browser,
  }, testInfo) => {
    const size = { width: 1920, height: 1080, dpr: 1 };
    const page = await tablePage(browser, size);
    const table = await openTable(page, { fixture: "giantSysop" });
    await sizeChecks(page, size);
    await expect(page.locator("p[aria-live]").first()).toContainText(
      "Turn 7 · Team 1’s turn",
    );
    for (const [name, team] of [
      ["Bot 2, seat 2, team 1", "Team 1"],
      ["Bot 3, seat 3, team 2", "Team 2"],
      ["Bot 4, seat 4, team 2", "Team 2"],
    ])
      await expect(
        page.getByRole("article", { name }).getByText(team, { exact: true }),
      ).toBeVisible();
    await expect(
      page
        .getByRole("article", { name: "Bot 2, seat 2, team 1" })
        .getByRole("group", { name: "Bot 2's hand" })
        .getByRole("button"),
    ).toHaveCount(6);
    await page.screenshot({
      path: testInfo.outputPath("table-giant-sysop.jpg"),
      quality: 80,
    });
    table.send({
      ...after(table.fixture.snapshot, () => undefined),
      status: "finished",
      prompt: null,
      result: {
        kind: "completed",
        winner_seat: 2,
        winner_seats: [2, 3],
        draw: false,
        conceded_seats: [],
        turns: 9,
        error: null,
      },
    });
    await expect(
      page
        .getByRole("dialog", { name: "Game over" })
        .getByText("Team 2 won in 9 turns: Bot 3 and Bot 4."),
    ).toBeVisible();
    expect(table.commands).toEqual([]);
    expect(await table.problems()).toEqual([]);
    await page.context().close();
  });
});

// Turn control (rule 723, v0.5.1): Alice controls bob's turn 8 (Mindslaver). bob's hand lies face
// up by his board, hers to play while the control lasts, and his decisions come to her prompt
// column marked as his; bob's own table says who controls his turn.
test.describe("turn control at the table (v0.5.1)", () => {
  const BOB = { 1: "bob" };

  for (const [painter, size] of [
    ["webgl", { width: 1280, height: 720, dpr: 1 }],
    ["dom", { width: 1920, height: 1080, dpr: 1 }],
  ] as const)
    test(`plays bob's turn from his hand and her prompt column (${painter}, ${size.width} × ${size.height})`, async ({
      browser,
    }, testInfo) => {
      const page = await tablePage(browser, size);
      const table = await openTable(page, {
        fixture: "controlling",
        humans: BOB,
        settings: { painter: painter === "dom" ? "dom" : "auto" },
      });
      await sizeChecks(page, size, painter);
      await expect(page.locator("p[aria-live]").first()).toContainText(
        "Turn 8 · You control bob’s turn",
      );

      // bob's plate says it; his four cards are named buttons by his board, two of them offered.
      const bob = page.getByRole("article", {
        name: "bob, seat 2, whose turn you control",
      });
      await expect(bob.getByText("Controlled by you")).toBeVisible();
      const hand = bob.getByRole("group", { name: "bob's hand" });
      const cards = hand.getByRole("button");
      await expect(cards).toHaveCount(4);
      await expect(
        page.locator('[data-role="teammate-hand"][data-actionable]'),
      ).toHaveCount(2);
      await expect(
        hand.getByRole("button", { name: /^Brainstorm/ }),
      ).toHaveAccessibleName(/Options: /);
      if (painter === "dom")
        for (const card of await cards.all())
          await expect(card.locator("img")).toHaveCount(1);

      // His decision is in her prompt column, marked as his.
      const column = page.locator("section[data-prompt]");
      await expect(
        column.getByRole("heading", { level: 2, name: /^Priority for bob/ }),
      ).toBeVisible();
      await expect(
        column.getByText(
          "You make this choice for bob: you control bob’s turn.",
        ),
      ).toBeVisible();
      await page.screenshot({
        path: testInfo.outputPath(
          `table-controlling-${painter}-${size.width}.jpg`,
        ),
        quality: 80,
      });
      expect(await occluded(page)).toEqual([]);

      // Pressing bob's Island plays it for him: the answer is the prompt's own option.
      const prompt = table.fixture.snapshot.prompt!;
      const land = prompt.options.find((o) => o.action === "play_land")!;
      await hand.getByRole("button", { name: /^Island/ }).click();
      await expect.poll(() => table.commands.length).toBe(1);
      expect(table.commands[0]).toMatchObject({
        type: "submit_choice",
        prompt_id: prompt.id,
        expected_revision: table.fixture.snapshot.revision,
        payload: { option_id: land.id },
      });

      // The control ends with the turn: bob's hand goes back to a count, and the plate's pill goes.
      const ended = structuredClone(table.fixture.snapshot);
      ended.revision += 1;
      ended.prompt = null;
      ended.status = "waiting";
      const bobView = ended.view!.opponents[0];
      bobView.controlled_by = null;
      bobView.hand = null;
      ended.view!.turn = 9;
      ended.view!.active_seat = 0;
      ended.view!.priority_seat = 1;
      table.send(ended);
      await expect(page.locator("p[aria-live]").first()).toContainText(
        "Turn 9 · Your turn",
      );
      const after = page.getByRole("article", { name: "bob, seat 2" });
      await expect(
        after.getByRole("group", { name: "bob's hand" }),
      ).toHaveCount(0);
      await expect(after.getByText("Controlled by you")).toHaveCount(0);
      await expect(page.locator('[data-role="teammate-hand"]')).toHaveCount(0);
      expect(await occluded(page)).toEqual([]);
      expect(await table.problems()).toEqual([]);
      await page.context().close();
    });

  test("tells the controlled player who makes their choices", async ({
    browser,
  }, testInfo) => {
    const size = { width: 1920, height: 1080, dpr: 1 };
    const page = await tablePage(browser, size);
    const table = await openTable(page, { fixture: "controlled", humans: BOB });
    await sizeChecks(page, size);
    await expect(page.locator("p[aria-live]").first()).toContainText(
      "Turn 8 · bob controls your turn",
    );
    await expect(page.getByText("Controlled by bob")).toBeVisible();
    await expect(
      page
        .locator(
          "section[data-prompt], section[aria-labelledby='prompt-title']",
        )
        .first()
        .getByRole("status"),
    ).toContainText(
      "bob controls your turn and makes your choices while the control lasts.",
    );
    // Her own hand is hers to see, as ever; bob's is not shown to her.
    await expect(
      page.getByRole("group", { name: "Your hand" }).getByRole("button"),
    ).toHaveCount(3);
    await expect(page.locator('[data-role="teammate-hand"]')).toHaveCount(0);
    await page.screenshot({
      path: testInfo.outputPath("table-controlled.jpg"),
      quality: 80,
    });
    expect(table.commands).toEqual([]);
    expect(await table.problems()).toEqual([]);
    await page.context().close();
  });
});

test.describe("the chat bar at the table (v0.5.1)", () => {
  const ADA = "00000000-0000-4000-8000-0000000000a1";
  const ada = {
    id: ADA,
    handle: "ada",
    alliance: "jaya",
    avatar: "moon",
    tier: { id: "silver", name: "Silver", wins: 3 },
    presence: {
      state: "online",
      game_kind: null,
      game_format: null,
      appears_offline: false,
    },
    friendship: "friends",
  };
  const hello = {
    id: "00000000-0000-4000-9000-000000000001",
    sender_id: ADA,
    body: "Good luck out there!",
    created_at: "2026-10-23T10:00:00Z",
    client_id: "00000000-0000-4000-a000-000000000001",
  };

  /** The friends list and Ada's conversation, as the API would answer them. */
  async function friends(page: Page) {
    await page.route(/\/api\/v1\/(friends|conversations)(\/|$|\?)/, (route) => {
      const { pathname } = new URL(route.request().url());
      if (pathname === "/api/v1/friends")
        return route.fulfill({
          json: { friends: [ada], incoming: [], outgoing: [] },
        });
      if (pathname === "/api/v1/conversations")
        return route.fulfill({
          json: {
            conversations: [
              { player: ada, friends: true, last_message: hello, unread: 0 },
            ],
            unread: 0,
          },
        });
      if (pathname.endsWith("/read"))
        return route.fulfill({ json: { unread: 0 } });
      return route.fulfill({
        json: {
          player: ada,
          friends: true,
          messages: [hello],
          next: null,
          unread: 0,
        },
      });
    });
  }

  /** Whether the element at a control's centre is that control. */
  const reachable = (control: Locator) =>
    control.evaluate((element) => {
      const box = element.getBoundingClientRect();
      const hit = document.elementFromPoint(
        box.left + box.width / 2,
        box.top + box.height / 2,
      );
      return hit === element || element.contains(hit);
    });

  for (const size of [SIZES[0], SIZES[3]])
    test(`folds away into the band at ${size.width} × ${size.height}, comes out on demand, and keeps its keys`, async ({
      browser,
    }, testInfo) => {
      const page = await tablePage(browser, size);
      await friends(page);
      const table = await openTable(page, { fixture: "duel" });
      await sizeChecks(page, size);
      const diamond = page.getByRole("button", {
        name: /^Friends and messages/,
      });
      expect(await reachable(diamond)).toBe(true);
      await expect(diamond).toHaveAttribute("aria-expanded", "false");
      expect(await occluded(page)).toEqual([]);

      // Brought out: the bar floats over the table's lower right, with focus in it.
      await diamond.click();
      const bar = page.getByRole("complementary", {
        name: "Friends and messages",
      });
      await expect(bar).toBeVisible();
      await expect(diamond).toHaveAttribute("aria-expanded", "true");
      const list = bar.getByRole("button", { name: /^Friends/ });
      await expect(list).toBeFocused();
      await list.click();
      await bar.getByRole("button", { name: /^Chat with ada/ }).click();
      const ada = bar.getByRole("region", { name: "Chat with ada" });
      const box = ada.getByLabel("Write to ada");
      await expect(box).toBeFocused();
      await expect(
        ada.getByRole("list", { name: "Messages with ada" }),
      ).toContainText("Good luck out there!");
      // A message's Report dialog keeps its own Escape: it closes, and the bar stays out, with
      // the table in reach behind it.
      await ada
        .getByRole("button", { name: "More about the message from ada" })
        .click();
      await ada.getByRole("button", { name: "Report" }).click();
      const report = page.getByRole("dialog", { name: "Report a message" });
      await expect(report).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(report).toBeHidden();
      await expect(bar).toBeVisible();
      await expect(diamond).toHaveAttribute("aria-expanded", "true");
      expect(await reachable(diamond)).toBe(true);
      // It stays below the band, and nothing in it leaves the game.
      const band = (await diamond.boundingBox())!;
      for (const part of [ada, bar.getByRole("region", { name: "Friends" })])
        expect((await part.boundingBox())!.y).toBeGreaterThanOrEqual(
          band.y + band.height,
        );
      await expect(bar.getByRole("link")).toHaveCount(0);
      // P, F, T and Space typed in it are letters: no pass, no full screen, no timer.
      await box.pressSequentially("Pass the salt, Frank, then tap");
      await expect(box).toHaveValue("Pass the salt, Frank, then tap");
      expect(table.commands).toEqual([]);
      expect(
        await page.evaluate(() => document.fullscreenElement === null),
      ).toBe(true);
      await page.screenshot({
        path: testInfo.outputPath(`chatbar-table-${size.width}.png`),
      });

      // Escape puts it away, back to the diamond, and the table is clear again; brought out
      // again, what was being written is still there.
      await box.press("Escape");
      await expect(bar).toHaveCount(0);
      await expect(diamond).toBeFocused();
      await expect(diamond).toHaveAttribute("aria-expanded", "false");
      expect(await occluded(page)).toEqual([]);
      await diamond.click();
      await expect(box).toHaveValue("Pass the salt, Frank, then tap");
      await diamond.click();
      await expect(bar).toHaveCount(0);
      expect(await table.problems()).toEqual([]);
      await page.context().close();
    });
});

test.describe("a library a card shows the top of (v0.9.14)", () => {
  test("is a button on the table that lists the card, which may be cast from there", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    const table = await openTable(page, { fixture: "library-top" });
    const library = page.getByRole("button", {
      name: /^Library \d+, 1 shown$/,
    });
    await expect(library).toBeVisible();
    await expect(library).toHaveAttribute("data-actionable");
    // The prompt column leaves the card to the library.
    await expect(page.getByText("Looking at: Top of your library")).toHaveCount(
      0,
    );
    await library.click();
    await expect(
      page.getByRole("heading", { name: "Your library" }),
    ).toBeVisible();
    await expect(page.getByText(/^1 card shown, of \d+$/)).toBeVisible();
    await expect(
      page
        .getByRole("group", { name: "Your library" })
        .getByRole("button", { name: /Serra Angel/ }),
    ).toBeVisible();
    expect(await table.problems()).toEqual([]);
  });
});

test.describe("several attackers at once, on the table (v1.0.0)", () => {
  // The three-player fixture declares attackers with goblins in a pile. As the engine sends
  // them, every creature the prompt offers is named.
  function declaring(): TableFixture {
    const fixture = tableFixture("three");
    const names = new Map(
      fixture.snapshot.view!.battlefield.map((permanent) => [
        permanent.id,
        permanent.card.name,
      ]),
    );
    for (const option of fixture.snapshot.prompt!.options)
      if (option.object_id) option.label = names.get(option.object_id) ?? null;
    return fixture;
  }

  for (const painter of ["auto", "dom"] as const)
    test(`a pile has its own button, aimed at the defender chosen first, by pointer and by keyboard (${painter === "dom" ? "the plain table" : "the scene"})`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({ width: 1920, height: 1080 });
      const table = await openTable(page, {
        fixture: declaring(),
        settings: { painter },
      });
      await sizeChecks(
        page,
        { width: 1920, height: 1080, dpr: 1 },
        painter === "dom" ? "dom" : undefined,
      );
      const goblins = table.fixture.snapshot
        .prompt!.options.filter(
          (option) =>
            option.action === "toggle_attacker" &&
            !option.selected &&
            option.label === "Goblin Token",
        )
        .map((option) => option.object_id);
      expect(goblins.length).toBeGreaterThan(1);
      // The pile's own button, where the pile stands: drawn by the DOM in both painters.
      const pile = page.locator("[data-pile-batch] button");
      await expect(pile).toHaveCount(1);
      await expect(pile).toHaveAccessibleName(
        `Attack with all ${goblins.length} Goblin Token`,
      );
      await expect(pile).toBeVisible();
      await expect(pile).toHaveText(`Attack with all ${goblins.length}`);
      // Two players may be attacked: one is chosen first, on their plate.
      await page
        .getByRole("button", { name: /Aim several attackers at Bot 3$/ })
        .click();
      await expect(
        page.locator('[data-seat="2"]').getByText("Defender"),
      ).toBeVisible();
      await expect(pile).toHaveAccessibleName(
        `Attack Bot 3 with all ${goblins.length} Goblin Token`,
      );
      // The prompt column says the same, and its chooser is a radio group for the keyboard.
      const chooser = page.getByRole("radiogroup", {
        name: "Aim several attackers at",
      });
      await expect(chooser.getByRole("radio", { name: "Bot 3" })).toBeChecked();
      await chooser.getByRole("radio", { name: "Bot 2" }).focus();
      await page.keyboard.press("Enter");
      await expect(
        page.locator('[data-seat="1"]').getByText("Defender"),
      ).toBeVisible();
      await expect(pile).toHaveText(`Attack Bot 2 with all ${goblins.length}`);
      await page.screenshot({
        path: testInfo.outputPath(`pile-batch-${painter}.jpg`),
        quality: 85,
      });
      // By the keyboard: the pile's button is an ordinary one.
      await pile.focus();
      await page.keyboard.press("Enter");
      await expect.poll(() => table.commands.length).toBe(1);
      expect(table.commands[0]).toMatchObject({
        type: "submit_choice",
        prompt_id: table.fixture.snapshot.prompt!.id,
        payload: { batch: { objects: goblins, then: { seat: 1 } } },
      });
      // Nothing was confirmed for the player: Done is still theirs to press.
      await expect(page.locator('[data-action="done"]').first()).toBeVisible();
      expect(await table.problems()).toEqual([]);
    });
});

test.describe("one answer for the rest of a group (v1.0.0)", () => {
  // Three like triggers ask their target one after another: the first asks, and two more wait
  // (the engine says so: prompt.repeat).
  function asking(): TableFixture {
    const fixture = tableFixture("three");
    fixture.snapshot.prompt = {
      id: "0b7d2f6e-5a0c-4f0e-9d53-7c1f0c2a9e11",
      kind: "choose_target",
      message: "Select any target",
      detail: null,
      options: [
        {
          id: "1",
          action: "choose",
          label: "Bot 2",
          object_id: null,
          seat: 1,
          selected: false,
        },
        {
          id: "2",
          action: "choose",
          label: "Bot 3",
          object_id: null,
          seat: 2,
          selected: false,
        },
      ],
      amounts: null,
      piles: null,
      xmage_query: null,
      repeat: { more: 2 },
    };
    return fixture;
  }

  for (const painter of ["auto", "dom"] as const)
    test(`the box above a prompt's choices, ticked by keyboard, sends the answer for the rest too (${painter === "dom" ? "the plain table" : "the scene"})`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({ width: 1920, height: 1080 });
      const table = await openTable(page, {
        fixture: asking(),
        settings: { painter },
      });
      const column = page.locator("[data-prompt]");
      const box = column.getByRole("checkbox", {
        name: "The same target for the other 2",
      });
      await expect(box).toBeVisible();
      await expect(box).not.toBeChecked();
      // What it does and when it ends is read with it.
      await expect(box).toHaveAccessibleDescription(
        /gives your answer again each time it asks this same question/,
      );
      await box.focus();
      await page.keyboard.press("Space");
      await expect(box).toBeChecked();
      // The box and its words fit the prompt column.
      const fits = await column
        .locator("[data-repeat]")
        .evaluate((node) => node.scrollWidth <= node.clientWidth + 1);
      expect(fits).toBe(true);
      await page.screenshot({
        path: testInfo.outputPath(`repeat-${painter}.jpg`),
        quality: 85,
      });
      await column.getByRole("button", { name: /Bot 3/ }).first().click();
      await expect.poll(() => table.commands.length).toBe(1);
      expect(table.commands[0]).toMatchObject({
        type: "submit_choice",
        prompt_id: table.fixture.snapshot.prompt!.id,
        payload: { repeat: { option_id: "2" } },
      });
      expect(await table.problems()).toEqual([]);
    });
});

test.describe("the choices keep their place (v1.1.2)", () => {
  // The owner's report of 2026-12-19: paying a spell from his mana pool, the cost's line went from
  // two lines to one, the choices slid up under his resting pointer, and the next press
  // sacrificed his Black Lotus. And his word of 2026-12-20 (v1.1.4), after a spell of 39 paid
  // from the pool took far too long: nothing may slow the presses down, and nothing highlights.
  type Snapshot = TableFixture["snapshot"];
  const option = (id: string, action: string, label: string | null) => ({
    id,
    action,
    label,
    object_id: null,
    seat: null,
    selected: false,
  });
  /** The pool's choice as the engine words it: it reads differently after every press. */
  const pool = (left: number) =>
    option(`pool${left}`, "use_pool", `${left} black mana in pool`);
  const SOURCES = [
    option("s1", "tap_source", "Swamp"),
    option("lotus", "tap_source", "Black Lotus"),
    option("x", "cancel", null),
  ];
  const paying = (
    base: Snapshot,
    id: string,
    revision: number,
    message: string,
    options: typeof SOURCES,
  ): Snapshot =>
    ({
      ...base,
      revision,
      status: "your_prompt",
      prompt: {
        id,
        kind: "pay_mana",
        message,
        detail: null,
        options,
        amounts: null,
        piles: null,
        xmage_query: null,
      },
    }) as Snapshot;
  /** What is highlighted on the page. */
  const highlighted = (page: Page) =>
    page.evaluate(() => String(window.getSelection() ?? ""));

  test("a payment's first choice never moves up, and every press is taken at once", async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 1920, height: 1080 });
    const fixture = tableFixture("duel");
    const base = fixture.snapshot;
    const POOL = 6;
    const cost = (left: number) =>
      left === POOL
        ? "Pay {4}{B}{B} for Peer into the Abyss, cast from your hand"
        : `Pay {${left}}`;
    fixture.snapshot = paying(base, `p${POOL}`, base.revision, cost(POOL), [
      pool(POOL),
      ...SOURCES,
    ]);
    const table = await openTable(page, { fixture });
    await sizeChecks(page, { width: 1920, height: 1080, dpr: 1 });
    const column = page.locator("[data-column]");
    const choice = (id: string) => column.locator(`[data-option="${id}"]`);
    const top = async (id: string) => (await choice(id).boundingBox())!.y;
    const question = () =>
      column
        .locator("#prompt-message")
        .evaluate((line) => (line as HTMLElement).offsetHeight);

    // The column is 316 units of the stage's 1,080, and ends above your portrait and mana pool.
    expect(await column.boundingBox()).toEqual({
      x: 16,
      y: 540,
      width: 444,
      height: 316,
    });
    const box = (await choice(`pool${POOL}`).boundingBox())!;
    const first = box.y;
    const lines = await question();
    await page.screenshot({
      path: testInfo.outputPath("payment-two-lines.jpg"),
      quality: 85,
    });

    // A choice that is ever kept from the pointer, however briefly, is noted as it is drawn.
    await page.evaluate(() => {
      const kept: string[] = [];
      (window as unknown as { __kept: string[] }).__kept = kept;
      const look = () => {
        for (const control of document.querySelectorAll<HTMLElement>(
          "[data-column] [data-option]:not(:disabled)",
        ))
          if (
            control.dataset.settling ||
            getComputedStyle(control).pointerEvents === "none"
          )
            kept.push(control.dataset.option ?? "");
      };
      new MutationObserver(look).observe(
        document.querySelector("[data-column]")!,
        { subtree: true, childList: true, attributes: true },
      );
    });
    const kept = () =>
      page.evaluate(() => (window as unknown as { __kept: string[] }).__kept);

    // The pointer goes to the pool's choice once and never moves again: every press after the
    // first is made where it rests, the moment the next question is drawn.
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    await page.mouse.move(x, y);
    const sent: string[] = [];
    for (let left = POOL; left >= 1; left -= 1) {
      await page.mouse.down();
      await page.mouse.up();
      sent.push(`pool${left}`);
      await expect.poll(() => table.commands.length).toBe(sent.length);
      const next = left - 1;
      table.send(
        paying(
          base,
          `p${next}`,
          base.revision + sent.length,
          cost(Math.max(next, 1)),
          next > 0 ? [pool(next), ...SOURCES] : SOURCES,
        ),
      );
      await expect(page.locator(`[data-prompt='p${next}']`)).toHaveCount(1);
      // The cost is on one line now, and what is asked next is where the first choice was.
      expect(await question()).toBeLessThan(lines);
      const under = next > 0 ? `pool${next}` : "s1";
      expect(Math.abs((await top(under)) - first)).toBeLessThanOrEqual(1);
      await expect(choice(under)).toBeEnabled();
    }
    await page.screenshot({
      path: testInfo.outputPath("payment-one-line.jpg"),
      quality: 85,
    });
    // The pool is spent and the list has closed up: the Swamp is under the pointer, and is
    // tapped by the very next press.
    await page.mouse.down();
    await page.mouse.up();
    sent.push("s1");
    await expect.poll(() => table.commands.length).toBe(sent.length);
    expect(table.commands.map((command) => command.payload)).toEqual(
      sent.map((option_id) => ({ option_id })),
    );
    expect(await kept()).toEqual([]);
    expect(await highlighted(page)).toBe("");
    expect(await occluded(page)).toEqual([]);
    expect(await table.problems()).toEqual([]);
  });

  test("nothing on the table highlights, by quick presses or by a drag (v1.1.4)", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1920, height: 1080 });
    const fixture = tableFixture("duel");
    const base = fixture.snapshot;
    fixture.snapshot = paying(base, "a", base.revision, "Pay {1}", [
      pool(1),
      ...SOURCES,
    ]);
    const table = await openTable(page, { fixture });
    const column = page.locator("[data-column]");
    const centre = async (locator: Locator) => {
      const box = (await locator.boundingBox())!;
      return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    };
    // The question, its heading and a group's title: words that are no control at all.
    for (const words of [
      column.locator("#prompt-message"),
      column.locator("#prompt-title"),
      column.getByRole("heading", { name: "Mana", exact: true }),
    ]) {
      const at = await centre(words);
      await page.mouse.click(at.x, at.y, { clickCount: 2 });
      expect(await highlighted(page)).toBe("");
      await page.mouse.click(at.x, at.y, { clickCount: 3 });
      expect(await highlighted(page)).toBe("");
    }
    // A drag from the question down across the choices.
    const from = await centre(column.locator("#prompt-message"));
    const to = await centre(column.locator('[data-option="lotus"]'));
    await page.mouse.move(from.x - 60, from.y);
    await page.mouse.down();
    await page.mouse.move(to.x, to.y, { steps: 8 });
    await page.mouse.up();
    expect(await highlighted(page)).toBe("");
    // Select all.
    await page.keyboard.press("ControlOrMeta+a");
    expect(await highlighted(page)).toBe("");
    expect(table.commands).toHaveLength(0);
    // And three quick presses on a choice itself, as in the owner's screenshot. Each press that
    // finds the choice ready answers it (the fake table says yes at once and asks nothing new),
    // so one to three answers go out, all of them the pool's; none of them highlights its words.
    const choice = await centre(column.locator('[data-option="pool1"]'));
    await page.mouse.click(choice.x, choice.y, { clickCount: 3 });
    await expect.poll(() => table.commands.length).toBeGreaterThan(0);
    expect(await highlighted(page)).toBe("");
    expect(
      table.commands.every(
        (command) =>
          (command.payload as { option_id?: string }).option_id === "pool1",
      ),
    ).toBe(true);
    expect(await table.problems()).toEqual([]);
  });
});

test.describe("a bot's Thinking (v1.1.5)", () => {
  // The owner's word of 2026-12-24, with a picture of King's Table where the badge lay over a
  // bot's portrait: "in the middle of the player block in the blank space underneath 'Can attack'
  // and above the mana, centered and larger".
  for (const painter of ["auto", "dom"] as const)
    test(`stands between the pills and the lands, in the middle of the block (${painter})`, async ({
      browser,
    }, testInfo) => {
      const size = { width: 1920, height: 1080, dpr: 1 };
      const page = await tablePage(browser, size);
      const fixture = tableFixture("kings");
      fixture.snapshot.prompt = null;
      fixture.snapshot.status = "waiting";
      fixture.snapshot.view!.priority_seat = 3;
      const table = await openTable(page, { fixture, settings: { painter } });
      await sizeChecks(page, size, painter === "dom" ? "dom" : "webgl");
      const block = page.getByRole("article").filter({
        has: page.locator('[data-seat="3"]'),
      });
      const badge = block.locator('[data-thinking="block"] > span');
      await expect(badge).toBeVisible();
      // Its place, not its way in: the badge grows a little as it comes.
      await badge.evaluate((node) =>
        Promise.all(
          node.parentElement!.getAnimations().map((each) => each.finished),
        ),
      );
      const box = (await badge.boundingBox())!;
      const pill = (await block.getByText("Can attack").boundingBox())!;
      const lands = await block
        .locator("button[data-card]")
        .evaluateAll((nodes) =>
          Math.min(...nodes.map((node) => node.getBoundingClientRect().top)),
        );
      // The first of five columns of 384: its middle is 192.
      expect(Math.abs(box.x + box.width / 2 - 192)).toBeLessThan(1);
      expect(box.y).toBeGreaterThanOrEqual(pill.y + pill.height);
      expect(box.y + box.height).toBeLessThanOrEqual(lands);
      // It was 19 tall over the portrait.
      expect(box.height).toBeGreaterThan(34);
      // The word is drawn once (v1.1.6): what the plate holds for a screen reader is a point.
      const drawn = await block.getByText("Thinking").evaluateAll(
        (nodes) =>
          nodes.filter((node) => {
            const { width, height } = node.getBoundingClientRect();
            return width > 1 && height > 1;
          }).length,
      );
      expect(drawn).toBe(1);
      await page.screenshot({
        path: testInfo.outputPath(`thinking-${painter}.jpg`),
        quality: 85,
      });
      // It takes no press from what is under it, and goes with the bot's priority.
      expect(await occluded(page)).toEqual([]);
      const passed = structuredClone(table.fixture.snapshot);
      passed.revision += 1;
      passed.view!.priority_seat = 4;
      table.send(passed);
      await expect(badge).toHaveCount(0);
      await expect(
        page.locator('[data-seat="4"] [data-thinking="block"]'),
      ).toHaveCount(1);
      expect(await table.problems()).toEqual([]);
      await page.context().close();
    });
});
