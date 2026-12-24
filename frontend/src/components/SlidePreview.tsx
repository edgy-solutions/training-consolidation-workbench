import React from 'react';
import type { LayoutArchetype } from './LayoutContext';
import { marked } from 'marked';
import { useResolvedMarkdown } from '../assetPlaceholders';
import { FORMULA_ROUTE } from '../api';
import { renderTable } from '../markdownTable';

// One frame of the preview: the page the api paginated, drawn in the layout of its slide type. The text is the
// page's body (markdown), the figure is the page's one figure (an image id or a link). Nothing here paginates.

// A formula image is drawn at a fixed resolution, so its pixel size says how big its text is. Stretching
// each one to the column width would blow a short fraction up far past a long equation's text; instead every
// formula keeps the same scale (natural size x FORMULA_PREVIEW_SCALE), never wider than its box.
const FORMULA_PREVIEW_SCALE = 0.3;

const FigureImg: React.FC<{ src?: string; alt?: string; className: string }> = ({ src, alt, className }) => {
    const [width, setWidth] = React.useState<number | undefined>(undefined);
    if (!src?.includes(FORMULA_ROUTE)) {
        return <img src={src} alt={alt} className={className} />;
    }
    return (
        <img
            src={src}
            alt={alt}
            className="block max-w-full h-auto mx-auto my-2"
            style={width ? { width } : { visibility: 'hidden' }}
            onLoad={e => setWidth(Math.round(e.currentTarget.naturalWidth * FORMULA_PREVIEW_SCALE))}
        />
    );
};

interface SlidePreviewProps {
    markdown?: string | null;
    figure?: string | null; // the page's figure: a deck-prefixed image id ({{id}} in the text) or a link
    layoutArchetype: LayoutArchetype;
    title?: string;
}

const IMAGE_ID = /^[0-9a-f]{12}--\S+$/;

/** The markdown that shows a figure: an image id as the {{id}} placeholder the resolver knows, a link as an image. */
export const figureMarkdown = (figure: string): string => IMAGE_ID.test(figure) ? `{{${figure}}}` : `![](${figure})`;

const Prose: React.FC<{ markdown: string; className?: string }> = ({ markdown, className }) => {
    const resolved = useResolvedMarkdown(markdown);
    return (
        <div
            className={className ?? 'prose prose-sm max-w-none text-slate-700'}
            dangerouslySetInnerHTML={{ __html: marked.parse(resolved) as string }}
        />
    );
};

/** The page's figure, resolved the way every image in the app is. An image that cannot be resolved shows its id. */
const Figure: React.FC<{ figure: string; className: string }> = ({ figure, className }) => {
    const resolved = useResolvedMarkdown(figureMarkdown(figure));
    const src = resolved.match(/!\[[^\]]*\]\(([^)\s]+)\)/)?.[1];
    if (src) {
        return <div data-testid="page-figure" className="flex justify-center"><FigureImg src={src} alt="" className={className} /></div>;
    }
    return (
        <div data-testid="page-figure" className="bg-slate-200 rounded-md flex items-center justify-center p-2 text-slate-500 text-[10px] break-all">
            {figure}
        </div>
    );
};

// A markdown table drawn with the editor's own renderer (cells are built as DOM nodes, never as HTML).
const TableBlock: React.FC<{ markdown: string }> = ({ markdown }) => {
    const host = React.useRef<HTMLDivElement>(null);
    React.useEffect(() => { host.current?.replaceChildren(renderTable(markdown)); }, [markdown]);
    return <div ref={host} className="text-xs text-slate-700 overflow-auto [&_table]:w-full [&_td]:border [&_th]:border [&_td]:px-1 [&_th]:px-1 [&_th]:bg-slate-100" />;
};

/** Text with its tables drawn as tables. */
const TableBody: React.FC<{ markdown: string }> = ({ markdown }) => {
    const parts = marked.lexer(markdown).reduce<{ table: boolean; raw: string }[]>((out, t) => {
        const table = t.type === 'table';
        const last = out[out.length - 1];
        if (last && !table && !last.table) last.raw += t.raw; else out.push({ table, raw: t.raw });
        return out;
    }, []);
    return (
        <div className="flex flex-col gap-2">
            {parts.map((p, i) => p.table ? <TableBlock key={i} markdown={p.raw} /> : <Prose key={i} markdown={p.raw} />)}
        </div>
    );
};

const Title: React.FC<{ title?: string; className?: string }> = ({ title, className }) =>
    title ? <h1 className={className ?? 'text-lg font-bold text-slate-800 border-b pb-2'}>{title}</h1> : null;

const DocumentaryLayout: React.FC<{ markdown: string; figure?: string | null; title?: string }> = ({ markdown, figure, title }) => (
    <div className="p-4 flex flex-col gap-2 bg-white h-full overflow-auto">
        <Title title={title} />
        <div className="flex-1"><Prose markdown={markdown} /></div>
        {figure && <Figure figure={figure} className="w-1/2 mx-auto rounded-md shadow-sm my-2" />}
    </div>
);

