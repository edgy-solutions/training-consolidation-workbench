import { test, expect, openApp, section, slideIds, reviewRow, SEC, TITLE, REASON } from './world';

const RESOLVE = '/draft/unplaced/resolve';

test('U1: each parked slide shows its suggestion and reason; no suggestion means no Accept', async ({ page }) => {
    await openApp(page);
    const park = section(page, SEC.park);

    const kneading = reviewRow(park, REASON.bake_p7);
    await expect(kneading.getByText(`Suggested: ${TITLE[SEC.dough]}`)).toBeVisible();
    await expect(kneading.getByRole('button', { name: 'Accept' })).toBeEnabled();

    const spokes = reviewRow(park, REASON.bike_p5);
    await expect(spokes.getByText(`Suggested: ${TITLE[SEC.wheels]}`)).toBeVisible();

    const watering = reviewRow(park, REASON.plant_p2);
    await expect(watering.getByText('No suggestion')).toBeVisible();
    await expect(watering.getByRole('button', { name: 'Accept' })).toBeDisabled();
    await expect(watering.getByRole('button', { name: 'Dismiss' })).toBeEnabled();
});

test('U2: Accept moves the slide into the suggested section without a reload', async ({ page, fake }) => {
    await openApp(page);
    const park = section(page, SEC.park);

    await reviewRow(park, REASON.bake_p7).getByRole('button', { name: 'Accept' }).click();

    await expect(park.getByText(REASON.bake_p7)).toHaveCount(0);
    await expect(slideIds(park)).toHaveText(['bike_p5', 'plant_p2']);
    await expect(slideIds(section(page, SEC.dough))).toHaveText(['bake_p2', 'bake_p3', 'bake_p4', 'bake_p7']);
    expect(fake.callsTo('POST', RESOLVE).map(c => c.body)).toEqual([
        { node_id: SEC.park, slide_id: 'bake_p7', action: 'accept', target_node_id: null },
    ]);
});

test('U3: "Move to…" puts the slide in the chosen section, not the suggested one', async ({ page, fake }) => {
    await openApp(page);
    const park = section(page, SEC.park);

    await reviewRow(park, REASON.bake_p7).getByRole('combobox').selectOption({ label: TITLE[SEC.safety] });

    await expect(park.getByText(REASON.bake_p7)).toHaveCount(0);
    await expect(slideIds(section(page, SEC.safety))).toHaveText(['plant_p1', 'bake_p7']);
    await expect(slideIds(section(page, SEC.dough))).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
    expect(fake.slidesOf(SEC.safety)).toEqual(['plant_p1', 'bake_p7']);
});

test('U4: "Move to…" offers every section except the unassigned one', async ({ page }) => {
    await openApp(page);
    const options = reviewRow(section(page, SEC.park), REASON.plant_p2).getByRole('combobox').locator('option');

    const labels = (await options.allTextContents()).map(t => t.replace(/ /g, '').trim());
    expect(labels[0]).toBe('Move to…');
    expect([...labels.slice(1)].sort()).toEqual(
        [SEC.intro, SEC.safety, SEC.wheels, SEC.dough, SEC.shape, SEC.rest].map(id => TITLE[id]).sort()
    );
});

