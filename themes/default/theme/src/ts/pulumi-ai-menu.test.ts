// Unit tests for the "Explore with Neo" menu, run against jsdom.

import * as assert from "assert";
import { test } from "node:test";

const { JSDOM } = require("jsdom");

const PROMPT = "Explain the resource aws.s3/bucket.Bucket (v2). Provide a detailed overview.";
const PROMPT_URL = "https://app.pulumi.com/neo?prompt=Explain+the+resource+aws.s3%2Fbucket.Bucket+%28v2%29.+Provide+a+detailed+overview.&prefer_signup=true";

function load(modulePath: string) {
    delete require.cache[require.resolve(modulePath)];
    require(modulePath);
}

async function mount() {
    const dom = new JSDOM(
        `<!doctype html><body>
            <div data-component="pulumi-ai-menu">
                <button type="button" data-role="trigger" aria-expanded="false">Explore with Neo</button>
                <div role="menu" data-role="dropdown" hidden>
                    <a data-neo-prompt="${PROMPT}" target="_blank" rel="noopener" role="menuitem">Explain</a>
                </div>
            </div>
        </body>`,
        { url: "https://www.pulumi.com/registry/packages/aws/" },
    );
    const win = dom.window;
    const tracked: any[] = [];
    win.analytics = { track: (name: string, data: any) => tracked.push({ name, data }) };

    const g: any = globalThis;
    g.window = win;
    g.document = win.document;

    const loaded = new Promise(resolve => win.addEventListener("load", resolve));
    load("./tracking");
    load("./pulumi-ai-menu");
    await loaded;

    return {
        win,
        tracked,
        trigger: win.document.querySelector("button"),
        dropdown: win.document.querySelector('[role="menu"]'),
        item: win.document.querySelector('[role="menuitem"]'),
    };
}

test("a menu link has no href until the menu opens", async () => {
    const { trigger, dropdown, item } = await mount();
    assert.ok(!item.hasAttribute("href"));

    trigger.click();
    assert.ok(!dropdown.hasAttribute("hidden"));
    assert.strictEqual(item.getAttribute("href"), PROMPT_URL);
});

test("ArrowDown opens the menu and focuses the first link", async () => {
    const { win, trigger, item } = await mount();
    trigger.focus();
    trigger.dispatchEvent(new win.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));

    assert.strictEqual(win.document.activeElement, item);
    assert.strictEqual(item.getAttribute("href"), PROMPT_URL);
});

test("Escape closes the menu and returns focus to the trigger", async () => {
    const { win, trigger, dropdown, item } = await mount();
    trigger.focus();
    trigger.click();
    item.dispatchEvent(new win.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));

    assert.ok(dropdown.hasAttribute("hidden"));
    assert.strictEqual(win.document.activeElement, trigger);
});

test("a click on a menu link tracks the full URL", async () => {
    const { win, tracked, trigger, item } = await mount();
    trigger.click();
    item.addEventListener("click", (event: Event) => event.preventDefault());
    item.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));

    assert.strictEqual(tracked.length, 1);
    assert.strictEqual(tracked[0].name, "link-click");
    assert.strictEqual(tracked[0].data.destinationPath, PROMPT_URL);
    const path = PROMPT_URL.replace("https://", "").split("/").join("-");
    assert.strictEqual(tracked[0].data.element_id, `registry-packages-aws-${path}-0`);
});
