// A stateful, in-memory stand-in for the api. It keeps the rules the real api keeps (one home
// per slide, the synthesis cap, dismiss and undo), so a test sees what the page does with the
// api's answers. Every request the page makes is recorded; one this file doesn't know fails the test.
import { readFileSync } from 'node:fs';
import type { Page, Route } from '@playwright/test';
import { createHash } from 'node:crypto';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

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
    /** Opt-in: the extraction review screen. Null means the feature is off, as it is by default. */
    review: FakeReview | null = null;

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
        if (key.includes(' /extraction-review/')) return this.review ? this.review.handle(method, path, query, body) : this.reviewOff(key);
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

    private reviewOff(key: string): unknown {
        if (key === 'GET /extraction-review/access') {
            return { enabled: false, scopes: [], source: null, ledger: null, writes_enabled: false };
        }
        throw new Refusal(404, 'Not found'); // the real api answers 404 on every other route with the flag off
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

export class Refusal extends Error {
    status: number;
    detail: unknown;
    constructor(status: number, message: string, detail?: unknown) {
        super(message);
        this.status = status;
        this.detail = detail ?? message;
    }
}

// ---------------------------------------------------------------------------------------------
// The extraction review: reads the same fixture files as the api and keeps the same reviewer rules
// as src/extraction_review/ledger.py, so a screen that sends something the api refuses fails here.

const WARNING_TYPES = ['warning', 'caution', 'note'];
const STATUSES = ['unreviewed', 'approved', 'rejected'];
const ROLES: Record<string, string> = { 'ops-internal': 'operations reviewer', 'security-internal': 'security reviewer' };
const CASES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../tests/fixtures/extraction_review/cases');

const sha = (b: Buffer | string) => createHash('sha256').update(b).digest('hex');
const collapse = (t: string) => t.replace(/\s+/g, ' ').trim();

export interface ReviewEntry {
    doc_id: string; piece_id: string; text_sha256: string; status: string; reviewer_id: string; reviewer_role: string;
    reviewed_at: string; seq: number; suggested_type: string | null; chosen_type: string | null; note: string;
}

interface ReviewPiece {
    doc_id: string; piece_id: string; text_sha256: string; kind: string; type: string | null; suggested_type: string | null;
    text: string; repo: string; path: string; commit: string; scope: string; lines: [number, number];
    source_changed: boolean; contained: boolean; model: string | null; prompt_version: string | null;
    all_lines: string[];
}

export class FakeReview {
    userId = 'fake-user';
    scopes: string[];
    writesEnabled: boolean;
    ledger: boolean;
    pieces: ReviewPiece[] = [];
    entries: ReviewEntry[] = [];

    constructor(opts: { scopes: string[]; writesEnabled?: boolean; ledger?: boolean }) {
        this.scopes = opts.scopes;
        this.writesEnabled = opts.writesEnabled ?? true;
        this.ledger = opts.ledger ?? true;
        for (const dir of readdirSync(CASES).sort()) {
            const c = JSON.parse(readFileSync(path.join(CASES, dir, 'case.json'), 'utf8'));
            for (const p of c.pieces) {
                if (p.found_by !== 'model') continue;
                const src = c.sources.find((x: { id: string }) => x.id === p.source);
                const bytes = readFileSync(path.join(CASES, dir, src.file));
                const lines = bytes.toString('utf8').split(/\r?\n/);
                if (lines.at(-1) === '') lines.pop();
                const doc_id = `${src.repo}/${src.path}`;
                const [first, last] = p.lines as [number, number];
                this.pieces.push({
                    doc_id, piece_id: `${doc_id}#${p.id}`, text_sha256: sha(p.text), kind: p.kind, type: p.type ?? null,
                    suggested_type: p.suggested_type ?? null, text: p.text, repo: src.repo, path: src.path, commit: src.commit,
                    scope: src.scope, lines: [first, last], source_changed: sha(bytes) !== src.md_sha256,
                    contained: collapse(lines.slice(first - 1, last).join(' ')).includes(collapse(p.text)),
                    model: p.model ?? null, prompt_version: p.prompt_version ?? null, all_lines: lines,
                });
            }
        }
    }

    /** The piece's text changes behind the page's back (a new extraction), so its hash changes. */
    changeText(idEnd: string, text: string) {
        const p = this.pieces.find(x => x.piece_id.endsWith(idEnd));
        if (!p) throw new Error(`fake review: no piece ${idEnd}`);
        p.text = text;
        p.text_sha256 = sha(text);
    }

    private history(p: { doc_id: string; piece_id: string; text_sha256: string }) {
        return this.entries.filter(e => e.doc_id === p.doc_id && e.piece_id === p.piece_id && e.text_sha256 === p.text_sha256)
            .sort((a, b) => a.seq - b.seq);
    }

    private view(p: ReviewPiece) {
        const { all_lines: _, ...rest } = p;
        return { ...rest, latest: this.history(p).at(-1) ?? null };
    }

    private find(doc_id: string, piece_id: string) {
        const p = this.pieces.find(x => x.doc_id === doc_id && x.piece_id === piece_id && this.scopes.includes(x.scope));
        if (!p) throw new Refusal(404, 'Piece not found');
        return p;
    }

    handle(method: string, path_: string, query: Record<string, string>, body: any): unknown {
        const key = `${method} ${path_}`;
        if (key === 'GET /extraction-review/access') {
            return { enabled: true, scopes: this.scopes, source: 'fixture', ledger: this.ledger ? 'fake' : null, writes_enabled: this.writesEnabled };
        }
        if (key === 'GET /extraction-review/queue') {
            const state = query.state ?? 'open';
            const rows = this.pieces.filter(p => this.scopes.includes(p.scope)).filter(p => {
                const s = this.history(p).at(-1)?.status ?? 'unreviewed';
                return (state === 'open') === (s === 'unreviewed');
            });
            rows.sort((a, b) => Number(a.kind !== 'warning') - Number(b.kind !== 'warning')
                || a.doc_id.localeCompare(b.doc_id) || a.lines[0] - b.lines[0]);
            return { pieces: rows.map(p => this.view(p)) };
        }
        if (key === 'GET /extraction-review/piece') {
            const p = this.find(query.doc_id, query.piece_id);
            const lo = Math.max(1, p.lines[0] - 3), hi = Math.min(p.all_lines.length, p.lines[1] + 3);
            const source_lines = Array.from({ length: hi - lo + 1 }, (_, i) => ({
                n: lo + i, text: p.all_lines[lo + i - 1], hit: lo + i >= p.lines[0] && lo + i <= p.lines[1],
            }));
            return { piece: this.view(p), source_lines, history: this.history(p) };
        }
        if (key === 'POST /extraction-review/verdicts') return this.verdict(body);
        return undefined;
    }

    private verdict(b: { doc_id: string; piece_id: string; text_sha256: string; status: string; chosen_type?: string | null; note?: string }) {
        if (!this.writesEnabled) throw new Refusal(403, 'Writes to the shared graph are held (WB_STORE_WRITES is not on).');
        if (!this.ledger) throw new Refusal(503, 'No review ledger is configured.');
        const p = this.find(b.doc_id, b.piece_id);
        if (b.text_sha256 !== p.text_sha256) throw new Refusal(409, 'This piece changed since you opened it. Reload it.');
        const chosen = b.chosen_type ?? null;
        const note = b.note ?? '';
        const rule = (m: string) => new Refusal(422, m);
        if (!STATUSES.includes(b.status)) throw rule('status must be one of unreviewed, approved, rejected');
        if (note.length > 500 || /[\r\n]/.test(note)) throw rule('the reason must be one line of at most 500 characters');
        if (p.kind === 'warning' && p.type === 'proposed') {
            if (b.status === 'approved' && !(chosen && WARNING_TYPES.includes(chosen))) throw rule('approving a proposed warning needs a type: warning, caution, note');
            if (b.status !== 'approved' && chosen !== null) throw rule('only an approval carries a chosen type');
        } else if (chosen !== null) throw rule('only a proposed warning has a type to choose');
        if (p.source_changed && b.status === 'approved') throw rule('the source changed since this piece was found; it can be rejected, not approved');
        const last = this.history(p).at(-1);
        if (!last && b.status === 'unreviewed') throw rule('nothing to withdraw: no verdict for this piece');
        if (last && last.status === b.status && last.chosen_type === chosen) throw rule(`already ${b.status}`);
        const entry: ReviewEntry = {
            doc_id: p.doc_id, piece_id: p.piece_id, text_sha256: p.text_sha256, status: b.status, reviewer_id: this.userId,
            reviewer_role: ROLES[p.scope], reviewed_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
            seq: (last?.seq ?? 0) + 1, suggested_type: p.suggested_type, chosen_type: chosen, note,
        };
        this.entries.push(entry);
        return entry;
    }
}
