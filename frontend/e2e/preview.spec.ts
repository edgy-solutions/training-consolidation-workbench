// The inspector's preview draws pages, as the api's one pagination makes them (GET /draft/pages, POST /draft/paginate).
// The fake answers from pages-golden.json, which scripts/e2e_pages_golden.py writes from the real pagination.
import { readFileSync } from 'node:fs';
import type { Page } from '@playwright/test';
import { test, expect, openApp, section, PROJECT, SEC, previewOutline } from './world';
import type { FakeApi, FakePlan } from './fake-api';
import { joinedMarkdown } from './fake-api';

interface GoldenPage { page_id: string; title: string; slide_type: string; continued: boolean; role: string; figure: string | null }
test.beforeEach(({ fake }) => { fake.nodes = previewOutline(); }); // the preview world: the outline plus the sections' texts

const GOLDEN = JSON.parse(readFileSync(new URL('./pages-golden.json', import.meta.url), 'utf8'));
const WORLD: { sections: Record<string, GoldenPage[]>; deck: GoldenPage[] } = GOLDEN.projects[PROJECT];
const CASES: Record<string, { plans: FakePlan[] }> = JSON.parse(readFileSync(new URL('./pages-cases.json', import.meta.url), 'utf8'));

const WHEELS = 'Truing a Wheel';
const cards = (page: Page) => section(page, SEC.wheels).getByTestId('slide-card');
const inspector = (page: Page, id: string) => page.locator(`[data-testid=preview-section][data-section-id=${id}]`);
const frames = (page: Page, id: string) => inspector(page, id).getByTestId('page-frame');
const slidePuts = (fake: FakeApi) => fake.callsTo('PUT', '/draft/node/slides').length;

/** Opens the inspector's spatial preview from a section's "View Spatial Preview" button. */
async function openPreview(page: Page, id: string = SEC.wheels) {
    await section(page, id).getByRole('button', { name: /View Spatial Preview/ }).click();
    await expect(page.getByText('Spatial Slide Preview')).toBeVisible();
}

function storePlans(fake: FakeApi, plans: FakePlan[], rev = 1) {
    const node = fake.node(SEC.wheels);
    node.slide_plans_stored = { rev, plans };
    node.content_markdown = joinedMarkdown(node.title, plans);
    node.status = 'complete';
}

/** Errors the page raised: an unrenderable frame would show up here. */
function pageErrors(page: Page) {
    const errors: string[] = [];
    page.on('pageerror', e => errors.push(e.message));
    return errors;
}

test('Q1: for the untouched world, the frames are the api\'s pages for each section: count, order, id, title, type, continued', async ({ page, fake }) => {
    await openApp(page);
    await openPreview(page);
    let total = 0;
    for (const [id, pages] of Object.entries(WORLD.sections)) {
        total += pages.length;
        // the preview lists the sections that have pages, each under its own header
        await expect(frames(page, id)).toHaveCount(pages.length);
        const got = await frames(page, id).evaluateAll(els => els.map(e => ({
            page_id: e.getAttribute('data-page-id'),
            slide_type: e.getAttribute('data-slide-type'),
            title: e.querySelector('[data-testid=page-title]')?.textContent,
            continued: !!e.querySelector('[data-testid=continued]'),
        })));
        expect(got, `frames of ${id}`).toEqual(pages.map(p => ({ page_id: p.page_id, slide_type: p.slide_type, title: p.title, continued: p.continued })));
    }
    await expect(page.getByTestId('page-frame')).toHaveCount(total);
    expect(fake.callsTo('GET', `/draft/pages/${PROJECT}`).length).toBeGreaterThan(0);
});

test('Q2: typing in a card until it overflows shows a second frame for the section, marked continued', async ({ page, fake }) => {
    const wheelFive = CASES['wheel-five'].plans[0];
    const node = fake.node(SEC.wheels);
    node.content_markdown = wheelFive.content_markdown;
    node.status = 'complete';
    await openApp(page);
    await openPreview(page);
    await expect(frames(page, SEC.wheels)).toHaveCount(1);
    await expect(inspector(page, SEC.wheels).getByTestId('continued')).toHaveCount(0);

    await cards(page).getByText('Spin and check again').click();
    await page.keyboard.press('End');
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => r(null))));
    await page.keyboard.press('Enter');
    await page.keyboard.type('Repeat for the next spoke');

    // After the pause the frames are those of the plans on screen, before they are saved.
    await expect(frames(page, SEC.wheels)).toHaveCount(2);
    await expect(frames(page, SEC.wheels).nth(0).getByTestId('continued')).toHaveCount(0);
    await expect(frames(page, SEC.wheels).nth(1).getByTestId('continued')).toBeVisible();
    await expect(frames(page, SEC.wheels).nth(1).getByTestId('page-title')).toHaveText(`${WHEELS} (cont.)`);
    // and they stay once the save lands and the saved pages are read
    await expect.poll(() => slidePuts(fake), { timeout: 5_000 }).toBe(1);
    await page.waitForTimeout(1_500);
    await expect(frames(page, SEC.wheels)).toHaveCount(2);
    await expect(inspector(page, SEC.wheels).getByTestId('continued')).toHaveCount(1);
});

