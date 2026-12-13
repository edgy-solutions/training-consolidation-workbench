// Slide order inside one section: what a drag saves, and what it must leave alone.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import type { TargetDraftNode } from '../src/api';
import { node } from './fixtures';

vi.mock('../src/api', async (original) => {
    const real = await original<typeof import('../src/api')>();
    return {
        ...real,
        api: {
            getSlideDetails: vi.fn(async (id: string) => ({ id, s3_url: '', text_preview: '', concepts: [] })),
            mapSlideToNode: vi.fn(),
        },
    };
});

import { api } from '../src/api';
import { SynthBlock } from '../src/components/SynthBlock';

const mocked = vi.mocked(api);
const dough = node({ id: 'sec-dough', title: 'Mixing the dough', source_refs: ['bake_p1', 'bake_p2', 'bake_p3'] });

const drag = (activeId: string, overId: string) => act(() => {
    window.dispatchEvent(new CustomEvent('slide-reorder', { detail: { activeId, overId } }));
});

// The slide ids as the person reads them down the section's list
const shownOrder = (container: HTMLElement) =>
    [...container.querySelectorAll('span')].map(s => s.textContent ?? '').filter(t => /^bake_p\d+$/.test(t));

function draw(n: TargetDraftNode = dough) {
    const onRefresh = vi.fn();
    const view = render(<SynthBlock node={n} sections={[]} onRefresh={onRefresh} />);
    return { ...view, onRefresh };
}

beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    mocked.mapSlideToNode.mockResolvedValue({});
});

describe('reordering the slides of a section', () => {
    it('moves the dragged slide, shows the new order at once and saves the whole list in that order', async () => {
        const { container, onRefresh } = draw();
        expect(shownOrder(container)).toEqual(['bake_p1', 'bake_p2', 'bake_p3']);

        drag('bake_p3', 'bake_p1');

        expect(shownOrder(container)).toEqual(['bake_p3', 'bake_p1', 'bake_p2']);
        expect(mocked.mapSlideToNode).toHaveBeenCalledExactlyOnceWith('sec-dough', ['bake_p3', 'bake_p1', 'bake_p2']);
        await waitFor(() => expect(onRefresh).toHaveBeenCalled());
    });

    it('neither loses nor doubles a slide', () => {
        const { container } = draw();
        drag('bake_p1', 'bake_p3');
        expect([...shownOrder(container)].sort()).toEqual(['bake_p1', 'bake_p2', 'bake_p3']);
    });

    it('ignores a drag that belongs to another section', () => {
        const { container } = draw();
        drag('bike_p1', 'bike_p2');
        drag('bake_p1', 'bike_p2');
        expect(mocked.mapSlideToNode).not.toHaveBeenCalled();
        expect(shownOrder(container)).toEqual(['bake_p1', 'bake_p2', 'bake_p3']);
    });

    it('saves nothing when the slide is dropped where it was', () => {
        draw();
        drag('bake_p2', 'bake_p2');
        expect(mocked.mapSlideToNode).not.toHaveBeenCalled();
    });

    it('asks for the outline again when the api refuses, so the old order comes back', async () => {
        mocked.mapSlideToNode.mockRejectedValue(new Error('409'));
        const { onRefresh } = draw();
        drag('bake_p3', 'bake_p1');
        await waitFor(() => expect(onRefresh).toHaveBeenCalled());
    });

    it('follows the order the api sends afterwards', () => {
        const { container, rerender } = draw();
        drag('bake_p3', 'bake_p1');
        rerender(<SynthBlock node={{ ...dough, source_refs: ['bake_p2', 'bake_p1', 'bake_p3'] }} sections={[]} onRefresh={() => {}} />);
        expect(shownOrder(container)).toEqual(['bake_p2', 'bake_p1', 'bake_p3']);
    });
});

describe('what a section says about its slides', () => {
    it('counts its own slides and not the ones that are only also relevant', () => {
        draw({ ...dough, also_relevant_ids: ['bike_p4', 'bike_p5'] });
        expect(screen.getByText('3 Sources')).toBeTruthy();
        expect(screen.getByRole('button', { name: /Also relevant \(2\)/ })).toBeTruthy();
    });

    it('lists the slides a suggested section would take, not its empty own list', () => {
        const { container } = draw(node({
            id: 'sec-new', title: 'Shaping', is_suggestion: true, suggested_source_ids: ['bake_p8', 'bake_p9'],
        }));
        expect(shownOrder(container)).toEqual(['bake_p8', 'bake_p9']);
        expect(within(container).getByText('2 Sources')).toBeTruthy();
    });
});
