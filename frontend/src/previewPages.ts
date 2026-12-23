// What the inspector's preview draws: the api's pages, never paginated here.
import type { Page, PagesView } from './api';

/**
 * The frames of a section. A section with unsaved changes has an entry in `live` (the pages of the plans on screen,
 * from POST /draft/paginate); otherwise they are the pages of GET /draft/pages.
 */
export function framesFor(nodeId: string, pages: PagesView | null, live: Record<string, Page[]>): Page[] {
    return live[nodeId] ?? pages?.sections[nodeId] ?? [];
}

/** The deck's pages for the course view, or the section pages in outline order (with the problems) when there is no deck. */
export function courseRows(
    pages: PagesView | null, outlineOrder: string[], live: Record<string, Page[]>,
): { rows: Page[]; problems: string[] } {
    if (!pages) return { rows: [], problems: [] };
    if (pages.deck) return { rows: pages.deck, problems: [] };
    return { rows: outlineOrder.flatMap(id => framesFor(id, pages, live)), problems: pages.problems };
}

/** The pages of a section as the store keeps them after a save: stamped with the section they belong to. */
export const stampSection = (pages: Page[], nodeId: string): Page[] => pages.map(p => ({ ...p, section_id: nodeId }));
