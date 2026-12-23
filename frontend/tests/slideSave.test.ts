// Saving a section's slides: shown at once, saved whole a second after the last change, one request at a time.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SlidePlan } from '../src/api';
import { node, PROJECT_ID, root } from './fixtures';

vi.mock('../src/api', async (original) => {
    const real = await original<typeof import('../src/api')>();
    return {
        ...real,
        api: { getDraftStructure: vi.fn(), getSectionConcepts: vi.fn(), saveSlides: vi.fn(), setSlideTarget: vi.fn() },
    };
});

import { api } from '../src/api';
import { useAppStore } from '../src/store';

const mocked = vi.mocked(api);
const plan = (n: number, text: string): SlidePlan => ({
    id: `p${n}`, title: `Part ${n}`, slide_type: 'documentary', content_markdown: text, source_slide_ids: [], origin: 'edited',
});
const stale = () => Object.assign(new Error('409'), { isAxiosError: true, response: { status: 409, data: { detail: { reason: 'stale', rev: 5 } } } });
const unprocessable = () => Object.assign(new Error('422'), { isAxiosError: true, response: { status: 422, data: { detail: { problems: ['plan 1: bad'] } } } });

const dough = node({
    id: 'sec-dough', title: 'Dough', content_markdown: 'Knead.',
    slide_plans: { rev: 2, plans: [plan(1, 'Knead.')], notice: null, stored: true },
});
const planOf = () => useAppStore.getState().structure.find(n => n.id === 'sec-dough')!;

beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});
    useAppStore.setState({ projectId: PROJECT_ID, structure: [root, dough], sectionConcepts: {}, projectStatus: 'ready', planMessages: {} });
    mocked.getSectionConcepts.mockResolvedValue({});
});
afterEach(() => vi.useRealTimers());

