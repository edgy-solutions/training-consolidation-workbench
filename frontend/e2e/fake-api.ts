// A stateful, in-memory stand-in for the api. It keeps the rules the real api keeps (one home
// per slide, the synthesis cap, dismiss and undo), so a test sees what the page does with the
// api's answers. Every request the page makes is recorded; one this file doesn't know fails the test.
import { readFileSync } from 'node:fs';
import type { Page, Route } from '@playwright/test';

export const API_PATH = '/__api';

export interface Unplaced { slide_id: string; section_id: string | null; section_title: string | null; kind: string; reason: string }
export interface Dismissed { slide_id: string; user: string | null; at: string | null; section_title: string | null; reason: string }

export interface FakeNode {
    id: string;
    title: string;
    parent_id: string | null;
    source_refs: string[];
    status: string;
    section_type?: string;
    order?: number;
    level?: number;
    target_layout?: string;
    also_relevant_ids?: string[];
    slides_synthesized?: number | null;
    slides_left_out?: number;
    split_candidate?: boolean;
    content_markdown?: string;
    synthesis_error?: string | null; // why the last synthesis failed, as the server keeps it
    is_unassigned?: boolean;
    is_suggestion?: boolean; // the api sets it when the stored status is 'suggestion'
    suggested_source_ids?: string[]; // SUGGESTED_SOURCE links; a suggestion's slides are drawn from these
    unplaced?: Unplaced[];
    dismissed?: Dismissed[];
    slide_plans_stored?: { rev: number; plans: FakePlan[] }; // the plans the api holds for the section; none: it opens as one
    slide_target?: number | null;
}

export interface FakePlan {
    id: string; title: string; slide_type: string; content_markdown: string; source_slide_ids: string[]; origin: string;
}

// What the api's real pagination answered for the plan lists the tests send (scripts/e2e_pages_golden.py writes it).
// `cases` is keyed by the plan list; `projects` holds the exact GET /draft/pages answer for the untouched e2e world.
interface PagesAnswer { sections: Record<string, Record<string, unknown>[]>; deck: unknown[] | null; problems: string[]; capacities: unknown }
interface Golden {
    capacities: Record<string, unknown>;
    cases: Record<string, { name: string; pages: Record<string, unknown>[] }>;
    projects: Record<string, PagesAnswer>;
}
const GOLDEN: Golden = JSON.parse(readFileSync(new URL('./pages-golden.json', import.meta.url), 'utf8'));
// The key of each world section's own initial plans ("world:<section id>" cases): a section is untouched while it still has them.
const WORLD_KEY: Record<string, string> = Object.fromEntries(
    Object.entries(GOLDEN.cases).filter(([, c]) => c.name.startsWith('world:')).map(([k, c]) => [c.name.slice('world:'.length), k]));

/** The key of a plan list in the golden file: JSON with the keys sorted, no spaces. */
export function canonicalJson(v: unknown): string {
    const sort = (x: unknown): unknown => Array.isArray(x) ? x.map(sort)
        : x && typeof x === 'object' ? Object.fromEntries(Object.keys(x).sort().map(k => [k, sort((x as Record<string, unknown>)[k])]))
        : x;
    return JSON.stringify(sort(v));
}

/** The section's content_markdown for these plans, as joined_markdown in src/workbench/slide_plans.py writes it. */
export function joinedMarkdown(sectionTitle: string, plans: FakePlan[]): string {
    if (plans.length === 1 && (plans[0].title || '') === (sectionTitle || '')) return plans[0].content_markdown || '';
    return plans.map(p => {
        const content = (p.content_markdown || '').trimEnd();
        return p.title ? `## ${p.title}\n\n${content}` : content;
    }).join('\n\n');
}

/** Test scaffolding only, for a plan list the golden file does not hold: one page per plan, nothing continued. */
function scaffoldPages(plans: FakePlan[], sectionId: string | null) {
    return plans.map(p => ({
        page_id: `${p.id}:1`, role: 'concept', title: p.title, body: p.content_markdown, slide_type: p.slide_type,
        plan_id: p.id, section_id: sectionId, figure: null, sources: p.source_slide_ids, notes: '', continued: false,
    }));
}

