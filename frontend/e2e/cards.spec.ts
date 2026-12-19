// A section's slides as cards: opening, splitting, merging, adding, deleting, ordering, typing, and saving them.
import { readFileSync } from 'node:fs';
import { test, expect, openApp, section, SEC } from './world';
import type { FakeApi, FakePlan } from './fake-api';
import { joinedMarkdown } from './fake-api';

const LONG: FakePlan = JSON.parse(readFileSync(new URL('./pages-cases.json', import.meta.url), 'utf8'))['long-wheel'].plans[0];

const WHEELS = 'Truing a Wheel';

const plan = (n: number, text: string, extra: Partial<FakePlan> = {}): FakePlan => ({
    id: `pl${n}`, title: `Part ${n}`, slide_type: 'documentary', content_markdown: text,
    source_slide_ids: ['bike_p3', 'bike_p4'], origin: 'edited', ...extra,
});

/** Gives the wheels section these stored plans, with the text they join to. */
function storePlans(fake: FakeApi, plans: FakePlan[], rev = 1) {
    const node = fake.node(SEC.wheels);
    node.slide_plans_stored = { rev, plans };
    node.content_markdown = joinedMarkdown(node.title, plans);
    node.status = 'complete';
}

const cards = (page: import('@playwright/test').Page) => section(page, SEC.wheels).getByTestId('slide-card');
const titles = (page: import('@playwright/test').Page) =>
    cards(page).locator('input[aria-label="Slide title"]').evaluateAll(els => els.map(e => (e as HTMLInputElement).value));
const storedPlans = (fake: FakeApi) => fake.node(SEC.wheels).slide_plans_stored?.plans ?? [];
const slidePuts = (fake: FakeApi) => fake.callsTo('PUT', '/draft/node/slides').length;

// The editor and the browser each keep a cursor, and a test can move faster than they agree. Two waits keep a
// keyboard test honest (a person never types fast enough to need them):
// - after a click, ProseMirror copies its own cursor back to the page in a zero-delay timer, undoing any key pressed
//   before it runs; a zero-delay timer started now runs after it.
// - after a key moves the cursor, the editor learns of it from the browser's selectionchange event, some time later,
//   and a re-render in between (a capacity answer arriving, say) puts the page's cursor back to the editor's, losing
//   the key. So the keys are pressed again until the editor's own cursor (tiptap keeps the editor on its element) is
//   where they put it.
const afterClick = (page: import('@playwright/test').Page) => page.evaluate(() => new Promise(r => setTimeout(r, 0)));
const editorCursor = (card: import('@playwright/test').Locator) =>
    card.locator('.ProseMirror').evaluate(el => (el as HTMLElement & { editor: { state: { selection: { from: number } } } })
        .editor.state.selection.from);

test('P1: an old section opens as one card with its text and its slides, and nothing is saved', async ({ page, fake }) => {
    const node = fake.node(SEC.wheels);
    node.content_markdown = 'Tighten each spoke a quarter turn at a time.';
    node.status = 'complete';
    await openApp(page);

    await expect(cards(page)).toHaveCount(1);
    await expect(cards(page).getByText('Tighten each spoke')).toBeVisible();
    await expect(cards(page).getByLabel('Slide title')).toHaveValue(WHEELS);
    await expect(cards(page).getByTestId('source-chip')).toHaveCount(2);
    await expect(cards(page).locator('[data-testid=source-chip][aria-pressed=true]')).toHaveCount(2);
    await page.waitForTimeout(2_500);

    expect(fake.callsTo('PUT', '/draft/node/slides')).toEqual([]);
    expect(fake.callsTo('PUT', '/draft/node/content')).toEqual([]);
    expect(fake.callsTo('PUT', '/draft/node/slide-target')).toEqual([]);
    expect(fake.node(SEC.wheels).slide_plans_stored).toBeUndefined();
});

