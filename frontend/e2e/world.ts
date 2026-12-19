// Shared set-up: an invented workshop project, the fake api, and the few gestures the tests repeat.
// Everything here is made up for the tests (bread, bicycles, houseplants). The world's data lives in world-data.ts.
import { test as base, expect } from '@playwright/test';
import type { Locator, Page } from '@playwright/test';
import { FakeApi } from './fake-api';
import { COURSES, workshopOutline } from './world-data';

export { PROJECT, PROJECT_TITLE, SEC, TITLE, REASON, COURSES, workshopOutline, previewOutline, worldData } from './world-data';

export const test = base.extend<{ fake: FakeApi; alerts: string[] }>({
    // Installed for every test, asked for or not: without it the page has no api and no config.
    fake: [async ({ page }, use) => {
        const fake = new FakeApi();
        fake.courses = structuredClone(COURSES);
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
