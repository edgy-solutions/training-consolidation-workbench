import React, { useState, useEffect, useRef } from 'react';
import { useDroppable } from '@dnd-kit/core';
import { SortableContext, arrayMove, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { Sparkles, GripVertical, X, MessageSquare, ChevronRight, ChevronDown, LayoutTemplate } from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'sonner';
import { api, assetSrc, httpError, slideLabel } from '../api';
import type { SectionConcepts, TargetDraftNode } from '../api';
import { placeholderFromUrl } from '../assetPlaceholders';
import { goToSection } from '../sectionNav';
import { useAppStore } from '../store';
import { AssetDrawer } from './AssetDrawer';
import { SlideCards, plansOf } from './SlideCards';
import { setContent } from '../slidePlans';
import type { SlideType } from '../api';


// Reuse the SortableThumbnail from previous implementation (will need to export/move it or redefine)
// For now, I'll redefine a simpler version or import if I extract it. 
// Slides placed in another section, where their evidence is stronger. Read-only: not draggable, not removable.
const ALSO_RELEVANT_SHOWN = 12;

const AlsoRelevant: React.FC<{ ids: string[] }> = ({ ids }) => {
    const [open, setOpen] = useState(false);
    const [urls, setUrls] = useState<Record<string, string>>({});
    const setActiveSlideId = useAppStore(state => state.setActiveSlideId);
    const shown = ids.slice(0, ALSO_RELEVANT_SHOWN);

    useEffect(() => {
        if (!open) return;
        let cancelled = false;
        (async () => {
            for (const id of ids.slice(0, ALSO_RELEVANT_SHOWN)) {
                try {
                    const details = await api.getSlideDetails(id);
                    if (!cancelled) setUrls(prev => ({ ...prev, [id]: details.s3_url }));
                } catch (e) { console.error(e); }
            }
        })();
        return () => { cancelled = true; };
    }, [open, ids]);

    return (
        <div className="mt-2">
            <button
                type="button"
                onClick={() => setOpen(o => !o)}
                title="Placed in another section, where its evidence is stronger"
                className="flex items-center gap-1 text-[10px] font-medium text-slate-500 hover:text-brand-teal"
            >
                {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                Also relevant ({ids.length})
            </button>
            {open && (
                <div className="mt-1 flex flex-wrap gap-1.5">
                    {shown.map(id => (
                        <button
                            key={id}
                            type="button"
                            onClick={() => setActiveSlideId(id)}
                            title={slideLabel(id)}
                            className="w-16 h-10 bg-slate-100 rounded overflow-hidden border border-slate-200 hover:border-brand-teal"
                        >
                            {urls[id] ? (
                                <img src={assetSrc(urls[id])} alt="Thumbnail" className="w-full h-full object-cover" />
                            ) : (
                                <span className="text-[8px] text-slate-400">...</span>
                            )}
                        </button>
                    ))}
                    {ids.length > ALSO_RELEVANT_SHOWN && (
                        <span className="self-center text-[10px] text-slate-400">+{ids.length - ALSO_RELEVANT_SHOWN} more</span>
                    )}
                </div>
            )}
        </div>
    );
};

// Let's extract SortableSlideThumbnail to a shared component first? 
// Or just include it here for now.

import { useSortable } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';

const SortableSlideThumbnail: React.FC<{ id: string, url?: string, onRemove?: () => void, parentNode: TargetDraftNode }> = ({ id, url, onRemove, parentNode }) => {
    const { attributes, listeners, setNodeRef, transform, transition } = useSortable({
        id,
        data: { type: 'sortable-item', node: parentNode }
    });

    const setActiveSlideId = useAppStore(state => state.setActiveSlideId);
    const activeSlideId = useAppStore(state => state.activeSlideId);
    const isActive = activeSlideId === id;

    const style = {
        transform: CSS.Transform.toString(transform),
        transition,
    };

    return (
        <div
            ref={setNodeRef}
            style={style}
            onClick={() => setActiveSlideId(id)}
            className={clsx(
                "group relative w-full h-14 bg-white border rounded flex items-center gap-3 p-1.5 shadow-sm hover:shadow-md transition-all",
                isActive ? "border-brand-teal ring-1 ring-brand-teal/20 bg-brand-teal/5" : "border-slate-200 hover:border-brand-teal"
            )}
        >
            {/* Drag Handle */}
            <div {...attributes} {...listeners} className="cursor-grab active:cursor-grabbing text-slate-300 hover:text-slate-500 p-1">
                <GripVertical size={14} />
            </div>

            {/* Thumbnail */}
            <div className="w-16 h-10 bg-slate-100 rounded overflow-hidden flex-shrink-0 border border-slate-100">
                {url ? (
                    <img src={assetSrc(url)} alt="Thumbnail" className="w-full h-full object-cover" />
                ) : (
                    <div className="w-full h-full flex items-center justify-center text-[8px] text-slate-400">No Img</div>
                )}
            </div>

            {/* Info */}
            <div className="flex-1 min-w-0">
                <span className="text-[10px] font-medium text-slate-700 block truncate">{slideLabel(id)}</span>
                <span className="text-[9px] text-slate-400 block truncate">{id}</span>
            </div>

            {/* Remove Action (Visual only for now, logic later) */}
            <button onClick={onRemove} className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-500 p-1 transition-opacity">
                <X size={14} />
            </button>
        </div>
    );
};

interface SynthBlockProps {
    node: TargetDraftNode;
    concepts?: SectionConcepts;
    sections?: { id: string; title: string; level?: number }[]; // where a parked slide can be moved
    onRefresh: () => void;
}

export const SynthBlock: React.FC<SynthBlockProps> = ({ node, concepts, sections, onRefresh }) => {
    // Handle Drop from Source Browser to Block
    const { isOver, setNodeRef } = useDroppable({
        id: node.id,
        data: { type: 'target', node }
    });

    const [instruction, setInstruction] = useState("");
    // The card the person last worked in; an image from the drawer goes to it.
    const focusedPlan = useRef<string | null>(null);
    const [synthesizing, setSynthesizing] = useState(false);
    const [synthError, setSynthError] = useState<string | null>(null);
    // One synthesis wait at a time; a new run or unmounting ends the old one's polling.
    const synthRun = useRef(0);
    const synthTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    useEffect(() => () => {
        synthRun.current += 1;
        if (synthTimer.current) clearTimeout(synthTimer.current);
    }, []);
    const [expanded, setExpanded] = useState(true);
    const setActiveSlideId = useAppStore(state => state.setActiveSlideId);


    // Ref for the title input to enable auto-focus
    const titleInputRef = useRef<HTMLInputElement>(null);
    const newlyAddedNodeId = useAppStore(state => state.newlyAddedNodeId);
    const setNewlyAddedNodeId = useAppStore(state => state.setNewlyAddedNodeId);

    // Determine effective items (manual sources OR suggested sources)
    const effectiveItems = node.is_suggestion
        ? (node.suggested_source_ids || [])
        : node.source_refs;

    const [items, setItems] = useState(effectiveItems);
    const [thumbnails, setThumbnails] = useState<Record<string, string>>({});

    // Auto-focus on newly added nodes
    useEffect(() => {
        if (newlyAddedNodeId === node.id && titleInputRef.current) {
            titleInputRef.current.focus();
            titleInputRef.current.select();
            setNewlyAddedNodeId(null); // Clear after focusing
        }
    }, [newlyAddedNodeId, node.id, setNewlyAddedNodeId]);

    // Sync local items with props
    useEffect(() => {
        const currentEffective = node.is_suggestion
            ? (node.suggested_source_ids || [])
            : node.source_refs;

        if (JSON.stringify(items) !== JSON.stringify(currentEffective)) {
            setItems(currentEffective);
        }
    }, [node.source_refs, node.suggested_source_ids, node.is_suggestion]);

    // Load thumbnails
    useEffect(() => {
        const load = async () => {
            const thumbs: Record<string, string> = {};
            for (const refId of items) {
                try {
                    const details = await api.getSlideDetails(refId);
                    thumbs[refId] = details.s3_url;
                } catch (e) { console.error(e); }
            }
            setThumbnails(thumbs);
        };
        if (items.length > 0) load();
    }, [items]);

    // A drag within this section reorders it. The order is saved, and synthesis is sent the
    // first slides of it (the cap), so the person decides what synthesis sees.
    useEffect(() => {
        const onReorder = (ev: Event) => {
            const { activeId, overId } = (ev as CustomEvent<{ activeId: string; overId: string }>).detail;
            const from = items.indexOf(activeId);
            const to = items.indexOf(overId);
            if (from < 0 || to < 0 || from === to) return;
            const newItems = arrayMove(items, from, to);
            setItems(newItems); // Optimistic update
            api.mapSlideToNode(node.id, newItems).then(onRefresh, (e) => {
                console.error("Failed to reorder slides", e);
                onRefresh(); // Revert
            });
        };
        window.addEventListener('slide-reorder', onReorder);
        return () => window.removeEventListener('slide-reorder', onReorder);
    }, [items, node.id, onRefresh]);

    const handleRemove = async (slideId: string) => {
        // Allow removing from suggestions (will convert to draft on backend)

        const newItems = items.filter(id => id !== slideId);
        setItems(newItems); // Optimistic update
        try {
            await api.mapSlideToNode(node.id, newItems);
            onRefresh();
        } catch (e) {
            console.error("Failed to remove slide", e);
            onRefresh(); // Revert
        }
    };

    const [openSources, setOpenSources] = useState<Set<string>>(new Set());
    const toggleSources = (concept: string) => setOpenSources(prev => {
        const next = new Set(prev);
        if (next.has(concept)) next.delete(concept); else next.add(concept);
        return next;
    });

    const handleRemoveConcept = async (concept: string, sourceCount = 0) => {
        if (sourceCount > 0 && !window.confirm(
            `Remove "${concept}" from this section? It is on ${sourceCount} source slide${sourceCount === 1 ? '' : 's'}.`
        )) return;
        try {
            await api.removeSectionConcept(node.id, concept);
            onRefresh();
        } catch (e) {
            const { detail } = httpError(e);
            toast.error(typeof detail === 'string' ? detail : 'Failed to remove concept');
        }
    };

    // What synthesis aims for when no target is set: one slide per source slide, up to the synthesis cap (ruled 2026-12-19).
    const cap = node.synthesis_slide_cap ?? null;
    const capped = cap != null && items.length > cap;
    const defaultTarget = capped ? cap : items.length;

    const handleSynthesize = async () => {
        if (node.content_markdown && plansOf(node).some(p => p.origin === 'edited')
            && !window.confirm("Re-synthesising replaces this section's slides, including your edits. Continue?")) return;
        const run = ++synthRun.current;
        setSynthesizing(true);
        setSynthError(null);
        const finish = (problem: string | null) => {
            if (synthRun.current !== run) return;
            synthTimer.current = null;
            setSynthesizing(false);
            setSynthError(problem);
            onRefresh();
        };
        try {
            await api.triggerSynthesis(node.id, instruction || "Professional standard");
        } catch (e) {
            const { detail } = httpError(e);
            finish(`Synthesis could not start: ${typeof detail === 'string' ? detail : 'the server did not accept the request.'}`);
            return;
        }
        // The trigger marks the section 'drafting' before it answers, so wait until it is no longer drafting.
        // Waiting for text instead stops at once on a section that still has its old text.
        let misses = 0;
        const poll = async () => {
            if (synthRun.current !== run) return;
            try {
                const result = await api.getSynthesisPreview(node.id);
                misses = 0;
                if (result.status === 'error') {
                    finish(`Synthesis failed: ${result.error || 'the server gave no reason.'}`);
                    return;
                }
                if (result.status !== 'drafting') {
                    finish(null);
                    return;
                }
            } catch {
                misses += 1;
                if (misses >= 3) {
                    finish('Synthesis status could not be read. Reload the page to see whether it finished.');
                    return;
                }
            }
            if (synthRun.current === run) synthTimer.current = setTimeout(poll, 2000);
        };
        synthTimer.current = setTimeout(poll, 2000);
    };

    const handleAccept = async () => {
        try {
            await api.acceptSuggestedNode(node.id);
            onRefresh();
        } catch (e) {
            console.error("Failed to accept suggestion", e);
            alert("Failed to accept suggestion");
        }
    };

    // The generator writes "⚠️ Unassigned / For Review", so match on the flag or the title's text
    const isUnassigned = node.is_unassigned || node.title.includes("Unassigned / For Review");
    // Robust check: Use flag OR fallback to rationale string for legacy data
    const isPlaceholder = node.is_placeholder || node.rationale === "NO_SOURCE_DATA";
    const isSuggestion = node.is_suggestion && !isPlaceholder && !isUnassigned;

    const resolveUnplaced = async (slideId: string, action: 'accept' | 'move' | 'dismiss' | 'restore', targetId?: string) => {
        try {
            await api.resolveUnplaced(node.id, slideId, action, targetId);
            onRefresh();
        } catch (e) {
            console.error("Failed to resolve unplaced slide", e);
            alert("Failed to update this slide");
            onRefresh();
        }
    };

    const [suggesting, setSuggesting] = useState(false);
    const [showDismissed, setShowDismissed] = useState(false);

    const suggestHomes = async () => {
        setSuggesting(true);
        try {
            await api.suggestUnplaced(node.id);
        } catch (e) {
            console.error("Failed to suggest homes", e);
            alert("Failed to suggest homes");
        }
        setSuggesting(false);
        onRefresh();
    };

    const dismissAllUnplaced = async () => {
        try {
            for (const slideId of items) {
                await api.resolveUnplaced(node.id, slideId, 'dismiss');
            }
        } catch (e) {
            console.error("Failed to dismiss unplaced slides", e);
            alert("Failed to dismiss all slides");
        }
        onRefresh();
    };

    return (
        <div
            id={`section-${node.id}`}
            className={clsx(
                "border rounded-xl transition-all mb-6 shadow-sm group relative overflow-hidden",
                isSuggestion
                    ? "bg-purple-50/50 border-purple-200 border-dashed"
                    : isUnassigned
                        ? "bg-slate-100 border-slate-300 border-dashed bg-[repeating-linear-gradient(45deg,transparent,transparent_10px,#e2e8f0_10px,#e2e8f0_20px)]"
                        : "bg-white border-slate-200"
            )}
        >
            {/* Header Row */}
            <div className={clsx(
                "flex items-center p-3 border-b rounded-t-xl",
                isSuggestion ? "border-purple-100 bg-purple-50/80" :
                    isUnassigned ? "border-slate-300 bg-slate-200" : "border-slate-100 bg-slate-50/50"
            )}>
                <button onClick={() => setExpanded(!expanded)} className="text-slate-400 hover:text-slate-600 mr-2">
                    {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                </button>
                <div className="flex-1 mr-4">
                    {/* Title is editable for technical sections only */}
                    {node.section_type === 'technical' ? (
                        <input
                            ref={titleInputRef}
                            type="text"
                            defaultValue={node.title}
                            className="bg-transparent font-bold text-slate-800 text-sm focus:outline-none focus:ring-1 focus:ring-brand-teal/30 focus:bg-white rounded px-1 -ml-1 w-full"
                            onBlur={async (e) => {
                                const newTitle = e.target.value.trim();
                                if (newTitle && newTitle !== node.title) {
                                    try {
                                        await api.updateNodeTitle(node.id, newTitle);
                                        onRefresh();
                                    } catch (err) {
                                        console.error("Failed to update title", err);
                                        e.target.value = node.title; // Revert
                                    }
                                }
                            }}
                            onKeyDown={(e) => {
                                if (e.key === 'Enter') {
                                    e.currentTarget.blur();
                                }
                            }}
                        />
                    ) : (
                        <span className="font-bold text-slate-800 text-sm">{node.title}</span>
                    )}
                    {node.rationale && !isPlaceholder && !isSuggestion && (
                        <div className="text-[10px] text-slate-500 mt-0.5 italic line-clamp-2" title={node.rationale}>
                            {node.rationale}
                        </div>
                    )}
                    {isPlaceholder && (
                        <div className="text-[10px] text-amber-600 mt-0.5 italic truncate flex items-center gap-1">
                            <span className="w-1.5 h-1.5 rounded-full bg-amber-500 inline-block" />
                            Content missing from source material
                        </div>
                    )}
                </div>

                <div className="flex items-center gap-3">
                    {/* Layout Selector */}
                    {!isSuggestion && !isUnassigned && !isPlaceholder && (
                        <div className="relative group/layout">
                            <select
                                className="appearance-none bg-slate-100 hover:bg-slate-200 text-[10px] font-medium text-slate-600 px-2 py-1 pr-6 rounded cursor-pointer border-transparent focus:border-brand-teal outline-none transition-colors"
                                title="Default type"
                                aria-label="Default type"
                                value={node.target_layout || 'documentary'}
                                onChange={async (e) => {
                                    try {
                                        await api.updateNodeLayout(node.id, e.target.value);
                                        onRefresh();
                                    } catch (err) {
                                        console.error("Failed to update layout", err);
                                    }
                                }}
                            >
                                <option value="documentary">Content (Standard)</option>
                                <option value="hero">Title Slide</option>
                                <option value="split">Split (Text + Img)</option>
                                <option value="content_caption">Image w/ Caption</option>
                                <option value="grid">Grid (Multi-Img)</option>
                                <option value="table">Table</option>
                                <option value="blank">Blank</option>
                            </select>
                            <LayoutTemplate size={12} className="absolute right-1.5 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
                        </div>
                    )}

                    {/* Suggestion Badge Inline */}
                    {isSuggestion && (
                        <span className="inline-flex items-center gap-1 px-2 py-1 rounded-full bg-purple-100 text-purple-700 text-[10px] font-medium border border-purple-200 whitespace-nowrap">
                            <Sparkles size={10} />
                            AI Suggestion
                        </span>
                    )}
                    {isUnassigned && (
                        <span className="inline-flex items-center gap-1 px-2 py-1 rounded-full bg-slate-300 text-slate-700 text-[10px] font-medium border border-slate-400 whitespace-nowrap">
                            Parking Lot
                        </span>
                    )}

                    <span className="text-[10px] bg-slate-200 text-slate-600 px-2 py-0.5 rounded-full whitespace-nowrap">
                        {items.length} Sources
                    </span>
                    {node.split_candidate && (
                        <span
                            className="text-[10px] bg-amber-100 text-amber-800 px-2 py-0.5 rounded-full border border-amber-200 whitespace-nowrap"
                            title="More slides than one synthesis call is sent; consider splitting this section in two"
                        >
                            Split candidate
                        </span>
                    )}
                </div>
            </div>

            {expanded && concepts && concepts.concepts.length > 0 && (
                <div className="px-4 py-2 border-b border-slate-100 bg-white">
                    <div className="text-[10px] font-bold text-slate-400 uppercase mb-1 tracking-wider">Concepts</div>
                    {!concepts.exported && (
                        <div className="text-[10px] text-slate-400 mb-1">Subsections carry the exported concepts</div>
                    )}
                    <div className="text-[10px] text-slate-400 mb-1">Concepts pick this section's slides, are listed on the summary and in the notes, and steer synthesis.</div>
                    <ul className="space-y-0.5">
                        {concepts.concepts.map(c => {
                            const first = c.sources[0];
                            return (
                                <li key={c.concept} className="flex items-center flex-wrap gap-x-2 gap-y-0.5 text-[11px] leading-5">
                                    <span className="font-medium text-slate-700">{c.concept}</span>
                                    {first ? (
                                        <>
                                            <span className="text-slate-400">
                                                {first.filename} ·{' '}
                                                <button
                                                    onClick={() => setActiveSlideId(first.slide_id)}
                                                    className="text-brand-teal hover:underline"
                                                >
                                                    {slideLabel(first.slide_id, first.number)}
                                                </button>
                                                {c.sources.length > 1 && (
                                                    <>
                                                        {' '}
                                                        <button
                                                            onClick={() => toggleSources(c.concept)}
                                                            aria-expanded={openSources.has(c.concept)}
                                                            title="Show all source slides"
                                                            className="text-brand-teal hover:underline cursor-pointer"
                                                        >
                                                            {openSources.has(c.concept) ? '−' : `+${c.sources.length - 1}`}
                                                        </button>
                                                    </>
                                                )}
                                            </span>
                                            {!first.in_section && (
                                                <span className="text-slate-400 italic">not on this section's slides</span>
                                            )}
                                        </>
                                    ) : (
                                        <span className="text-slate-400 italic">no source slide</span>
                                    )}
                                    {c.covered === false && (
                                        <span
                                            className="text-amber-700 italic"
                                            title="The deck lists this concept but the synthesized text doesn't mention it. Remove it or re-synthesize."
                                        >
                                            listed, not covered
                                        </span>
                                    )}
                                    {c.repeated_in.length > 0 && (() => {
                                        const why = c.overlap
                                            ? "Overlap: rendering will ask for a reason"
                                            : "Overview, safety and assessment sections revisit by design";
                                        const badge = clsx(
                                            "px-1.5 rounded-full border cursor-pointer",
                                            c.overlap
                                                ? "bg-amber-50 text-amber-700 border-amber-200"
                                                : "bg-slate-100 text-slate-500 border-slate-200"
                                        );
                                        if (c.repeated_in.length === 1) {
                                            const r = c.repeated_in[0];
                                            return (
                                                <button
                                                    onClick={() => goToSection(r.id)}
                                                    className={clsx(badge, "hover:underline")}
                                                    title={`${why} — go to ${r.title}`}
                                                >
                                                    also in {r.title}
                                                </button>
                                            );
                                        }
                                        return (
                                            <span className={badge} title={why}>
                                                also in{' '}
                                                {c.repeated_in.map((r, i) => (
                                                    <React.Fragment key={r.id}>
                                                        {i > 0 && ', '}
                                                        <button onClick={() => goToSection(r.id)} className="hover:underline cursor-pointer">
                                                            {r.title}
                                                        </button>
                                                    </React.Fragment>
                                                ))}
                                            </span>
                                        );
                                    })()}
                                    <button
                                        onClick={() => handleRemoveConcept(c.concept, c.sources.length)}
                                        className="ml-auto text-slate-300 hover:text-red-500"
                                        title="Remove this concept from this section only"
                                        aria-label={`Remove ${c.concept} from this section`}
                                    >
                                        <X size={12} />
                                    </button>
                                    {openSources.has(c.concept) && (
                                        <ul className="basis-full pl-3 text-slate-400">
                                            {c.sources.map(s => (
                                                <li key={s.slide_id}>
                                                    {s.filename} ·{' '}
                                                    <button
                                                        onClick={() => setActiveSlideId(s.slide_id)}
                                                        className="text-brand-teal hover:underline"
                                                    >
                                                        {slideLabel(s.slide_id, s.number)}
                                                    </button>
                                                    {!s.in_section && (
                                                        <span className="italic ml-2">not on this section's slides</span>
                                                    )}
                                                </li>
                                            ))}
                                        </ul>
                                    )}
                                </li>
                            );
                        })}
                    </ul>
                </div>
            )}

            {expanded && (
                <div className="p-4 flex gap-6">
                    {/* Left: Ingredients (Source Stack) */}
                    <div className="w-1/3 flex flex-col border-r border-slate-100 pr-6">
                        <div className="text-[10px] font-bold text-slate-400 uppercase mb-2 tracking-wider">
                            {isUnassigned ? "Unused Slides" : "Ingredients"}
                        </div>

                        <div
                            ref={setNodeRef}
                            className={clsx(
                                "flex-1 min-h-[100px] rounded-lg border p-2 transition-colors",
                                isSuggestion
                                    ? "bg-white/50 border-purple-100 border-dashed"
                                    : isUnassigned
                                        ? "bg-white/80 border-slate-300 border-dashed"
                                        : "bg-slate-50 border-dashed border-slate-200",
                                isOver && !isSuggestion ? "border-brand-teal bg-brand-teal/5 ring-2 ring-brand-teal/20" : ""
                            )}
                        >
                            {items.length === 0 ? (
                                <div className="h-full flex flex-col items-center justify-center text-slate-400 text-center">
                                    <Sparkles size={16} className="mb-2 opacity-50" />
                                    <span className="text-xs italic">
                                        {isSuggestion ? "No sources found" : isUnassigned ? "All slides assigned!" : "Drag source slides here"}
                                    </span>
                                </div>
                            ) : (
                                <div className="space-y-2">
                                    <SortableContext items={items} strategy={verticalListSortingStrategy}>
                                        {items.map(refId => (
                                            <SortableSlideThumbnail
                                                key={refId}
                                                id={refId}
                                                url={thumbnails[refId]}
                                                parentNode={node}
                                                onRemove={() => handleRemove(refId)}
                                            />
                                        ))}
                                    </SortableContext>
                                </div>
                            )}
                        </div>

                        {!isUnassigned && !isPlaceholder && node.also_relevant_ids && node.also_relevant_ids.length > 0 && (
                            <AlsoRelevant ids={node.also_relevant_ids} />
                        )}
                    </div>

                    {/* Right: Synthesis (Instruction + Output) */}
                    <div className="flex-1 flex flex-col min-w-0">
                        {isSuggestion ? (
                            <div className="flex-1 flex flex-col items-center justify-center text-center p-6 bg-white/50 rounded-lg border border-purple-100 border-dashed">
                                <Sparkles size={24} className="text-purple-300 mb-3" />
                                <h4 className="text-sm font-medium text-purple-900 mb-1">AI Suggested Section</h4>

                                {node.rationale && (
                                    <div className="mb-4 px-4 py-2 bg-purple-50 rounded border border-purple-100 text-xs text-purple-800 italic relative max-h-20 overflow-hidden" title={node.rationale}>
                                        <span className="absolute top-0 left-1 text-purple-300 text-lg">"</span>
                                        <div className="line-clamp-3">{node.rationale}</div>
                                        <span className="absolute bottom-0 right-1 text-purple-300 text-lg">"</span>
                                    </div>
                                )}

                                <p className="text-xs text-purple-600 mb-4 max-w-xs">
                                    Review the suggested sources and rationale. Accept to edit and synthesize.
                                </p>
                                <div className="flex gap-3">
                                    <button
                                        onClick={async () => {
                                            try {
                                                await api.rejectSuggestedNode(node.id);
                                                onRefresh();
                                            } catch (e) {
                                                console.error("Failed to reject suggestion", e);
                                                alert("Failed to reject suggestion");
                                            }
                                        }}
                                        className="px-3 py-1.5 text-xs font-medium text-slate-500 hover:text-red-600 hover:bg-red-50 rounded-md transition-colors"
                                    >
                                        {node.section_type === 'technical' ? 'Reject' : 'Clear Suggestions'}
                                    </button>
                                    <button
                                        onClick={handleAccept}
                                        className="px-4 py-1.5 text-xs font-medium text-white bg-purple-600 hover:bg-purple-700 rounded-md shadow-sm transition-colors flex items-center gap-1.5"
                                    >
                                        <Sparkles size={12} />
                                        Accept Suggestion
                                    </button>
                                </div>
                            </div>
                        ) : isUnassigned ? (
                            <div className="flex-1 flex flex-col p-3 min-h-0">
                                <div className="flex items-center justify-between mb-2">
                                    <p className="font-medium text-sm text-slate-600">Review Unassigned Slides</p>
                                    <div className="flex items-center gap-2">
                                    <button
                                        onClick={suggestHomes}
                                        disabled={suggesting || items.length === 0}
                                        title="Suggest a section for each slide from the outline as it is now. No AI call; your edits are kept."
                                        className="px-3 py-1 text-xs font-medium text-slate-700 bg-white border border-slate-300 hover:bg-slate-50 disabled:opacity-40 rounded-md shadow-sm transition-colors"
                                    >
                                        {suggesting ? 'Suggesting…' : 'Suggest homes'}
                                    </button>
                                    <button
                                        onClick={dismissAllUnplaced}
                                        disabled={items.length === 0}
                                        className="px-3 py-1 text-xs font-medium text-red-600 bg-white border border-red-200 hover:bg-red-50 disabled:opacity-40 rounded-md shadow-sm transition-colors flex items-center gap-1"
                                    >
                                        <X size={12} />
                                        Dismiss all
                                    </button>
                                    </div>
                                </div>
                                <div className="flex-1 overflow-y-auto max-h-96 space-y-2 pr-1">
                                    {(node.unplaced ?? []).map(entry => (
                                        <div key={entry.slide_id} className="flex gap-2 p-2 bg-white border border-slate-300 rounded-md">
                                            <div className="w-16 h-10 bg-slate-100 rounded overflow-hidden flex-shrink-0 border border-slate-200">
                                                {thumbnails[entry.slide_id] ? (
                                                    <img src={assetSrc(thumbnails[entry.slide_id])} alt="Thumbnail" className="w-full h-full object-cover" />
                                                ) : (
                                                    <div className="w-full h-full flex items-center justify-center text-[8px] text-slate-400">No Img</div>
                                                )}
                                            </div>
                                            <div className="flex-1 min-w-0">
                                                <p className="text-xs font-medium text-slate-700 truncate">
                                                    {entry.section_title ? `Suggested: ${entry.section_title}` : 'No suggestion'}
                                                </p>
                                                <p className="text-[10px] text-slate-500">{entry.reason}</p>
                                                <div className="flex items-center gap-2 mt-1">
                                                    <button
                                                        onClick={() => resolveUnplaced(entry.slide_id, 'accept')}
                                                        disabled={!entry.section_id}
                                                        className="px-2 py-0.5 text-[10px] font-medium text-slate-700 bg-slate-100 border border-slate-300 hover:bg-slate-200 disabled:opacity-40 rounded"
                                                    >
                                                        Accept
                                                    </button>
                                                    <select
                                                        value=""
                                                        onChange={(e) => e.target.value && resolveUnplaced(entry.slide_id, 'move', e.target.value)}
                                                        className="px-1 py-0.5 text-[10px] text-slate-700 bg-white border border-slate-300 rounded max-w-[10rem]"
                                                    >
                                                        <option value="">Move to…</option>
                                                        {(sections ?? []).map(sec => (
                                                            <option key={sec.id} value={sec.id}>
                                                                {'\u00a0\u00a0'.repeat(Math.max((sec.level ?? 0) - 1, 0))}{sec.title}
                                                            </option>
                                                        ))}
                                                    </select>
                                                    <button
                                                        onClick={() => resolveUnplaced(entry.slide_id, 'dismiss')}
                                                        className="px-2 py-0.5 text-[10px] font-medium text-red-600 bg-white border border-red-200 hover:bg-red-50 rounded"
                                                    >
                                                        Dismiss
                                                    </button>
                                                </div>
                                            </div>
                                        </div>
                                    ))}
                                    {(node.unplaced ?? []).length === 0 && (
                                        <p className="text-xs text-slate-400 text-center py-4">Nothing left to review.</p>
                                    )}
                                </div>
                                {(node.dismissed ?? []).length > 0 && (
                                    <div className="mt-2 border-t border-slate-200 pt-2">
                                        <button
                                            onClick={() => setShowDismissed(v => !v)}
                                            className="text-xs font-medium text-slate-600 hover:text-slate-800"
                                        >
                                            {showDismissed ? '▾' : '▸'} Dismissed ({(node.dismissed ?? []).length})
                                        </button>
                                        {showDismissed && (
                                            <div className="mt-1 space-y-1 max-h-48 overflow-y-auto pr-1">
                                                {(node.dismissed ?? []).map(entry => (
                                                    <div key={entry.slide_id} className="flex gap-2 p-1.5 bg-slate-50 border border-slate-200 rounded-md items-center">
                                                        <div className="w-12 h-8 bg-slate-100 rounded overflow-hidden flex-shrink-0 border border-slate-200">
                                                            {thumbnails[entry.slide_id] ? (
                                                                <img src={assetSrc(thumbnails[entry.slide_id])} alt="Thumbnail" className="w-full h-full object-cover" />
                                                            ) : (
                                                                <div className="w-full h-full flex items-center justify-center text-[8px] text-slate-400">No Img</div>
                                                            )}
                                                        </div>
                                                        <div className="flex-1 min-w-0">
                                                            <p className="text-xs font-medium text-slate-700 truncate">
                                                                {entry.section_title ?? 'No suggestion'}
                                                            </p>
                                                            <p className="text-[10px] text-slate-500">{entry.reason}</p>
                                                        </div>
                                                        <button
                                                            onClick={() => resolveUnplaced(entry.slide_id, 'restore')}
                                                            className="px-2 py-0.5 text-[10px] font-medium text-slate-700 bg-white border border-slate-300 hover:bg-slate-100 rounded"
                                                        >
                                                            Undo
                                                        </button>
                                                    </div>
                                                ))}
                                            </div>
                                        )}
                                    </div>
                                )}
                            </div>
                        ) : isPlaceholder && items.length === 0 && !node.content_markdown ? (
                            <div className="flex-1 flex flex-col items-center justify-center text-center p-6 bg-slate-50 rounded-lg border border-slate-200 border-dashed">
                                <div className="text-slate-400 mb-2">
                                    <Sparkles size={20} className="mx-auto mb-2 opacity-50" />
                                    <p className="font-medium text-sm text-slate-600">No Content Found</p>
                                    <p className="text-xs mt-1 max-w-xs mx-auto text-slate-500">
                                        The source material didn't contain information for this section.
                                    </p>
                                </div>
                                <div className="text-[10px] text-slate-400 italic">
                                    Drag relevant slides here or write content manually.
                                </div>
                            </div>
                        ) : (
                            <>
                                <div className="text-[10px] font-bold text-slate-400 uppercase mb-2 tracking-wider">
                                    Synthesis
                                </div>

                                {/* Output Preview/Editor (if exists) */}
                                {node.content_markdown || node.slide_plans?.stored ? (
                                    <div className="mb-4 overflow-hidden">
                                        <div className="flex items-center justify-between mb-2">
                                            <div className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                                                Editable Content
                                                {!!node.slides_left_out && (
                                                    <span
                                                        className="ml-2 normal-case tracking-normal font-medium text-amber-700"
                                                        title="Synthesis is sent the first slides in this section's order, up to its limit; the rest stay in the section. Drag to reorder and choose which are sent."
                                                    >
                                                        from {node.slides_synthesized} slides, {node.slides_left_out} left out
                                                    </span>
                                                )}
                                            </div>
                                            <button
                                                onClick={() => {
                                                    // Set active Node ID to show in Inspector with spatial preview
                                                    useAppStore.getState().setActiveSlideId(null);
                                                    useAppStore.getState().setActiveNodeId(node.id);
                                                }}
                                                className="text-xs text-brand-teal hover:text-brand-teal-dark flex items-center gap-1 font-medium transition-colors"
                                            >
                                                <Sparkles size={12} />
                                                View Spatial Preview →
                                            </button>
                                        </div>

                                        <SlideCards
                                            node={node}
                                            sectionSlides={items}
                                            defaultType={((node.target_layout as SlideType) || 'documentary')}
                                            onFocusPlan={(id) => { focusedPlan.current = id; }}
                                        />

                                        <div className="text-[10px] text-slate-500 mt-2 flex items-center gap-1">
                                            <Sparkles size={10} className="text-brand-teal" />
                                            Auto-saved as you type
                                        </div>

                                        {/* Visual Assets Drawer */}
                                        <AssetDrawer
                                            slideIds={items}
                                            onInsert={(url, filename) => {
                                                // Insert at the end. Store the {{id}} placeholder (the export resolves it and the
                                                // editor shows it through assetSrc), never a short-lived signed link.
                                                const image = placeholderFromUrl(url) ?? `![${filename}](${assetSrc(url)})`;
                                                const imageMarkdown = `\n\n${image}\n\n`;
                                                // Into the card the person last worked in, or the last card.
                                                const fresh = useAppStore.getState().structure.find(n => n.id === node.id) ?? node;
                                                const plans = plansOf(fresh);
                                                if (plans.length === 0) return;
                                                const found = plans.findIndex(p => p.id === focusedPlan.current);
                                                const i = found >= 0 ? found : plans.length - 1;
                                                useAppStore.getState().updateNodePlans(
                                                    node.id, setContent(plans, i, plans[i].content_markdown + imageMarkdown));
                                            }}
                                        />
                                    </div>
                                ) : null}

                                {/* Controls */}
                                <div className="mt-auto bg-slate-50 p-3 rounded-lg border border-slate-200">
                                    <div className="flex items-start gap-2 mb-3">
                                        <MessageSquare size={14} className="text-slate-400 mt-1" />
                                        <textarea
                                            className="w-full bg-transparent text-xs text-slate-700 resize-none focus:outline-none"
                                            placeholder="Instructions for AI: e.g. 'Merge these slides, emphasizing safety protocols...'"
                                            rows={2}
                                            value={instruction}
                                            onChange={(e) => setInstruction(e.target.value)}
                                        />
                                    </div>
                                    <div className="flex justify-end items-center gap-2">
                                        <label className="flex items-center gap-1 text-[10px] text-slate-500" title="How many slides synthesis aims for">
                                            Slides:
                                            <input
                                                type="number"
                                                data-testid="slide-target"
                                                aria-label="Slides"
                                                min={1}
                                                max={64}
                                                className="w-12 text-xs border border-slate-200 rounded px-1 py-0.5 bg-white"
                                                value={node.slide_target ?? defaultTarget}
                                                onChange={(e) => {
                                                    const n = Math.round(Number(e.target.value));
                                                    if (!Number.isFinite(n) || e.target.value === '') return;
                                                    useAppStore.getState().setSlideTarget(node.id, Math.min(64, Math.max(1, n)));
                                                }}
                                            />
                                        </label>
                                        {capped && (
                                            <span
                                                data-testid="slide-target-cap"
                                                className="text-[10px] text-slate-400"
                                                title={`One synthesis call is sent at most ${cap} of this section's ${items.length} source slides`}
                                            >
                                                cap {cap}
                                            </span>
                                        )}
                                        {node.slide_target != null && (
                                            <button
                                                type="button"
                                                className="text-[10px] text-brand-teal hover:underline"
                                                onClick={() => useAppStore.getState().setSlideTarget(node.id, null)}
                                            >
                                                reset
                                            </button>
                                        )}
                                        <button
                                            onClick={handleSynthesize}
                                            disabled={synthesizing || items.length === 0}
                                            className="bg-teal-600 text-white text-xs font-medium px-3 py-1.5 rounded-md flex items-center gap-1.5 hover:bg-teal-700 disabled:bg-slate-300 disabled:text-slate-500 disabled:cursor-not-allowed transition-colors shadow-sm"
                                        >
                                            {synthesizing ? (
                                                <span className="animate-pulse">Synthesizing...</span>
                                            ) : (
                                                <>
                                                    <Sparkles size={12} />
                                                    Synthesize Block
                                                </>
                                            )}
                                        </button>
                                    </div>
                                    {synthError && (
                                        <div role="alert" className="mt-2 text-xs text-red-600 break-words">{synthError}</div>
                                    )}
                                </div>
                            </>
                        )}
                    </div>
                </div>
            )}
        </div>
    );
};
