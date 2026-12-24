import { create } from 'zustand';
import { api, httpError } from './api';
import type { Page, PagesView, TargetDraftNode, SectionConcepts, SlidePlan } from './api';
import { stampSection } from './previewPages';
import { AUTH_DISABLED } from './auth/config';

// 'empty': no project could be loaded and auth is off, so show an empty outline.
// 'error': no project could be loaded with auth on.
export type ProjectStatus = 'loading' | 'ready' | 'empty' | 'error';

interface AppState {
    discipline: string;
    projectId: string | null;
    structure: TargetDraftNode[];
    sectionConcepts: Record<string, SectionConcepts>; // by node id; empty when the view could not be loaded
    projectStatus: ProjectStatus;
    activeNodeId: string | null; // The node currently being edited/viewed in Right Pane
    activeSlideId: string | null; // The source slide currently being inspected
    newlyAddedNodeId: string | null; // Track the most recently added node for auto-focus
    nodeContentJson: Record<string, any>; // Tiptap JSON per node; the inspector no longer reads it
    pages: PagesView | null; // GET /draft/pages: what the preview draws; null until the first answer
    livePages: Record<string, Page[]>; // by section id: the pages of its unsaved plans (only while a save is pending or out)
    setLivePages: (nodeId: string, pages: Page[]) => void;

    // Actions
    setDiscipline: (d: string) => void;
    setProjectId: (id: string | null) => void;
    setActiveNodeId: (id: string | null) => void;
    setActiveSlideId: (id: string | null) => void;
    setNewlyAddedNodeId: (id: string | null) => void;
    fetchStructure: () => Promise<void>;
    createProjectIfNeeded: () => Promise<void>;
    addNode: (parentId: string, title: string) => Promise<void>;
    mapSlideToNode: (nodeId: string, slideIds: string | string[]) => Promise<void>;
    updateNodeContent: (nodeId: string, markdown: string) => void;
    updateNodeContentJson: (nodeId: string, json: any) => void;
    // The slides of a section: the whole list is shown at once and saved a second after the last change.
    updateNodePlans: (nodeId: string, plans: SlidePlan[]) => void;
    planMessages: Record<string, string>; // by node id: why the last save of the section's slides did not land
    setSlideTarget: (nodeId: string, target: number | null) => void;
    // Heatmap State
    heatmapMode: boolean;
    searchQuery: string;
    heatmapData: Record<string, { score: number, type: string }>;
    setHeatmapMode: (mode: boolean) => void;
    setSearchQuery: (query: string) => void;
    setHeatmapData: (data: Record<string, { score: number, type: string }>) => void;
    // Staging State
    stagingMode: boolean;
    setStagingMode: (mode: boolean) => void;
    outlineNotice: string | null; // shown in the consolidation view after Generate Outline
    setOutlineNotice: (notice: string | null) => void;
}

import { persist } from 'zustand/middleware';

// One draft project per discipline, found again by this exact title. '' is "All".
export function projectTitle(discipline: string): string {
    return `Unified ${discipline || 'All'} Standard`;
}

