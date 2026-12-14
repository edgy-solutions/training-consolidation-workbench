// The wait after "Synthesize Block": it follows the section's status, not whether the section has text,
// and a failure gives the button back with the reason.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError } from 'axios';
import { node } from './fixtures';

vi.mock('../src/api', async (original) => {
    const real = await original<typeof import('../src/api')>();
    return {
        ...real,
        api: {
            getSlideDetails: vi.fn(async (id: string) => ({ id, s3_url: '', text_preview: '', concepts: [] })),
            mapSlideToNode: vi.fn(),
            triggerSynthesis: vi.fn(),
            getSynthesisPreview: vi.fn(),
        },
    };
});

import { api } from '../src/api';
import { SynthBlock } from '../src/components/SynthBlock';

const mocked = vi.mocked(api);
const dough = node({ id: 'sec-dough', title: 'Mixing the dough', source_refs: ['bake_p1', 'bake_p2'] });
const POLL_WAIT = { timeout: 6_000 };

function draw() {
    const onRefresh = vi.fn();
    render(<SynthBlock node={dough} sections={[]} onRefresh={onRefresh} />);
    return { onRefresh, user: userEvent.setup() };
}

beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    mocked.triggerSynthesis.mockReset().mockResolvedValue({ status: 'queued', run_id: 'sec-dough' });
    mocked.getSynthesisPreview.mockReset();
});

describe('waiting for a synthesis', () => {
    it('keeps waiting while the section is drafting, even though its old text is there', async () => {
        mocked.getSynthesisPreview
            .mockResolvedValueOnce({ content: 'The old dough text.', status: 'drafting' })
            .mockResolvedValue({ content: 'The new dough text.', status: 'complete' });
        const { onRefresh, user } = draw();

        await user.click(screen.getByRole('button', { name: 'Synthesize Block' }));
        await waitFor(() => expect(mocked.getSynthesisPreview).toHaveBeenCalledTimes(1), POLL_WAIT);
        expect((screen.getByRole('button', { name: 'Synthesizing...' }) as HTMLButtonElement).disabled).toBe(true);
        expect(onRefresh).not.toHaveBeenCalled();

        await waitFor(() => expect((screen.getByRole('button', { name: 'Synthesize Block' }) as HTMLButtonElement).disabled).toBe(false), POLL_WAIT);
        expect(mocked.getSynthesisPreview).toHaveBeenCalledTimes(2);
        expect(onRefresh).toHaveBeenCalledTimes(1);
        expect(screen.queryByRole('alert')).toBeNull();
    }, 15_000);

    it('gives the button back after a failure and says what failed', async () => {
        mocked.getSynthesisPreview.mockResolvedValue({ content: '', status: 'error', error: 'the model call timed out' });
        const { onRefresh, user } = draw();

        await user.click(screen.getByRole('button', { name: 'Synthesize Block' }));
        await waitFor(() => expect((screen.getByRole('button', { name: 'Synthesize Block' }) as HTMLButtonElement).disabled).toBe(false), POLL_WAIT);
        expect(screen.getByRole('alert').textContent).toBe('Synthesis failed: the model call timed out');
        expect(onRefresh).toHaveBeenCalledTimes(1);
    }, 15_000);

    it('says so at once when the synthesis cannot start', async () => {
        const refused = new AxiosError('Request failed');
        refused.response = { status: 409, data: { detail: 'this section is already being drafted' } } as never;
        mocked.triggerSynthesis.mockRejectedValue(refused);
        const { user } = draw();

        await user.click(screen.getByRole('button', { name: 'Synthesize Block' }));
        expect((await screen.findByRole('alert')).textContent).toBe(
            'Synthesis could not start: this section is already being drafted');
        expect((screen.getByRole('button', { name: 'Synthesize Block' }) as HTMLButtonElement).disabled).toBe(false);
        expect(mocked.getSynthesisPreview).not.toHaveBeenCalled();
    });
});
