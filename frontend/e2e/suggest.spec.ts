import type { FakeApi } from './fake-api';
import { test, expect, openApp, section, slideIds, reviewRow, SEC, TITLE } from './world';

const SUGGEST = '/draft/unplaced/suggest';
const PLACED = [SEC.intro, SEC.safety, SEC.wheels, SEC.dough, SEC.shape, SEC.rest];
const WHY = {
    bake_p7: 'Its kneading terms match that section.',
    bike_p5: 'Its spoke terms match that section.',
    plant_p2: 'Its pruning-shear warning matches that section.',
};

/** An outline parked before suggestions existed: nothing is proposed for any slide. */
function olderProject(fake: FakeApi) {
    const park = fake.node(SEC.park);
    park.unplaced = park.unplaced!.map(u => ({ ...u, section_id: null, section_title: null, kind: 'none', reason: 'Parked before reasons were recorded.' }));
    fake.suggestions = {
        bake_p7: { section_id: SEC.dough, reason: WHY.bake_p7 },
        bike_p5: { section_id: SEC.wheels, reason: WHY.bike_p5 },
        plant_p2: { section_id: SEC.safety, reason: WHY.plant_p2 },
    };
}

test('S1: "Suggest homes" fills in a suggestion and a reason for each parked slide', async ({ page, fake }) => {
    olderProject(fake);
    await openApp(page);
    const park = section(page, SEC.park);
    await expect(park.getByText('No suggestion')).toHaveCount(3);
    fake.delayNext('POST', SUGGEST, 600);

    await park.getByRole('button', { name: 'Suggest homes' }).click();

    await expect(park.getByRole('button', { name: 'Suggesting…' })).toBeDisabled();
    await expect(reviewRow(park, WHY.bake_p7).getByText(`Suggested: ${TITLE[SEC.dough]}`)).toBeVisible();
    await expect(reviewRow(park, WHY.bike_p5).getByText(`Suggested: ${TITLE[SEC.wheels]}`)).toBeVisible();
    await expect(reviewRow(park, WHY.plant_p2).getByText(`Suggested: ${TITLE[SEC.safety]}`)).toBeVisible();
    await expect(park.getByText('No suggestion')).toHaveCount(0);
    await expect(park.getByRole('button', { name: 'Suggest homes' })).toBeEnabled();
});

test('S2: suggesting moves nothing', async ({ page, fake }) => {
    olderProject(fake);
    await openApp(page);
    const park = section(page, SEC.park);
    const before = Object.fromEntries(PLACED.map(id => [id, fake.slidesOf(id)]));

    await park.getByRole('button', { name: 'Suggest homes' }).click();
    await expect(park.getByText(/^Suggested: /)).toHaveCount(3);

    for (const id of PLACED) await expect(slideIds(section(page, id))).toHaveText(before[id]);
    await expect(slideIds(park)).toHaveText(['bake_p7', 'bike_p5', 'plant_p2']);
    await expect(park.getByRole('button', { name: /Dismissed \(/ })).toHaveCount(0);
    expect(fake.callsTo('POST', '/draft/unplaced/resolve')).toEqual([]);
    expect(fake.callsTo('PUT', '/draft/node/map')).toEqual([]);
});

test('S3: a suggestion is applied only when that slide\'s Accept is pressed', async ({ page, fake }) => {
    olderProject(fake);
    await openApp(page);
    const park = section(page, SEC.park);
    await park.getByRole('button', { name: 'Suggest homes' }).click();

    await reviewRow(park, WHY.bike_p5).getByRole('button', { name: 'Accept' }).click();

    await expect(slideIds(section(page, SEC.wheels))).toHaveText(['bike_p3', 'bike_p4', 'bike_p5']);
    await expect(slideIds(park)).toHaveText(['bake_p7', 'plant_p2']);
    await expect(slideIds(section(page, SEC.dough))).toHaveText(['bake_p2', 'bake_p3', 'bake_p4']);
    await expect(slideIds(section(page, SEC.safety))).toHaveText(['plant_p1']);
    await expect(park.getByText(/^Suggested: /)).toHaveCount(2);
});

test('S4: "Suggest homes" starts no outline generation and no synthesis', async ({ page, fake }) => {
    olderProject(fake);
    await openApp(page);
    const park = section(page, SEC.park);

    await park.getByRole('button', { name: 'Suggest homes' }).click();
    await expect(park.getByText(/^Suggested: /)).toHaveCount(3);

    expect(fake.callsTo('POST', SUGGEST).map(c => c.body)).toEqual([{ node_id: SEC.park }]);
    expect(fake.calls.filter(c => c.path.startsWith('/project/') || c.path.startsWith('/synthesis/'))).toEqual([]);
    // Apart from the one suggest request, the page only read.
    expect(fake.calls.filter(c => c.method !== 'GET' && c.path !== SUGGEST && !c.path.startsWith('/source/'))).toEqual([]);
});

test('S5: a failed "Suggest homes" is announced and the button works again', async ({ page, fake, alerts }) => {
    olderProject(fake);
    await openApp(page);
    const park = section(page, SEC.park);
    fake.failNext('POST', SUGGEST, 500, 'suggestions are unavailable');

    await park.getByRole('button', { name: 'Suggest homes' }).click();

    await expect.poll(() => alerts).toEqual(['Failed to suggest homes']);
    const button = park.getByRole('button', { name: 'Suggest homes' });
    await expect(button).toBeEnabled();
    await expect(park.getByText('No suggestion')).toHaveCount(3);
    await button.click();
    await expect(park.getByText(/^Suggested: /)).toHaveCount(3);
});