export const useAppStore = create<AppState>()(
    persist(
        (set, get) => ({
            discipline: '',
            projectId: null,
            structure: [],
            sectionConcepts: {},
            projectStatus: 'loading',
            activeNodeId: null,
            activeSlideId: null,
            newlyAddedNodeId: null,
            nodeContentJson: {},
            pages: null,
            livePages: {},
            planMessages: {},

            // Heatmap State
            heatmapMode: false,
            searchQuery: '',
            heatmapData: {},

            // Staging State
            stagingMode: false,
            outlineNotice: null,

            setDiscipline: (d) => set({ discipline: d, projectId: null, structure: [], sectionConcepts: {}, pages: null, livePages: {}, projectStatus: 'loading' }),
            setProjectId: (id) => set({ projectId: id }),
            setActiveNodeId: (id) => set({ activeNodeId: id }),
            setActiveSlideId: (id) => set({ activeSlideId: id }),
            setNewlyAddedNodeId: (id) => set({ newlyAddedNodeId: id }),

            setHeatmapMode: (mode) => set({ heatmapMode: mode }),
            setSearchQuery: (query) => set({ searchQuery: query }),
            setHeatmapData: (data) => set({ heatmapData: data }),
            setStagingMode: (mode) => set({ stagingMode: mode }),
            setOutlineNotice: (notice) => set({ outlineNotice: notice }),

            // A paginate answer for plans nobody has saved yet. One for a section with nothing waiting is dropped:
            // the saved pages are the truth for it.
            setLivePages: (nodeId, pages) => {
                if (!planSavePending(nodeId)) return;
                set((state) => ({ livePages: { ...state.livePages, [nodeId]: pages } }));
            },

            updateNodeContentJson: (nodeId, json) => {
                set((state) => ({
                    nodeContentJson: { ...state.nodeContentJson, [nodeId]: json }
                }));
            },

            fetchStructure: async () => {
                const { projectId } = get();
                if (!projectId) return;
                try {
                    const fresh = await api.getDraftStructure(projectId);
                    // A section whose slides are waiting to be saved keeps them: this answer predates the edit.
                    const mine = new Map(get().structure.map(n => [n.id, n]));
                    const nodes = fresh.map(n => {
                        const local = mine.get(n.id);
                        return planSavePending(n.id) && local
                            ? { ...n, slide_plans: local.slide_plans, content_markdown: local.content_markdown }
                            : n;
                    });
                    set({ structure: nodes, projectStatus: 'ready' });
                    schedulePages(set, get);
                    // The concepts view never breaks the outline: a failure leaves it empty.
                    let concepts: Record<string, SectionConcepts> = {};
                    try {
                        concepts = await api.getSectionConcepts(projectId);
                    } catch (e) {
                        console.error("Failed to fetch section concepts", e);
                    }
                    // A slower answer for a project the user has left must not land on the current one.
                    if (get().projectId === projectId) set({ sectionConcepts: concepts });
                } catch (e) {
                    console.error("Failed to fetch structure", e);
                    if (get().projectStatus === 'loading') projectLoadFailed(set);
                }
            },

            createProjectIfNeeded: async () => {
                const { projectId, discipline } = get();

                // If we already have a projectId (loaded from persist), just fetch structure
                if (projectId) {
                    console.log(`[Store] Using persisted project: ${projectId}`);
                    get().fetchStructure();
                    return;
                }

                try {
                    // 1. Check if user already has projects
                    const existingProjects = await api.listUserProjects();

                    // Find most recent project for this discipline
                    // We reverse the list assuming the backend returns them in some order, or we just take the first match
                    // Ideally backend should sort by created_at desc
                    const matchingProject = existingProjects.find(p => p.title === projectTitle(discipline));

                    if (matchingProject) {
                        console.log(`[Store] Found existing project: ${matchingProject.title}`);
                        set({ projectId: matchingProject.id });
                        get().fetchStructure();
                    } else {
                        console.log(`[Store] Creating new project for ${discipline || 'all disciplines'}`);
                        const p = await api.createDraftProject(projectTitle(discipline));
                        set({ projectId: p.id });

                        // Create initial default node
                        await api.addDraftNode(p.id, "Module 1: Fundamentals");
                        get().fetchStructure();
                    }
                } catch (e) {
                    console.error("Failed to create/load project", e);
                    projectLoadFailed(set);
                }
            },

            addNode: async (parentId, title) => {
                try {
                    const newNode = await api.addDraftNode(parentId, title);
                    set({ newlyAddedNodeId: newNode.id });
                    get().fetchStructure();
                } catch (e) {
                    console.error("Failed to add node", e);
                }
            },

            mapSlideToNode: async (nodeId, slideIds) => {
                try {
                    // If slideIds is a string (legacy call), wrap it. If array, use as is.
                    const ids = Array.isArray(slideIds) ? slideIds : [slideIds];
                    await api.mapSlideToNode(nodeId, ids);
                    get().fetchStructure(); // Refresh to see the new link
                } catch (e) {
                    console.error("Failed to map slide", e);
                }
            },

            updateNodeContent: (nodeId, markdown) => {
                // 1. Update the node's content locally immediately (Optimistic UI)
                set((state) => ({
                    structure: state.structure.map(node =>
                        node.id === nodeId ? { ...node, content_markdown: markdown } : node
                    )
                }));

                // 2. Debounce the API call
                // Clear existing timeout for this node
                if (saveTimeouts[nodeId]) {
                    clearTimeout(saveTimeouts[nodeId]);
                }

                // Set new timeout
                saveTimeouts[nodeId] = setTimeout(async () => {
                    try {
                        await api.updateNodeContent(nodeId, markdown);
                        console.log(`[AutoSave] Saved content for node ${nodeId}`);
                        delete saveTimeouts[nodeId];
                    } catch (e) {
                        console.error(`[AutoSave] Failed to save content for node ${nodeId}`, e);
                    }
                }, 1000); // 1 second debounce
            },

            updateNodePlans: (nodeId, plans) => {
                // The list shows at once; the save follows a second after the last change, one per section.
                set((state) => ({
                    structure: state.structure.map(node => node.id === nodeId ? {
                        ...node,
                        slide_plans: { rev: node.slide_plans?.rev ?? 0, ...node.slide_plans, plans, notice: null, stored: true },
                    } : node),
                }));
                if (planTimers[nodeId]) clearTimeout(planTimers[nodeId]);
                planTimers[nodeId] = setTimeout(() => {
                    delete planTimers[nodeId];
                    void savePlans(nodeId, set, get);
                }, 1000);
            },

            setSlideTarget: (nodeId, target) => {
                set((state) => ({
                    structure: state.structure.map(node => node.id === nodeId ? { ...node, slide_target: target } : node),
                }));
                if (targetTimers[nodeId]) clearTimeout(targetTimers[nodeId]);
                targetTimers[nodeId] = setTimeout(async () => {
                    delete targetTimers[nodeId];
                    try {
                        await api.setSlideTarget(nodeId, target);
                    } catch (e) {
                        console.error(`Failed to save the slide target for node ${nodeId}`, e);
                    }
                }, 500);
            },
        }),
        {
            name: 'workbench-storage', // unique name
            partialize: (state) => ({
                discipline: state.discipline,
                projectId: state.projectId
            }), // Only persist these fields
            // Version 0 persisted the old hardcoded default, Mechanical, whether or not anyone
            // chose it. Start those stores on "All", with no project, rather than hide courses.
            version: 1,
            migrate: (persisted, version) => {
                const state = persisted as { discipline: string; projectId: string | null };
                return version < 1 ? { ...state, discipline: '', projectId: null } : state;
            },
        }
    )
);

