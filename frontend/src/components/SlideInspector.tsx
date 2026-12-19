import React, { useEffect, useState, useRef } from 'react';
import { FileText, Copy, Check, Image as ImageIcon, Maximize2, X, ChevronLeft, ChevronRight, Sparkles, Download, Layout } from 'lucide-react';
import { useAppStore } from '../store';
import { api, assetSrc, httpError, slideLabel, API_URL } from '../api';
import type { RenderGateDetail, SourceSlide } from '../api';
import { goToSection } from '../sectionNav';
import { conceptKey, mergeByCase } from '../conceptCase';
import clsx from 'clsx';
import { marked } from 'marked';
import { useResolvedMarkdown } from '../assetPlaceholders';
import { SlidePreview } from './SlidePreview';
import { courseRows, framesFor } from '../previewPages';
import { toast } from 'sonner';

// Own component so the placeholder-resolving hook is legal inside the node map
const ResolvedMarkdown: React.FC<{ markdown: string }> = ({ markdown }) => {
    const resolved = useResolvedMarkdown(markdown);
    return (
        <div
            className="prose prose-sm max-w-none text-slate-700"
            dangerouslySetInnerHTML={{ __html: marked.parse(resolved) as string }}
        />
    );
};

// One line per set of sections that share 2+ repeated concepts.
function recurringPairs(overlaps: { concept: string; sections: { id: string; title: string }[] }[]): string[] {
    const groups = new Map<string, { titles: string[]; count: number }>();
    for (const o of overlaps) {
        const key = o.sections.map(s => s.id).sort().join('|');
        const g = groups.get(key);
        if (g) g.count += 1;
        else groups.set(key, { titles: o.sections.map(s => s.title), count: 1 });
    }
    return [...groups.values()].filter(g => g.count >= 2).map(g => {
        const names = g.titles.length > 1
            ? `${g.titles.slice(0, -1).join(', ')} and ${g.titles[g.titles.length - 1]}`
            : g.titles[0];
        return `${g.count} concepts repeat between ${names}`;
    });
}

