import { test, expect, openApp, section, SEC } from './world';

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

// KNOWN BUG, reported and not fixed in this change: when a synthesis ends in an error the page
// goes on showing "Synthesizing..." with the button off, for as long as the page stays open.
// `test.fail` makes this test pass while the bug is there and fail once it is fixed; remove the
// marker with the fix.
test('C4: after a failed synthesis the button can be used again', async ({ page, fake }) => {
    test.fail(!process.env.E2E_SHOW_KNOWN_BUGS, 'known bug: a failed synthesis leaves "Synthesizing..." on');
    fake.synthesis[SEC.wheels] = { ends: 'error', polls: 1 };
    await openApp(page);
    const wheels = section(page, SEC.wheels);

    await wheels.getByRole('button', { name: 'Synthesize Block' }).click();
    await expect(wheels.getByRole('button', { name: 'Synthesizing...' })).toBeDisabled();
    await expect.poll(() => fake.node(SEC.wheels).status).toBe('error');

    await expect(wheels.getByRole('button', { name: 'Synthesize Block' })).toBeEnabled({ timeout: 9_000 });
});

// KNOWN BUG, reported and not fixed in this change: on a section that already has text, the page
// stops waiting at its first check because the old text is still there, so "Synthesizing..." ends
// before the new text exists and the old text stays on the page.
test('C5: synthesizing a section again waits for the new text', async ({ page, fake }) => {
    test.fail(!process.env.E2E_SHOW_KNOWN_BUGS, 'known bug: a repeat synthesis stops waiting while the old text is still there');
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
});

// KNOWN BUG, reported and not fixed in this change: the editor has no table support, so a table in
// a section's text is shown as run-together words, and about a second after the section is first
// shown the page saves that flattened text over the stored text, with nobody typing.
test('C6: opening a project leaves a table in a section\'s text as a table', async ({ page, fake }) => {
    test.fail(!process.env.E2E_SHOW_KNOWN_BUGS, 'known bug: a table is flattened on screen and then saved that way');
    const node = fake.node(SEC.wheels);
    node.content_markdown = 'Tools for the job.\n\n| Tool | Use |\n| --- | --- |\n| Spoke key | Tension |\n';
    node.status = 'complete';
    await openApp(page);
    const wheels = section(page, SEC.wheels);
    await expect(wheels.getByText('Tools for the job.')).toBeVisible();

    await expect.soft(wheels.getByRole('cell', { name: 'Spoke key' })).toBeVisible();
    // Give the page's own delayed save time to happen, then look at what is stored.
    await page.waitForTimeout(2_500);
    expect(fake.node(SEC.wheels).content_markdown).toContain('| Spoke key | Tension |');
});