// Text on the left, the figure on the right.
const SplitLayout: React.FC<{ markdown: string; figure?: string | null; title?: string }> = ({ markdown, figure, title }) => (
    <div className="p-4 grid grid-cols-2 gap-4 h-full bg-white">
        {title && <div className="col-span-2 text-lg font-bold text-slate-800 border-b pb-2">{title}</div>}
        <div className="bg-slate-50 p-3 rounded-md overflow-auto"><Prose markdown={markdown} /></div>
        <div className="bg-slate-100 p-3 rounded-md overflow-auto flex items-center justify-center">
            {figure
                ? <Figure figure={figure} className="max-w-full max-h-48 rounded-md shadow-sm" />
                : <span className="text-slate-400 text-xs italic">Right column empty</span>}
        </div>
    </div>
);

// Four slots; a page has at most one figure, which takes the first.
const GridLayout: React.FC<{ markdown: string; figure?: string | null; title?: string }> = ({ markdown, figure, title }) => (
    <div className="p-4 flex flex-col h-full bg-white">
        <Title title={title} className="text-lg font-bold text-slate-800 border-b pb-2 mb-3" />
        <div className="grid grid-cols-2 grid-rows-2 gap-2 flex-1">
            {[0, 1, 2, 3].map(idx => (
                <div key={idx} className="bg-slate-100 rounded-md flex items-center justify-center p-1 overflow-hidden">
                    {idx === 0 && figure
                        ? <Figure figure={figure} className="max-w-full max-h-full object-contain rounded" />
                        : <span className="text-slate-400 text-xs italic">Slot {idx + 1}</span>}
                </div>
            ))}
        </div>
        <Prose markdown={markdown} className="mt-2 prose prose-xs max-w-none text-slate-600" />
    </div>
);

// The figure fills the frame; the text sits over it.
const HeroLayout: React.FC<{ markdown: string; figure?: string | null; title?: string }> = ({ markdown, figure, title }) => (
    <div className="relative h-full bg-gradient-to-br from-slate-700 to-slate-900 overflow-hidden">
        {figure && <div className="absolute inset-0 opacity-60 [&_img]:w-full [&_img]:h-full [&_img]:object-cover"><Figure figure={figure} className="w-full h-full object-cover" /></div>}
        <div className="relative z-10 p-4 h-full flex flex-col justify-end">
            <Title title={title} className="text-xl font-bold text-white mb-2 drop-shadow-lg" />
            <Prose markdown={markdown} className="text-white/90 text-xs drop-shadow prose prose-invert prose-xs" />
        </div>
    </div>
);

// The figure large, the text as its caption underneath.
const ContentCaptionLayout: React.FC<{ markdown: string; figure?: string | null; title?: string }> = ({ markdown, figure, title }) => (
    <div className="p-4 flex flex-col gap-2 bg-white h-full overflow-hidden">
        <Title title={title} />
        <div className="flex-1 min-h-0 flex items-center justify-center bg-slate-100 rounded-md p-1 overflow-hidden">
            {figure
                ? <Figure figure={figure} className="max-w-full max-h-full object-contain rounded" />
                : <span className="text-slate-400 text-xs italic">No figure</span>}
        </div>
        <div data-testid="caption"><Prose markdown={markdown} className="prose prose-xs max-w-none text-slate-600 text-center" /></div>
    </div>
);

const TableLayout: React.FC<{ markdown: string; figure?: string | null; title?: string }> = ({ markdown, figure, title }) => (
    <div className="p-4 flex flex-col gap-2 bg-white h-full overflow-auto">
        <Title title={title} />
        <TableBody markdown={markdown} />
        {figure && <Figure figure={figure} className="w-1/3 mx-auto rounded-md shadow-sm my-2" />}
    </div>
);

// Plain text, no title band.
const BlankLayout: React.FC<{ markdown: string; figure?: string | null }> = ({ markdown, figure }) => (
    <div className="p-4 flex flex-col gap-2 bg-white h-full overflow-auto">
        <Prose markdown={markdown} />
        {figure && <Figure figure={figure} className="w-1/2 mx-auto rounded-md shadow-sm my-2" />}
    </div>
);

export const SlidePreview: React.FC<SlidePreviewProps> = ({ markdown, figure, layoutArchetype, title }) => {
    const text = markdown || '';
    if (!text && !figure && !title) {
        return (
            <div className="h-full flex items-center justify-center bg-slate-100 rounded-lg">
                <span className="text-slate-400 text-sm">No content to preview</span>
            </div>
        );
    }
    switch (layoutArchetype) {
        case 'split': return <SplitLayout markdown={text} figure={figure} title={title} />;
        case 'grid': return <GridLayout markdown={text} figure={figure} title={title} />;
        case 'hero': return <HeroLayout markdown={text} figure={figure} title={title} />;
        case 'content_caption': return <ContentCaptionLayout markdown={text} figure={figure} title={title} />;
        case 'table': return <TableLayout markdown={text} figure={figure} title={title} />;
        case 'blank': return <BlankLayout markdown={text} figure={figure} />;
        case 'documentary':
        default: return <DocumentaryLayout markdown={text} figure={figure} title={title} />;
    }
};

export default SlidePreview;
