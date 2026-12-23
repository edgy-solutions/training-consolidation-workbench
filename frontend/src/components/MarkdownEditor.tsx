import React, { useEffect, useRef, useState } from 'react';
import { useEditor, EditorContent, ReactNodeViewRenderer, NodeViewWrapper, getHTMLFromFragment } from '@tiptap/react';
import type { Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Placeholder from '@tiptap/extension-placeholder';
import Link from '@tiptap/extension-link';
import Image from '@tiptap/extension-image';
import { Bold, Italic, List, ListOrdered, Heading2, Link as LinkIcon, Code, X, Sigma } from 'lucide-react';
import clsx from 'clsx';
import { Marked, marked } from 'marked';
import TurndownService from 'turndown';
import { useLayout } from './LayoutContext';
import { api, assetSrc, checkFormula, formulaLink } from '../api';
import { formulaFromUrl, placeholderFromUrl, resolveAssetPlaceholders, resolveFormulaLinks } from '../assetPlaceholders';
import { MarkdownTable, tableBlockHtml, tableMarkdownOf } from '../markdownTable';

// ... (other code)

type EditorState = Editor['state'];

interface MarkdownEditorProps {
    content: string;
    onSave: (markdown: string) => void;
    onJsonChange?: (json: any) => void; // Optional: export Tiptap JSON for spatial preview
    // When set, Ctrl+Shift+Enter splits the text at the cursor into two markdown halves (never an empty one).
    onSplit?: (before: string, after: string) => void;
    // Filled with a function that does the same split, for a button outside the editor.
    splitRef?: React.MutableRefObject<(() => void) | null>;
}

function renderImage({ href, title, text }: { href: string; title: string | null; text: string }) {
    const titleAttr = title ? ` title="${title}"` : '';
    return `<img src="${href}" alt="${text}"${titleAttr} class="max-w-full h-auto rounded-lg shadow-sm my-2" />`;
}

// Configure marked v17 to properly render images and allow raw HTML
marked.use({
    // Allow raw HTML to pass through (for resized images saved as <img> tags)
    async: false,
    breaks: false,
    gfm: true,
    renderer: {
        image: renderImage,
    }
});

// The editor's own renderer: the same, except that a table becomes the block that keeps its markdown.
// The shared one above stays as it is for the slide previews, which show tables as HTML.
const editorMarked = new Marked({
    async: false,
    breaks: false,
    gfm: true,
    renderer: {
        image: renderImage,
        table: (token: { raw: string }) => tableBlockHtml(token.raw),
    }
});

// Enable HTML passthrough - raw <img> tags in markdown will render properly
// @ts-ignore - marked types may not include this but it works
marked.setOptions({
    // In marked v17, HTML is allowed by default, but we ensure it
});

// Initialize turndown for HTML to Markdown conversion
const turndownService = new TurndownService({
    headingStyle: 'atx',
    codeBlockStyle: 'fenced',
});

/**
 * Convert a presigned MinIO URL to a stable minio:// reference.
 * This prevents URLs from expiring in saved content.
 * 
 * Input:  http://localhost:9000/training-content/abc123/images/fig1.jpg?X-Amz-...
 * Output: minio://training-content/abc123/images/fig1.jpg
 */
const toStableUrl = (url: string): string => {
    try {
        // Check if it's already a stable URL
        if (url.startsWith('minio://')) return url;

        // Check if it's a presigned MinIO URL
        if (url.includes('X-Amz-') || url.includes('/training-content/') || url.includes('/published/')) {
            const parsed = new URL(url);
            // Remove query params (the signature) and convert to minio:// format
            const path = parsed.pathname.replace(/^\//, ''); // Remove leading slash
            return `minio://${path}`;
        }

        return url;
    } catch {
        return url;
    }
};

// A table block gives back the markdown it holds, unchanged
turndownService.addRule('markdownTable', {
    filter: node => node.nodeName === 'DIV' && tableMarkdownOf(node as HTMLElement) !== null,
    replacement: (_content, node) => `\n\n${tableMarkdownOf(node as HTMLElement)}\n\n`,
});

// Ensure turndown properly converts images back to markdown with stable URLs
turndownService.addRule('images', {
    filter: 'img',
    replacement: function (_content, node) {
        const img = node as HTMLImageElement;
        const alt = (img.alt || '').replace(/"/g, '&quot;'); // Escape quotes in ALT
        const rawSrc = img.src || '';
        // Deck image placeholders go back to {{id}}, never the signed URL
        const placeholder = placeholderFromUrl(rawSrc);
        if (placeholder) return placeholder;
        // A formula goes back to its api-relative link; its alt is the LaTeX, so escape what markdown would eat
        const formula = formulaFromUrl(rawSrc);
        if (formula && !img.getAttribute('width')) {
            return `![${(img.alt || '').replace(/([\\[\]])/g, '\\$1')}](${formula})`;
        }
        const src = formula ?? toStableUrl(rawSrc); // Convert to stable URL
        const title = (img.title || '').replace(/"/g, '&quot;'); // Escape quotes in TITLE
        const width = img.getAttribute('width');

        // If width is explicitly set (resized), enable HTML output to persist it
        if (width) {
            return `<img src="${src}" alt="${alt}" width="${width}"${title ? ` title="${title}"` : ''} />`;
        }

        // standard markdown fallback
        return `![${alt}](${src}${title ? ` "${title}"` : ''})`;
    }
});

/**
 * The two halves of the document split at the cursor, as the markdown the editor would save for each; null when
 * either half would be empty. In a paragraph or heading the block itself is cut at the cursor. Anywhere else (a list,
 * a table, a quote, a code block, an image) the cut is at the edge of the top-level block holding the cursor: before
 * it, or after it when the cursor is at its very end.
 */
export function splitAtCursor(state: EditorState): [string, string] | null {
    const { doc, selection } = state;
    const $from = selection.$from;
    let pos: number;
    if ($from.depth === 0) {
        pos = selection.from; // a block selected whole: the cut is before it
    } else {
        const top = $from.node(1);
        const atEnd = $from.parentOffset === $from.parent.content.size && $from.after(1) - $from.pos === $from.depth;
        const atStart = $from.depth === 1 && $from.parentOffset === 0;
        const plain = $from.depth === 1 && (top.type.name === 'paragraph' || top.type.name === 'heading');
        if (plain && !atEnd && !atStart) pos = $from.pos;
        else pos = atEnd ? $from.after(1) : $from.before(1);
    }
    const md = (from: number, to: number) =>
        turndownService.turndown(getHTMLFromFragment(doc.cut(from, to).content, state.schema));
    const before = md(0, pos);
    const after = md(pos, doc.content.size);
    return before.trim() && after.trim() ? [before, after] : null;
}

// Custom Resizable Image Node View with Layout Role Selector
const ImageNodeView = (props: any) => {
    const { node, updateAttributes, deleteNode, selected } = props;
    const [resizing, setResizing] = useState(false);
    const [width, setWidth] = useState(node.attrs.width || '100%');
    const imgRef = useRef<HTMLImageElement>(null);
    const startXRef = useRef(0);
    const startWidthRef = useRef(0);

    // Get layout context for role options
    const { getLayoutRoles, currentLayout } = useLayout();
    const layoutRoles = getLayoutRoles();

    useEffect(() => {
        setWidth(node.attrs.width || '100%');
    }, [node.attrs.width]);

    const handleMouseDown = (e: React.MouseEvent) => {
        e.preventDefault();
        e.stopPropagation();
        if (!imgRef.current) return;

        setResizing(true);
        startXRef.current = e.clientX;
        startWidthRef.current = imgRef.current.offsetWidth;

        const handleMouseMove = (moveEvent: MouseEvent) => {
            if (resizing || startWidthRef.current) {
                const currentX = moveEvent.clientX;
                const diffX = currentX - startXRef.current;
                const newWidth = Math.max(50, startWidthRef.current + diffX); // Min width 50px
                setWidth(`${newWidth}px`);
            }
        };

        const handleMouseUp = (upEvent: MouseEvent) => {
            document.removeEventListener('mousemove', handleMouseMove);
            document.removeEventListener('mouseup', handleMouseUp);
            setResizing(false);

            // Commit the width change - explicitly preserve layoutRole
            const currentX = upEvent.clientX;
            const diffX = currentX - startXRef.current;
            const finalWidth = Math.max(50, startWidthRef.current + diffX);
            const currentLayoutRole = node.attrs.layoutRole || 'auto';
            updateAttributes({ width: `${finalWidth}px`, layoutRole: currentLayoutRole });
        };

        document.addEventListener('mousemove', handleMouseMove);
        document.addEventListener('mouseup', handleMouseUp);
    };
    // Destructure to exclude layoutRole from being spread to DOM
    const { layoutRole: _layoutRole, ...domAttrs } = node.attrs;

    return (
        <NodeViewWrapper
            className="relative inline-block group leading-none my-2 max-w-full"
            data-drag-handle
        >
            {/* Container with data-drag-handle for TipTap drag support */}
            <div className="relative inline-block">
                {/* The Image */}
                <img
                    ref={imgRef}
                    src={domAttrs.src}
                    alt={domAttrs.alt || ''}
                    title={domAttrs.title || undefined}
                    style={{ ...domAttrs.style, width: width }}
                    draggable={false}
                    className={clsx(
                        "max-w-full h-auto rounded-lg shadow-sm transition-shadow",
                        selected ? "ring-2 ring-brand-teal" : ""
                    )}
                />

                {/* Layout Role Selector - appears when selected */}
                {selected && (
                    <div className="absolute top-2 left-2 z-20" contentEditable={false}>
                        <select
                            value={node.attrs.layoutRole || 'auto'}
                            onChange={(e) => {
                                e.stopPropagation();
                                updateAttributes({ layoutRole: e.target.value });
                            }}
                            onClick={(e) => e.stopPropagation()}
                            className="text-xs px-2 py-1 bg-white/95 border border-slate-300 rounded shadow-md focus:outline-none focus:ring-1 focus:ring-brand-teal"
                            title={`Layout role for ${currentLayout} layout`}
                        >
                            {layoutRoles.map(role => (
                                <option key={role.value} value={role.value}>
                                    {role.label}
                                </option>
                            ))}
                        </select>
                    </div>
                )}

                {/* Resize Handle */}
                <div
                    onMouseDown={(e) => {
                        e.stopPropagation();
                        handleMouseDown(e);
                    }}
                    className="absolute bottom-1 right-1 w-4 h-4 bg-brand-teal border-2 border-white rounded-full cursor-nwse-resize opacity-0 group-hover:opacity-100 transition-opacity z-20 shadow-sm"
                    title="Resize image"
                    contentEditable={false}
                />

                {/* Delete Button */}
                <button
                    onClick={(e) => {
                        e.stopPropagation();
                        e.preventDefault();
                        deleteNode();
                    }}
                    onMouseDown={(e) => e.stopPropagation()}
                    className="absolute top-2 right-2 bg-white/90 p-1.5 rounded-full text-slate-500 hover:text-red-500 hover:bg-white shadow-md opacity-0 group-hover:opacity-100 transition-opacity z-20"
                    title="Remove image"
                    type="button"
                    contentEditable={false}
                >
                    <X size={14} />
                </button>
            </div>
        </NodeViewWrapper>
    );
};

// ... (rest of imports)

// ... inside MarkdownEditor component ...

export const MarkdownEditor: React.FC<MarkdownEditorProps> = ({ content, onSave, onJsonChange, onSplit, splitRef }) => {
    // The editor is made once; the handlers it calls are looked up at the time of the key press.
    const onSplitRef = useRef(onSplit);
    onSplitRef.current = onSplit;
    const splitNow = (state: EditorState) => {
        const halves = splitAtCursor(state);
        if (halves) onSplitRef.current?.(halves[0], halves[1]);
    };
    // Initialize to empty - so first content load won't be skipped
    // After loading, this will be set to content value
    const lastSavedContent = useRef<string>('');
    const [viewMode, setViewMode] = useState<'wysiwyg' | 'markdown'>('wysiwyg');
    const [markdownText, setMarkdownText] = useState(content);
    const [resolvedContent, setResolvedContent] = useState<string | null>(null);
    // The content prop that resolvedContent was made from: until they match, the resolved text is stale
    const [resolvedFor, setResolvedFor] = useState<string | null>(null);
    // Insert formula: LaTeX drawn by the api as an image; the image keeps the LaTeX as its alt text
    const [formulaOpen, setFormulaOpen] = useState(false);
    const [formulaTex, setFormulaTex] = useState('');
    const [formulaError, setFormulaError] = useState<string | null>(null);
    const [formulaBusy, setFormulaBusy] = useState(false);

    /**
     * Resolve minio:// URLs in markdown to fresh presigned URLs.
     * This is called when content is loaded to make images displayable.
     */
    const resolveMinioUrls = async (markdown: string): Promise<string> => {
        // Find all minio:// URLs in the content
        const minioUrlPattern = /minio:\/\/[^\s"')\]]+/g;
        const matches = markdown.match(minioUrlPattern);

        if (!matches || matches.length === 0) {
            return markdown;
        }

        // Deduplicate
        const uniqueUrls = [...new Set(matches)];

        try {
            // Resolve all URLs in one batch request
            const urlMap = await api.resolveImageUrls(uniqueUrls);

            // Replace all occurrences
            let resolved = markdown;
            for (const [stable, presigned] of Object.entries(urlMap)) {
                // Escape special regex chars in the stable URL
                const escaped = stable.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
                resolved = resolved.replace(new RegExp(escaped, 'g'), assetSrc(presigned) ?? presigned);
            }

            return resolved;
        } catch (e) {
            console.error('Failed to resolve minio URLs:', e);
            return markdown;
        }
    };

    // Resolve URLs when content prop changes
    useEffect(() => {
        let cancelled = false;

        const resolve = async () => {
            if (content) {
                const resolved = await resolveAssetPlaceholders(await resolveMinioUrls(content));
                if (!cancelled) {
                    setResolvedContent(resolved);
                    setResolvedFor(content);
                }
            } else {
                setResolvedContent(content);
                setResolvedFor(content);
            }
        };

        resolve();

        return () => { cancelled = true; };
    }, [content]);

    const editor = useEditor({
        extensions: [
            StarterKit.configure({
                heading: {
                    levels: [1, 2, 3],
                },
            }),
            Placeholder.configure({
                placeholder: 'Start editing the synthesized content...',
            }),
            Link.configure({
                openOnClick: false,
            }),
            MarkdownTable,
            // Use extend to add React Node View and support width
            Image.extend({
                addAttributes() {
                    return {
                        src: { default: null },
                        alt: { default: null },
                        title: { default: null },
                        width: {
                            default: null,
                            parseHTML: element => element.getAttribute('width'),
                            renderHTML: attributes => {
                                if (!attributes.width) return {};
                                return { width: attributes.width };
                            }
                        },
                        layoutRole: {
                            default: 'auto',
                            parseHTML: element => element.getAttribute('data-layout-role') || 'auto',
                            renderHTML: attributes => {
                                if (!attributes.layoutRole || attributes.layoutRole === 'auto') return {};
                                return { 'data-layout-role': attributes.layoutRole };
                            }
                        },
                    };
                },
                addNodeView() {
                    return ReactNodeViewRenderer(ImageNodeView);
                },
            }).configure({
                inline: false,
                allowBase64: true,
            }),
        ],
        // Start empty - content will be set via useEffect once URLs are resolved
        content: '',
        editorProps: {
            attributes: {
                class: 'prose prose-sm max-w-none focus:outline-none min-h-[200px] p-3 overflow-x-hidden break-words',
                style: 'word-break: break-word; overflow-wrap: anywhere;',
            },
            handleKeyDown: (view, event) => {
                if (event.key === 'Enter' && event.ctrlKey && event.shiftKey && onSplitRef.current) {
                    event.preventDefault();
                    splitNow(view.state);
                    return true;
                }
                return false;
            },
            handleDrop: (view, event, _slice, moved) => {
                // Let TipTap handle internal moves (including image repositioning)
                if (moved) return false;

                // Only handle external drops with our custom asset data (from AssetDrawer)
                if (!event.dataTransfer) return false;

                const assetData = event.dataTransfer.getData('application/x-asset');
                if (!assetData) return false; // Let TipTap handle other drops

                try {
                    const asset = JSON.parse(assetData);
                    if (asset.url) {
                        // Build alt text with optional size metadata
                        let altText = asset.filename || '';

                        if (asset.bbox && asset.canvas_width && asset.canvas_height) {
                            const sizeInfo = {
                                bw: Math.round(asset.bbox.width),
                                bh: Math.round(asset.bbox.height),
                                cw: Math.round(asset.canvas_width),
                                ch: Math.round(asset.canvas_height)
                            };
                            altText = `${asset.filename}|${JSON.stringify(sizeInfo)}`;
                        }

                        // Calculate drop position and insert
                        const coordinates = view.posAtCoords({ left: event.clientX, top: event.clientY });
                        const dropPos = coordinates ? coordinates.pos : view.state.selection.from;
                        const { schema } = view.state;
                        // The api's links are api-relative; assetSrc points them at the api, which may not be the UI's host.
                        const node = schema.nodes.image.create({ src: assetSrc(asset.url), alt: altText });
                        const transaction = view.state.tr.insert(dropPos, node);
                        view.dispatch(transaction);
                        event.preventDefault();
                        return true;
                    }
                } catch (e) {
                    console.error('Failed to parse asset data:', e);
                }

                return false;
            },
        },
        onUpdate: ({ editor }) => {
            // Export Tiptap JSON for spatial preview (preserves layoutRole)
            // This must be called on EVERY update, not just markdown changes
            if (onJsonChange) {
                onJsonChange(editor.getJSON());
            }

            // Convert HTML back to markdown
            const html = editor.getHTML();
            const markdown = turndownService.turndown(html);

            // Only save to backend if content actually changed
            if (markdown !== lastSavedContent.current) {
                lastSavedContent.current = markdown;
                // IMPORTANT: Also update lastLoadedContentRef to prevent useEffect from 
                // overwriting our edit when the prop updates with this same content
                if (lastLoadedContentRef.current !== null) {
                    lastLoadedContentRef.current = markdown;
                }
                setMarkdownText(markdown);
                onSave(markdown);
            }
        },
    });

    // Track the last content we loaded into the editor (the prop value, not resolved)
    const lastLoadedContentRef = useRef<string | null>(null);

    // Update editor content when resolved content is ready or content prop changes
    // BUT skip if the content matches what we just saved (to prevent overwriting edits)
    useEffect(() => {
        if (!editor) {
            console.log('[MarkdownEditor] No editor yet');
            return;
        }
        // A new content prop arrives before its resolved text does: loading now would show the old text
        // and mark the new one as loaded, so the new text would never be shown.
        if (resolvedContent === null || resolvedFor !== content) {
            console.log('[MarkdownEditor] Waiting for URL resolution...');
            return;
        }

        console.log('[MarkdownEditor] Sync check:', {
            contentLength: content?.length || 0,
            resolvedContentLength: resolvedContent?.length || 0,
            lastSavedLength: lastSavedContent.current?.length || 0,
            lastLoadedLength: lastLoadedContentRef.current?.length || 0,
            contentMatchesSaved: content === lastSavedContent.current,
            contentMatchesLoaded: content === lastLoadedContentRef.current,
        });

        // Skip if content matches what we last saved (echo from auto-save)
        if (content === lastSavedContent.current) {
            console.log('[MarkdownEditor] Skipping sync - content matches last saved');
            return;
        }

        // Skip if content matches what we last loaded (no change)
        if (content === lastLoadedContentRef.current) {
            console.log('[MarkdownEditor] Skipping sync - content matches last loaded');
            return;
        }

        // Load the new content into the editor
        console.log('[MarkdownEditor] Loading new content into editor, length:', resolvedContent?.length || 0);
        const newHtml = editorMarked.parse(resolvedContent || '') as string;
        console.log('[MarkdownEditor] Parsed HTML length:', newHtml.length);
        // Loading is not an edit: no update event, so nothing is saved. The baseline is what the editor
        // would write back for this text untouched, so only a change the person makes differs from it.
        editor.commands.setContent(newHtml, { emitUpdate: false });
        lastLoadedContentRef.current = content;
        lastSavedContent.current = turndownService.turndown(editor.getHTML());
        setMarkdownText(content);
        onJsonChange?.(editor.getJSON());
        console.log('[MarkdownEditor] Content updated from props successfully');
    }, [resolvedContent, resolvedFor, editor, content]);

    useEffect(() => {
        if (!splitRef) return;
        splitRef.current = editor ? () => splitNow(editor.state) : null;
        return () => { splitRef.current = null; };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [editor, splitRef]);

    const insertFormula = async () => {
        const tex = formulaTex.trim();
        if (!editor || !tex || formulaBusy) return;
        setFormulaBusy(true);
        const problem = await checkFormula(tex);
        setFormulaBusy(false);
        if (problem) {
            setFormulaError(problem); // never insert an image the api can't draw
            return;
        }
        editor.chain().focus().insertContent({ type: 'image', attrs: { src: assetSrc(formulaLink(tex)), alt: tex } }).run();
        setFormulaTex('');
        setFormulaError(null);
        setFormulaOpen(false);
    };

    if (!editor) {
        return <div className="p-4 text-slate-400 text-sm">Loading editor...</div>;
    }

    return (
        <div className="border border-slate-200 rounded-lg bg-white overflow-hidden">
            {/* Toolbar */}
            <div className="flex items-center justify-between gap-1 p-2 bg-slate-50 border-b border-slate-200 flex-wrap">
                <div className="flex items-center gap-1">
                    {viewMode === 'wysiwyg' && (
                        <>
                            <button
                                onClick={() => editor.chain().focus().toggleBold().run()}
                                className={clsx(
                                    'p-1.5 rounded hover:bg-slate-200 transition-colors',
                                    editor.isActive('bold') ? 'bg-slate-200 text-brand-teal' : 'text-slate-600'
                                )}
                                title="Bold (Ctrl+B)"
                            >
                                <Bold size={14} />
                            </button>
                            <button
                                onClick={() => editor.chain().focus().toggleItalic().run()}
                                className={clsx(
                                    'p-1.5 rounded hover:bg-slate-200 transition-colors',
                                    editor.isActive('italic') ? 'bg-slate-200 text-brand-teal' : 'text-slate-600'
                                )}
                                title="Italic (Ctrl+I)"
                            >
                                <Italic size={14} />
                            </button>
                            <div className="w-px h-4 bg-slate-300 mx-1" />
                            <button
                                onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
                                className={clsx(
                                    'p-1.5 rounded hover:bg-slate-200 transition-colors',
                                    editor.isActive('heading', { level: 2 }) ? 'bg-slate-200 text-brand-teal' : 'text-slate-600'
                                )}
                                title="Heading 2"
                            >
                                <Heading2 size={14} />
                            </button>
                            <div className="w-px h-4 bg-slate-300 mx-1" />
                            <button
                                onClick={() => editor.chain().focus().toggleBulletList().run()}
                                className={clsx(
                                    'p-1.5 rounded hover:bg-slate-200 transition-colors',
                                    editor.isActive('bulletList') ? 'bg-slate-200 text-brand-teal' : 'text-slate-600'
                                )}
                                title="Bullet List"
                            >
                                <List size={14} />
                            </button>
                            <button
                                onClick={() => editor.chain().focus().toggleOrderedList().run()}
                                className={clsx(
                                    'p-1.5 rounded hover:bg-slate-200 transition-colors',
                                    editor.isActive('orderedList') ? 'bg-slate-200 text-brand-teal' : 'text-slate-600'
                                )}
                                title="Ordered List"
                            >
                                <ListOrdered size={14} />
                            </button>
                            <div className="w-px h-4 bg-slate-300 mx-1" />
                            <button
                                onClick={() => {
                                    const url = window.prompt('Enter URL:');
                                    if (url) {
                                        editor.chain().focus().setLink({ href: url }).run();
                                    }
                                }}
                                className={clsx(
                                    'p-1.5 rounded hover:bg-slate-200 transition-colors',
                                    editor.isActive('link') ? 'bg-slate-200 text-brand-teal' : 'text-slate-600'
                                )}
                                title="Add Link"
                            >
                                <LinkIcon size={14} />
                            </button>
                            <button
                                onClick={() => { setFormulaOpen(!formulaOpen); setFormulaError(null); }}
                                className={clsx(
                                    'p-1.5 rounded hover:bg-slate-200 transition-colors',
                                    formulaOpen ? 'bg-slate-200 text-brand-teal' : 'text-slate-600'
                                )}
                                title="Insert formula (LaTeX)"
                            >
                                <Sigma size={14} />
                            </button>
                        </>
                    )}
                </div>

                {/* Toggle between WYSIWYG and Markdown */}
                <button
                    onClick={() => setViewMode(viewMode === 'wysiwyg' ? 'markdown' : 'wysiwyg')}
                    className="flex items-center gap-1 px-2 py-1 text-xs font-medium text-slate-600 hover:text-brand-teal hover:bg-slate-100 rounded transition-colors"
                    title={viewMode === 'wysiwyg' ? 'View Raw Markdown' : 'View Rich Editor'}
                >
                    <Code size={12} />
                    {viewMode === 'wysiwyg' ? 'View Markdown' : 'View Editor'}
                </button>
            </div>

            {formulaOpen && viewMode === 'wysiwyg' && (
                <div className="p-2 bg-slate-50 border-b border-slate-200 space-y-1">
                    <div className="flex items-center gap-2">
                        <input
                            autoFocus
                            value={formulaTex}
                            onChange={(e) => { setFormulaTex(e.target.value); setFormulaError(null); }}
                            onKeyDown={(e) => {
                                if (e.key === 'Enter') { e.preventDefault(); insertFormula(); }
                                if (e.key === 'Escape') { setFormulaOpen(false); }
                            }}
                            placeholder="LaTeX, e.g. F_n = \sqrt{K/M}"
                            className="flex-1 px-2 py-1 font-mono text-sm border border-slate-300 rounded focus:outline-none focus:border-brand-teal"
                        />
                        <button
                            onClick={insertFormula}
                            disabled={formulaBusy || !formulaTex.trim()}
                            className="px-2 py-1 text-xs font-medium text-white bg-brand-teal rounded disabled:opacity-50"
                        >
                            {formulaBusy ? 'Drawing…' : 'Insert'}
                        </button>
                        <button
                            onClick={() => setFormulaOpen(false)}
                            className="px-2 py-1 text-xs text-slate-600 hover:bg-slate-200 rounded"
                        >
                            Cancel
                        </button>
                    </div>
                    {formulaError ? (
                        <div className="text-xs text-red-600">{formulaError}</div>
                    ) : (
                        <div className="text-[10px] text-slate-500">
                            One line per formula. Fractions, roots, Greek letters, sub- and superscripts, accents (\dot, \ddot, \hat).
                        </div>
                    )}
                </div>
            )}

            {/* Editor Content */}
            {viewMode === 'wysiwyg' ? (
                <EditorContent editor={editor} className="bg-white" />
            ) : (
                <textarea
                    value={markdownText}
                    onChange={(e) => {
                        const newMarkdown = e.target.value;
                        setMarkdownText(newMarkdown);

                        // Update TipTap editor with new markdown
                        const html = editorMarked.parse(resolveFormulaLinks(newMarkdown || '')) as string;
                        editor.commands.setContent(html);

                        // Save
                        lastSavedContent.current = newMarkdown;
                        onSave(newMarkdown);
                    }}
                    className="w-full min-h-[200px] p-3 font-mono text-sm text-slate-700 bg-white focus:outline-none resize-none"
                    placeholder="Enter markdown here..."
                />
            )}
        </div>
    );
};
