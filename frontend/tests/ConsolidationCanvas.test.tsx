// Ordering: the order sections are drawn in, and which sections a parked slide can be moved to.
// SynthBlock is replaced by a stub so that only the canvas's own rules are under test.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { TargetDraftNode } from '../src/api';
import { node, PROJECT_ID, root } from './fixtures';

vi.mock('../src/api', async (original) => {
    const real = await original<typeof import('../src/api')>();
    return { ...real, api: { getDraftStructure: vi.fn(), getSectionConcepts: vi.fn() } };
});

vi.mock('../src/components/SynthBlock', () => ({
    SynthBlock: ({ node, sections }: { node: TargetDraftNode; sections: { title: string }[] }) => (
        <div data-testid="section" data-move-targets={sections.map(s => s.title).join('|')}>{node.title}</div>
    ),
}));

import { api } from '../src/api';
import { ConsolidationCanvas } from '../src/components/ConsolidationCanvas';
import { useAppStore } from '../src/store';

function draw(structure: TargetDraftNode[]) {
    vi.mocked(api.getDraftStructure).mockResolvedValue(structure);
    vi.mocked(api.getSectionConcepts).mockResolvedValue({});
    useAppStore.setState({ projectId: PROJECT_ID, structure, sectionConcepts: {}, projectStatus: 'ready' });
    render(<ConsolidationCanvas projectId={PROJECT_ID} setProjectId={() => {}} discipline="" />);
    return screen.queryAllByTestId('section').map(el => el.textContent);
}

beforeEach(() => vi.spyOn(console, 'error').mockImplementation(() => {}));

describe('the order of sections', () => {
    it('draws the groups as introduction, safety, technical, assessment, whatever order the api sent', () => {
        const titles = draw([
            root,
            node({ id: 'quiz', title: 'Quiz', section_type: 'mandatory_assessment' }),
            node({ id: 'dough', title: 'Mixing the dough', section_type: 'technical' }),
            node({ id: 'burns', title: 'Avoiding burns', section_type: 'mandatory_safety' }),
            node({ id: 'welcome', title: 'Welcome', section_type: 'introduction' }),
        ]);
        expect(titles).toEqual(['Welcome', 'Avoiding burns', 'Mixing the dough', 'Quiz']);
        expect(screen.getAllByRole('heading', { level: 3 }).map(h => h.textContent))
            .toEqual(['Introduction', 'Safety & Compliance', 'Technical Content', 'Assessment']);
    });

    it('keeps top-level sections of one group in the order the api sent', () => {
        const titles = draw([
            root,
            node({ id: 'b', title: 'Baking', order: 2 }),
            node({ id: 'a', title: 'Mixing the dough', order: 1 }),
        ]);
        expect(titles).toEqual(['Baking', 'Mixing the dough']);
    });

    it('puts each sub-section straight after its parent, sorted by its order', () => {
        const titles = draw([
            root,
            node({ id: 'dough', title: 'Mixing the dough' }),
            node({ id: 'oven', title: 'Baking' }),
            node({ id: 'steam', title: 'Steam', parent_id: 'oven', order: 2, level: 1 }),
            node({ id: 'knead', title: 'Kneading', parent_id: 'dough', order: 2, level: 1 }),
            node({ id: 'heat', title: 'Oven heat', parent_id: 'oven', order: 1, level: 1 }),
            node({ id: 'flour', title: 'Choosing flour', parent_id: 'dough', order: 1, level: 1 }),
            node({ id: 'rye', title: 'Rye flour', parent_id: 'flour', order: 1, level: 2 }),
        ]);
        expect(titles).toEqual(['Mixing the dough', 'Choosing flour', 'Rye flour', 'Kneading', 'Baking', 'Oven heat', 'Steam']);
    });

    it('draws a sub-section in the group of its top-level parent, whatever its own type says', () => {
        const titles = draw([
            root,
            node({ id: 'dough', title: 'Mixing the dough', section_type: 'technical' }),
            node({ id: 'welcome', title: 'Welcome', section_type: 'introduction' }),
            node({ id: 'tools', title: 'Tools you need', parent_id: 'welcome', section_type: 'technical', level: 1 }),
        ]);
        expect(titles).toEqual(['Welcome', 'Tools you need', 'Mixing the dough']);
    });

    it('treats a section without a type as technical content', () => {
        const titles = draw([root, node({ id: 'misc', title: 'Odds and ends', section_type: undefined })]);
        expect(titles).toEqual(['Odds and ends']);
        expect(screen.getByRole('heading', { level: 3 }).textContent).toBe('Technical Content');
    });

    it('draws every section exactly once and never the project itself', () => {
        const titles = draw([
            root,
            node({ id: 'dough', title: 'Mixing the dough' }),
            node({ id: 'knead', title: 'Kneading', parent_id: 'dough', level: 1 }),
            node({ id: 'oven', title: 'Baking' }),
        ]);
        expect([...titles].sort()).toEqual(['Baking', 'Kneading', 'Mixing the dough']);
    });

    it('says the outline is empty when the project has no sections', () => {
        expect(draw([root])).toEqual([]);
        expect(screen.getByText('Ready to Consolidate')).toBeTruthy();
    });
});

describe('where a parked slide can be moved', () => {
    it('offers every section, sub-sections too, and never the parking lot or the project', () => {
        draw([
            root,
            node({ id: 'dough', title: 'Mixing the dough' }),
            node({ id: 'knead', title: 'Kneading', parent_id: 'dough', level: 1 }),
            node({ id: 'park', title: 'Unassigned / For Review', is_unassigned: true }),
            node({ id: 'park-old', title: '⚠️ Unassigned / For Review' }), // older projects carry only the title
        ]);
        const offered = screen.getAllByTestId('section')[0].getAttribute('data-move-targets');
        expect(offered).toBe('Mixing the dough|Kneading');
    });
});
