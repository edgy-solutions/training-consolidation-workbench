// Invented outline data for the logic tests. Nothing here comes from a real course.
import type { TargetDraftNode } from '../src/api';

export const PROJECT_ID = 'proj-kitchen';

export function node(partial: Partial<TargetDraftNode> & { id: string; title: string }): TargetDraftNode {
    return { parent_id: PROJECT_ID, source_refs: [], status: 'draft', section_type: 'technical', ...partial };
}

export const root: TargetDraftNode = { id: PROJECT_ID, title: 'Unified All Standard', source_refs: [], status: 'draft' };
