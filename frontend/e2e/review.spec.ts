// The extraction review screen. The fake api reads the same fixture files as the real one and keeps its reviewer rules.
import { test, expect, openApp } from './world';
import { FakeReview } from './fake-api';
import type { FakeApi } from './fake-api';
import type { Locator, Page } from '@playwright/test';

const VERDICTS = '/extraction-review/verdicts';
const TEAM = 'This empties the retry buffer.'; // a proposed warning, suggested caution (ops-internal)
const ROTATE = 'Keep two copies of the old file'; // a proposed warning, suggested note, source changed (ops-internal)
const HANDOVER = 'Never leave a handover note unsigned.'; // a proposed warning, suggested warning (security-internal)
const PURGE = 'The retention window is 7 days'; // a term
const REPLAY = 'the retention window is 14 days'; // a term
const AUDIT = 'the retention window is 30 days'; // a term
const ROTATION = 'a rotation size of 4 GB'; // a term

async function openReview(page: Page, fake: FakeApi, review = new FakeReview({ scopes: ['ops-internal'] })) {
    fake.review = review;
    await openApp(page);
    await page.getByRole('button', { name: 'Extraction review' }).click();
    const dialog = page.getByRole('dialog', { name: 'Extraction review' });
    await expect(dialog.getByTestId('queue-row').first()).toBeVisible();
    return dialog;
}

const row = (dialog: Locator, text: string) => dialog.getByTestId('queue-row').filter({ hasText: text });
const rows = (dialog: Locator) => dialog.getByTestId('queue-row');
const pick = async (dialog: Locator, text: string) => {
    await row(dialog, text).click();
    await expect(dialog.getByTestId('piece-text')).toHaveText(text);
};
const tab = (dialog: Locator, name: string) => dialog.getByRole('tab', { name });

test('X1: the queue shows only the granted scopes, warnings first, and more with a second scope', async ({ page, fake }) => {
    const dialog = await openReview(page, fake);
    await expect(rows(dialog)).toHaveCount(7);
    await expect(row(dialog, HANDOVER)).toHaveCount(0);
    await expect(row(dialog, 'The handover window is 15 minutes.')).toHaveCount(0);
    await expect(rows(dialog).nth(0)).toContainText('proposed warning');
    await expect(rows(dialog).nth(1)).toContainText('proposed warning');
    for (let i = 2; i < 7; i++) await expect(rows(dialog).nth(i)).not.toContainText('warning');
    await expect(rows(dialog).nth(0)).toContainText('example-playbooks/runbooks/restart-relay.md:12-12');

    // granted both scopes, the second scope's pieces are there too
    await page.reload();
    const both = await openReview(page, fake, new FakeReview({ scopes: ['ops-internal', 'security-internal'] }));
    await expect(rows(both)).toHaveCount(9);
    await expect(row(both, HANDOVER)).toHaveCount(1);
    for (let i = 0; i < 3; i++) await expect(rows(both).nth(i)).toContainText('proposed warning');
    await expect(rows(both).nth(3)).not.toContainText('warning');
});

test('X2: the suggested type is preselected; a changed type is recorded and the piece moves to Decided', async ({ page, fake }) => {
    const dialog = await openReview(page, fake);
    await pick(dialog, TEAM);
    const type = dialog.getByTestId('warning-type');
    await expect(type).toHaveValue('caution');
    await expect(dialog.getByText('Suggested: caution')).toBeVisible();
    await type.selectOption('note');
    await dialog.getByTestId('verdict-approve').click();

    await expect(row(dialog, TEAM)).toHaveCount(0);
    expect(fake.callsTo('POST', VERDICTS).map(c => c.body)).toMatchObject([{ status: 'approved', chosen_type: 'note' }]);
    await tab(dialog, 'Decided').click();
    await expect(row(dialog, TEAM)).toContainText('approved as note');
    await row(dialog, TEAM).click();
    await expect(dialog.getByTestId('verdict-history').locator('li')).toHaveText([/^approved as note \(suggested caution\) · fake-user \(operations reviewer\) · /]);

    // a term has no type to choose
    await tab(dialog, 'To review').click();
    await pick(dialog, PURGE);
    await expect(dialog.getByTestId('warning-type')).toHaveCount(0);
    await dialog.getByTestId('verdict-approve').click();
    await expect(row(dialog, PURGE)).toHaveCount(0);
    expect(fake.callsTo('POST', VERDICTS).at(-1)?.body).toMatchObject({ status: 'approved', chosen_type: null });
});