describe('updateNodePlans', () => {
    it('shows the change at once and saves only the last list, a second after the last change', async () => {
        mocked.saveSlides.mockResolvedValue({ rev: 3, content_markdown: '## Part 1\n\nKnead well.' });
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'Knead')]);
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'Knead well.')]);
        expect(planOf().slide_plans!.plans[0].content_markdown).toBe('Knead well.');
        await vi.advanceTimersByTimeAsync(999);
        expect(mocked.saveSlides).not.toHaveBeenCalled();
        await vi.advanceTimersByTimeAsync(1);
        expect(mocked.saveSlides).toHaveBeenCalledExactlyOnceWith('sec-dough', 2, [plan(1, 'Knead well.')]);
        expect(planOf().slide_plans!.rev).toBe(3);
        expect(planOf().content_markdown).toBe('## Part 1\n\nKnead well.');
    });

    it('sends nothing until a change is made', async () => {
        await vi.advanceTimersByTimeAsync(5000);
        expect(mocked.saveSlides).not.toHaveBeenCalled();
    });

    it('sends a change made during a save afterwards, with the rev the first save returned', async () => {
        let finish!: (v: { rev: number; content_markdown: string }) => void;
        mocked.saveSlides.mockImplementationOnce(() => new Promise(r => { finish = r; }));
        mocked.saveSlides.mockResolvedValueOnce({ rev: 4, content_markdown: 'B' });
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'A')]);
        await vi.advanceTimersByTimeAsync(1000);
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'B')]);
        await vi.advanceTimersByTimeAsync(1000);
        expect(mocked.saveSlides).toHaveBeenCalledTimes(1);
        finish({ rev: 3, content_markdown: 'A' });
        await vi.advanceTimersByTimeAsync(0);
        expect(mocked.saveSlides).toHaveBeenCalledTimes(2);
        expect(mocked.saveSlides).toHaveBeenLastCalledWith('sec-dough', 3, [plan(1, 'B')]);
    });

    it('reloads the section and says so when the api reports it changed elsewhere', async () => {
        mocked.saveSlides.mockRejectedValue(stale());
        mocked.getDraftStructure.mockResolvedValue([root, { ...dough, slide_plans: { rev: 5, plans: [plan(1, 'Theirs')], notice: null, stored: true } }]);
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'Mine')]);
        await vi.advanceTimersByTimeAsync(1000);
        expect(mocked.getDraftStructure).toHaveBeenCalledTimes(1);
        expect(planOf().slide_plans!.plans[0].content_markdown).toBe('Theirs');
        expect(useAppStore.getState().planMessages['sec-dough']).toBe('This section changed elsewhere; reloaded.');
    });

    it('shows the problems when the api refuses the slides', async () => {
        mocked.saveSlides.mockRejectedValue(unprocessable());
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'x')]);
        await vi.advanceTimersByTimeAsync(1000);
        expect(useAppStore.getState().planMessages['sec-dough']).toContain('plan 1: bad');
        expect(planOf().slide_plans!.plans[0].content_markdown).toBe('x');
    });

    it('keeps slides that are waiting to be saved when the outline is read again', async () => {
        mocked.getDraftStructure.mockResolvedValue([root, dough]);
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'Typed')]);
        await useAppStore.getState().fetchStructure();
        expect(planOf().slide_plans!.plans[0].content_markdown).toBe('Typed');
    });

    it('shows the stored slides and sends nothing more when the api reports a change elsewhere while the user edited again', async () => {
        let fail!: (e: unknown) => void;
        mocked.saveSlides.mockImplementationOnce(() => new Promise((_, r) => { fail = r; }));
        mocked.getDraftStructure.mockResolvedValue([root, { ...dough, slide_plans: { rev: 5, plans: [plan(1, 'Theirs')], notice: null, stored: true } }]);
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'A')]);
        await vi.advanceTimersByTimeAsync(1000);
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'B')]);
        fail(stale());
        await vi.advanceTimersByTimeAsync(0);
        expect(planOf().slide_plans!.plans[0].content_markdown).toBe('Theirs');
        await vi.advanceTimersByTimeAsync(5000);
        expect(mocked.saveSlides).toHaveBeenCalledTimes(1);
        expect(planOf().slide_plans!.plans[0].content_markdown).toBe('Theirs');
    });

    it('clears the could-not-be-saved message when a later save lands', async () => {
        mocked.saveSlides.mockRejectedValueOnce(unprocessable());
        mocked.saveSlides.mockResolvedValueOnce({ rev: 3, content_markdown: 'y' });
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'x')]);
        await vi.advanceTimersByTimeAsync(1000);
        expect(useAppStore.getState().planMessages['sec-dough']).toContain('plan 1: bad');
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'y')]);
        await vi.advanceTimersByTimeAsync(1000);
        expect(mocked.saveSlides).toHaveBeenCalledTimes(2);
        expect(useAppStore.getState().planMessages['sec-dough']).toBeUndefined();
    });

    it('drops the derived-slides notice and marks the slides stored as soon as the user edits', () => {
        const derived = { ...dough, content_markdown: '', slide_plans: { rev: 0, plans: [plan(1, 'Knead.')], notice: 'Derived from the text.', stored: false } };
        useAppStore.setState({ structure: [root, derived] });
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'Knead more.')]);
        expect(planOf().slide_plans!.notice).toBeNull();
        expect(planOf().slide_plans!.stored).toBe(true);
    });

    it('keeps both the waiting slides and their preview text when the outline is read again', async () => {
        mocked.getDraftStructure.mockResolvedValue([root, dough]);
        mocked.saveSlides.mockResolvedValue({ rev: 3, content_markdown: '## Part 1\n\nTyped' });
        useAppStore.setState({ structure: [root, { ...dough, content_markdown: 'Local preview.' }] });
        useAppStore.getState().updateNodePlans('sec-dough', [plan(1, 'Typed')]);
        await useAppStore.getState().fetchStructure();
        expect(planOf().slide_plans!.plans[0].content_markdown).toBe('Typed');
        expect(planOf().content_markdown).toBe('Local preview.');
    });
});

describe('setSlideTarget', () => {
    it('shows the number at once and saves the last one after half a second', async () => {
        mocked.setSlideTarget.mockResolvedValue({});
        useAppStore.getState().setSlideTarget('sec-dough', 4);
        useAppStore.getState().setSlideTarget('sec-dough', 5);
        expect(planOf().slide_target).toBe(5);
        await vi.advanceTimersByTimeAsync(499);
        expect(mocked.setSlideTarget).not.toHaveBeenCalled();
        await vi.advanceTimersByTimeAsync(1);
        expect(mocked.setSlideTarget).toHaveBeenCalledExactlyOnceWith('sec-dough', 5);
    });
    it('saves null for reset', async () => {
        mocked.setSlideTarget.mockResolvedValue({});
        useAppStore.getState().setSlideTarget('sec-dough', null);
        await vi.advanceTimersByTimeAsync(500);
        expect(mocked.setSlideTarget).toHaveBeenCalledExactlyOnceWith('sec-dough', null);
    });
});
