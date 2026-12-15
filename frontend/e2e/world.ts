// Shared set-up: an invented workshop project, the fake api, and the few gestures the tests repeat.
// Everything here is made up for the tests (bread, bicycles, houseplants).
import { test as base, expect } from '@playwright/test';
import type { Locator, Page } from '@playwright/test';
import { FakeApi } from './fake-api';
import type { FakeNode } from './fake-api';

export const PROJECT = 'proj-home';
// The page opens the project with this title when it remembers none (no discipline chosen).
export const PROJECT_TITLE = 'Unified All Standard';

export const SEC = {
    intro: 'sec-intro',
    safety: 'sec-safety',
    wheels: 'sec-wheels',
    dough: 'sec-dough',
    rest: 'sec-dough-rest',
    shape: 'sec-dough-shape',
    park: 'sec-park',
} as const;

export const TITLE: Record<string, string> = {
    [SEC.intro]: 'Welcome to the Workshop',
    [SEC.safety]: 'Sharp Tools and Hot Ovens',
    [SEC.wheels]: 'Truing a Wheel',
    [SEC.dough]: 'Mixing and Kneading',
    [SEC.rest]: 'Resting the Dough',
    [SEC.shape]: 'Shaping Loaves',
    [SEC.park]: 'Unassigned / For Review',
};

export const REASON = {
    bake_p7: 'Shares the kneading terms with that section.',
    bike_p5: 'Mentions spoke tension, like that section.',
    plant_p2: 'No section covers watering schedules.',
} as const;

const sec = (id: string, extra: Partial<FakeNode>): FakeNode => ({
    id, title: TITLE[id], parent_id: PROJECT, source_refs: [], status: 'draft', section_type: 'technical', level: 1, ...extra,
});

/** The outline most tests open. The api lists the two sub-sections against their `order`. */
export function workshopOutline(): FakeNode[] {
    return [
        { id: PROJECT, title: PROJECT_TITLE, parent_id: null, source_refs: [], status: 'draft' },
        sec(SEC.intro, { section_type: 'introduction', source_refs: ['bake_p1'] }),
        sec(SEC.wheels, { source_refs: ['bike_p3', 'bike_p4'] }),
        sec(SEC.dough, { source_refs: ['bake_p2', 'bake_p3', 'bake_p4'], also_relevant_ids: ['bike_p1', 'bike_p2'] }),
        sec(SEC.rest, { parent_id: SEC.dough, level: 2, order: 2, source_refs: ['bake_p6'] }),
        sec(SEC.shape, { parent_id: SEC.dough, level: 2, order: 1, source_refs: ['bake_p5'] }),
        sec(SEC.safety, { section_type: 'mandatory_safety', source_refs: ['plant_p1'] }),
        sec(SEC.park, {
            section_type: undefined, is_unassigned: true,
            source_refs: ['bake_p7', 'bike_p5', 'plant_p2'],
            unplaced: [
                { slide_id: 'bake_p7', section_id: SEC.dough, section_title: TITLE[SEC.dough], kind: 'suggested', reason: REASON.bake_p7 },
                { slide_id: 'bike_p5', section_id: SEC.wheels, section_title: TITLE[SEC.wheels], kind: 'suggested', reason: REASON.bike_p5 },
                { slide_id: 'plant_p2', section_id: null, section_title: null, kind: 'none', reason: REASON.plant_p2 },
            ],
            dismissed: [],
        }),
    ];
}

export const test = base.extend<{ fake: FakeApi; alerts: string[] }>({
    // Installed for every test, asked for or not: without it the page has no api and no config.
    fake: [async ({ page }, use) => {
        const fake = new FakeApi();
        fake.courses = [
            { id: 'bake', name: 'Bread Baking Basics', unit: 'Weekend Workshops', slideCount: 8, concept: 'Sourdough' },
            { id: 'bike', name: 'Bicycle Repair at Home', unit: 'Weekend Workshops', slideCount: 6, concept: 'Derailleur' },
            { id: 'plant', name: 'Houseplant Care', unit: 'Weekend Workshops', slideCount: 4, concept: 'Repotting' },
        ];
        fake.nodes = workshopOutline();
        await fake.install(page);
        await use(fake);
        // A request the fake doesn't know means the page did something the tests don't cover.
        expect(fake.unknown, 'requests the fake api does not know').toEqual([]);
    }, { auto: true }],
    // Browser alerts the page raised, accepted as a person would.
    alerts: async ({ page }, use) => {
        const seen: string[] = [];
        page.on('dialog', async d => { seen.push(d.message()); await d.accept(); });
        await use(seen);
    },
});

export { expect };

export async function openApp(page: Page) {
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Consolidated Outline' })).toBeVisible();
}

export const section = (page: Page, id: string) => page.locator(`#section-${id}`);

/** The slides a section lists, top to bottom, as the ids printed under each "Slide N". */
export const slideIds = (sectionLocator: Locator) => sectionLocator.getByText(/^[a-z]+_p\d+$/);

export async function expectTitle(sectionLocator: Locator, title: string) {
    await expect(
        sectionLocator.locator(`input[value="${title}"]`).or(sectionLocator.getByText(title, { exact: true })).first()
    ).toBeVisible();
}

/** One row of the review panel, found by the reason it prints. */
export const reviewRow = (park: Locator, reason: string) =>
    park.getByText(reason, { exact: true }).locator('xpath=ancestor::div[.//button][1]');

/** A real drag: press, move past the 10px threshold, travel in steps, release. */
export async function drag(page: Page, from: Locator, to: Locator, at: 'centre' | 'upper' = 'centre') {
    // The two ends can sit in different scrolling panes; bring both on screen before measuring.
    await to.scrollIntoViewIfNeeded();
    await from.scrollIntoViewIfNeeded();
    await expect(to).toBeInViewport();
    await expect(from).toBeInViewport();
    const a = await from.boundingBox();
    const b = await to.boundingBox();
    if (!a || !b) throw new Error('drag: an end of the drag is not on the page');
    const start = { x: a.x + a.width / 2, y: a.y + a.height / 2 };
    const aim = (box: { x: number; y: number; width: number; height: number }) =>
        ({ x: box.x + box.width / 2, y: box.y + (at === 'upper' ? box.height * 0.3 : box.height / 2) });
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    await page.mouse.move(start.x + 4, start.y + 14, { steps: 4 });
    let end = aim(b);
    await page.mouse.move(end.x, end.y, { steps: 15 });
    // The page scrolls by itself while a drag is near an edge, as it does for a person, who
    // follows the target with the pointer. Re-aim until the target holds still under it.
    for (let i = 0; i < 20; i++) {
        await page.waitForTimeout(150);
        const now = await to.boundingBox();
        if (!now) throw new Error('drag: the target left the page');
        const next = aim(now);
        if (Math.abs(next.x - end.x) < 1 && Math.abs(next.y - end.y) < 1) break;
        end = next;
        await page.mouse.move(end.x, end.y, { steps: 4 });
    }
    await page.mouse.move(end.x, end.y + 1, { steps: 2 });
    await page.waitForTimeout(100);
    await page.mouse.up();
}

/** Opens a course in the source browser and returns the row of one of its slides. */
export async function sourceSlide(page: Page, courseName: string, conceptOnSlide: string) {
    const row = page.getByText(conceptOnSlide, { exact: true });
    if (!(await row.isVisible())) await page.getByText(courseName, { exact: true }).click();
    await expect(row).toBeVisible();
    return row;
}
