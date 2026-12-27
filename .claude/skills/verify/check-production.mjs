// Smoke test for the live site. Compares it with the log on origin/main, so
// run `git fetch origin` first. No credentials needed.
import { execFileSync } from "node:child_process";

const SITE = "https://claude-pulse.chatbot.tw";
const OLD_SITE = "https://clementtang.github.io/claude-pulse/";
const LOCALE_PATHS = ["/", "/zh-TW/", "/zh-CN/", "/ja/", "/ko/"];
const TIMEOUT_MS = 20_000;
const FEED_ITEMS = 50;
const HOME_WINDOW_DAYS = 14;
const DAY_MS = 86_400_000;

let failures = 0;

async function check(label, run) {
  try {
    console.log(`PASS ${label}: ${await run()}`);
  } catch (error) {
    failures += 1;
    console.log(`FAIL ${label}: ${error.message}`);
  }
}

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

const load = (url) => fetch(url, { signal: AbortSignal.timeout(TIMEOUT_MS) });

async function loadText(path) {
  const response = await load(SITE + path);
  expect(response.ok, `${path} returned HTTP ${response.status}`);
  return response.text();
}

const decode = (html) => html.replaceAll("&amp;", "&").replaceAll("&#38;", "&");

function newestEntry() {
  const log = execFileSync("git", ["show", "origin/main:claude_pulse_log.md"], {
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  });
  const rows = log
    .split("\n")
    .filter((line) => /^\| 20\d\d-/.test(line))
    .map((line) => {
      const cells = line.split(/(?<!\\)\|/).map((cell) => cell.trim());
      return { at: `${cells[1]}T${cells[2]}`, date: cells[1], url: cells[6] };
    });
  expect(rows.length > 0, "no entries found in the log");
  return rows.reduce((newest, row) => (row.at > newest.at ? row : newest));
}

const newest = newestEntry();
const homes = new Map();

await check("five languages", async () => {
  for (const path of LOCALE_PATHS) {
    const html = await loadText(path);
    const locale = path.replaceAll("/", "") || "en";
    expect(
      html.includes(`data-locale="${locale}"`),
      `${path} is not the ${locale} page`,
    );
    expect(html.includes('<article class="card"'), `${path} has no entries`);
    homes.set(path, html);
  }
  return LOCALE_PATHS.join(" ");
});

await check("newest entry is live", async () => {
  const age = Date.now() - Date.parse(`${newest.date}T00:00:00Z`);
  expect(
    age < HOME_WINDOW_DAYS * DAY_MS,
    `the newest entry is from ${newest.date}; the pipeline may have stopped`,
  );
  for (const [path, html] of homes) {
    expect(decode(html).includes(newest.url), `${path} lacks ${newest.url}`);
  }
  expect(homes.size === LOCALE_PATHS.length, "not every language loaded");
  return `${newest.date} ${newest.url}`;
});

await check("page scripts", async () => {
  const scripts = new Set(
    [...homes.values()].flatMap((html) =>
      [...html.matchAll(/src="(\/_astro\/[^"]+\.js)"/g)].map((m) => m[1]),
    ),
  );
  expect(scripts.size > 0, "no script found in the pages");
  for (const script of scripts) await loadText(script);
  return `${scripts.size} files`;
});

await check("archive", async () => {
  const home = homes.get("/zh-TW/") ?? "";
  const share = home.match(/data-share-path="([^"#]+)#([^"]+)"/);
  expect(share, "no archive link on the home page");
  const [, path, anchor] = share;
  expect(
    (await loadText(path)).includes(`id="${anchor}"`),
    `${path} lacks #${anchor}`,
  );
  await loadText(path.replace(/w\d\/$/, ""));
  return `${path}#${anchor}`;
});

await check("RSS", async () => {
  const items = (await loadText("/feed.xml")).match(/<item>/g)?.length ?? 0;
  expect(items === FEED_ITEMS, `expected ${FEED_ITEMS} items, got ${items}`);
  return `${items} items`;
});

await check("sitemap", async () => {
  const index = await loadText("/sitemap-index.xml");
  const maps = [...index.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]);
  expect(maps.length > 0, "the sitemap index is empty");
  const pages = (await loadText(new URL(maps[0]).pathname)).match(/<loc>/g);
  expect(pages?.length > 0, "the sitemap has no pages");
  return `${pages.length} pages`;
});

await check("unknown page", async () => {
  const response = await load(`${SITE}/verify-missing-page/`);
  expect(response.status === 404, `expected 404, got ${response.status}`);
  return "HTTP 404";
});

await check("old address redirects", async () => {
  const response = await load(OLD_SITE);
  expect(response.ok, `HTTP ${response.status}`);
  expect(
    (await response.text()).includes(`url=${SITE}/`),
    "the page does not point to the new site",
  );
  return OLD_SITE;
});

console.log(failures === 0 ? "All checks passed" : `${failures} check(s) failed`);
process.exitCode = failures === 0 ? 0 : 1;