test('P2: Ctrl+Shift+Enter splits the text at the cursor into two cards that both keep the sources', async ({ page, fake }) => {
    const node = fake.node(SEC.wheels);
    node.content_markdown = 'First paragraph.\n\nSecond paragraph.';
    node.status = 'complete';
    await openApp(page);
    await expect(cards(page)).toHaveCount(1);

    await cards(page).getByText('First paragraph.').click();
    await afterClick(page);
    await expect(async () => {
        await page.keyboard.press('End');
        expect(await editorCursor(cards(page))).toBe(17); // the end of "First paragraph."
    }).toPass({ timeout: 5_000 });
    await page.keyboard.press('Control+Shift+Enter');

    await expect(cards(page)).toHaveCount(2);
    await expect(cards(page).nth(0)).toContainText('First paragraph.');
    await expect(cards(page).nth(0)).not.toContainText('Second paragraph.');
    await expect(cards(page).nth(1)).toContainText('Second paragraph.');
    await expect(cards(page).nth(1).getByLabel('Slide title')).toHaveValue(`${WHEELS} (2)`);
    for (const i of [0, 1]) {
        await expect(cards(page).nth(i).locator('[data-testid=source-chip][aria-pressed=true]')).toHaveCount(2);
    }
    await expect.poll(() => slidePuts(fake), { timeout: 5_000 }).toBe(1);
    const stored = storedPlans(fake);
    expect(stored.map(p => p.content_markdown.trim())).toEqual(['First paragraph.', 'Second paragraph.']);
    expect(stored.map(p => p.source_slide_ids)).toEqual([['bike_p3', 'bike_p4'], ['bike_p3', 'bike_p4']]);
    expect(fake.node(SEC.wheels).content_markdown).toBe(`## ${WHEELS}\n\nFirst paragraph.\n\n## ${WHEELS} (2)\n\nSecond paragraph.`);
});

test('P3: "Split here" cuts a paragraph where the cursor is', async ({ page, fake }) => {
    const node = fake.node(SEC.wheels);
    node.content_markdown = 'Alpha beta gamma.';
    node.status = 'complete';
    await openApp(page);

    await cards(page).getByText('Alpha beta gamma.').click();
    await afterClick(page);
    await expect(async () => {
        await page.keyboard.press('Home');
        for (let i = 0; i < 5; i++) await page.keyboard.press('ArrowRight');
        await expect.poll(() => editorCursor(cards(page)), { timeout: 500 }).toBe(6); // after "Alpha"
    }).toPass({ timeout: 5_000 });
    await cards(page).getByRole('button', { name: 'Split here' }).click();

    await expect(cards(page)).toHaveCount(2);
    await expect(cards(page).nth(0).locator('.ProseMirror')).toHaveText('Alpha');
    await expect(cards(page).nth(1).locator('.ProseMirror')).toContainText('beta gamma.');
    await expect.poll(() => storedPlans(fake).length, { timeout: 5_000 }).toBe(2);
});

test('P4: "Merge with next" makes one card of two, with both texts and all the sources', async ({ page, fake }) => {
    storePlans(fake, [plan(1, 'First text.', { source_slide_ids: ['bike_p3'] }), plan(2, 'Second text.', { source_slide_ids: ['bike_p4'] })]);
    await openApp(page);
    await expect(cards(page)).toHaveCount(2);

    await cards(page).nth(0).getByRole('button', { name: 'Merge with next' }).click();

    await expect(cards(page)).toHaveCount(1);
    await expect(cards(page).getByText('First text.')).toBeVisible();
    await expect(cards(page).getByText('Second text.')).toBeVisible();
    await expect(cards(page).getByLabel('Slide title')).toHaveValue('Part 1');
    await expect(cards(page).locator('[data-testid=source-chip][aria-pressed=true]')).toHaveCount(2);
    await expect.poll(() => storedPlans(fake).length, { timeout: 5_000 }).toBe(1);
    expect(storedPlans(fake)[0].content_markdown).toBe('First text.\n\nSecond text.');
    expect(storedPlans(fake)[0].source_slide_ids).toEqual(['bike_p3', 'bike_p4']);
});

