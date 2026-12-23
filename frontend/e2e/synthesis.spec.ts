import { test, expect, openApp, section, SEC } from './world';
import type { FakePlan } from './fake-api';
import { joinedMarkdown } from './fake-api';

const KNEAD = 'Knead until the dough is smooth and springs back.';
const TRUE_WHEEL = 'Tighten each spoke a quarter turn at a time.';

test('C1: over the cap, the page shows how many slides were sent and how many were left out', async ({ page, fake }) => {
    fake.node(SEC.shape).source_refs = [];
    fake.node(SEC.rest).source_refs = [];
    fake.node(SEC.dough).source_refs = ['bake_p2', 'bake_p3', 'bake_p4', 'bake_p5', 'bake_p6'];
    fake.cap = 3;
    fake.synthesis[SEC.dough] = { ends: 'complete', polls: 1, text: KNEAD };
    await openApp(page);
    const dough = section(page, SEC.dough);
    await expect(dough.getByText('5 Sources')).toBeVisible();

    await dough.getByRole('button', { name: 'Synthesize Block' }).click();

    await expect(dough.getByRole('button', { name: 'Synthesizing...' })).toBeDisabled();
    await expect(dough.getByText(KNEAD)).toBeVisible();
    await expect(dough.getByText('from 3 slides, 2 left out')).toBeVisible();
    await expect(dough.getByRole('button', { name: 'Synthesize Block' })).toBeEnabled();
    // The slides themselves all stay in the section.
    await expect(dough.getByText('5 Sources')).toBeVisible();
});

test('C2: under the cap there is no "left out" line', async ({ page, fake }) => {
    fake.cap = 3;
    fake.synthesis[SEC.wheels] = { ends: 'complete', polls: 1, text: TRUE_WHEEL };
    await openApp(page);
    const wheels = section(page, SEC.wheels);

    await wheels.getByRole('button', { name: 'Synthesize Block' }).click();

    await expect(wheels.getByText(TRUE_WHEEL)).toBeVisible();
    await expect(wheels.getByText('Editable Content')).toBeVisible();
    await expect(wheels.getByText(/left out/)).toHaveCount(0);
});

test('C3: "Split candidate" is shown on the section the api flags and on no other', async ({ page, fake }) => {
    fake.node(SEC.dough).split_candidate = true;
    await openApp(page);

    await expect(section(page, SEC.dough).getByText('Split candidate')).toBeVisible();
    await expect(page.getByText('Split candidate')).toHaveCount(1);
});

const keep = (n: number, text: string): FakePlan => ({
    id: `${SEC.wheels}/${n}`, title: `Kept ${n}`, slide_type: 'documentary', content_markdown: text,
    source_slide_ids: ['bike_p3', 'bike_p4'], origin: 'synthesized',
});

test('C4: after a failed synthesis the button can be used again and the page says what failed', async ({ page, fake }) => {
    // Two stored plans of origin synthesized (so no confirm dialog): a failed run must leave both as they were.
    const node = fake.node(SEC.wheels);
    const stored = [keep(1, 'A pump pushes air in.'), keep(2, 'A valve keeps it there.')];
    node.slide_plans_stored = { rev: 3, plans: stored };
    node.content_markdown = joinedMarkdown(node.title, stored);
    node.status = 'complete';
    fake.synthesis[SEC.wheels] = { ends: 'error', polls: 1, reason: 'the model call timed out' };
    await openApp(page);
    const wheels = section(page, SEC.wheels);
    const cardsOf = wheels.getByTestId('slide-card');
    await expect(cardsOf).toHaveCount(2);

    await wheels.getByRole('button', { name: 'Synthesize Block' }).click();
    await expect(wheels.getByRole('button', { name: 'Synthesizing...' })).toBeDisabled();
    await expect.poll(() => fake.node(SEC.wheels).status).toBe('error');

    await expect(wheels.getByRole('button', { name: 'Synthesize Block' })).toBeEnabled({ timeout: 9_000 });
    await expect(wheels.getByRole('alert')).toHaveText('Synthesis failed: the model call timed out');
    // The same two cards, with the same text, and nothing was saved.
    await expect(cardsOf).toHaveCount(2);
    await expect(cardsOf.nth(0).getByText('A pump pushes air in.')).toBeVisible();
    await expect(cardsOf.nth(1).getByText('A valve keeps it there.')).toBeVisible();
    expect(fake.callsTo('PUT', '/draft/node/slides')).toEqual([]);
    expect(fake.node(SEC.wheels).slide_plans_stored?.plans).toEqual(stored);
});

test('C5: synthesizing a section again waits for the new text', async ({ page, fake }) => {
    const node = fake.node(SEC.wheels);
    node.content_markdown = 'The old wheel text.';
    node.status = 'complete';
    fake.synthesis[SEC.wheels] = { ends: 'complete', polls: 3, text: TRUE_WHEEL };
    await openApp(page);
    const wheels = section(page, SEC.wheels);
    await expect(wheels.getByText('The old wheel text.')).toBeVisible();

    await wheels.getByRole('button', { name: 'Synthesize Block' }).click();
    await expect(wheels.getByRole('button', { name: 'Synthesizing...' })).toBeDisabled();

    // When the page stops waiting, the new text should be what it shows.
    await expect(wheels.getByRole('button', { name: 'Synthesize Block' })).toBeEnabled({ timeout: 12_000 });
    await expect(wheels.getByText(TRUE_WHEEL)).toBeVisible({ timeout: 1_500 });
    await expect(wheels.getByText('The old wheel text.')).toHaveCount(0);
});