export interface FakeCourse { id: string; name: string; unit: string; slideCount: number; concept: string }

export interface Call { method: string; path: string; query: Record<string, string>; body: unknown }

interface Planned { status: number; detail?: string; delayMs?: number }

export type SynthesisPlan =
    | { ends: 'complete'; polls: number; text: string; plans?: Omit<FakePlan, 'id' | 'origin'>[] }
    | { ends: 'error'; polls: number; reason?: string }
    | { ends: 'never' };

export interface GenerationPlan {
    ends: 'SUCCESS' | 'FAILURE' | 'LOST';
    error?: string;
    project?: FakeNode[]; // root first; opened on SUCCESS
    section_count?: number;
    unassigned_count?: number;
}

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v));

export class FakeApi {
    nodes: FakeNode[] = [];
    courses: FakeCourse[] = [];
    calls: Call[] = [];
    unknown: string[] = [];
    cap = 16;
    /** What "Suggest homes" will propose, by slide id. */
    suggestions: Record<string, { section_id: string; reason: string }> = {};
    synthesis: Record<string, SynthesisPlan> = {};
    generation: GenerationPlan = { ends: 'FAILURE', error: 'not planned' };

    private planned = new Map<string, Planned[]>();
    private pollsLeft: Record<string, number> = {};
    private jobs = new Map<string, { polls: number }>();
    private seq = 0;

    /** The next matching request is answered with this instead of being handled. */
    failNext(method: string, path: string, status = 500, detail = 'refused by the test') {
        this.plan(method, path, { status, detail });
    }

    /** The next matching request is handled normally, but answered after a wait. */
    delayNext(method: string, path: string, delayMs: number) {
        this.plan(method, path, { status: 0, delayMs });
    }

    private plan(method: string, path: string, p: Planned) {
        const key = `${method} ${path}`;
        this.planned.set(key, [...(this.planned.get(key) ?? []), p]);
    }

    callsTo(method: string, pathStart: string) {
        return this.calls.filter(c => c.method === method && c.path.startsWith(pathStart));
    }

    node(id: string) {
        const n = this.nodes.find(x => x.id === id);
        if (!n) throw new Error(`fake api: no node ${id}`);
        return n;
    }

    slidesOf(id: string) {
        return [...this.node(id).source_refs];
    }

    private knownSlide(id: string) {
        const m = id.match(/^(.+)_p(\d+)$/);
        const course = m && this.courses.find(c => c.id === m[1]);
        return !!course && Number(m![2]) >= 1 && Number(m![2]) <= course.slideCount;
    }

    /** The node as the api lists it: with its slide plans (the one-plan view when none is stored) and slide target. */
    private withPlans(n: FakeNode) {
        const { slide_plans_stored: stored, ...rest } = n;
        const out: Record<string, unknown> = { ...rest, slide_target: n.slide_target ?? null, synthesis_slide_cap: this.cap };
        if (n.parent_id === null) return { ...out, slide_plans: null };
        if (stored) {
            const current = new Set(n.source_refs);
            const plans = stored.plans.map(p => ({ ...p, source_slide_ids: p.source_slide_ids.filter(id => current.has(id)) }));
            return { ...out, slide_plans: { rev: stored.rev, plans, notice: null, stored: true } };
        }
        const layout = ['documentary', 'split', 'grid', 'hero', 'content_caption', 'table', 'blank'].includes(n.target_layout ?? '')
            ? n.target_layout : 'documentary';
        const plans = [{ id: `${n.id}/1`, title: n.title || '', slide_type: layout, content_markdown: n.content_markdown || '',
            source_slide_ids: [...n.source_refs], origin: 'synthesized' }];
        return { ...out, slide_plans: { rev: 0, plans, notice: null, stored: false } };
    }