function projectLoadFailed(set: (s: Partial<AppState>) => void) {
    set({ projectStatus: AUTH_DISABLED ? 'empty' : 'error' });
}

// Keep track of timeouts outside the store to avoid state churn
const saveTimeouts: Record<string, ReturnType<typeof setTimeout>> = {};
const planTimers: Record<string, ReturnType<typeof setTimeout>> = {};
const targetTimers: Record<string, ReturnType<typeof setTimeout>> = {};
const planBusy: Record<string, boolean> = {};
const planAgain: Record<string, boolean> = {};

// GET /draft/pages, 500 ms after the last reason to ask, one request out at a time; the newest answer wins.
// A failure leaves the pages as they were and shows nothing.
let pagesTimer: ReturnType<typeof setTimeout> | undefined;
let pagesBusy = false;
let pagesAgain = false;

function schedulePages(set: Setter, get: () => AppState) {
    if (pagesTimer) clearTimeout(pagesTimer);
    pagesTimer = setTimeout(() => { pagesTimer = undefined; void fetchPages(set, get); }, 500);
}

async function fetchPages(set: Setter, get: () => AppState) {
    if (pagesBusy) { pagesAgain = true; return; }
    const projectId = get().projectId;
    if (!projectId) return;
    pagesBusy = true;
    let answer: PagesView | null = null;
    try {
        answer = await api.getDraftPages(projectId);
    } catch {
        answer = null;
    } finally {
        pagesBusy = false;
    }
    if (pagesAgain) { pagesAgain = false; void fetchPages(set, get); return; } // asked again meanwhile: this answer is old
    if (answer && get().projectId === projectId) set(() => ({ pages: answer }));
}

const planSavePending = (nodeId: string) => !!planTimers[nodeId] || !!planBusy[nodeId];

type Setter = (fn: (s: AppState) => Partial<AppState>) => void;

function planMessage(set: Setter, nodeId: string, message: string | null) {
    set((s) => {
        const next = { ...s.planMessages };
        if (message) next[nodeId] = message; else delete next[nodeId];
        return { planMessages: next };
    });
}

// Saves the section's slides as they are now. One request at a time per section; a change made while one is out
// goes in the next request, with the rev the first one returned.
async function savePlans(nodeId: string, set: Setter, get: () => AppState) {
    if (planBusy[nodeId]) { planAgain[nodeId] = true; return; }
    planBusy[nodeId] = true;
    try {
        const view = get().structure.find(n => n.id === nodeId)?.slide_plans;
        if (!view) return;
        const answer = await api.saveSlides(nodeId, view.rev, view.plans);
        planMessage(set, nodeId, null);
        set((s) => ({
            structure: s.structure.map(n => n.id === nodeId && n.slide_plans
                ? { ...n, content_markdown: answer.content_markdown, slide_plans: { ...n.slide_plans, rev: answer.rev } }
                : n),
        }));
        // The saved pages take over from the live ones, so the preview does not flicker back while GET /draft/pages is asked.
        if (!planTimers[nodeId] && !planAgain[nodeId]) {
            set((s) => {
                const live = s.livePages[nodeId];
                const rest = { ...s.livePages };
                delete rest[nodeId];
                return {
                    livePages: rest,
                    pages: live && s.pages ? { ...s.pages, sections: { ...s.pages.sections, [nodeId]: stampSection(live, nodeId) } } : s.pages,
                };
            });
        }
        schedulePages(set, get);
    } catch (e) {
        const { status, detail } = httpError(e);
        const problems = (detail as { problems?: string[] } | undefined)?.problems;
        if (status === 409) {
            // Changed elsewhere: take the stored version, and drop what was waiting to go on top of it.
            if (planTimers[nodeId]) { clearTimeout(planTimers[nodeId]); delete planTimers[nodeId]; }
            planAgain[nodeId] = false;
            planBusy[nodeId] = false;
            planMessage(set, nodeId, 'This section changed elsewhere; reloaded.');
            set((s) => { const rest = { ...s.livePages }; delete rest[nodeId]; return { livePages: rest }; });
            await get().fetchStructure();
        } else if (status === 422 && Array.isArray(problems)) {
            planMessage(set, nodeId, `The slides could not be saved: ${problems.join('; ')}`);
        } else {
            planMessage(set, nodeId, 'The slides could not be saved. Your changes are still on this page; try again.');
            console.error(`[AutoSave] Failed to save slides for node ${nodeId}`, e);
        }
    } finally {
        planBusy[nodeId] = false;
        if (planAgain[nodeId]) {
            planAgain[nodeId] = false;
            void savePlans(nodeId, set, get);
        }
    }
}
