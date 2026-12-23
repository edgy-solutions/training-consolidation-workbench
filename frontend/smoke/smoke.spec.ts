// Smoke test for a trial install: read-only, no model call, no ingest. See README.md beside this file.
//
// Every request the page makes to the api goes through a guard first. The guard lets through a GET
// to a route on the read list below, or a POST the api lists as read-only, and refuses everything
// else. So the smoke test cannot change stored data, even on a build that has the fault it looks
// for. A refused write fails the test; a refused read is listed in the report.
import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';
import { API_PATH, FakeApi } from '../e2e/fake-api';
import type { FakeNode } from '../e2e/fake-api';
import { PROJECT, SEC, workshopOutline } from '../e2e/world';

const FAKE = process.env.SMOKE_FAKE === '1';
const PROJECT_ID = FAKE ? PROJECT : process.env.SMOKE_PROJECT_ID?.trim();

// GET routes the page may call during the smoke test. Each reads stored data and calls no model.
// Not here, on purpose: /search/concepts (a vector search) and every route that is not a GET.
const READS: RegExp[] = [
    /^\/healthz$/,
    /^\/draft\/(list|structure\/[^/]+|concepts\/[^/]+|reviewers\/[^/]+)$/,
    /^\/synthesis\/preview\/[^/]+$/,
    /^\/source\/(tree|filters|resolve-image-url|formula\.png)$/,
    /^\/source\/(slide|embedded-images|fixture-asset|graph\/concept)\/[^/]+$/,
    /^\/source\/course\/[^/]+\/(slides|sections)$/,
    /^\/(templates\/list|render\/templates|settings\/deck-template\/enabled)$/,
    /^\/alignment\/(review-access|proposals)$/,
];

// POST routes the api itself lists as read-only (READ_ONLY_POSTS in src/workbench/main.py): they
// look up and presign source images, or work out pages from the plans in the request, and store nothing. The page sends them when a project opens.
// Not here, on purpose: /source/search, the other read-only POST, is a vector search.
const READ_POSTS: RegExp[] = [
    /^\/source\/(embedded-images-for-slides|resolve-image-urls)$/,
    /^\/draft\/paginate$/, // the pages some plans would make (in READ_ONLY_POSTS); the cards ask it for their capacity line
];

// A markdown table: a row of cells, then a delimiter row.
const TABLE = /^\s*\|.*\|\s*$\n^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/m;