const TABLE = '| Tool | Use |\n| --- | --- |\n| Spoke key | Tension |';

test('C6: opening a project leaves a table in a section\'s text as a table', async ({ page, fake }) => {
    const node = fake.node(SEC.wheels);
    node.content_markdown = `Tools for the job.\n\n${TABLE}\n`;
    node.status = 'complete';
    await openApp(page);
    const wheels = section(page, SEC.wheels);
    await expect(wheels.getByText('Tools for the job.')).toBeVisible();

    await expect(wheels.getByRole('cell', { name: 'Spoke key' })).toBeVisible();
    // Give any delayed save time to happen, then look at what is stored.
    await page.waitForTimeout(2_500);
    expect(fake.node(SEC.wheels).content_markdown).toContain('| Spoke key | Tension |');
});

test('C7: a synthesis that makes three slides shows three cards, in order, and the pages are asked for again', async ({ page, fake }) => {
    const made = [
        { title: 'Pump barrel', slide_type: 'documentary', content_markdown: '- The barrel holds the air.', source_slide_ids: ['bike_p3'] },
        { title: 'Pump valve', slide_type: 'split', content_markdown: '- The valve keeps the air in.', source_slide_ids: ['bike_p4'] },
        { title: 'Pump hose', slide_type: 'documentary', content_markdown: '- The hose joins the pump to the tyre.', source_slide_ids: ['bike_p3', 'bike_p4'] },
    ];
    fake.synthesis[SEC.wheels] = { ends: 'complete', polls: 1, text: 'unused', plans: made };
    await openApp(page);
    const wheels = section(page, SEC.wheels);
    await expect.poll(() => fake.callsTo('GET', '/draft/pages/').length).toBeGreaterThan(0);
    await page.waitForTimeout(1_000); // the page's own asks at opening are over
    const before = fake.callsTo('GET', '/draft/pages/').length;

    await wheels.getByRole('button', { name: 'Synthesize Block' }).click();
    await expect(wheels.getByRole('button', { name: 'Synthesize Block' })).toBeEnabled({ timeout: 9_000 });

    const cardsOf = wheels.getByTestId('slide-card');
    await expect(cardsOf).toHaveCount(3);
    const titles = await cardsOf.locator('input[aria-label="Slide title"]').evaluateAll(els => els.map(e => (e as HTMLInputElement).value));
    expect(titles).toEqual(['Pump barrel', 'Pump valve', 'Pump hose']);
    await expect(cardsOf.nth(1).getByText('The valve keeps the air in.')).toBeVisible();
    await expect.poll(() => fake.callsTo('GET', '/draft/pages/').length).toBeGreaterThan(before);
    expect(fake.node(SEC.wheels).slide_plans_stored?.rev).toBe(1);
    expect(fake.callsTo('PUT', '/draft/node/slides')).toEqual([]);
});

// Opening a project is not an edit: whatever the sections hold, nothing is written back.
test('N1: opening a project writes nothing', async ({ page, fake }) => {
    const texts: Record<string, string> = {
        [SEC.wheels]: `## Truing\n\nTighten each spoke a *quarter* turn.\n\n- check the rim\n- spin the wheel\n\n${TABLE}\n`,
        [SEC.dough]: 'Knead until smooth.\n\n1. mix\n2. rest\n',
        [SEC.rest]: 'Cover the bowl and wait **one hour**.\n',
    };
    for (const [id, text] of Object.entries(texts)) {
        fake.node(id).content_markdown = text;
        fake.node(id).status = 'complete';
    }
    await openApp(page);
    await expect(section(page, SEC.wheels).getByText('Tighten each spoke')).toBeVisible();
    await expect(section(page, SEC.rest).getByText('one hour')).toBeVisible();
    await page.waitForTimeout(2_500);

    expect(fake.callsTo('PUT', '/draft/node/content')).toEqual([]);
    expect(fake.callsTo('PUT', '/draft/node/slides')).toEqual([]);
    for (const [id, text] of Object.entries(texts)) expect(fake.node(id).content_markdown).toBe(text);
});

// Editing next to a table saves the person's change and the table exactly as it was.
test('N2: typing in a section that holds a table saves the table unchanged', async ({ page, fake }) => {
    const node = fake.node(SEC.wheels);
    node.content_markdown = `Tools for the job.\n\n${TABLE}\n`;
    node.status = 'complete';
    await openApp(page);
    const wheels = section(page, SEC.wheels);

    await wheels.getByText('Tools for the job.').click();
    await page.keyboard.press('End');
    await page.keyboard.type(' Keep them clean.');
    await expect.poll(() => fake.callsTo('PUT', '/draft/node/slides').length, { timeout: 5_000 }).toBeGreaterThan(0);

    const saved = fake.node(SEC.wheels).content_markdown ?? '';
    expect(saved).toContain('Tools for the job. Keep them clean.');
    expect(saved).toContain(TABLE);
    await expect(wheels.getByRole('cell', { name: 'Spoke key' })).toBeVisible();
});
