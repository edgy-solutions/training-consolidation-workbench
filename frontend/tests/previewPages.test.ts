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

    it('with no deck, lists a section with unsaved edits by its live pages', () => {
        const pages = view({ a: [page('a/1:1')], b: [page('b/1:1')] }, null);
        const live = { a: [page('a/1:1'), page('a/1:2', { continued: true })] };
        expect(courseRows(pages, ['a', 'b'], live).rows.map(p => p.page_id)).toEqual(['a/1:1', 'a/1:2', 'b/1:1']);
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

    // GET /draft/pages held open until the test lets it go.
    const held = () => {
        const out: Array<(v: PagesView) => void> = [];
        mocked.getDraftPages.mockImplementation(() => new Promise<PagesView>(r => { out.push(r); }));
        return out;
    };
    const ask = async () => {
        await useAppStore.getState().fetchStructure();
        await vi.advanceTimersByTimeAsync(600);
    };
    const secPages = (id: string) => view({ 'sec-dough': [page(id)] });

    it('asks again when a save lands while a request is out, and keeps only the newer answer', async () => {
        const out = held();
        const seen: Array<string | undefined> = [];
        const unsub = useAppStore.subscribe(s => { seen.push(s.pages?.sections['sec-dough']?.[0]?.page_id); });
        await ask();
        expect(out).toHaveLength(1);
        await ask(); // asked again while the first is out
        expect(out).toHaveLength(1);
        out[0](secPages('first'));
        await vi.advanceTimersByTimeAsync(0);
        expect(mocked.getDraftPages).toHaveBeenCalledTimes(2);
        expect(seen).not.toContain('first'); // the old answer is never shown, even in between
        out[1](secPages('second'));
        await vi.advanceTimersByTimeAsync(0);
        unsub();
        expect(useAppStore.getState().pages?.sections['sec-dough'][0].page_id).toBe('second');
        expect(seen).not.toContain('first');
    });

    it('does not show an answer for a project the user has left', async () => {
        const out = held();
        useAppStore.setState({ pages: view({ keep: [page('keep/1:1')] }) });
        await ask();
        useAppStore.setState({ projectId: 'other-project' });
        out[0](secPages('left'));
        await vi.advanceTimersByTimeAsync(0);
        expect(useAppStore.getState().pages?.sections.keep).toHaveLength(1);
        expect(useAppStore.getState().pages?.sections['sec-dough']).toBeUndefined();
    });

    describe('around a save', () => {
        const live = [page('sec-dough/1:1'), page('sec-dough/1:2', { continued: true })];

        it('keeps the live pages while a second edit is waiting when the first save lands', async () => {
            let finish!: (v: { rev: number; content_markdown: string }) => void;
            mocked.saveSlides.mockImplementationOnce(() => new Promise(r => { finish = r; }));
            useAppStore.setState({ pages: secPages('saved') });
            useAppStore.getState().updateNodePlans('sec-dough', plans);
            await vi.advanceTimersByTimeAsync(1000); // the first save is out
            useAppStore.getState().updateNodePlans('sec-dough', [{ ...plans[0], content_markdown: 'More.' }]);
            useAppStore.getState().setLivePages('sec-dough', live);
            finish({ rev: 1, content_markdown: 'Knead.' });
            await vi.advanceTimersByTimeAsync(0);
            expect(useAppStore.getState().livePages['sec-dough']).toEqual(live);
            expect(useAppStore.getState().pages?.sections['sec-dough'][0].page_id).toBe('saved');
            mocked.saveSlides.mockResolvedValue({ rev: 2, content_markdown: 'More.' });
            await vi.advanceTimersByTimeAsync(1500); // let the second save land, leaving nothing pending
        });

        it('asks for the pages again after a save lands', async () => {
            mocked.saveSlides.mockResolvedValue({ rev: 1, content_markdown: 'Knead.' });
            useAppStore.getState().updateNodePlans('sec-dough', plans);
            await vi.advanceTimersByTimeAsync(1000);
            expect(mocked.saveSlides).toHaveBeenCalledTimes(1);
            expect(mocked.getDraftPages).not.toHaveBeenCalled();
            await vi.advanceTimersByTimeAsync(500);
            expect(mocked.getDraftPages).toHaveBeenCalledTimes(1);
        });

        it('drops the live pages when the api reports the section changed elsewhere', async () => {
            mocked.saveSlides.mockRejectedValue(Object.assign(new Error('409'), {
                isAxiosError: true, response: { status: 409, data: { detail: { reason: 'stale', rev: 5 } } },
            }));
            useAppStore.getState().updateNodePlans('sec-dough', plans);
            useAppStore.getState().setLivePages('sec-dough', live);
            expect(useAppStore.getState().livePages['sec-dough']).toEqual(live);
            await vi.advanceTimersByTimeAsync(1000);
            expect(mocked.saveSlides).toHaveBeenCalledTimes(1);
            expect(useAppStore.getState().livePages['sec-dough']).toBeUndefined();
        });
    });

    it('empties the pages and the live pages when the discipline changes', () => {
        useAppStore.setState({ pages: secPages('x'), livePages: { 'sec-dough': [page('y')] } });
        useAppStore.getState().setDiscipline('other');
        expect(useAppStore.getState().pages).toBeNull();
        expect(useAppStore.getState().livePages).toEqual({});
    });
});
