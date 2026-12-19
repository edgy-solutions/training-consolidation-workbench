// Operations on a section's slide plans. Pure: each takes a list and returns a new one, and nothing it is
// given is changed. The cards in SynthBlock call these, then save the whole list.
import type { SlidePlan, SlideType } from './api';

export type NewId = () => string;
const randomId: NewId = () => crypto.randomUUID();

const edited = (p: SlidePlan, change: Partial<SlidePlan>): SlidePlan => ({ ...p, ...change, origin: 'edited' });

const replaceAt = (plans: SlidePlan[], i: number, change: Partial<SlidePlan>): SlidePlan[] =>
    plans.map((p, k) => (k === i ? edited(p, change) : p));

export const setType = (plans: SlidePlan[], i: number, type: SlideType) => replaceAt(plans, i, { slide_type: type });
export const setTitle = (plans: SlidePlan[], i: number, title: string) => replaceAt(plans, i, { title });
export const setContent = (plans: SlidePlan[], i: number, md: string) => replaceAt(plans, i, { content_markdown: md });
export const setSources = (plans: SlidePlan[], i: number, ids: string[]) =>
    replaceAt(plans, i, { source_slide_ids: [...new Set(ids)] });

/** The ids of a card with one slide toggled, in the section's order (ids the section no longer holds drop out). */
export function toggleSource(current: string[], id: string, sectionOrder: string[]): string[] {
    const on = new Set(current);
    if (on.has(id)) on.delete(id); else on.add(id);
    return sectionOrder.filter(s => on.has(s));
}

/** Plan i keeps `before`; a new plan right after it gets `after`, the same type, "<title> (2)" and a copy of the sources. */
export function splitPlan(plans: SlidePlan[], i: number, before: string, after: string, newId: NewId = randomId): SlidePlan[] {
    const p = plans[i];
    if (!p) return [...plans];
    const second: SlidePlan = {
        id: newId(), title: `${p.title} (2)`, slide_type: p.slide_type, content_markdown: after,
        source_slide_ids: [...p.source_slide_ids], origin: 'edited',
    };
    return [...plans.slice(0, i), edited(p, { content_markdown: before }), second, ...plans.slice(i + 1)];
}

/** Plan i and the one after it become one: the first's title and type, both texts, the sources of both. */
export function mergeWithNext(plans: SlidePlan[], i: number): SlidePlan[] {
    const a = plans[i];
    const b = plans[i + 1];
    if (!a || !b) return [...plans];
    const content = !a.content_markdown.trim() ? b.content_markdown
        : !b.content_markdown.trim() ? a.content_markdown
        : `${a.content_markdown.trimEnd()}\n\n${b.content_markdown.trimStart()}`;
    const sources = [...new Set([...a.source_slide_ids, ...b.source_slide_ids])];
    return [...plans.slice(0, i), edited(a, { content_markdown: content, source_slide_ids: sources }), ...plans.slice(i + 2)];
}

/** An empty plan after plan i (i = -1: at the start). */
export function addAfter(plans: SlidePlan[], i: number, defaultType: SlideType, newId: NewId = randomId): SlidePlan[] {
    const fresh: SlidePlan = { id: newId(), title: '', slide_type: defaultType, content_markdown: '', source_slide_ids: [], origin: 'edited' };
    const at = Math.min(Math.max(i + 1, 0), plans.length);
    return [...plans.slice(0, at), fresh, ...plans.slice(at)];
}

export interface Removed { plan: SlidePlan; index: number }

export function deletePlan(plans: SlidePlan[], i: number): { plans: SlidePlan[]; removed: Removed | null } {
    if (!plans[i]) return { plans: [...plans], removed: null };
    return { plans: plans.filter((_, k) => k !== i), removed: { plan: plans[i], index: i } };
}

/** Puts a deleted plan back at its index (undo). */
export function restorePlan(plans: SlidePlan[], removed: Removed): SlidePlan[] {
    const at = Math.min(removed.index, plans.length);
    return [...plans.slice(0, at), removed.plan, ...plans.slice(at)];
}

const swap = (plans: SlidePlan[], a: number, b: number) => {
    const out = [...plans];
    [out[a], out[b]] = [out[b], out[a]];
    return out;
};
export const moveUp = (plans: SlidePlan[], i: number) => (i > 0 && i < plans.length ? swap(plans, i, i - 1) : [...plans]);
export const moveDown = (plans: SlidePlan[], i: number) => (i >= 0 && i < plans.length - 1 ? swap(plans, i, i + 1) : [...plans]);

const FENCE = /^ {0,3}(`{3,}|~{3,})/;

/** Where each top-level block of a markdown text starts and ends: separated by blank lines; a fenced code block is one block. */
export function markdownBlocks(markdown: string): { start: number; end: number }[] {
    const blocks: { start: number; end: number }[] = [];
    let pos = 0;
    let open: { start: number; end: number } | null = null;
    let fence: string | null = null;
    while (pos <= markdown.length) {
        const nl = markdown.indexOf('\n', pos);
        const stop = nl < 0 ? markdown.length : nl;
        const line = markdown.slice(pos, stop).replace(/\r$/, '');
        if (fence) {
            const close = line.match(/^ {0,3}(`{3,}|~{3,})\s*$/);
            if (close && close[1][0] === fence[0] && close[1].length >= fence.length) fence = null;
            if (open) open.end = pos + line.length;
        } else if (line.trim() === '') {
            if (open) { blocks.push(open); open = null; }
        } else {
            if (!open) open = { start: pos, end: pos };
            open.end = pos + line.length;
            const f = line.match(FENCE);
            if (f && !(f[1][0] === '`' && line.slice(f[0].length).includes('`'))) fence = f[1];
        }
        if (nl < 0) break;
        pos = nl + 1;
    }
    if (open) blocks.push(open);
    return blocks;
}

/**
 * Splits at the boundary before top-level block `blockIndex` -> [before, after]. When the boundary was a single
 * blank line, before + "\n\n" + after is the original. An index outside the text gives the whole text and ''.
 */
export function splitMarkdownAt(markdown: string, blockIndex: number): [string, string] {
    const blocks = markdownBlocks(markdown);
    if (blockIndex <= 0) return ['', markdown];
    if (blockIndex >= blocks.length) return [markdown, ''];
    return [markdown.slice(0, blocks[blockIndex - 1].end), markdown.slice(blocks[blockIndex].start)];
}

/** The one-plan view of a section the api has no plans for (as src/workbench/slide_plans.py builds it). */
export function onePlanView(node: {
    id: string; title: string; target_layout?: string; content_markdown?: string; source_refs: string[];
}): SlidePlan[] {
    const known: SlideType[] = ['documentary', 'split', 'grid', 'hero', 'content_caption', 'table', 'blank'];
    const layout = known.find(t => t === node.target_layout) ?? 'documentary';
    return [{
        id: `${node.id}/1`, title: node.title || '', slide_type: layout, content_markdown: node.content_markdown || '',
        source_slide_ids: [...(node.source_refs || [])], origin: 'synthesized',
    }];
}

/**
 * About how many lines of a slide a page body fills: one per non-empty line, and where the type wraps at
 * `charsPerLine`, one per line of that width. A guide for the card, not the exporter's own count.
 */
export function linesUsed(body: string, charsPerLine: number | null): number {
    let total = 0;
    for (const raw of body.split('\n')) {
        if (!raw.trim()) continue;
        const visible = raw.trim().replace(/^(#{1,6}|[-*+]|\d+[.)])\s+/, '');
        total += charsPerLine ? Math.max(1, Math.ceil(visible.length / charsPerLine)) : 1;
    }
    return total;
}