/** The api address the page uses, as the install's runtime config gives it. */
async function apiBase(page: Page): Promise<string> {
    if (FAKE) return new URL(API_PATH, test.info().project.use.baseURL).toString();
    const res = await page.request.get('/config.js');
    expect(res.ok(), 'the install serves /config.js').toBe(true);
    const m = (await res.text()).match(/["']?VITE_API_URL["']?\s*:\s*["']([^"']+)["']/);
    expect(m, 'the runtime config names VITE_API_URL').not.toBeNull();
    return m![1].replace(/\/+$/, '');
}

/** The project the fake mode opens: one section holds a table, the parking lot is as the generator stores it. */
function fakeWorld(): FakeNode[] {
    const nodes = workshopOutline();
    const wheels = nodes.find(n => n.id === SEC.wheels)!;
    wheels.content_markdown = 'Tools for the job.\n\n| Tool | Use |\n| --- | --- |\n| Spoke key | Tension |\n';
    wheels.status = 'complete';
    const park = nodes.find(n => n.id === SEC.park)!;
    Object.assign(park, { title: '⚠️ Unassigned / For Review', status: 'suggestion', is_suggestion: true,
        suggested_source_ids: [...park.source_refs] });
    return nodes;
}

test('A: the install answers and serves the 0.1.17 UI (no login)', async ({ page }) => {
    await test.step('the UI bundle has the table block added in 0.1.17', async () => {
        const html = await (await page.request.get('/')).text();
        const scripts = [...html.matchAll(/<script[^>]+src="([^"]+\.js)"/g)].map(m => m[1]);
        expect(scripts.length, 'index.html loads a script').toBeGreaterThan(0);
        let found = false;
        for (const src of scripts) found ||= (await (await page.request.get(src)).text()).includes('data-md-table');
        expect(found, 'the bundle contains the 0.1.17 table block (data-md-table)').toBe(true);
    });
    if (FAKE) return; // the fake api lives inside the page; the health route is checked against an install only
    await test.step('the api answers its health route', async () => {
        const res = await page.request.get(`${await apiBase(page)}/healthz`);
        expect(res.status()).toBe(200);
        expect(await res.json()).toEqual({ status: 'ok' });
    });
});

test('B: opening a project writes nothing and shows what 0.1.15 to 0.1.17 fixed (log in when asked)', async ({ page }) => {
    expect(PROJECT_ID, 'set SMOKE_PROJECT_ID to the id of the project to open (see README.md)').toBeTruthy();
    const base = await apiBase(page);
    const basePath = new URL(base).pathname.replace(/\/+$/, '');
    const writes: string[] = [];
    const readsRefused: string[] = [];

    let fake: FakeApi | null = null;
    if (FAKE) {
        fake = new FakeApi();
        fake.nodes = fakeWorld();
        await fake.install(page);
    }
    // Registered after the fake, so it sees each request first.
    await page.route(`${base}/**`, route => {
        const req = route.request();
        const path = new URL(req.url()).pathname.slice(basePath.length);
        if (req.method() === 'GET' && READS.some(r => r.test(path))) return route.fallback();
        if (req.method() === 'POST' && READ_POSTS.some(r => r.test(path))) return route.fallback();
        (req.method() === 'GET' ? readsRefused : writes).push(`${req.method()} ${path}`);
        return route.abort('blockedbyclient');
    });
    // Open the named project. With no project remembered, the page would look for one and create
    // one if none matched; the guard would refuse that, but the smoke test should not start it.
    const origin = new URL(test.info().project.use.baseURL!).origin;
    await page.addInitScript(([id, appOrigin]) => {
        if (window.location.origin !== appOrigin) return;
        localStorage.setItem('workbench-storage', JSON.stringify({ state: { discipline: '', projectId: id }, version: 1 }));
    }, [PROJECT_ID!, origin] as const);

    let nodes: Array<FakeNode & { content_markdown?: string | null; slide_plans?: { stored: boolean } | null }> = [];
    await test.step('the project opens', async () => {
        const opened = page.waitForResponse(
            r => r.request().method() === 'GET' && r.url().endsWith(`/draft/structure/${PROJECT_ID}`),
            { timeout: test.info().timeout - 30_000 });
        await page.goto('/');
        if (!FAKE) console.log('Log in in the browser window if it asks. The smoke test waits for the project to open.');
        const res = await opened;
        expect(res.status(), 'the api returned the project').toBe(200);
        nodes = await res.json();
        await expect(page.getByRole('heading', { name: 'Consolidated Outline' })).toBeVisible();
        expect(nodes.length, 'the project has sections').toBeGreaterThan(0);
    });

    await test.step('opening the project writes nothing (fixed in 0.1.17)', async () => {
        await page.waitForTimeout(4_000); // the editor saved about a second after loading; give it time
        expect.soft(writes, 'writes the page tried while only opening the project').toEqual([]);
    });

    await test.step('a section saved before slide plans opens as one card, and nothing is written (0.1.18)', async () => {
        const old = nodes.filter(n => n.content_markdown && n.slide_plans && !n.slide_plans.stored);
        if (!old.length) {
            test.info().annotations.push({ type: 'not checked', description: 'no section without stored slide plans holds text (or the api is older than 0.1.18)' });
            return;
        }
        for (const n of old) {
            await expect.soft(page.locator(`#section-${n.id}`).getByTestId('slide-card'), `section "${n.title}" opens as one card`).toHaveCount(1);
        }
        await page.waitForTimeout(2_000); // a save would come about a second after loading
        expect.soft(writes.filter(w => /\/draft\/node\/(content|slides)$/.test(w)), 'writes of section text while opening').toEqual([]);
    });

    await test.step('each section whose text holds a table shows a table (fixed in 0.1.17)', async () => {
        const withTable = nodes.filter(n => n.content_markdown && TABLE.test(n.content_markdown));
        if (!withTable.length) {
            test.info().annotations.push({ type: 'not checked', description: 'no section of this project holds a table' });
            return;
        }
        for (const n of withTable) {
            const cell = page.locator(`#section-${n.id}`).locator('table').locator('td, th').first();
            await expect.soft(cell, `section "${n.title}" shows its table`).toBeVisible();
        }
    });

    await test.step('the parking lot is drawn as the parking lot (fixed in 0.1.15)', async () => {
        const park = nodes.find(n => n.is_unassigned || n.title?.includes('Unassigned / For Review'));
        if (!park) {
            test.info().annotations.push({ type: 'not checked', description: 'this project has no parking lot' });
            return;
        }
        const sec = page.locator(`#section-${park.id}`);
        await expect.soft(sec.getByText('Parking Lot', { exact: true })).toBeVisible();
        await expect.soft(sec.getByText('AI Suggestion', { exact: true })).toHaveCount(0);
    });

    await test.step('the api reports why a synthesis failed (fixed in 0.1.17)', async () => {
        const target = nodes.find(n => n.parent_id) ?? nodes[0];
        // Asked from inside the page, so the login stays in the browser. Only the status and the
        // names of the fields come back.
        const got = await page.evaluate(async ([b, id]) => {
            const key = Object.keys(sessionStorage).find(k => k.startsWith('oidc.user:'));
            const token = key ? JSON.parse(sessionStorage.getItem(key) ?? '{}').access_token : null;
            const r = await fetch(`${b}/synthesis/preview/${id}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
            return { status: r.status, fields: r.ok ? Object.keys(await r.json()) : [] };
        }, [base, target.id] as const);
        expect.soft(got.status, 'the preview answered').toBe(200);
        expect.soft(got.fields, 'the preview has the failure reason field').toContain('error');
    });

    await test.step('no write was tried during the whole run', async () => {
        expect(writes, 'writes the page tried').toEqual([]);
        if (readsRefused.length) {
            test.info().annotations.push({ type: 'reads refused', description: [...new Set(readsRefused)].join(', ') });
        }
        if (fake) expect(fake.unknown, 'requests the fake api does not know').toEqual([]);
    });
});
