import type { Locator, Page } from '@playwright/test';
import { test, expect, openApp, section, slideIds, drag, sourceSlide, SEC } from './world';

const MAP = '/draft/node/map';

/** The handle at the left of a slide's row in a section. */
const grip = (sectionLocator: Locator, slideId: string) =>
    sectionLocator.getByText(slideId, { exact: true }).locator('xpath=ancestor::div[2]/div[1]');
const row = (sectionLocator: Locator, slideId: string) =>
    sectionLocator.getByText(slideId, { exact: true }).locator('xpath=ancestor::div[2]');

async function dragThirdToTop(page: Page) {
    const dough = section(page, SEC.dough);
    await expect(slideIds(dough)).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
    await drag(page, grip(dough, 'bake_p4'), row(dough, 'bake_p2'), 'upper');
    return dough;
}

test('R1: dragging the third slide to the top saves the new order and loses or doubles nothing', async ({ page, fake }) => {
    await openApp(page);

    const dough = await dragThirdToTop(page);

    await expect(slideIds(dough)).toHaveText(['bake_p4', 'bake_p2', 'bake_p3']);
    await expect(dough.getByText('3 Sources')).toBeVisible();
    await expect.poll(() => fake.callsTo('PUT', MAP).map(c => [c.query.node_id, c.body])).toEqual([
        [SEC.dough, ['bake_p4', 'bake_p2', 'bake_p3']],
    ]);
    // The other sections are as they were.
    await expect(slideIds(section(page, SEC.wheels))).toHaveText(['bike_p3', 'bike_p4']);
    await expect(slideIds(section(page, SEC.shape))).toHaveText(['bake_p5']);
});

test('R2: the new order is still there after a reload', async ({ page }) => {
    await openApp(page);
    const dough = await dragThirdToTop(page);
    await expect(slideIds(dough)).toHaveText(['bake_p4', 'bake_p2', 'bake_p3']);

    await page.reload();

    await expect(slideIds(section(page, SEC.dough))).toHaveText(['bake_p4', 'bake_p2', 'bake_p3']);
});

test('R3: a refused reorder goes back to the old order', async ({ page, fake }) => {
    await openApp(page);
    fake.failNext('PUT', MAP, 409, 'This section changed since you opened it');

    const dough = await dragThirdToTop(page);

    // The page did ask for the new order...
    await expect.poll(() => fake.callsTo('PUT', MAP).map(c => c.body)).toEqual([['bake_p4', 'bake_p2', 'bake_p3']]);
    // ...and shows the old one once the api has refused.
    await expect(slideIds(dough)).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
    await page.waitForTimeout(500);
    await expect(slideIds(dough)).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
});

test('H1: a slide dragged from the source browser into another section leaves its old one at once', async ({ page }) => {
    await openApp(page);
    const dough = section(page, SEC.dough);
    const wheels = section(page, SEC.wheels);
    await expect(slideIds(dough)).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);

    const slide = await sourceSlide(page, 'Bread Baking Basics', 'Sourdough 3');
    await drag(page, slide, row(wheels, 'bike_p4'));

    await expect(slideIds(wheels)).toHaveText(['bike_p3', 'bike_p4', 'bake_p3']);
    await expect(slideIds(dough)).toHaveText(['bake_p2', 'bake_p4']);
    await expect(dough.getByText('2 Sources')).toBeVisible();
    await expect(wheels.getByText('3 Sources')).toBeVisible();
});

test('H2: dropping a slide on the section that already holds it does not double it', async ({ page, fake }) => {
    await openApp(page);
    const wheels = section(page, SEC.wheels);

    const slide = await sourceSlide(page, 'Bicycle Repair at Home', 'Derailleur 3');
    await drag(page, slide, row(wheels, 'bike_p4'));

    await expect.poll(() => fake.callsTo('PUT', MAP).length).toBe(1);
    expect(fake.callsTo('PUT', MAP)[0].body).toEqual(['bike_p3', 'bike_p4']);
    await expect(slideIds(wheels)).toHaveText(['bike_p3', 'bike_p4']);
    await expect(wheels.getByText('2 Sources')).toBeVisible();
});
