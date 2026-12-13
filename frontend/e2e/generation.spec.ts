import type { Page } from '@playwright/test';
import type { FakeNode } from './fake-api';
import { test, expect, section, slideIds, expectTitle, PROJECT_TITLE, TITLE, SEC } from './world';

const NEW = 'proj-generated';
const NEW_TITLES = ['Starter and Flour', 'Kneading by Hand', 'Baking Day', 'Fixing a Flat', 'Brake Adjustment'];
const PARKED = ['bake_p8', 'bike_p3', 'bike_p4', 'bike_p5', 'bike_p6', 'plant_p1', 'plant_p2'];

function generatedOutline(): FakeNode[] {
    const refs = [['bake_p1', 'bake_p2'], ['bake_p3', 'bake_p4'], ['bake_p5', 'bake_p6', 'bake_p7'], ['bike_p1'], ['bike_p2']];
    return [
        { id: NEW, title: PROJECT_TITLE, parent_id: null, source_refs: [], status: 'draft' },
        ...NEW_TITLES.map((title, i): FakeNode => ({
            id: `gen-${i + 1}`, title, parent_id: NEW, source_refs: refs[i], status: 'draft', section_type: 'technical', level: 1,
        })),
        {
            id: 'gen-park', title: 'Unassigned / For Review', parent_id: NEW, status: 'draft', is_unassigned: true,
            source_refs: PARKED,
            unplaced: PARKED.map((slide_id, i) => ({ slide_id, section_id: null, section_title: null, kind: 'none', reason: `Parked slide number ${i + 1} fits no section.` })),
            dismissed: [],
        },
    ];
}

async function pickCoursesAndGenerate(page: Page) {
    await page.goto('/');
    for (const course of ['Bread Baking Basics', 'Bicycle Repair at Home', 'Houseplant Care']) {
        await page.locator(`div[title^="${course}"]`).getByRole('checkbox').check();
    }
    await expect(page.getByText('3 items selected')).toBeVisible();
    await page.getByRole('button', { name: 'Review Selected' }).click();
    await expect(page.getByText('Staging & Comparison')).toBeVisible();
    await page.getByRole('button', { name: 'Generate Outline' }).click();
}

test('G1: a finished generation shows its own counts and opens the new outline', async ({ page, fake }) => {
    fake.generation = { ends: 'SUCCESS', project: generatedOutline(), section_count: 5, unassigned_count: 7 };
    await pickCoursesAndGenerate(page);

    await expect(page.getByText(
        'Outline ready: 5 sections. 7 source slides were not assigned; they are under "Unassigned / For Review".'
    )).toBeVisible();
    for (let i = 0; i < NEW_TITLES.length; i++) await expectTitle(section(page, `gen-${i + 1}`), NEW_TITLES[i]);
    // The outline that was open before is no longer the one shown.
    await expect(section(page, SEC.dough)).toHaveCount(0);
    await expect(page.locator(`input[value="${TITLE[SEC.dough]}"]`)).toHaveCount(0);

    const sent = fake.callsTo('POST', '/project/generate_skeleton')[0].body as { selected_source_ids: string[] };
    expect([...sent.selected_source_ids].sort()).toEqual(['bake', 'bike', 'plant']);
});

test('G2: a failed generation shows the api\'s message and can be tried again', async ({ page, fake }) => {
    fake.generation = { ends: 'FAILURE', error: 'The outline came back empty for these courses.' };
    await pickCoursesAndGenerate(page);

    await expect(page.getByText('The outline came back empty for these courses.')).toBeVisible();
    await expect(page.getByText('Staging & Comparison')).toBeVisible();
    const again = page.getByRole('button', { name: 'Generate Outline' });
    await expect(again).toBeEnabled();
    await again.click();
    await expect.poll(() => fake.callsTo('POST', '/project/generate_skeleton').length).toBe(2);
});

test('G3: a lost generation says so and stops waiting', async ({ page, fake }) => {
    fake.generation = { ends: 'LOST' };
    await pickCoursesAndGenerate(page);

    await expect(page.getByText('The api restarted while generating; nothing was saved.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Retry' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Generate Outline' })).toBeEnabled();
    const asked = fake.callsTo('GET', '/project/generate_skeleton/').length;
    await page.waitForTimeout(3500); // longer than one polling interval
    expect(fake.callsTo('GET', '/project/generate_skeleton/').length).toBe(asked);
});

test('G4: the unassigned section lists as many slides as the notice counts', async ({ page, fake }) => {
    fake.generation = { ends: 'SUCCESS', project: generatedOutline(), section_count: 5, unassigned_count: 7 };
    await pickCoursesAndGenerate(page);

    await expect(page.getByText(/7 source slides were not assigned/)).toBeVisible();
    const park = section(page, 'gen-park');
    await expect(slideIds(park)).toHaveText(PARKED);
    await expect(park.getByText(/^Parked slide number \d fits no section\.$/)).toHaveCount(7);
});