test('P5: "Add slide after" adds an empty card of the default type, which can be filled in', async ({ page, fake }) => {
    fake.node(SEC.wheels).target_layout = 'split';
    storePlans(fake, [plan(1, 'Only text.', { slide_type: 'split' })]);
    await openApp(page);

    await cards(page).getByRole('button', { name: 'Add slide after' }).click();

    await expect(cards(page)).toHaveCount(2);
    await expect(cards(page).nth(1).getByLabel('Slide type')).toHaveValue('split');
    await expect(cards(page).nth(1).locator('[data-testid=source-chip][aria-pressed=true]')).toHaveCount(0);
    await cards(page).nth(1).getByLabel('Slide title').fill('Safety first');
    await expect.poll(() => storedPlans(fake).map(p => p.title), { timeout: 5_000 }).toEqual(['Part 1', 'Safety first']);
    expect(storedPlans(fake)[1]).toMatchObject({ content_markdown: '', slide_type: 'split', source_slide_ids: [] });
});

test('P6: deleting a card asks first, and Undo puts it back where it was', async ({ page, fake, alerts }) => {
    storePlans(fake, [plan(1, 'One.'), plan(2, 'Two.'), plan(3, 'Three.')]);
    await openApp(page);
    await expect(cards(page)).toHaveCount(3);

    await cards(page).nth(1).getByRole('button', { name: 'Delete' }).click();

    expect(alerts).toHaveLength(1);
    await expect(cards(page)).toHaveCount(2);
    await expect(page.getByText('Two.')).toHaveCount(0);
    await expect.poll(() => storedPlans(fake).length, { timeout: 5_000 }).toBe(2);

    await section(page, SEC.wheels).getByRole('button', { name: 'Undo' }).click();

    await expect(cards(page)).toHaveCount(3);
    await expect(cards(page).nth(1)).toContainText('Two.');
    await expect.poll(() => storedPlans(fake).map(p => p.id), { timeout: 5_000 }).toEqual(['pl1', 'pl2', 'pl3']);
    expect(storedPlans(fake)[1].content_markdown).toBe('Two.');
});

test('P7: Move up and Move down reorder the cards, and the order is saved', async ({ page, fake }) => {
    storePlans(fake, [plan(1, 'One.'), plan(2, 'Two.'), plan(3, 'Three.')]);
    await openApp(page);
    await expect(cards(page).nth(0).getByRole('button', { name: 'Move up' })).toBeDisabled();
    await expect(cards(page).nth(2).getByRole('button', { name: 'Move down' })).toBeDisabled();

    await cards(page).nth(0).getByRole('button', { name: 'Move down' }).click();
    await expect.poll(() => titles(page)).toEqual(['Part 2', 'Part 1', 'Part 3']);
    await cards(page).nth(2).getByRole('button', { name: 'Move up' }).click();

    await expect.poll(() => titles(page)).toEqual(['Part 2', 'Part 3', 'Part 1']);
    await expect.poll(() => storedPlans(fake).map(p => p.id), { timeout: 5_000 }).toEqual(['pl2', 'pl3', 'pl1']);
});

test('P8: choosing a type for a card saves it, and moving a source chip saves the sources', async ({ page, fake }) => {
    storePlans(fake, [plan(1, 'One.')]);
    await openApp(page);

    await cards(page).getByLabel('Slide type').selectOption('table');
    await cards(page).locator('[data-slide-id=bike_p4]').click();

    await expect(cards(page).locator('[data-slide-id=bike_p4]')).toHaveAttribute('aria-pressed', 'false');
    await expect.poll(() => storedPlans(fake)[0].slide_type, { timeout: 5_000 }).toBe('table');
    await expect.poll(() => storedPlans(fake)[0].source_slide_ids, { timeout: 5_000 }).toEqual(['bike_p3']);
});