    /**
     * GET /draft/pages/{project}: the pages of every leaf section, and the deck's.
     * A section still on its initial plans answers the golden project's pages for it; one whose plans are in the golden
     * cases answers those; any other gets one page per plan (scaffolding, below). The deck is the golden deck while every
     * section is untouched (a section's own text is the only thing the tests change); otherwise it is null, with a problem.
     * Pagination is not done here: every page comes from the real api through pages-golden.json.
     */
    private pagesOf(rootId: string) {
        const nodes = this.projectOf(rootId);
        if (nodes.length === 0 || !nodes.some(n => n.id === rootId)) throw new Refusal(404, 'no such project');
        const live = nodes.filter(n => n.id !== rootId && !n.is_unassigned);
        const leaves = live.filter(n => !live.some(k => k.parent_id === n.id));
        const world = GOLDEN.projects[rootId];
        const sections: Record<string, unknown[]> = {};
        let untouched = !!world && leaves.length === Object.keys(world.sections).length;
        for (const n of leaves) {
            const plans = (this.withPlans(n) as { slide_plans: { plans: FakePlan[] } }).slide_plans.plans;
            const key = canonicalJson(plans);
            if (world && WORLD_KEY[n.id] === key && world.sections[n.id]) {
                sections[n.id] = world.sections[n.id];
                continue;
            }
            untouched = false;
            const hit = GOLDEN.cases[key];
            sections[n.id] = hit ? hit.pages.map(p => ({ ...p, section_id: n.id })) : scaffoldPages(plans, n.id);
        }
        if (untouched) return clone(world);
        return {
            sections, deck: null, problems: ['e2e fake: deck pages only for the untouched world'], capacities: GOLDEN.capacities,
        };
    }

    private projectOf(rootId: string) {
        const ids = new Set([rootId]);
        for (let grew = true; grew;) {
            grew = false;
            for (const n of this.nodes) {
                if (n.parent_id && ids.has(n.parent_id) && !ids.has(n.id)) { ids.add(n.id); grew = true; }
            }
        }
        return this.nodes.filter(n => ids.has(n.id));
    }

    async install(page: Page) {
        await page.route('**/config.js', route => route.fulfill({
            contentType: 'application/javascript',
            body: `window.__RUNTIME_CONFIG__ = { VITE_NO_AUTH: 'true', VITE_API_URL: window.location.origin + '${API_PATH}' };`,
        }));
        await page.route(`**${API_PATH}/**`, route => this.answer(route));
    }

