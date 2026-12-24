// The end-to-end world as plain data: an invented workshop project (bread, bicycles, houseplants).
// No Playwright import here, so Vitest and the Python tests can read it. world.json is this data as JSON
// (tests/world.test.ts keeps them equal; the Python parity and golden-pages tests read world.json).
import type { FakeCourse, FakeNode } from './fake-api';

export const PROJECT = 'proj-home';
// The page opens the project with this title when it remembers none (no discipline chosen).
export const PROJECT_TITLE = 'Unified All Standard';

export const SEC = {
    intro: 'sec-intro',
    safety: 'sec-safety',
    wheels: 'sec-wheels',
    dough: 'sec-dough',
    rest: 'sec-dough-rest',
    shape: 'sec-dough-shape',
    park: 'sec-park',
} as const;

export const TITLE: Record<string, string> = {
    [SEC.intro]: 'Welcome to the Workshop',
    [SEC.safety]: 'Sharp Tools and Hot Ovens',
    [SEC.wheels]: 'Truing a Wheel',
    [SEC.dough]: 'Mixing and Kneading',
    [SEC.rest]: 'Resting the Dough',
    [SEC.shape]: 'Shaping Loaves',
    [SEC.park]: 'Unassigned / For Review',
};

export const REASON = {
    bake_p7: 'Shares the kneading terms with that section.',
    bike_p5: 'Mentions spoke tension, like that section.',
    plant_p2: 'No section covers watering schedules.',
} as const;

const sec = (id: string, extra: Partial<FakeNode>): FakeNode => ({
    id, title: TITLE[id], parent_id: PROJECT, source_refs: [], status: 'draft', section_type: 'technical', level: 1, ...extra,
});

/** The outline most tests open. The api lists the two sub-sections against their `order`. */
export function workshopOutline(): FakeNode[] {
    return [
        { id: PROJECT, title: PROJECT_TITLE, parent_id: null, source_refs: [], status: 'draft' },
        sec(SEC.intro, { section_type: 'introduction', source_refs: ['bake_p1'] }),
        sec(SEC.wheels, { source_refs: ['bike_p3', 'bike_p4'] }),
        sec(SEC.dough, { source_refs: ['bake_p2', 'bake_p3', 'bake_p4'], also_relevant_ids: ['bike_p1', 'bike_p2'] }),
        sec(SEC.rest, { parent_id: SEC.dough, level: 2, order: 2, source_refs: ['bake_p6'] }),
        sec(SEC.shape, { parent_id: SEC.dough, level: 2, order: 1, source_refs: ['bake_p5'] }),
        sec(SEC.safety, { section_type: 'mandatory_safety', source_refs: ['plant_p1'] }),
        sec(SEC.park, {
            section_type: undefined, is_unassigned: true,
            source_refs: ['bake_p7', 'bike_p5', 'plant_p2'],
            unplaced: [
                { slide_id: 'bake_p7', section_id: SEC.dough, section_title: TITLE[SEC.dough], kind: 'suggested', reason: REASON.bake_p7 },
                { slide_id: 'bike_p5', section_id: SEC.wheels, section_title: TITLE[SEC.wheels], kind: 'suggested', reason: REASON.bike_p5 },
                { slide_id: 'plant_p2', section_id: null, section_title: null, kind: 'none', reason: REASON.plant_p2 },
            ],
            dismissed: [],
        }),
    ];
}

/** What the preview tests open: the workshop outline plus a text for each section that holds slides, so the api can paginate it.
    The other tests start without these texts (an outline with no output yet), so they stay as strict as before. */
const PREVIEW_TEXT: Record<string, string> = {
    [SEC.intro]: '- Bring an apron and a helmet\n- Two benches: one for bread, one for bicycles',
    [SEC.wheels]: '- Check the rim for wobble\n- Tighten the spoke a quarter turn',
    [SEC.dough]: 'Flour, water and salt make the dough.',
    [SEC.rest]: '- Cover the bowl\n- Wait an hour',
    [SEC.shape]: '- Fold the edges inward\n- Roll the loaf toward you',
    [SEC.safety]: '- Keep fingers clear of the blade\n- Oven mitts on before the door opens',
};

export function previewOutline(): FakeNode[] {
    return workshopOutline().map(n => (n.id in PREVIEW_TEXT ? { ...n, content_markdown: PREVIEW_TEXT[n.id] } : n));
}

/** The source courses the fake api lists; slide `<id>_p<n>` exists for n = 1..slideCount. */
export const COURSES: FakeCourse[] = [
    { id: 'bake', name: 'Bread Baking Basics', unit: 'Weekend Workshops', slideCount: 8, concept: 'Sourdough' },
    { id: 'bike', name: 'Bicycle Repair at Home', unit: 'Weekend Workshops', slideCount: 6, concept: 'Derailleur' },
    { id: 'plant', name: 'Houseplant Care', unit: 'Weekend Workshops', slideCount: 4, concept: 'Repotting' },
];

/** Everything the fake starts from, as world.json holds it. */
export function worldData() {
    return { project: { id: PROJECT, title: PROJECT_TITLE }, courses: COURSES, outline: previewOutline() };
}
