// Placement state: what the page remembers about the open project and how a placement is saved.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TargetDraftNode } from '../src/api';
import { node, PROJECT_ID, root } from './fixtures';

vi.mock('../src/api', async (original) => {
    const real = await original<typeof import('../src/api')>();
    return {
        ...real,
        api: {
            getDraftStructure: vi.fn(),
            getSectionConcepts: vi.fn(),
            mapSlideToNode: vi.fn(),
            listUserProjects: vi.fn(),
            createDraftProject: vi.fn(),
            addDraftNode: vi.fn(),
            updateNodeContent: vi.fn(),
        },
    };
});

import { api } from '../src/api';
import { projectTitle, useAppStore } from '../src/store';

const mocked = vi.mocked(api);
const flush = () => new Promise(resolve => setTimeout(resolve, 0));

const dough = node({ id: 'sec-dough', title: 'Mixing the dough', source_refs: ['bake_p1', 'bake_p2'] });
const oven = node({ id: 'sec-oven', title: 'Baking', source_refs: ['bake_p3'] });

beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});
    useAppStore.setState({
        discipline: '', projectId: PROJECT_ID, structure: [root, dough, oven], sectionConcepts: {},
        projectStatus: 'ready', newlyAddedNodeId: null,
    });
    mocked.getSectionConcepts.mockResolvedValue({});
});

describe('placing slides in a section', () => {
    it('sends the whole list for that section, then shows what the api holds', async () => {
        // The api moves the slide out of its old home; the page must show that, not its own guess.
        const after: TargetDraftNode[] = [root, { ...dough, source_refs: ['bake_p1'] }, { ...oven, source_refs: ['bake_p3', 'bake_p2'] }];
        mocked.mapSlideToNode.mockResolvedValue({});
        mocked.getDraftStructure.mockResolvedValue(after);

        await useAppStore.getState().mapSlideToNode('sec-oven', ['bake_p3', 'bake_p2']);
        await flush();

        expect(mocked.mapSlideToNode).toHaveBeenCalledExactlyOnceWith('sec-oven', ['bake_p3', 'bake_p2']);
        expect(mocked.getDraftStructure).toHaveBeenCalledWith(PROJECT_ID);
        expect(useAppStore.getState().structure).toEqual(after);
    });

    it('accepts one slide id as well as a list', async () => {
        mocked.mapSlideToNode.mockResolvedValue({});
        mocked.getDraftStructure.mockResolvedValue([root, dough, oven]);
        await useAppStore.getState().mapSlideToNode('sec-oven', 'bake_p9');
        expect(mocked.mapSlideToNode).toHaveBeenCalledWith('sec-oven', ['bake_p9']);
    });

    it('keeps the outline as it was when the api refuses', async () => {
        mocked.mapSlideToNode.mockRejectedValue(new Error('409'));
        await useAppStore.getState().mapSlideToNode('sec-oven', ['bake_p3', 'bake_p2']);
        await flush();
        expect(useAppStore.getState().structure).toEqual([root, dough, oven]);
        expect(mocked.getDraftStructure).not.toHaveBeenCalled();
    });
});

describe('reading the outline', () => {
    it('still shows the outline when the concepts request fails', async () => {
        mocked.getDraftStructure.mockResolvedValue([root, dough]);
        mocked.getSectionConcepts.mockRejectedValue(new Error('500'));
        useAppStore.setState({ projectStatus: 'loading', structure: [] });

        await useAppStore.getState().fetchStructure();

        expect(useAppStore.getState().structure).toEqual([root, dough]);
        expect(useAppStore.getState().projectStatus).toBe('ready');
        expect(useAppStore.getState().sectionConcepts).toEqual({});
    });

    it('does not put a slow answer for a project the person has left onto the current one', async () => {
        mocked.getDraftStructure.mockResolvedValue([root, dough]);
        let answer!: (v: Record<string, never>) => void;
        mocked.getSectionConcepts.mockReturnValue(new Promise(resolve => { answer = resolve; }));

        const pending = useAppStore.getState().fetchStructure();
        await flush();
        useAppStore.setState({ projectId: 'proj-other' });
        answer({ 'sec-dough': { concepts: [], exported: true } } as never);
        await pending;

        expect(useAppStore.getState().sectionConcepts).toEqual({});
    });

    it('says the project is unavailable when the first read fails, and keeps a loaded outline when a later one does', async () => {
        mocked.getDraftStructure.mockRejectedValue(new Error('500'));

        useAppStore.setState({ projectStatus: 'loading', structure: [] });
        await useAppStore.getState().fetchStructure();
        expect(useAppStore.getState().projectStatus).toBe('error');

        useAppStore.setState({ projectStatus: 'ready', structure: [root, dough] });
        await useAppStore.getState().fetchStructure();
        expect(useAppStore.getState().projectStatus).toBe('ready');
        expect(useAppStore.getState().structure).toEqual([root, dough]);
    });

    it('asks for nothing when no project is open', async () => {
        useAppStore.setState({ projectId: null });
        await useAppStore.getState().fetchStructure();
        expect(mocked.getDraftStructure).not.toHaveBeenCalled();
    });
});