    private async answer(route: Route) {
        const req = route.request();
        const url = new URL(req.url());
        const path = url.pathname.slice(API_PATH.length);
        const method = req.method();
        const query = Object.fromEntries(url.searchParams);
        let body: unknown = null;
        try { body = req.postDataJSON(); } catch { body = req.postData(); }
        this.calls.push({ method, path, query, body });

        const json = (data: unknown, status = 200) =>
            route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) });

        const queue = this.planned.get(`${method} ${path}`);
        const planned = queue?.shift();
        if (planned?.delayMs) await new Promise(r => setTimeout(r, planned.delayMs));
        if (planned && planned.status) return json({ detail: planned.detail }, planned.status);

        try {
            const result = this.handle(method, path, query, body);
            if (result === undefined) {
                this.unknown.push(`${method} ${path}`);
                return json({ detail: 'the fake api has no such route' }, 501);
            }
            return json(result);
        } catch (e) {
            if (e instanceof Refusal) return json({ detail: e.detail }, e.status);
            throw e;
        }
    }

    private handle(method: string, path: string, query: Record<string, string>, body: any): unknown {
        const key = `${method} ${path}`;
        let m: RegExpMatchArray | null;

        // --- what the page reads on load ---
        if (key === 'GET /source/filters') return { origins: [], domains: [], intents: [], types: [] };
        if (key === 'GET /settings/deck-template/enabled') return { enabled: false };
        if (key === 'GET /alignment/review-access') return { enabled: false, can_review: false, writes_enabled: false };
        if (key === 'GET /render/templates') return { templates: [] };
        if (key === 'GET /templates/list') return { templates: [{ name: 'standard', display_name: 'Standard' }] };
        if (key === 'POST /source/embedded-images-for-slides') return { images: [] };
        if (key === 'POST /source/resolve-image-urls') return { urls: {} };

        // --- source side ---
        if (key === 'GET /source/tree') {
            const units = [...new Set(this.courses.map(c => c.unit))];
            return units.map(unit => ({
                id: `unit-${unit}`, name: unit, type: 'BusinessUnit',
                children: this.courses.filter(c => c.unit === unit).map(c => ({
                    id: c.id, name: c.name, type: 'Course', filename: `${c.id}.pptx`, version: null,
                })),
            }));
        }
        if ((m = path.match(/^\/source\/course\/([^/]+)\/slides$/)) && method === 'GET') {
            const c = this.courses.find(x => x.id === m![1]);
            if (!c) throw new Refusal(404, 'no such course');
            return Array.from({ length: c.slideCount }, (_, i) => ({
                id: `${c.id}_p${i + 1}`, number: i + 1, s3_url: '', text_preview: `${c.name}, page ${i + 1}`,
                text: `${c.name}, page ${i + 1}`, concepts: [{ name: `${c.concept} ${i + 1}`, domain: 'general', salience: null }],
                course_id: c.id, course_title: c.name,
            }));
        }
        if ((m = path.match(/^\/source\/course\/([^/]+)\/sections$/)) && method === 'GET') {
            const c = this.courses.find(x => x.id === m![1]);
            if (!c) throw new Refusal(404, 'no such course');
            return [{ id: `${c.id}-s1`, title: `${c.name}: part one`, level: 1, parent_id: null, slide_count: c.slideCount, concepts: [c.concept] }];
        }
        if ((m = path.match(/^\/source\/slide\/(.+)$/)) && method === 'GET') {
            const id = decodeURIComponent(m[1]);
            if (!this.knownSlide(id)) throw new Refusal(404, 'no such slide');
            return { id, s3_url: '', text_preview: '', concepts: [], number: Number(id.match(/_p(\d+)$/)![1]) };
        }

        // --- projects and the outline ---
        if (key === 'GET /draft/list') return clone(this.nodes.filter(n => n.parent_id === null));
        if (key === 'POST /draft/create') {
            const root: FakeNode = { id: `proj-new-${++this.seq}`, title: query.title, parent_id: null, source_refs: [], status: 'draft' };
            this.nodes.push(root);
            return clone(root);
        }
        if (key === 'POST /draft/node/add') {
            const n: FakeNode = { id: `sec-new-${++this.seq}`, title: query.title, parent_id: query.parent_id, source_refs: [], status: 'draft', section_type: 'technical' };
            this.nodes.push(n);
            return clone(n);
        }
        if ((m = path.match(/^\/draft\/structure\/(.+)$/)) && method === 'GET') {
            if (!this.nodes.some(n => n.id === m![1])) throw new Refusal(404, 'no such project');
            return clone(this.projectOf(m[1])).map(n => this.withPlans(n));
        }
        if (path.match(/^\/draft\/concepts\/.+$/) && method === 'GET') return { sections: {} };

        // --- placing slides ---
        if (key === 'PUT /draft/node/map') {
            const target = this.node(query.node_id);
            const ids = body as string[];
            const unknown = ids.filter(id => !this.knownSlide(id));
            if (unknown.length) throw new Refusal(400, `unknown source slides: ${unknown.join(', ')}`);
            // One home: a slide placed here leaves whichever section held it.
            for (const n of this.nodes) {
                if (n === target) continue;
                n.source_refs = n.source_refs.filter(id => !ids.includes(id));
                if (n.unplaced) n.unplaced = n.unplaced.filter(u => !ids.includes(u.slide_id));
            }
            target.source_refs = [...ids];
            return { status: 'success', mapped_slides: ids.length, auto_layout: 'documentary' };
        }
        if (key === 'PUT /draft/node/content') {
            // The editor saves what the person types, about a second after they stop.
            this.node(query.node_id).content_markdown = body.content_markdown;
            return { status: 'success' };
        }
        if (key === 'PUT /draft/node/slides') {
            const n = this.node(body.node_id);
            const rev = n.slide_plans_stored?.rev ?? 0;
            if (body.rev !== rev) throw new Refusal(409, 'stale', { reason: 'stale', rev });
            const plans = (body.plans as FakePlan[]).map(p => ({ ...p, origin: p.origin ?? 'edited' }));
            n.slide_plans_stored = { rev: rev + 1, plans };
            n.content_markdown = joinedMarkdown(n.title, plans);
            return { status: 'success', node_id: n.id, rev: rev + 1, content_markdown: n.content_markdown };
        }
        if (key === 'PUT /draft/node/slide-target') {
            this.node(body.node_id).slide_target = body.slide_target;
            return { status: 'success', node_id: body.node_id, slide_target: body.slide_target };
        }
        if (key === 'POST /draft/paginate') {
            const plans = body.plans as FakePlan[];
            const hit = GOLDEN.cases[canonicalJson(plans)];
            // Test scaffolding only: a plan list the golden file does not hold is one page per plan.
            const pages = hit ? hit.pages : scaffoldPages(plans, null);
            return { pages, capacities: GOLDEN.capacities };
        }
        if ((m = path.match(/^\/draft\/pages\/(.+)$/)) && method === 'GET') return this.pagesOf(m[1]);
        if (key === 'POST /draft/unplaced/resolve') return this.resolve(body);
        if (key === 'POST /draft/unplaced/suggest') {
            const park = this.node(body.node_id);
            let count = 0;
            park.unplaced = (park.unplaced ?? []).map(u => {
                const s = this.suggestions[u.slide_id];
                if (!s) return u;
                count++;
                return { ...u, section_id: s.section_id, section_title: this.node(s.section_id).title, kind: 'suggested', reason: s.reason };
            });
            return { status: 'ok', count, by_kind: { suggested: count } };
        }

        // --- synthesis ---
        if (key === 'POST /synthesis/trigger') {
            const n = this.node(body.target_node_id);
            const plan = this.synthesis[n.id];
            if (!plan) throw new Refusal(500, 'the test planned no synthesis for this section');
            n.status = 'drafting';
            n.synthesis_error = null;
            this.pollsLeft[n.id] = plan.ends === 'never' ? Infinity : plan.polls;
            return { status: 'queued', run_id: n.id };
        }
        if ((m = path.match(/^\/synthesis\/preview\/(.+)$/)) && method === 'GET') {
            const n = this.node(m[1]);
            const plan = this.synthesis[n.id];
            if (plan && n.status === 'drafting' && --this.pollsLeft[n.id] <= 0) {
                if (plan.ends === 'complete') {
                    const sent = Math.min(n.source_refs.length, this.cap);
                    // Synthesis replaces all the section's plans (rev + 1, origin synthesized); without `plans`, one plan of `text`
                    const made = plan.plans ?? [{ title: n.title, slide_type: n.target_layout ?? 'documentary', content_markdown: plan.text, source_slide_ids: [...n.source_refs] }];
                    const plans: FakePlan[] = made.map((p, i) => ({ ...p, id: `${n.id}/${i + 1}`, origin: 'synthesized' }));
                    n.slide_plans_stored = { rev: (n.slide_plans_stored?.rev ?? 0) + 1, plans };
                    n.content_markdown = plan.plans ? joinedMarkdown(n.title, plans) : plan.text;
                    n.slides_synthesized = sent;
                    n.slides_left_out = n.source_refs.length - sent;
                    n.status = 'complete';
                } else if (plan.ends === 'error') {
                    n.status = 'error'; // the text, if any, stays as it was
                    n.synthesis_error = plan.reason ?? null;
                }
            }
            return { content: n.content_markdown ?? null, status: n.status, error: n.synthesis_error ?? null };
        }

        // --- outline generation ---
        if (key === 'POST /project/generate_skeleton') {
            const job_id = `job-${++this.seq}`;
            this.jobs.set(job_id, { polls: 0 });
            return { job_id, status: 'QUEUED', step: null, elapsed: 0, result: null, error: null, steps: [{ key: 'draft', label: 'Drafting the outline' }] };
        }
        if ((m = path.match(/^\/project\/generate_skeleton\/(.+)$/)) && method === 'GET') {
            const job = this.jobs.get(m[1]);
            if (!job) throw new Refusal(404, 'no such job');
            const g = this.generation;
            const base = { job_id: m[1], step: 'draft', elapsed: 3, steps: [{ key: 'draft', label: 'Drafting the outline' }] };
            if (g.ends === 'FAILURE') return { ...base, status: 'FAILURE', result: null, error: g.error ?? null };
            if (g.ends === 'LOST') return { ...base, status: 'LOST', result: null, error: 'lost' };
            const project = g.project!;
            if (!this.nodes.some(n => n.id === project[0].id)) this.nodes.push(...clone(project));
            return {
                ...base, status: 'SUCCESS', error: null,
                result: { project_id: project[0].id, section_count: g.section_count, unassigned_count: g.unassigned_count },
            };
        }
        return undefined;
    }

    private resolve(body: { node_id: string; slide_id: string; action: string; target_node_id: string | null }) {
        const park = this.node(body.node_id);
        if (!park.is_unassigned) throw new Refusal(404, 'Not an unassigned section');
        const sid = body.slide_id;
        const entry = (park.unplaced ?? []).find(u => u.slide_id === sid);
        const leave = () => {
            park.source_refs = park.source_refs.filter(id => id !== sid);
            park.unplaced = (park.unplaced ?? []).filter(u => u.slide_id !== sid);
        };
        if (body.action === 'restore') {
            const gone = (park.dismissed ?? []).find(d => d.slide_id === sid);
            if (!gone) throw new Refusal(409, 'Only a dismissed slide can be restored');
            park.dismissed = park.dismissed!.filter(d => d.slide_id !== sid);
            park.source_refs.push(sid);
            const home = this.nodes.find(n => n.title === gone.section_title && !n.is_unassigned);
            park.unplaced = [...(park.unplaced ?? []), {
                slide_id: sid, section_id: home?.id ?? null, section_title: gone.section_title, kind: home ? 'suggested' : 'none', reason: gone.reason,
            }];
            return { status: 'ok', action: 'restore', slide_id: sid, target_node_id: null };
        }
        if (!entry) throw new Refusal(409, 'That slide is not on this unassigned section');
        if (body.action === 'dismiss') {
            leave();
            park.dismissed = [...(park.dismissed ?? []), {
                slide_id: sid, user: 'tester', at: '2026-01-01T00:00:00Z', section_title: entry.section_title, reason: entry.reason,
            }];
            return { status: 'ok', action: 'dismiss', slide_id: sid, target_node_id: null };
        }
        const targetId = body.action === 'accept' ? entry.section_id : body.target_node_id;
        if (body.action !== 'accept' && body.action !== 'move') throw new Refusal(422, 'unknown action');
        if (!targetId) throw new Refusal(409, 'No section to place this slide in');
        const target = this.node(targetId);
        if (target.is_unassigned) throw new Refusal(409, 'A slide cannot be moved to the unassigned section');
        leave();
        if (!target.source_refs.includes(sid)) target.source_refs.push(sid);
        return { status: 'ok', action: body.action, slide_id: sid, target_node_id: targetId };
    }
}

class Refusal extends Error {
    status: number;
    detail: unknown;
    constructor(status: number, message: string, detail?: unknown) {
        super(message);
        this.status = status;
        this.detail = detail ?? message;
    }
}