test('X3: keys J and K move, A approves, R rejects; keys typed in the reason box do nothing', async ({ page, fake }) => {
    const dialog = await openReview(page, fake);
    await pick(dialog, PURGE);
    const selected = dialog.locator('[data-testid=queue-row][aria-current=true]');

    await page.keyboard.press('j');
    await expect(selected).not.toContainText(PURGE);
    await page.keyboard.press('k');
    await expect(selected).toContainText(PURGE);

    const box = dialog.getByLabel('Reason');
    await box.click();
    await page.keyboard.type('ajrk');
    await expect(box).toHaveValue('ajrk');
    await expect(selected).toContainText(PURGE);
    expect(fake.callsTo('POST', VERDICTS)).toHaveLength(0);
    await box.fill('');
    await box.blur();

    await page.keyboard.press('a');
    await expect(row(dialog, PURGE)).toHaveCount(0);
    await pick(dialog, REPLAY);
    await page.keyboard.press('r');
    await expect(row(dialog, REPLAY)).toHaveCount(0);
    expect(fake.callsTo('POST', VERDICTS).map(c => (c.body as { status: string }).status)).toEqual(['approved', 'rejected']);
});

test('X4: a changed source shows the banner, Approve is disabled and Reject works', async ({ page, fake }) => {
    const dialog = await openReview(page, fake);
    await pick(dialog, ROTATE);
    await expect(dialog.getByTestId('source-changed')).toHaveText('The source changed since this piece was found.');
    await expect(dialog.getByTestId('verdict-approve')).toBeDisabled();
    await expect(dialog.getByTestId('verdict-approve')).toHaveAttribute('title', /can be rejected, not approved/);
    await page.keyboard.press('a');
    expect(fake.callsTo('POST', VERDICTS)).toHaveLength(0);
    await dialog.getByTestId('verdict-reject').click();
    await expect(row(dialog, ROTATE)).toHaveCount(0);
    await tab(dialog, 'Decided').click();
    await expect(row(dialog, ROTATE)).toContainText('rejected');
    // another piece shows no banner
    await tab(dialog, 'To review').click();
    await pick(dialog, PURGE);
    await expect(dialog.getByTestId('source-changed')).toHaveCount(0);
});

test('X5: Withdraw returns a decided piece to To review; the history keeps every entry, newest first', async ({ page, fake }) => {
    const dialog = await openReview(page, fake);
    await pick(dialog, AUDIT);
    await dialog.getByLabel('Reason').fill('wrong window');
    await dialog.getByTestId('verdict-reject').click();
    await expect(row(dialog, AUDIT)).toHaveCount(0);
    await tab(dialog, 'Decided').click();
    await row(dialog, AUDIT).click();
    await expect(dialog.getByTestId('verdict-withdraw')).toBeVisible();
    await dialog.getByTestId('verdict-withdraw').click();
    await expect(row(dialog, AUDIT)).toHaveCount(0);

    await tab(dialog, 'To review').click();
    await pick(dialog, AUDIT);
    await expect(dialog.getByTestId('verdict-withdraw')).toHaveCount(0);
    const items = dialog.getByTestId('verdict-history').locator('li');
    await expect(items).toHaveCount(2);
    await expect(items.nth(0)).toContainText('unreviewed · fake-user (operations reviewer)');
    await expect(items.nth(1)).toContainText('rejected · fake-user (operations reviewer)');
    await expect(items.nth(1)).toContainText(' · wrong window');
    // and it can be approved again
    await dialog.getByTestId('verdict-approve').click();
    await expect(row(dialog, AUDIT)).toHaveCount(0);
    expect(fake.review!.entries.map(e => e.seq)).toEqual([1, 2, 3]);
});

