// A section's slides as a list of cards: each has its own title, type, text, sources and capacity line.
// Every change shows at once and is saved with the whole list (see updateNodePlans in the store).
import React, { useEffect, useRef, useState } from 'react';
import clsx from 'clsx';
import { api, SLIDE_TYPES } from '../api';
import type { Capacity, Page, SlidePlan, SlideType, TargetDraftNode } from '../api';
import { useAppStore } from '../store';
import {
    addAfter, deletePlan, linesUsed, mergeWithNext, moveDown, moveUp, onePlanView, restorePlan, setContent, setSources,
    setTitle, setType, splitPlan, toggleSource,
} from '../slidePlans';
import type { Removed } from '../slidePlans';
import { stampSection } from '../previewPages';
import { MarkdownEditor } from './MarkdownEditor';
import { LayoutProvider } from './LayoutContext';

// The labels the section's own layout select uses.
export const TYPE_LABELS: Record<SlideType, string> = {
    documentary: 'Content (Standard)',
    hero: 'Title Slide',
    split: 'Split (Text + Img)',
    content_caption: 'Image w/ Caption',
    grid: 'Grid (Multi-Img)',
    table: 'Table',
    blank: 'Blank',
};

const chipLabel = (id: string) => id.replace(/_p(\d+)$/, ' · p$1');

/** The plans the section shows: the api's, or the one-plan view built here when it sent none. */
export const plansOf = (node: TargetDraftNode): SlidePlan[] => node.slide_plans?.plans ?? onePlanView(node);

interface Props {
    node: TargetDraftNode;
    sectionSlides: string[]; // the section's slides, in its order
    defaultType: SlideType;
    onFocusPlan: (planId: string) => void;
}

interface Paged { pages: Page[]; capacities: Record<string, Capacity> }