describe('which project opens', () => {
    it('reopens the remembered project without looking for another', async () => {
        mocked.getDraftStructure.mockResolvedValue([root, dough]);
        await useAppStore.getState().createProjectIfNeeded();
        await flush();
        expect(mocked.listUserProjects).not.toHaveBeenCalled();
        expect(mocked.getDraftStructure).toHaveBeenCalledWith(PROJECT_ID);
    });

    it('finds the project for the chosen discipline by its exact title', async () => {
        useAppStore.setState({ projectId: null, discipline: 'Baking' });
        mocked.listUserProjects.mockResolvedValue([
            { ...root, id: 'proj-all', title: projectTitle('') },
            { ...root, id: 'proj-baking', title: projectTitle('Baking') },
        ]);
        mocked.getDraftStructure.mockResolvedValue([]);

        await useAppStore.getState().createProjectIfNeeded();

        expect(useAppStore.getState().projectId).toBe('proj-baking');
        expect(mocked.createDraftProject).not.toHaveBeenCalled();
    });

    it('creates a project with a first section when the person has none', async () => {
        useAppStore.setState({ projectId: null, discipline: '' });
        mocked.listUserProjects.mockResolvedValue([]);
        mocked.createDraftProject.mockResolvedValue({ ...root, id: 'proj-new' });
        mocked.addDraftNode.mockResolvedValue(node({ id: 'sec-1', title: 'Module 1: Fundamentals' }));
        mocked.getDraftStructure.mockResolvedValue([]);

        await useAppStore.getState().createProjectIfNeeded();

        expect(mocked.createDraftProject).toHaveBeenCalledWith('Unified All Standard');
        expect(mocked.addDraftNode).toHaveBeenCalledWith('proj-new', 'Module 1: Fundamentals');
        expect(useAppStore.getState().projectId).toBe('proj-new');
    });

    it('says the project is unavailable when the list cannot be read', async () => {
        useAppStore.setState({ projectId: null, projectStatus: 'loading' });
        mocked.listUserProjects.mockRejectedValue(new Error('401'));
        await useAppStore.getState().createProjectIfNeeded();
        expect(useAppStore.getState().projectStatus).toBe('error');
    });

    it('closes the open project when the discipline changes', () => {
        useAppStore.getState().setDiscipline('Baking');
        const s = useAppStore.getState();
        expect([s.discipline, s.projectId, s.structure, s.projectStatus]).toEqual(['Baking', null, [], 'loading']);
    });
});

describe('what survives a reload', () => {
    it('saves the discipline and the project id, and nothing else', () => {
        useAppStore.setState({ discipline: 'Baking', projectId: 'proj-baking', stagingMode: true, outlineNotice: 'x' });
        const saved = JSON.parse(localStorage.getItem('workbench-storage')!);
        expect(saved.state).toEqual({ discipline: 'Baking', projectId: 'proj-baking' });
        expect(saved.version).toBe(1);
    });

    it('starts an old saved state on "All" with no project', async () => {
        localStorage.setItem('workbench-storage', JSON.stringify({ state: { discipline: 'Mechanical', projectId: 'proj-old' }, version: 0 }));
        await useAppStore.persist.rehydrate();
        expect(useAppStore.getState().discipline).toBe('');
        expect(useAppStore.getState().projectId).toBeNull();
    });

    it('keeps a current saved state as it is', async () => {
        localStorage.setItem('workbench-storage', JSON.stringify({ state: { discipline: 'Baking', projectId: 'proj-baking' }, version: 1 }));
        await useAppStore.persist.rehydrate();
        expect(useAppStore.getState().discipline).toBe('Baking');
        expect(useAppStore.getState().projectId).toBe('proj-baking');
    });
});

describe('editing synthesized text', () => {
    it('shows the edit at once and saves only the last version, one second after typing stops', async () => {
        vi.useFakeTimers();
        try {
            mocked.updateNodeContent.mockResolvedValue({});
            useAppStore.getState().updateNodeContent('sec-dough', 'Knead');
            useAppStore.getState().updateNodeContent('sec-dough', 'Knead for ten minutes');

            expect(useAppStore.getState().structure.find(n => n.id === 'sec-dough')!.content_markdown).toBe('Knead for ten minutes');
            await vi.advanceTimersByTimeAsync(999);
            expect(mocked.updateNodeContent).not.toHaveBeenCalled();
            await vi.advanceTimersByTimeAsync(1);
            expect(mocked.updateNodeContent).toHaveBeenCalledExactlyOnceWith('sec-dough', 'Knead for ten minutes');
        } finally {
            vi.useRealTimers();
        }
    });
});