test('P9: when the section was changed elsewhere, the page reloads it and says so', async ({ page, fake }) => {
    storePlans(fake, [plan(1, 'Mine.')], 1);
    await openApp(page);
    await expect(cards(page).getByText('Mine.')).toBeVisible();
    // Someone else saves the section first.
    storePlans(fake, [plan(1, 'Theirs, saved elsewhere.')], 4);

    await cards(page).getByLabel('Slide title').fill('My new title');

    await expect(section(page, SEC.wheels).getByText('This section changed elsewhere; reloaded.')).toBeVisible({ timeout: 5_000 });
    await expect(cards(page).getByText('Theirs, saved elsewhere.')).toBeVisible();
    await expect(cards(page).getByLabel('Slide title')).toHaveValue('Part 1');
    expect(storedPlans(fake)[0].content_markdown).toBe('Theirs, saved elsewhere.');
});

test('P10: the Slides stepper starts at the source-slide count, and saves the number and its reset', async ({ page, fake }) => {
    fake.node(SEC.wheels).content_markdown = 'Some text.';
    await openApp(page);
    const stepper = section(page, SEC.wheels).getByTestId('slide-target');
    await expect(stepper).toHaveValue('2');
    await expect(section(page, SEC.wheels).getByTestId('slide-target-cap')).toHaveCount(0); // 2 sources, under the cap
    expect(fake.callsTo('PUT', '/draft/node/slide-target')).toEqual([]);

    await stepper.fill('5');

    await expect(stepper).toHaveValue('5');
    await expect.poll(() => fake.node(SEC.wheels).slide_target, { timeout: 4_000 }).toBe(5);
    await section(page, SEC.wheels).getByRole('button', { name: 'reset' }).click();
    await expect.poll(() => fake.node(SEC.wheels).slide_target, { timeout: 4_000 }).toBeNull();
    await expect(stepper).toHaveValue('2');
});

test('P12: with more source slides than the synthesis cap, the stepper starts at the cap and shows it', async ({ page, fake }) => {
    fake.cap = 1;
    fake.node(SEC.wheels).content_markdown = 'Some text.';
    await openApp(page);
    const wheels = section(page, SEC.wheels);
    await expect(wheels.getByTestId('slide-target')).toHaveValue('1');
    await expect(wheels.getByTestId('slide-target-cap')).toHaveText('cap 1');
    expect(fake.callsTo('PUT', '/draft/node/slide-target')).toEqual([]);
});

test('P11: a card whose text will not fit one slide says how many slides it continues on', async ({ page, fake }) => {
    const node = fake.node(SEC.wheels);
    node.content_markdown = LONG.content_markdown;
    node.status = 'complete';
    fake.node(SEC.dough).content_markdown = 'Knead until smooth.';
    await openApp(page);

    await expect(cards(page).getByTestId('capacity-line')).toHaveText('continues on 2 slides');
    await expect(section(page, SEC.dough).getByTestId('capacity-line')).toHaveText('1 of 5 lines');
    expect(fake.callsTo('POST', '/draft/paginate').length).toBeGreaterThan(0);
});

test('P12: synthesising a section with edited slides asks first', async ({ page, fake, alerts }) => {
    storePlans(fake, [plan(1, 'My own words.')]);
    fake.synthesis[SEC.wheels] = { ends: 'complete', polls: 1, text: 'Fresh text.' };
    await openApp(page);

    await section(page, SEC.wheels).getByRole('button', { name: 'Synthesize Block' }).click();

    await expect(section(page, SEC.wheels).getByRole('button', { name: 'Synthesizing...' })).toBeDisabled();
    expect(alerts).toEqual(["Re-synthesising replaces this section's slides, including your edits. Continue?"]);
});
