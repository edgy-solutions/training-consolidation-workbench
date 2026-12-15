import type { FakeNode } from './fake-api';
import { test, expect, openApp, section, slideIds, expectTitle, PROJECT_TITLE, SEC, TITLE } from './world';

test('O1: sections come in the api\'s order, sub-sections under their parent, each with its own slides', async ({ page, fake }) => {
    await openApp(page);

    // Groups first (introduction, safety, technical); inside a group the api's order;
    // the two sub-sections follow their parent in their own order.
    const expected = [SEC.intro, SEC.safety, SEC.wheels, SEC.dough, SEC.shape, SEC.rest, SEC.park];
    await expect(page.locator('[id^="section-"]')).toHaveCount(expected.length);
    expect(await page.locator('[id^="section-"]').evaluateAll(els => els.map(e => e.id.replace('section-', '')))).toEqual(expected);

    for (const id of expected) {
        await expectTitle(section(page, id), TITLE[id]);
        await expect(slideIds(section(page, id))).toHaveText(fake.slidesOf(id));
    }
    // Every placed slide is drawn once on the whole page.
    const all = await slideIds(page.locator('[id^="section-"]')).allTextContents();
    expect(new Set(all).size).toBe(all.length);
    expect(all.length).toBe(12);
});

test('O2: "Also relevant" lists its slides apart from the section\'s own', async ({ page }) => {
    await openApp(page);
    const dough = section(page, SEC.dough);

    await expect(slideIds(dough)).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
    await dough.getByRole('button', { name: 'Also relevant (2)' }).click();
    await expect(dough.getByTitle('Slide 1', { exact: true })).toBeVisible();
    await expect(dough.getByTitle('Slide 2', { exact: true })).toBeVisible();
    // Still only its own three in the list of its slides, and the count says so.
    await expect(slideIds(dough)).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
    await expect(dough.getByText('3 Sources')).toBeVisible();
    // A section with none shows no such control.
    await expect(section(page, SEC.wheels).getByRole('button', { name: /Also relevant/ })).toHaveCount(0);
});

test('O3: after a reload the outline that was open is open again', async ({ page, fake }) => {
    // Two outlines carry the same title; only a remembered choice can tell them apart.
    const second: FakeNode[] = [
        { id: 'proj-second', title: PROJECT_TITLE, parent_id: null, source_refs: [], status: 'draft' },
        { id: 'second-1', title: 'Watering Through Winter', parent_id: 'proj-second', source_refs: ['plant_p3'], status: 'draft', section_type: 'technical', level: 1 },
    ];
    fake.generation = { ends: 'SUCCESS', project: second, section_count: 1, unassigned_count: 0 };
    await page.goto('/');
    await page.locator('div[title^="Houseplant Care"]').getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Review Selected' }).click();
    await page.getByRole('button', { name: 'Generate Outline' }).click();
    await expectTitle(section(page, 'second-1'), 'Watering Through Winter');

    await page.reload();

    await expectTitle(section(page, 'second-1'), 'Watering Through Winter');
    await expect(slideIds(section(page, 'second-1'))).toHaveText(['plant_p3']);
    await expect(section(page, SEC.dough)).toHaveCount(0);
});