test('Q3: changing a card\'s type changes its frame\'s type', async ({ page, fake }) => {
    await openApp(page);
    await openPreview(page);
    await expect(frames(page, SEC.wheels).first()).toHaveAttribute('data-slide-type', 'documentary');

    await cards(page).getByLabel('Slide type').selectOption('split');

    await expect(frames(page, SEC.wheels).first()).toHaveAttribute('data-slide-type', 'split');
    await expect.poll(() => slidePuts(fake), { timeout: 5_000 }).toBe(1);
    await page.waitForTimeout(1_500);
    await expect(frames(page, SEC.wheels).first()).toHaveAttribute('data-slide-type', 'split');
    await expect(frames(page, SEC.wheels)).toHaveCount(1);
});

const TYPES = ['documentary', 'split', 'grid', 'hero', 'content_caption', 'table', 'blank'];

test('Q4: each of the seven slide types draws a frame, with no figure', async ({ page, fake }) => {
    const errors = pageErrors(page);
    storePlans(fake, CASES['seven-types'].plans);
    await openApp(page);
    await openPreview(page);
    const wheels = frames(page, SEC.wheels);
    await expect(wheels).toHaveCount(7);
    expect(await wheels.evaluateAll(els => els.map(e => e.getAttribute('data-slide-type')))).toEqual(TYPES);
    for (const [i, t] of TYPES.entries()) {
        const f = wheels.nth(i);
        await expect(f.getByTestId('page-title')).toHaveText(`A ${t} slide`);
        await expect(f.getByTestId('page-figure')).toHaveCount(0);
    }
    await expect(wheels.nth(0).getByText('Keep tools clean')).toBeVisible();
    await expect(wheels.nth(1).getByText('Text on the left')).toBeVisible();
    await expect(wheels.nth(1).getByText('Right column empty')).toBeVisible();
    await expect(wheels.nth(2).getByText('Slot 4')).toBeVisible();
    await expect(wheels.nth(3).getByText('Ride safely')).toBeVisible();
    await expect(wheels.nth(4).getByTestId('caption')).toHaveText('A caption for the figure');
    await expect(wheels.nth(5).locator('table th')).toHaveText(['Tool', 'Use']);
    await expect(wheels.nth(5).locator('table td')).toHaveText(['Spoke key', 'Tension']);
    await expect(wheels.nth(6).getByText('Plain words only')).toBeVisible();
    await expect(wheels.nth(6).locator('h1')).toHaveCount(0); // blank: no title band
    expect(errors).toEqual([]);
});

test('Q5: each of the seven slide types draws its figure, in the place its layout gives it', async ({ page, fake }) => {
    const errors = pageErrors(page);
    storePlans(fake, CASES['seven-types-figures'].plans);
    await openApp(page);
    await openPreview(page);
    const wheels = frames(page, SEC.wheels);
    await expect(wheels).toHaveCount(7);
    for (const i of TYPES.keys()) await expect(wheels.nth(i).getByTestId('page-figure')).toHaveCount(1);
    // the figure's image id, as the api paginated it, is what a frame without a signed link shows
    await expect(wheels.nth(0).getByTestId('page-figure')).toHaveText('24ea01202009--figure-1.png');
    // grid: the one figure is in the first slot
    await expect(wheels.nth(2).locator('[data-testid=page-figure]').locator('xpath=..')).toContainText('24ea01202009--figure-1.png');
    await expect(wheels.nth(2).getByText('Slot 1')).toHaveCount(0);
    await expect(wheels.nth(2).getByText('Slot 2')).toBeVisible();
    // content_caption: figure above, text beneath
    const fig = await wheels.nth(4).getByTestId('page-figure').boundingBox();
    const cap = await wheels.nth(4).getByTestId('caption').boundingBox();
    expect(fig!.y).toBeLessThan(cap!.y);
    expect(errors).toEqual([]);
});

test('Q6: the course view lists the deck\'s pages in order, with title, role, type and the body', async ({ page, fake }) => {
    await openApp(page);
    await openPreview(page);
    await page.getByRole('button', { name: 'Course', exact: true }).click();
    const rows = page.getByTestId('deck-page');
    await expect(rows).toHaveCount(WORLD.deck.length);
    const got = await rows.evaluateAll(els => els.map(e => ({
        page_id: e.getAttribute('data-page-id'),
        title: e.querySelector('[data-testid=deck-page-title]')?.textContent,
        role: e.querySelector('[data-testid=deck-page-role]')?.textContent,
        continued: !!e.querySelector('[data-testid=deck-page-continued]'),
    })));
    expect(got).toEqual(WORLD.deck.map(p => ({ page_id: p.page_id, title: p.title, role: p.role, continued: p.continued })));
    await expect(page.getByTestId('course-problems')).toHaveCount(0);
    await expect(rows.filter({ hasText: 'Check the rim for wobble' }).first()).toBeVisible();
    expect(fake.callsTo('GET', `/draft/pages/${PROJECT}`).length).toBeGreaterThan(0);
});