test('X6: verdicts survive a page reload', async ({ page, fake }) => {
    const dialog = await openReview(page, fake);
    await pick(dialog, ROTATION);
    await dialog.getByTestId('verdict-approve').click();
    await expect(row(dialog, ROTATION)).toHaveCount(0);
    await page.reload();
    await page.getByRole('button', { name: 'Extraction review' }).click();
    const again = page.getByRole('dialog', { name: 'Extraction review' });
    await expect(rows(again)).toHaveCount(6);
    await expect(row(again, ROTATION)).toHaveCount(0);
    await tab(again, 'Decided').click();
    await expect(row(again, ROTATION)).toContainText('approved');
    await row(again, ROTATION).click();
    await expect(again.getByTestId('verdict-history').locator('li')).toHaveCount(1);
});

test('X9: /extraction-review opens the screen on load', async ({ page, fake }) => {
    fake.review = new FakeReview({ scopes: ['ops-internal'] });
    await page.goto('/extraction-review');
    await expect(page.getByRole('dialog', { name: 'Extraction review' })).toBeVisible();
});

test('X7: a piece that changed since it was opened refuses the verdict, shows why and reloads', async ({ page, fake }) => {
    const dialog = await openReview(page, fake);
    await pick(dialog, PURGE);
    fake.review!.changeText('#purge-term', 'The retention window is 9 days');
    await dialog.getByTestId('verdict-approve').click();
    await expect(dialog.getByTestId('verdict-error')).toHaveText('This piece changed since you opened it. Reload it.');
    await expect(dialog.getByTestId('piece-text')).toHaveText('The retention window is 9 days');
    await expect(row(dialog, 'The retention window is 9 days')).toHaveCount(1);
    expect(fake.review!.entries).toHaveLength(0);
    // the reloaded piece can be decided
    await dialog.getByTestId('verdict-approve').click();
    await expect(row(dialog, 'The retention window is 9 days')).toHaveCount(0);

    // any other refusal shows its message too
    await pick(dialog, REPLAY);
    fake.failNext('POST', VERDICTS, 422, 'already approved');
    await dialog.getByTestId('verdict-approve').click();
    await expect(dialog.getByTestId('verdict-error')).toHaveText('already approved');
    await expect(row(dialog, REPLAY)).toHaveCount(1);
});

test('X8: with writes off or no ledger the buttons are disabled with the reason, and nothing is sent', async ({ page, fake }) => {
    const dialog = await openReview(page, fake, new FakeReview({ scopes: ['ops-internal'], writesEnabled: false }));
    await pick(dialog, PURGE);
    await expect(dialog.getByTestId('verdict-disabled-why')).toContainText('writes are off');
    await expect(dialog.getByTestId('verdict-approve')).toBeDisabled();
    await expect(dialog.getByTestId('verdict-reject')).toBeDisabled();
    await page.keyboard.press('a');
    await page.keyboard.press('r');
    await page.waitForTimeout(200);
    expect(fake.callsTo('POST', VERDICTS)).toHaveLength(0);

    // no ledger: the same
    await page.reload();
    const noLedger = await openReview(page, fake, new FakeReview({ scopes: ['ops-internal'], ledger: false }));
    await pick(noLedger, PURGE);
    await expect(noLedger.getByTestId('verdict-disabled-why')).toContainText('No review ledger');
    await expect(noLedger.getByTestId('verdict-approve')).toBeDisabled();
    await expect(noLedger.getByTestId('verdict-reject')).toBeDisabled();
    await page.keyboard.press('a');
    await page.waitForTimeout(200);
    expect(fake.callsTo('POST', VERDICTS)).toHaveLength(0);
});

test('X10: the entry is hidden when the feature is off or no scope is granted', async ({ page, fake }) => {
    await openApp(page);
    await expect(page.getByRole('button', { name: 'Extraction review' })).toHaveCount(0);
    fake.review = new FakeReview({ scopes: [] });
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Consolidated Outline' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Extraction review' })).toHaveCount(0);
});