test('U5: Dismiss takes the slide off the list and keeps it under "Dismissed"', async ({ page }) => {
    await openApp(page);
    const park = section(page, SEC.park);
    await expect(park.getByRole('button', { name: /Dismissed \(/ })).toHaveCount(0);

    await reviewRow(park, REASON.bike_p5).getByRole('button', { name: 'Dismiss' }).click();

    await expect(slideIds(park)).toHaveText(['bake_p7', 'plant_p2']);
    await expect(park.getByText(REASON.bike_p5)).toHaveCount(0);
    await park.getByRole('button', { name: 'Dismissed (1)' }).click();
    const gone = reviewRow(park, REASON.bike_p5);
    await expect(gone.getByText(TITLE[SEC.wheels], { exact: true })).toBeVisible();
    await expect(gone.getByRole('button', { name: 'Undo' })).toBeVisible();
    // Dismissing placed it nowhere.
    await expect(slideIds(section(page, SEC.wheels))).toHaveText(['bike_p3', 'bike_p4']);
});

test('U6: Undo brings a dismissed slide back with its suggestion', async ({ page }) => {
    await openApp(page);
    const park = section(page, SEC.park);
    await reviewRow(park, REASON.bike_p5).getByRole('button', { name: 'Dismiss' }).click();
    await park.getByRole('button', { name: 'Dismissed (1)' }).click();

    await reviewRow(park, REASON.bike_p5).getByRole('button', { name: 'Undo' }).click();

    await expect(park.getByRole('button', { name: /Dismissed \(/ })).toHaveCount(0);
    await expect(slideIds(park)).toHaveText(['bake_p7', 'plant_p2', 'bike_p5']);
    const back = reviewRow(park, REASON.bike_p5);
    await expect(back.getByText(`Suggested: ${TITLE[SEC.wheels]}`)).toBeVisible();
    await expect(back.getByRole('button', { name: 'Accept' })).toBeEnabled();
});

test('U7: accept, move, dismiss and undo each survive a reload', async ({ page }) => {
    await openApp(page);
    const park = section(page, SEC.park);

    await reviewRow(park, REASON.bake_p7).getByRole('button', { name: 'Accept' }).click();
    await expect(park.getByText(REASON.bake_p7)).toHaveCount(0);
    await page.reload();
    await expect(slideIds(section(page, SEC.dough))).toHaveText(['bake_p2', 'bake_p3', 'bake_p4', 'bake_p7']);
    await expect(slideIds(park)).toHaveText(['bike_p5', 'plant_p2']);

    await reviewRow(park, REASON.plant_p2).getByRole('combobox').selectOption({ label: TITLE[SEC.intro] });
    await expect(park.getByText(REASON.plant_p2)).toHaveCount(0);
    await page.reload();
    await expect(slideIds(section(page, SEC.intro))).toHaveText(['bake_p1', 'plant_p2']);
    await expect(slideIds(park)).toHaveText(['bike_p5']);

    await reviewRow(park, REASON.bike_p5).getByRole('button', { name: 'Dismiss' }).click();
    await expect(park.getByText('Nothing left to review.')).toBeVisible();
    await page.reload();
    await expect(park.getByText('Nothing left to review.')).toBeVisible();
    await expect(slideIds(park)).toHaveCount(0);
    await park.getByRole('button', { name: 'Dismissed (1)' }).click();

    await reviewRow(park, REASON.bike_p5).getByRole('button', { name: 'Undo' }).click();
    await expect(slideIds(park)).toHaveText(['bike_p5']);
    await page.reload();
    await expect(slideIds(park)).toHaveText(['bike_p5']);
    await expect(reviewRow(park, REASON.bike_p5).getByRole('button', { name: 'Dismiss' })).toBeVisible();
    await expect(park.getByRole('button', { name: /Dismissed \(/ })).toHaveCount(0);
});

test('U8: a refused action is announced and the slide stays where it was', async ({ page, fake, alerts }) => {
    await openApp(page);
    const park = section(page, SEC.park);
    fake.failNext('POST', RESOLVE, 409, 'That slide changed since you opened this page');

    await reviewRow(park, REASON.bake_p7).getByRole('button', { name: 'Accept' }).click();

    await expect.poll(() => alerts).toEqual(['Failed to update this slide']);
    await expect(reviewRow(park, REASON.bake_p7).getByRole('button', { name: 'Accept' })).toBeEnabled();
    await expect(slideIds(park)).toHaveText(['bake_p7', 'bike_p5', 'plant_p2']);
    await expect(slideIds(section(page, SEC.dough))).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
});

test('U9: with nothing left the panel says so and its two buttons are off', async ({ page, fake }) => {
    const p = fake.node(SEC.park);
    p.source_refs = ['plant_p2'];
    p.unplaced = p.unplaced!.filter(u => u.slide_id === 'plant_p2');
    await openApp(page);
    const park = section(page, SEC.park);
    await expect(park.getByRole('button', { name: 'Suggest homes' })).toBeEnabled();
    await expect(park.getByRole('button', { name: 'Dismiss all' })).toBeEnabled();

    await reviewRow(park, REASON.plant_p2).getByRole('button', { name: 'Dismiss' }).click();

    await expect(park.getByText('Nothing left to review.')).toBeVisible();
    await expect(park.getByText('All slides assigned!')).toBeVisible();
    await expect(park.getByRole('button', { name: 'Suggest homes' })).toBeDisabled();
    await expect(park.getByRole('button', { name: 'Dismiss all' })).toBeDisabled();
});

test('U10: "Dismiss all" dismisses every parked slide', async ({ page, fake }) => {
    await openApp(page);
    const park = section(page, SEC.park);

    await park.getByRole('button', { name: 'Dismiss all' }).click();

    await expect(park.getByRole('button', { name: 'Dismissed (3)' })).toBeVisible();
    await expect(park.getByText('Nothing left to review.')).toBeVisible();
    await park.getByRole('button', { name: 'Dismissed (3)' }).click();
    for (const reason of Object.values(REASON)) await expect(park.getByText(reason, { exact: true })).toBeVisible();
    expect(fake.node(SEC.park).dismissed!.map(d => d.slide_id)).toEqual(['bake_p7', 'bike_p5', 'plant_p2']);
});

// Regression, fixed in 0.1.15: the parking lot was found by its exact title, "Unassigned / For Review",
// but the generator stores "⚠️ Unassigned / For Review" with status 'suggestion' and its slides as
// SUGGESTED_SOURCE links. So it was drawn as a
// purple AI suggestion with a section-level Accept, and its slides could not be reviewed one by one.
const GENERATED_TITLE = '⚠️ Unassigned / For Review';

test('U11: the parking lot as the generator stores it is drawn as the parking lot, not an AI suggestion', async ({ page, fake }) => {
    Object.assign(fake.node(SEC.park), { title: GENERATED_TITLE, status: 'suggestion', is_suggestion: true,
        suggested_source_ids: [...fake.node(SEC.park).source_refs] });
    await openApp(page);
    const park = section(page, SEC.park);

    await expect(park.getByText('Parking Lot', { exact: true })).toBeVisible();
    await expect(park.getByText('AI Suggestion', { exact: true })).toHaveCount(0);
    await expect(reviewRow(park, REASON.bake_p7).getByRole('button', { name: 'Accept' })).toBeEnabled();
    await expect(park.getByRole('button', { name: 'Dismiss all' })).toBeEnabled();
});

test('U12: a parking lot from an older project, with the title and no flag, is still the parking lot', async ({ page, fake }) => {
    Object.assign(fake.node(SEC.park), { title: GENERATED_TITLE, status: 'suggestion', is_suggestion: true,
        suggested_source_ids: [...fake.node(SEC.park).source_refs], is_unassigned: undefined });
    await openApp(page);
    const park = section(page, SEC.park);

    await expect(park.getByText('Parking Lot', { exact: true })).toBeVisible();
    await expect(park.getByText('AI Suggestion', { exact: true })).toHaveCount(0);
});