test('Q7: when the api has no deck, the course view lists the section pages and says why in one muted line', async ({ page, fake }) => {
    storePlans(fake, CASES['seven-types'].plans);
    await openApp(page);
    await openPreview(page);
    await page.getByRole('button', { name: 'Course', exact: true }).click();
    await expect(page.getByTestId('course-problems')).toHaveText('e2e fake: deck pages only for the untouched world');
    const rows = page.getByTestId('deck-page');
    // every leaf section's pages: the four untouched sections have one each, besides the wheels' seven
    await expect(rows).toHaveCount(4 + 7);
    await expect(rows.nth(0)).toBeVisible();
    expect(await rows.evaluateAll(els => els.filter(e => e.getAttribute('data-page-id')?.startsWith('t-')).length)).toBe(7);
});

test('Q8: opening the project writes nothing, and pages are fetched with GET', async ({ page, fake }) => {
    await openApp(page);
    await expect.poll(() => fake.callsTo('GET', '/draft/pages/').length).toBeGreaterThan(0);
    await page.waitForTimeout(2_500);
    const readOnlyPosts = new Set(['/draft/paginate', '/source/embedded-images-for-slides', '/source/resolve-image-urls']);
    const writes = fake.calls.filter(c => c.method !== 'GET' && !readOnlyPosts.has(c.path)).map(c => `${c.method} ${c.path}`);
    expect(writes).toEqual([]);
    expect(fake.calls.filter(c => c.path.startsWith('/draft/pages')).every(c => c.method === 'GET')).toBe(true);
});

test('Q9: a refused GET /draft/pages leaves the preview without pages and shows no banner', async ({ page, fake, alerts }) => {
    fake.failNext('GET', `/draft/pages/${PROJECT}`);
    await openApp(page);
    await expect.poll(() => fake.callsTo('GET', '/draft/pages/').length).toBe(1);
    await openPreview(page);
    await expect(inspector(page, SEC.wheels).getByText('(No pages yet)')).toBeVisible();
    await expect(page.getByTestId('page-frame')).toHaveCount(0);
    await expect(page.getByRole('alert')).toHaveCount(0);
    expect(alerts).toEqual([]);
});

test('Q10: a card edit that changes the page count shows in the inspector before the save lands', async ({ page, fake }) => {
    const wheelFive = CASES['wheel-five'].plans[0];
    const node = fake.node(SEC.wheels);
    node.content_markdown = wheelFive.content_markdown;
    node.status = 'complete';
    fake.delayNext('PUT', '/draft/node/slides', 6_000); // the save does not land while the test looks
    await openApp(page);
    await openPreview(page);
    await expect(frames(page, SEC.wheels)).toHaveCount(1);

    await cards(page).getByText('Spin and check again').click();
    await page.keyboard.press('End');
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => r(null))));
    await page.keyboard.press('Enter');
    await page.keyboard.type('Repeat for the next spoke');

    // Only the re-pagination of the plans on screen can say two: the stored plans still make one page.
    await expect(frames(page, SEC.wheels)).toHaveCount(2, { timeout: 2_500 });
    await expect(frames(page, SEC.wheels).nth(1).getByTestId('continued')).toBeVisible();
    expect(fake.node(SEC.wheels).slide_plans_stored).toBeUndefined();
});

test('Q11: the inspector lists a section by its pages, not by its saved text', async ({ page, fake }) => {
    const plan = (id: string): FakePlan => ({
        id: `${id}/1`, title: TITLE_OF[id], slide_type: 'documentary', content_markdown: 'Page text.', source_slide_ids: [], origin: 'edited',
    });
    const TITLE_OF: Record<string, string> = { [SEC.intro]: 'Welcome to the Workshop', [SEC.safety]: 'Sharp Tools and Hot Ovens' };
    // saved text but no pages
    const noPages = fake.node(SEC.safety);
    noPages.content_markdown = 'Saved text with no pages.';
    noPages.status = 'complete';
    noPages.slide_plans_stored = { rev: 1, plans: [] };
    // pages but no saved text
    const noText = fake.node(SEC.intro);
    noText.content_markdown = '';
    noText.status = 'complete';
    noText.slide_plans_stored = { rev: 1, plans: [plan(SEC.intro)] };
    await openApp(page);
    await openPreview(page); // the wheels section is the one open
    await expect(frames(page, SEC.intro)).toHaveCount(1);
    await expect(inspector(page, SEC.intro)).toBeVisible();
    await expect(inspector(page, SEC.safety)).toHaveCount(0);
    await expect(inspector(page, SEC.wheels)).toBeVisible();
});