export const SlideCards: React.FC<Props> = ({ node, sectionSlides, defaultType, onFocusPlan }) => {
    const plans = plansOf(node);
    const message = useAppStore(s => s.planMessages[node.id]);
    const [removed, setRemoved] = useState<Removed | null>(null);
    const splitRefs = useRef<Record<string, React.MutableRefObject<(() => void) | null>>>({});
    const splitRefFor = (id: string) => (splitRefs.current[id] ??= { current: null });

    // Applies a change to the list as it is now (not as it was when the handler was made), and saves it.
    const apply = (change: (plans: SlidePlan[]) => SlidePlan[], keepUndo = false) => {
        const st = useAppStore.getState();
        const fresh = st.structure.find(n => n.id === node.id) ?? node;
        st.updateNodePlans(node.id, change(plansOf(fresh)));
        if (!keepUndo) setRemoved(null);
    };
    const at = (id: string, op: (plans: SlidePlan[], i: number) => SlidePlan[], keepUndo = false) =>
        apply(list => { const i = list.findIndex(p => p.id === id); return i < 0 ? list : op(list, i); }, keepUndo);

    // The pages these plans make, asked 500 ms after the last change; one request out at a time.
    const [paged, setPaged] = useState<Paged | null>(null);
    const latest = useRef(plans);
    latest.current = plans;
    const out = useRef({ busy: false, again: false, alive: true });
    useEffect(() => () => { out.current.alive = false; }, []);
    const signature = JSON.stringify(plans);
    useEffect(() => {
        const ask = async () => {
            const o = out.current;
            if (o.busy) { o.again = true; return; }
            o.busy = true;
            let answer: Paged | null = null;
            try {
                const r = await api.paginate(latest.current);
                answer = { pages: r.pages, capacities: r.capacities };
            } catch {
                answer = null; // no capacity line, and no banner
            } finally {
                o.busy = false;
            }
            if (o.again) { o.again = false; void ask(); return; } // a newer ask supersedes this answer
            if (o.alive) {
                setPaged(answer);
                if (answer) useAppStore.getState().setLivePages(node.id, stampSection(answer.pages, node.id));
            }
        };
        const t = setTimeout(() => void ask(), 500);
        return () => clearTimeout(t);
    }, [signature]);

    // The spatial preview reads the editor's JSON of a section with one slide; with several it has none to read.
    const many = plans.length > 1;
    useEffect(() => {
        if (many) useAppStore.getState().updateNodeContentJson(node.id, null);
    }, [many, node.id]);

    const capacityLine = (p: SlidePlan) => {
        if (!paged) return null;
        const mine = paged.pages.filter(pg => pg.plan_id === p.id);
        if (mine.length > 1) return `continues on ${mine.length} slides`;
        const cap = paged.capacities[p.slide_type];
        if (mine.length === 1 && cap) return `${linesUsed(mine[0].body, cap.chars_per_line)} of ${cap.lines} lines`;
        return null;
    };

    const onSlides = new Set(plans.flatMap(p => p.source_slide_ids));
    const orphans = sectionSlides.filter(id => !onSlides.has(id));

    return (
        <div data-testid="slide-cards" className="space-y-3">
            {node.slide_plans?.notice && (
                <div data-testid="plans-notice" className="text-xs text-amber-700">{node.slide_plans.notice}</div>
            )}
            {message && (
                <div data-testid="plan-message" role="status" className="text-xs text-amber-700">{message}</div>
            )}
            {plans.length === 0 && (
                <div className="text-xs text-slate-500 flex items-center gap-2">
                    This section has no slides.
                    <button className="text-brand-teal hover:underline" onClick={() => apply(l => addAfter(l, -1, defaultType))}>
                        Add slide after
                    </button>
                </div>
            )}
            {plans.map((p, i) => (
                <div
                    key={p.id}
                    data-testid="slide-card"
                    data-plan-id={p.id}
                    onFocusCapture={() => onFocusPlan(p.id)}
                    className="border border-slate-200 rounded-lg bg-slate-50/50 p-2 space-y-2"
                >
                    <div className="flex items-center gap-2">
                        <span data-testid="slide-number" className="text-[10px] font-bold text-slate-400 w-4 text-right">{i + 1}</span>
                        <input
                            aria-label="Slide title"
                            className="flex-1 min-w-0 text-xs font-medium text-slate-700 border border-slate-200 rounded px-2 py-1 bg-white"
                            placeholder="Slide title"
                            value={p.title}
                            onChange={e => at(p.id, (l, k) => setTitle(l, k, e.target.value))}
                        />
                        <select
                            aria-label="Slide type"
                            className="text-[10px] font-medium text-slate-600 bg-slate-100 rounded px-2 py-1 border-transparent"
                            value={p.slide_type}
                            onChange={e => at(p.id, (l, k) => setType(l, k, e.target.value as SlideType))}
                        >
                            {SLIDE_TYPES.map(t => <option key={t} value={t}>{TYPE_LABELS[t]}</option>)}
                        </select>
                    </div>

                    <LayoutProvider initialLayout={p.slide_type}>
                        <MarkdownEditor
                            content={p.content_markdown}
                            onSave={markdown => at(p.id, (l, k) => setContent(l, k, markdown))}
                            onSplit={(before, after) => at(p.id, (l, k) => splitPlan(l, k, before, after))}
                            splitRef={splitRefFor(p.id)}
                            onJsonChange={plans.length === 1 ? json => useAppStore.getState().updateNodeContentJson(node.id, json) : undefined}
                        />
                    </LayoutProvider>

                    <div className="flex flex-wrap items-center gap-1">
                        {sectionSlides.map(id => {
                            const on = p.source_slide_ids.includes(id);
                            return (
                                <button
                                    key={id}
                                    data-testid="source-chip"
                                    data-slide-id={id}
                                    aria-pressed={on}
                                    title={`Source ${id}`}
                                    onClick={() => at(p.id, (l, k) => setSources(l, k, toggleSource(l[k].source_slide_ids, id, sectionSlides)))}
                                    className={clsx(
                                        'text-[10px] px-1.5 py-0.5 rounded-full border',
                                        on ? 'bg-brand-teal/10 text-brand-teal border-brand-teal/40' : 'bg-white text-slate-400 border-slate-200'
                                    )}
                                >
                                    {chipLabel(id)}
                                </button>
                            );
                        })}
                    </div>

                    <div className="flex flex-wrap items-center gap-1 text-[10px]">
                        <span data-testid="capacity-line" className="text-slate-500 mr-2">{capacityLine(p)}</span>
                        <CardButton onClick={() => splitRefFor(p.id).current?.()}>Split here</CardButton>
                        <CardButton disabled={i === plans.length - 1} onClick={() => at(p.id, mergeWithNext)}>Merge with next</CardButton>
                        <CardButton onClick={() => at(p.id, (l, k) => addAfter(l, k, defaultType))}>Add slide after</CardButton>
                        <CardButton disabled={i === 0} onClick={() => at(p.id, moveUp)}>Move up</CardButton>
                        <CardButton disabled={i === plans.length - 1} onClick={() => at(p.id, moveDown)}>Move down</CardButton>
                        <CardButton
                            danger
                            onClick={() => {
                                if (p.content_markdown.trim() && !window.confirm('Delete this slide and its text?')) return;
                                const taken: { removed: Removed | null } = { removed: null };
                                at(p.id, (l, k) => { const r = deletePlan(l, k); taken.removed = r.removed; return r.plans; }, true);
                                setRemoved(taken.removed);
                            }}
                        >
                            Delete
                        </CardButton>
                    </div>
                </div>
            ))}

            {removed && (
                <div className="text-xs text-slate-600 flex items-center gap-2">
                    Deleted a slide.
                    <button
                        className="text-brand-teal hover:underline font-medium"
                        onClick={() => { const r = removed; apply(l => restorePlan(l, r)); }}
                    >
                        Undo
                    </button>
                </div>
            )}

            {orphans.length > 0 && (
                <div data-testid="orphan-slides" className="text-[10px] text-slate-500">
                    Not on any slide: {orphans.map(chipLabel).join(', ')}
                </div>
            )}
        </div>
    );
};

const CardButton: React.FC<{ onClick: () => void; disabled?: boolean; danger?: boolean; children: React.ReactNode }> =
    ({ onClick, disabled, danger, children }) => (
        <button
            type="button"
            onClick={onClick}
            disabled={disabled}
            className={clsx(
                'px-1.5 py-0.5 rounded border border-slate-200 bg-white hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed',
                danger ? 'text-red-600' : 'text-slate-600'
            )}
        >
            {children}
        </button>
    );