export const SlideInspector: React.FC = () => {
    const activeSlideId = useAppStore(state => state.activeSlideId);
    const activeNodeId = useAppStore(state => state.activeNodeId);
    const structure = useAppStore(state => state.structure);
    const projectId = useAppStore(state => state.projectId);
    const heatmapMode = useAppStore(state => state.heatmapMode);
    const searchQuery = useAppStore(state => state.searchQuery);
    const heatmapData = useAppStore(state => state.heatmapData);
    const pages = useAppStore(state => state.pages);
    const livePages = useAppStore(state => state.livePages);

    const [slide, setSlide] = useState<SourceSlide | null>(null);
    const [loading, setLoading] = useState(false);
    const [rendering, setRendering] = useState(false);
    const [overlap, setOverlap] = useState<Extract<RenderGateDetail, { kind: 'concept_overlap' }> | null>(null);
    const [renderReason, setRenderReason] = useState("");
    const [copied, setCopied] = useState(false);
    const [loadError, setLoadError] = useState(false);
    const [reloadTick, setReloadTick] = useState(0); // Retry bumps this to refetch
    const copyId = () => {
        if (!slide) return;
        navigator.clipboard.writeText(slide.id).then(() => {
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
        }).catch(console.error);
    };
    const [renderFormat, setRenderFormat] = useState<"pptx" | "typ">("pptx");
    const [templates, setTemplates] = useState<string[]>(["standin"]);
    const [selectedTemplate, setSelectedTemplate] = useState<string>("standin");
    const [inspectorViewMode, setInspectorViewMode] = useState<'course' | 'spatial'>('spatial');
    const [embedded, setEmbedded] = useState<{ filename: string; url: string; size: number }[]>([]);
    const [embeddedLoading, setEmbeddedLoading] = useState(false);
    const [embeddedIdx, setEmbeddedIdx] = useState(0);
    const [lightbox, setLightbox] = useState(false);

    // Fetch templates on mount
    useEffect(() => {
        api.listTemplates().then(data => {
            setTemplates(data.templates);
        }).catch(err => console.error("Failed to load templates", err));
    }, []);

    // Refs for scrolling
    const nodeRefs = useRef<Record<string, HTMLDivElement | null>>({});

    // Effect for Source Slides
    useEffect(() => {
        if (activeSlideId) {
            // Drop the previous slide at once, and ignore a response that arrives after a newer click
            let cancelled = false;
            setSlide(null);
            setLoadError(false);
            setLoading(true);
            api.getSlideDetails(activeSlideId)
                .then(s => { if (!cancelled) setSlide(s); })
                .catch(e => {
                    console.error(e);
                    if (!cancelled) setLoadError(true);
                })
                .finally(() => { if (!cancelled) setLoading(false); });
            return () => { cancelled = true; };
        } else if (!activeNodeId) {
            // Only clear if no active node either
            setSlide(null);
            setLoadError(false);
        }
    }, [activeSlideId, reloadTick]);

    // Slides without a page render fall back to their embedded images
    useEffect(() => {
        setEmbedded([]);
        setEmbeddedIdx(0);
        setLightbox(false);
        if (!slide || slide.s3_url) {
            setEmbeddedLoading(false);
            return;
        }
        let cancelled = false;
        setEmbeddedLoading(true);
        api.getEmbeddedImagesForSlides([slide.id])
            .then(res => { if (!cancelled) setEmbedded(res.images || []); })
            .catch(console.error)
            .finally(() => { if (!cancelled) setEmbeddedLoading(false); });
        return () => { cancelled = true; };
    }, [slide]);

    // Lightbox keys: Escape closes, arrows step through embedded images
    useEffect(() => {
        if (!lightbox) return;
        const onKey = (e: KeyboardEvent) => {
            if (e.key === 'Escape') setLightbox(false);
            else if (e.key === 'ArrowLeft') setEmbeddedIdx(i => Math.max(0, i - 1));
            else if (e.key === 'ArrowRight') setEmbeddedIdx(i => Math.min(embedded.length - 1, i + 1));
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [lightbox, embedded.length]);

    // Effect to scroll active synthesized node into view
    useEffect(() => {
        if (activeNodeId && !activeSlideId && nodeRefs.current[activeNodeId]) {
            nodeRefs.current[activeNodeId]?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    }, [activeNodeId, activeSlideId]);

    const handleRender = () => startRender();

    const startRender = async (reason?: string) => {
        if (!projectId) return;
        setRendering(true);

        try {
            const result = await api.triggerRender(projectId, renderFormat, selectedTemplate, reason);
            const { run_id, filename } = result;

            // Show loading toast
            const toastId = toast.loading(`Rendering ${filename}...`, {
                description: 'This may take a minute'
            });

            // Subscribe to SSE for job status
            api.subscribeRenderEvents(run_id, {
                onStatus: (data) => {
                    // Optionally update toast with status
                    console.log('[Render] Status update:', data.status);
                },
                onComplete: (data) => {
                    toast.success('File ready!', {
                        id: toastId,
                        description: data.filename,
                        action: {
                            label: 'Download',
                            onClick: () => window.open(data.download_url.startsWith('/') ? `${API_URL}${data.download_url}` : data.download_url, '_blank')
                        },
                        duration: 30000 // Keep visible for 30s so user can download
                    });
                },
                onError: (data) => {
                    toast.error('Render failed', {
                        id: toastId,
                        description: data.error || data.status || 'Unknown error'
                    });
                }
            });

        } catch (e) {
            console.error(e);
            const { status, detail } = httpError(e);
            const gate = status === 409 && detail && typeof detail === 'object' ? (detail as RenderGateDetail) : null;
            if (gate?.kind === 'unfinished') {
                toast.error(gate.message, { description: gate.sections.map(s => s.title).join(', ') });
            } else if (gate?.kind === 'problems') {
                toast.error(gate.message, { description: gate.problems.join('; ') });
            } else if (gate?.kind === 'concept_overlap') {
                setRenderReason("");
                setOverlap(gate);
            } else {
                toast.error('Failed to start render job');
            }
        } finally {
            setRendering(false);
        }
    };

    // Render Logic
    // Case 1: Viewing a synthesized node (show ALL nodes)
    if (activeNodeId && !activeSlideId) {
        // The sections that have pages (or are the active one), in outline order. Frames come from the api's pages.
        const synthesizedNodes = structure
            .filter(n => framesFor(n.id, pages, livePages).length > 0 || n.id === activeNodeId)
            .sort((a, b) => (a.order || 0) - (b.order || 0));
        const course = courseRows(pages, synthesizedNodes.map(n => n.id), livePages);

        return (
            <div className="h-full flex flex-col bg-white">
                {/* Header */}
                <div className="p-4 border-b border-slate-100 bg-teal-50 shrink-0">
                    <h2 className="font-bold text-slate-800 text-sm flex items-center gap-2">
                        <Sparkles size={16} className="text-teal-600" />
                        Synthesis Inspector
                    </h2>
                    <div className="flex items-center justify-between mt-2">
                        <p className="text-xs text-slate-500 font-medium">
                            {inspectorViewMode === 'course' ? 'Full Course Preview' : 'Spatial Slide Preview'}
                        </p>
                        <div className="flex gap-1 bg-slate-200 rounded-md p-0.5">
                            <button
                                onClick={() => setInspectorViewMode('course')}
                                className={clsx(
                                    "px-2 py-1 text-xs font-medium rounded transition-colors",
                                    inspectorViewMode === 'course'
                                        ? "bg-white text-teal-700 shadow-sm"
                                        : "text-slate-500 hover:text-slate-700"
                                )}
                            >
                                Course
                            </button>
                            <button
                                onClick={() => setInspectorViewMode('spatial')}
                                className={clsx(
                                    "px-2 py-1 text-xs font-medium rounded transition-colors flex items-center gap-1",
                                    inspectorViewMode === 'spatial'
                                        ? "bg-white text-teal-700 shadow-sm"
                                        : "text-slate-500 hover:text-slate-700"
                                )}
                            >
                                <Layout size={12} />
                                Spatial
                            </button>
                        </div>
                    </div>
                </div>

                {/* Spatial Preview Mode - ALL slides as mini previews */}
                {inspectorViewMode === 'spatial' && (
                    <div className="flex-1 overflow-y-auto p-4 bg-slate-100 space-y-4 custom-scrollbar">
                        {synthesizedNodes.length === 0 && (
                            <div className="text-center text-slate-400 text-xs mt-10 italic">
                                No synthesized content to display.
                            </div>
                        )}

                        {synthesizedNodes.map((node, index) => (
                            <div
                                key={node.id}
                                data-testid="preview-section"
                                data-section-id={node.id}
                                ref={el => { nodeRefs.current[node.id] = el; }}
                                className={clsx(
                                    "bg-white rounded-lg shadow-sm p-3 transition-all duration-300",
                                    node.id === activeNodeId ? "ring-2 ring-teal-600 shadow-md" : "border border-slate-200 opacity-80 hover:opacity-100"
                                )}
                            >
                                <div className="text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2 flex justify-between items-center">
                                    <span>Section {index + 1}: {node.title}</span>
                                    <span className="text-[9px] font-normal bg-slate-100 px-1.5 py-0.5 rounded">{node.target_layout || 'documentary'}</span>
                                </div>
                                <div className="space-y-3">
                                    {framesFor(node.id, pages, livePages).length === 0 && (
                                        <div className="text-center text-slate-400 text-xs italic py-4">(No pages yet)</div>
                                    )}
                                    {framesFor(node.id, pages, livePages).map(page => (
                                        <div key={page.page_id} data-testid="page-frame" data-page-id={page.page_id} data-slide-type={page.slide_type ?? 'documentary'}>
                                            <div className="flex items-center justify-between text-[10px] text-slate-500 mb-1">
                                                <span data-testid="page-title" className="font-medium truncate">{page.title}</span>
                                                {page.continued && (
                                                    <span data-testid="continued" className="ml-2 shrink-0 bg-amber-100 text-amber-700 px-1.5 py-0.5 rounded">continued</span>
                                                )}
                                            </div>
                                            <div className="aspect-[16/9] bg-slate-50 rounded overflow-hidden border border-slate-100">
                                                <SlidePreview
                                                    markdown={page.body}
                                                    figure={page.figure}
                                                    layoutArchetype={page.slide_type ?? 'documentary'}
                                                    title={page.title}
                                                />
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            </div>
                        ))}
                    </div>
                )}

                {/* Course Preview Mode - the deck's pages, one row each, in export order */}
                {inspectorViewMode === 'course' && (
                    <div className="flex-1 overflow-y-auto bg-slate-50 p-4 space-y-3 custom-scrollbar">
                        {course.problems.length > 0 && (
                            <div data-testid="course-problems" className="text-[11px] text-slate-400">{course.problems.join('; ')}</div>
                        )}
                        {course.rows.length === 0 && (
                            <div className="text-center text-slate-400 text-xs mt-10 italic">
                                No synthesized content to display.
                            </div>
                        )}

                        {course.rows.map(page => (
                            <div
                                key={page.page_id}
                                data-testid="deck-page"
                                data-page-id={page.page_id}
                                className="bg-white border border-slate-200 rounded-lg shadow-sm p-4"
                            >
                                <div className="text-[10px] text-slate-400 mb-2 border-b border-slate-100 pb-2 flex items-center gap-2">
                                    <span data-testid="deck-page-title" className="font-bold text-slate-600 uppercase tracking-wider truncate">{page.title}</span>
                                    <span data-testid="deck-page-role" className="bg-slate-100 px-1.5 py-0.5 rounded">{page.role}</span>
                                    {page.slide_type && <span className="bg-slate-100 px-1.5 py-0.5 rounded">{page.slide_type}</span>}
                                    {page.continued && <span data-testid="deck-page-continued" className="bg-amber-100 text-amber-700 px-1.5 py-0.5 rounded">continued</span>}
                                </div>
                                {page.body ? (
                                    <ResolvedMarkdown markdown={page.body} />
                                ) : (
                                    <div className="text-slate-300 text-xs italic">(empty)</div>
                                )}
                            </div>
                        ))}
                    </div>
                )}

                {/* Footer / Render Actions */}
                <div className="p-4 border-t border-slate-100 bg-white shrink-0 flex justify-between items-center shadow-[0_-4px_6px_-1px_rgba(0,0,0,0.05)]">
                    <div className="text-[10px] text-slate-400">
                        {synthesizedNodes.length} sections ready
                    </div>
                    <div className="flex items-center gap-2">
                        {/* Template Selector */}
                        <select
                            value={selectedTemplate}
                            onChange={(e) => setSelectedTemplate(e.target.value)}
                            className="bg-slate-50 text-xs border border-slate-300 text-slate-700 font-medium px-2 py-1 rounded focus:outline-none focus:ring-1 focus:ring-teal-500 max-w-[100px]"
                            title="Select Template"
                        >
                            {templates.map(t => (
                                <option key={t} value={t}>{t === "standin" ? "Stand-in" : t}</option>
                            ))}
                        </select>

                        <select
                            value={renderFormat}
                            onChange={(e) => setRenderFormat(e.target.value as "pptx" | "typ")}
                            className="text-xs border border-slate-300 rounded px-2 py-1 bg-slate-50 text-slate-700 focus:outline-none focus:ring-1 focus:ring-teal-500"
                        >
                            <option value="pptx">PPTX</option>
                            <option value="typ">Typst</option>
                        </select>
                        <button
                            onClick={handleRender}
                            disabled={rendering}
                            className="bg-teal-600 text-white text-xs font-medium px-4 py-2 rounded-md shadow-sm hover:bg-teal-700 flex items-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                        >
                            {rendering ? (
                                <span className="animate-pulse">Starting Job...</span>
                            ) : (
                                <>
                                    <Download size={14} />
                                    Render to File
                                </>
                            )}
                        </button>
                    </div>
                </div>

                {overlap && (
                    <div
                        className="fixed inset-0 z-[200] bg-black/50 flex items-center justify-center"
                        onClick={() => setOverlap(null)}
                    >
                        <div
                            role="dialog"
                            aria-label="Concepts taught in more than one section"
                            className="bg-white rounded-xl shadow-xl w-[28rem] max-w-[90vw] max-h-[85vh] overflow-y-auto p-5"
                            onClick={e => e.stopPropagation()}
                        >
                            <h3 className="font-bold text-slate-800 text-sm mb-2">{overlap.message}</h3>
                            <p className="text-xs text-slate-600 mb-3">
                                Cancel to move concepts so each is taught once, or render anyway: the repeats and your reason are recorded with the project.
                            </p>
                            {recurringPairs(overlap.overlaps).map(line => (
                                <p key={line} className="text-xs font-medium text-slate-700 mb-1">{line}</p>
                            ))}
                            <ul className="space-y-1 mb-4 text-xs text-slate-600">
                                {overlap.overlaps.map(o => (
                                    <li key={o.concept}>
                                        <span className="font-medium text-slate-800">{o.concept}</span>
                                        {' in '}
                                        {o.sections.map((s, i) => (
                                            <React.Fragment key={s.id}>
                                                {i > 0 && ', '}
                                                <button
                                                    onClick={() => { setOverlap(null); goToSection(s.id); }}
                                                    className="text-teal-700 hover:underline"
                                                >
                                                    {s.title}
                                                </button>
                                            </React.Fragment>
                                        ))}
                                    </li>
                                ))}
                            </ul>
                            <label className="block text-xs font-medium text-slate-700 mb-1" htmlFor="render-anyway-reason">
                                Reason for rendering anyway
                            </label>
                            <textarea
                                id="render-anyway-reason"
                                value={renderReason}
                                maxLength={500}
                                onChange={e => setRenderReason(e.target.value)}
                                rows={3}
                                className="w-full text-xs border border-slate-300 rounded p-2 focus:outline-none focus:ring-1 focus:ring-teal-500"
                            />
                            <div className="flex justify-end gap-2 mt-4">
                                <button
                                    onClick={() => setOverlap(null)}
                                    className="text-xs px-3 py-2 rounded-md border border-slate-300 text-slate-600 hover:bg-slate-50"
                                >
                                    Cancel
                                </button>
                                <button
                                    onClick={() => { const r = renderReason.trim(); setOverlap(null); startRender(r); }}
                                    disabled={!renderReason.trim()}
                                    className="bg-teal-600 text-white text-xs font-medium px-4 py-2 rounded-md hover:bg-teal-700 disabled:opacity-50 disabled:cursor-not-allowed"
                                >
                                    Render anyway
                                </button>
                            </div>
                        </div>
                    </div>
                )}
            </div>
        );
    }
    // Case 2: No selection
    if (!activeSlideId) {
        return (
            <div className="h-full flex flex-col items-center justify-center text-slate-400 p-8 text-center">
                <ImageIcon size={48} className="mb-4 opacity-20" />
                <p className="font-medium">No Item Selected</p>
                <p className="text-xs mt-2">Click on a source slide or synthesized block to inspect details.</p>
            </div>
        );
    }

    // Case 3a: the details fetch failed
    if (loadError && !slide) {
        return (
            <div className="h-full flex flex-col items-center justify-center gap-2 text-slate-500 text-xs">
                <span>Couldn't load this slide.</span>
                <button className="text-blue-600 hover:underline" onClick={() => setReloadTick(t => t + 1)}>Retry</button>
            </div>
        );
    }

    // Case 3: Loading Slide
    if (loading || !slide) {
        return (
            <div className="h-full flex items-center justify-center text-slate-400">
                <span className="animate-pulse">Loading details...</span>
            </div>
        );
    }

    // Blank text elements are dropped; Image elements stay as a placeholder
    const shownElements = (slide.elements ?? []).filter(el => el.type === 'Image' || el.text?.trim());

    return (
        <div className="h-full flex flex-col bg-white">
            {/* Header */}
            <div className="p-4 border-b border-slate-100 flex justify-between items-start">
                <div className="min-w-0">
                    <h2 className="font-bold text-slate-800 text-sm flex items-center gap-2">
                        <FileText size={16} className="text-teal-600" />
                        Slide Inspector
                    </h2>
                    <div className="flex items-center gap-1 mt-1 text-xs text-slate-500">
                        <span className="truncate" title={slide.id}>
                            {slide.course_title ? `${slide.course_title} · ` : ''}{slideLabel(slide.id, slide.number)}
                        </span>
                        <button
                            type="button"
                            data-testid="copy-slide-id"
                            aria-label="Copy slide id"
                            title="Copy slide id"
                            onClick={copyId}
                            className="p-0.5 rounded text-slate-400 hover:text-slate-600 hover:bg-slate-100 flex-shrink-0"
                        >
                            {copied ? <Check size={12} className="text-teal-600" /> : <Copy size={12} />}
                        </button>
                    </div>
                </div>
            </div>

            {/* Image Preview (Top Half) */}
            <div className="flex-1 bg-slate-100 relative overflow-hidden flex items-center justify-center border-b border-slate-200 min-h-[40%]">
                {slide.s3_url ? (
                    <img src={assetSrc(slide.s3_url)} className="max-w-full max-h-full object-contain shadow-lg" alt="Slide Full" />
                ) : embedded.length > 0 ? (
                    <>
                        <img src={assetSrc(embedded[embeddedIdx]?.url)} className="max-w-full max-h-full object-contain shadow-lg" alt="Embedded" />
                        <span className="absolute top-3 left-3 text-[10px] text-slate-500 bg-white/80 rounded px-1.5 py-0.5">
                            Page render pending · embedded image {embeddedIdx + 1} of {embedded.length}
                        </span>
                        {embedded.length > 1 && (
                            <div className="absolute bottom-2 left-2 right-2 flex gap-1.5 justify-center overflow-x-auto">
                                {embedded.map((img, i) => (
                                    <button
                                        key={img.url}
                                        onClick={() => setEmbeddedIdx(i)}
                                        className={clsx(
                                            "h-10 w-14 flex-shrink-0 rounded border-2 bg-white overflow-hidden",
                                            i === embeddedIdx ? "border-teal-600" : "border-slate-300 opacity-70 hover:opacity-100"
                                        )}
                                    >
                                        <img src={assetSrc(img.url)} className="w-full h-full object-cover" alt={`Embedded ${i + 1}`} />
                                    </button>
                                ))}
                            </div>
                        )}
                    </>
                ) : (
                    <div className="text-slate-400 text-xs flex flex-col items-center">
                        <ImageIcon size={24} className="mb-2 opacity-40" />
                        Page render pending
                        {!embeddedLoading && <span className="mt-1 italic opacity-70">No embedded images on this slide</span>}
                    </div>
                )}
                {(slide.s3_url || embedded.length > 0) && (
                    <button
                        aria-label="Enlarge image"
                        onClick={() => setLightbox(true)}
                        className="absolute top-3 right-3 bg-black/50 text-white p-1.5 rounded hover:bg-black/70 transition-colors"
                    >
                        <Maximize2 size={16} />
                    </button>
                )}
            </div>

            {lightbox && (
                <div
                    className="fixed inset-0 z-[200] bg-black/85 flex items-center justify-center"
                    onClick={() => setLightbox(false)}
                >
                    <img
                        src={assetSrc(slide.s3_url || embedded[embeddedIdx]?.url)}
                        className="max-w-[90vw] max-h-[90vh] object-contain"
                        alt="Slide enlarged"
                        data-testid="lightbox-image"
                        onClick={e => e.stopPropagation()}
                    />
                    <button
                        aria-label="Close"
                        onClick={() => setLightbox(false)}
                        className="absolute top-4 right-4 text-white bg-black/50 p-2 rounded hover:bg-black/70"
                    >
                        <X size={20} />
                    </button>
                    {!slide.s3_url && embedded.length > 1 && (
                        <>
                            <button
                                aria-label="Previous image"
                                disabled={embeddedIdx === 0}
                                onClick={e => { e.stopPropagation(); setEmbeddedIdx(i => Math.max(0, i - 1)); }}
                                className="absolute left-4 top-1/2 -translate-y-1/2 text-white bg-black/50 p-2 rounded hover:bg-black/70 disabled:opacity-30"
                            >
                                <ChevronLeft size={24} />
                            </button>
                            <button
                                aria-label="Next image"
                                disabled={embeddedIdx === embedded.length - 1}
                                onClick={e => { e.stopPropagation(); setEmbeddedIdx(i => Math.min(embedded.length - 1, i + 1)); }}
                                className="absolute right-4 top-1/2 -translate-y-1/2 text-white bg-black/50 p-2 rounded hover:bg-black/70 disabled:opacity-30"
                            >
                                <ChevronRight size={24} />
                            </button>
                        </>
                    )}
                </div>
            )}

            {/* Text & Metadata (Bottom Half) */}
            <div className="flex-1 overflow-y-auto p-4">
                {/* Concepts */}
                <div className="mb-6">
                    <h3 className="text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Detected Concepts</h3>
                    <div className="flex flex-wrap gap-2">
                        {mergeByCase(slide.concepts)
                            .sort((a, b) => (b.salience || 0) - (a.salience || 0))
                            .map((c, i) => {
                                // Heatmap Logic
                                const heat = (slide && heatmapData) ? heatmapData[slide.id] : undefined;
                                const intensity = heat?.score || 0;

                                return (
                                    <span key={i} className={clsx(
                                        "text-xs px-2 py-1 rounded-md flex items-center gap-2 border transition-colors",
                                        // Heatmap Logic: Highlight concept tag if it likely matches the search
                                        (heatmapMode && intensity > 0 && searchQuery && conceptKey(c.name).includes(conceptKey(searchQuery)))
                                            ? ((c.salience || 0) > 0.7
                                                ? "bg-red-100 text-red-700 border-red-300 font-medium ring-1 ring-red-200"
                                                : "bg-orange-100 text-orange-700 border-orange-300 font-medium ring-1 ring-orange-200")
                                            : "bg-teal-50 text-teal-600 border-teal-100"
                                    )}>
                                        <span>{c.name}</span>
                                        {c.salience != null && (
                                            <span className={clsx(
                                                "font-mono text-[10px] px-1 rounded",
                                                // Heatmap Mode: Only color red if this specific concept is a match
                                                heatmapMode && intensity > 0
                                                    ? (searchQuery && conceptKey(c.name).includes(conceptKey(searchQuery))
                                                        ? (c.salience > 0.7 ? "text-red-600 font-bold" : "text-orange-500 font-medium")
                                                        : "text-slate-500")
                                                    : (c.salience > 0.7 ? "bg-teal-100 text-teal-700 font-bold border border-teal-200" : "bg-slate-100 text-slate-500 border border-slate-200")
                                            )}>
                                                {c.salience.toFixed(2)}
                                            </span>
                                        )}
                                    </span>
                                )
                            })}
                        {slide.concepts.length === 0 && <span className="text-xs text-slate-400 italic">None detected</span>}
                    </div>
                </div>

                <div>
                    <h3 className="text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Extracted Text</h3>
                    <div className="bg-slate-50 p-3 rounded border border-slate-100 text-xs text-slate-600 font-mono whitespace-pre-wrap leading-relaxed space-y-3">
                        {shownElements.length > 0 ? (
                            shownElements.map((el, i) => el.type === 'Image' ? (
                                <div key={i} className="flex items-center gap-2 text-[10px] font-sans text-slate-400">
                                    <ImageIcon size={12} />
                                    <span className="font-bold uppercase tracking-wide">Image</span>
                                    {(el.metadata?.filename || el.metadata?.alt_text || el.metadata?.alt) && <span className="truncate">{el.metadata.filename || el.metadata.alt_text || el.metadata.alt}</span>}
                                </div>
                            ) : (
                                <div key={i} className="group hover:bg-slate-100 p-1 -m-1 rounded transition-colors">
                                    <div className="flex items-center gap-2 mb-1 opacity-50 text-[10px] font-sans font-bold uppercase tracking-wide">
                                        <span className={clsx(
                                            "inline-block w-2 h-2 rounded-full",
                                            el.type === "Title" ? "bg-teal-400" :
                                                el.type === "NarrativeText" ? "bg-blue-400" :
                                                    el.type === "ListItem" ? "bg-orange-400" :
                                                        "bg-slate-400"
                                        )}></span>
                                        {el.type}
                                    </div>
                                    <div className="pl-3 border-l-2 border-slate-200 group-hover:border-teal-200 transition-colors">
                                        {el.text}
                                    </div>
                                </div>
                            ))
                        ) : (
                            slide.text_preview?.trim() || <span className="italic opacity-50">No text content extracted.</span>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
};
