// The pages the inspector draws: which a section's frames come from, and how the store gets and keeps them.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Page, PagesView, SlidePlan } from '../src/api';
import { node, PROJECT_ID, root } from './fixtures';

vi.mock('../src/api', async (original) => {
    const real = await original<typeof import('../src/api')>();
    return {
        ...real,
        api: {
            getDraftStructure: vi.fn(),
            getSectionConcepts: vi.fn(),
            getDraftPages: vi.fn(),
            saveSlides: vi.fn(),
        },
    };
});

import { api } from '../src/api';
import { courseRows, framesFor } from '../src/previewPages';
import { useAppStore } from '../src/store';

const mocked = vi.mocked(api);

const page = (id: string, extra: Partial<Page> = {}): Page => ({
    page_id: id, plan_id: id.split(':')[0], role: 'concept', slide_type: 'documentary', title: id, body: '', figure: null,
    sources: [], continued: false, ...extra,
});

const view = (sections: Record<string, Page[]>, deck: Page[] | null = null, problems: string[] = []): PagesView => ({ sections, deck, problems });

describe('which pages a section shows', () => {
    const saved = view({ a: [page('a/1:1')], b: [page('b/1:1'), page('b/1:2', { continued: true })] });

    it('the saved pages when nothing is unsaved', () => {
        expect(framesFor('b', saved, {}).map(p => p.page_id)).toEqual(['b/1:1', 'b/1:2']);
    });

    it('the live pages of a section with unsaved changes, and the saved pages of the others', () => {
        const live = { a: [page('a/1:1'), page('a/1:2', { continued: true })] };
        expect(framesFor('a', saved, live).map(p => p.page_id)).toEqual(['a/1:1', 'a/1:2']);
        expect(framesFor('b', saved, live)).toHaveLength(2);
    });

    it('none for a section the api sent no pages for, or before the first answer', () => {
        expect(framesFor('zzz', saved, {})).toEqual([]);
        expect(framesFor('a', null, {})).toEqual([]);
    });
});

describe('the course view', () => {
    it('lists the deck pages when there is a deck, in the deck order', () => {
        const deck = [page('title'), page('b/1:1'), page('a/1:1')];
        expect(courseRows(view({ a: [page('a/1:1')] }, deck), ['a'], {})).toEqual({ rows: deck, problems: [] });
    });

    it('lists the section pages in outline order, with the problems, when there is no deck', () => {
        const pages = view({ a: [page('a/1:1')], b: [page('b/1:1')] }, null, ['source deck x was not found']);
        const got = courseRows(pages, ['b', 'a'], {});
        expect(got.rows.map(p => p.page_id)).toEqual(['b/1:1', 'a/1:1']);
        expect(got.problems).toEqual(['source deck x was not found']);
    });

    it('is empty before the first answer', () => {
        expect(courseRows(null, ['a'], {})).toEqual({ rows: [], problems: [] });
    });
});

describe('the store keeps the pages', () => {
    const dough = node({ id: 'sec-dough', title: 'Mixing the dough', source_refs: ['bake_p1'] });
    const plans: SlidePlan[] = [{ id: 'sec-dough/1', title: 'Mixing the dough', slide_type: 'documentary', content_markdown: 'Knead.', source_slide_ids: ['bake_p1'], origin: 'edited' }];
    const planned = { ...dough, slide_plans: { rev: 0, plans, notice: null, stored: false } };

    beforeEach(() => {
        vi.useFakeTimers();
        vi.spyOn(console, 'error').mockImplementation(() => {});
        useAppStore.setState({
            projectId: PROJECT_ID, structure: [root, planned], sectionConcepts: {}, projectStatus: 'ready', pages: null, livePages: {},
        });
        mocked.getDraftStructure.mockResolvedValue([root, planned]);
        mocked.getSectionConcepts.mockResolvedValue({});
        mocked.getDraftPages.mockResolvedValue(view({ 'sec-dough': [page('sec-dough/1:1')] }));
    });
    afterEach(() => { vi.useRealTimers(); });

    it('asks for the pages once, 500 ms after the structure is read, however often it is read', async () => {
        await useAppStore.getState().fetchStructure();
        await useAppStore.getState().fetchStructure();
        await vi.advanceTimersByTimeAsync(499);
        expect(mocked.getDraftPages).not.toHaveBeenCalled();
        await vi.advanceTimersByTimeAsync(2);
        expect(mocked.getDraftPages).toHaveBeenCalledTimes(1);
        expect(mocked.getDraftPages).toHaveBeenCalledWith(PROJECT_ID);
        expect(useAppStore.getState().pages?.sections['sec-dough'].map(p => p.page_id)).toEqual(['sec-dough/1:1']);
    });

    it('keeps the last pages when a request fails, and says nothing', async () => {
        useAppStore.setState({ pages: view({ old: [page('old/1:1')] }) });
        mocked.getDraftPages.mockRejectedValue(new Error('down'));
        await useAppStore.getState().fetchStructure();
        await vi.advanceTimersByTimeAsync(600);
        expect(mocked.getDraftPages).toHaveBeenCalledTimes(1);
        expect(useAppStore.getState().pages?.sections.old).toHaveLength(1);
    });

    it('takes live pages only for a section with a save waiting, and drops them when the save lands', async () => {
        mocked.saveSlides.mockResolvedValue({ rev: 1, content_markdown: 'Knead.' });
        const live = [page('sec-dough/1:1'), page('sec-dough/1:2', { continued: true })];
        useAppStore.setState({ pages: view({ 'sec-dough': [page('sec-dough/1:1')] }) });

        useAppStore.getState().setLivePages('sec-dough', live); // nothing waiting: ignored
        expect(useAppStore.getState().livePages).toEqual({});

        useAppStore.getState().updateNodePlans('sec-dough', plans);
        useAppStore.getState().setLivePages('sec-dough', live);
        expect(useAppStore.getState().livePages['sec-dough']).toHaveLength(2);

        await vi.advanceTimersByTimeAsync(1_100); // the save goes out and lands
        expect(mocked.saveSlides).toHaveBeenCalledTimes(1);
        expect(useAppStore.getState().livePages).toEqual({});
        // the saved pages show the live ones at once, before the next answer
        expect(useAppStore.getState().pages?.sections['sec-dough']).toHaveLength(2);
    });
});
