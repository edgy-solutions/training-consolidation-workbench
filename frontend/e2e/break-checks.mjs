// Proves each end-to-end test can fail. For every check: break one behaviour in the app's source,
// build that broken source into a scratch folder, run the one test against it, and expect the
// test to FAIL. The source file is put back before the test runs, and again on any exit.
//
//   node e2e/break-checks.mjs            every check
//   node e2e/break-checks.mjs U2 R1      only these
//
// Exit code 0 means every test caught its break. Nothing here is part of the shipped bundle.
import { spawnSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const OUT = 'node_modules/.e2e/broken-dist';
const SYNTH = 'src/components/SynthBlock.tsx';
const STAGING = 'src/components/StagingArea.tsx';
const CANVAS = 'src/components/ConsolidationCanvas.tsx';
const EDITOR = 'src/components/MarkdownEditor.tsx';
const REVIEW = 'src/components/ExtractionReview.tsx';
const TOPBAR = 'src/components/TopBar.tsx';

const CHECKS = [
    { id: 'G1', what: 'swap the two counts in the notice', file: STAGING,
      find: 'Outline ready: ${r.section_count} sections. ${r.unassigned_count} source',
      replace: 'Outline ready: ${r.unassigned_count} sections. ${r.section_count} source' },
    { id: 'G2', what: 'ignore a FAILURE status', file: STAGING,
      find: "} else if (j.status === 'FAILURE') {", replace: "} else if (j.status === 'NEVER') {" },
    { id: 'G3', what: 'keep polling on LOST', file: STAGING,
      find: "} else if (j.status === 'LOST') {", replace: "} else if (j.status === 'NEVER') {" },
    { id: 'G4', what: "drop one slide when drawing a section's list", file: SYNTH,
      find: '{items.map(refId => (', replace: '{items.slice(1).map(refId => (' },
    { id: 'O1', what: 'sort sub-sections in reverse', file: CANVAS,
      find: 'children.sort((a, b) => (a.order ?? 0) - (b.order ?? 0));',
      replace: 'children.sort((a, b) => (b.order ?? 0) - (a.order ?? 0));' },
    { id: 'O2', what: 'hide the "Also relevant" list when it has entries', file: SYNTH,
      find: '{open && (', replace: '{open && shown.length === 0 && (' },
    { id: 'O3', what: 'stop saving the open project', file: 'src/store.ts',
      find: 'projectId: state.projectId', replace: 'projectId: null' },
    { id: 'U1', what: 'enable Accept always', file: SYNTH,
      find: 'disabled={!entry.section_id}', replace: 'disabled={false}' },
    { id: 'U2', what: 'send "dismiss" from the Accept button', file: SYNTH,
      find: "resolveUnplaced(entry.slide_id, 'accept')", replace: "resolveUnplaced(entry.slide_id, 'dismiss')" },
    { id: 'U3', what: 'send the suggested section, not the chosen one', file: SYNTH,
      find: "resolveUnplaced(entry.slide_id, 'move', e.target.value)",
      replace: "resolveUnplaced(entry.slide_id, 'move', entry.section_id ?? e.target.value)" },
    { id: 'U4', what: 'offer the unassigned section as a move target', file: CANVAS,
      find: '.filter(n => !n.is_unassigned && !n.title.includes("Unassigned / For Review"))', replace: '.filter(() => true)' },
    { id: 'U5', what: "don't draw the Dismissed list", file: SYNTH,
      find: '{(node.dismissed ?? []).length > 0 && (', replace: '{false && (' },
    { id: 'U6', what: 'send "dismiss" from Undo', file: SYNTH,
      find: "resolveUnplaced(entry.slide_id, 'restore')", replace: "resolveUnplaced(entry.slide_id, 'dismiss')" },
    { id: 'U7', what: 'change the page without sending the request', file: SYNTH,
      find: 'await api.resolveUnplaced(node.id, slideId, action, targetId);\n            onRefresh();',
      replace: 'const to = targetId ?? (node.unplaced ?? []).find(u => u.slide_id === slideId)?.section_id;\n'
          + '            useAppStore.setState(s => ({ structure: s.structure.map(n => n.id === node.id\n'
          + '                ? { ...n, source_refs: n.source_refs.filter(x => x !== slideId), unplaced: (n.unplaced ?? []).filter(u => u.slide_id !== slideId) }\n'
          + '                : n.id === to ? { ...n, source_refs: [...n.source_refs, slideId] } : n) }));' },
    { id: 'U8', what: "don't announce a refused action", file: SYNTH,
      find: 'alert("Failed to update this slide");', replace: '' },
    { id: 'U9', what: 'remove the disabled rule on "Suggest homes"', file: SYNTH,
      find: 'disabled={suggesting || items.length === 0}', replace: 'disabled={suggesting}' },
    { id: 'U10', what: 'stop "Dismiss all" after the first slide', file: SYNTH,
      find: "await api.resolveUnplaced(node.id, slideId, 'dismiss');", replace: "await api.resolveUnplaced(node.id, slideId, 'dismiss'); break;" },
    { id: 'S1', what: "don't re-read after suggesting", file: SYNTH,
      find: '        setSuggesting(false);\n        onRefresh();', replace: '        setSuggesting(false);' },
    { id: 'S2', what: 'make suggesting also take every slide off the list', file: SYNTH,
      find: 'await api.suggestUnplaced(node.id);',
      replace: "await api.suggestUnplaced(node.id); for (const s of items) await api.resolveUnplaced(node.id, s, 'dismiss');" },
    { id: 'S3', what: 'make one Accept accept every suggestion', file: SYNTH,
      find: "onClick={() => resolveUnplaced(entry.slide_id, 'accept')}",
      replace: "onClick={() => { for (const u of node.unplaced ?? []) resolveUnplaced(u.slide_id, 'accept'); }}" },
    { id: 'S4', what: 'add a synthesis call to "Suggest homes"', file: SYNTH,
      find: 'await api.suggestUnplaced(node.id);',
      replace: "await api.suggestUnplaced(node.id); api.triggerSynthesis(node.id, 'x').catch(() => {});" },
    { id: 'S5', what: "don't clear the waiting state", file: SYNTH,
      find: '        }\n        setSuggesting(false);', replace: '        }' },
    { id: 'R1', what: 'save the old order', file: SYNTH,
      find: 'api.mapSlideToNode(node.id, newItems).then(onRefresh, (e) => {', replace: 'api.mapSlideToNode(node.id, items).then(onRefresh, (e) => {' },
    { id: 'R2', what: 'reorder on the page without sending', file: SYNTH,
      find: 'api.mapSlideToNode(node.id, newItems).then(onRefresh, (e) => {', replace: 'Promise.resolve().then(() => {}, (e) => {' },
    { id: 'R3', what: "don't re-read after a refused reorder", file: SYNTH,
      find: 'console.error("Failed to reorder slides", e);\n                onRefresh(); // Revert', replace: 'console.error("Failed to reorder slides", e);' },
    { id: 'H1', what: 're-read only the target section after a placement', file: 'src/store.ts',
      find: 'get().fetchStructure(); // Refresh to see the new link',
      replace: 'set({ structure: get().structure.map(n => n.id === nodeId ? { ...n, source_refs: ids } : n) });' },
    { id: 'H2', what: 'remove the uniqueness step', file: 'src/App.tsx',
      find: 'Array.from(new Set([...currentSlides, slide.id]))', replace: '[...currentSlides, slide.id]' },
    { id: 'C1', what: 'hard-code 16 as the number sent', file: SYNTH,
      find: 'from {node.slides_synthesized} slides', replace: 'from 16 slides' },
    { id: 'C2', what: 'always show the "left out" line', file: SYNTH,
      find: '{!!node.slides_left_out && (', replace: '{true && (' },
    { id: 'C3', what: 'show "Split candidate" on every section', file: SYNTH,
      find: '{node.split_candidate && (', replace: '{true && (' },
    { id: 'C4', what: 'treat a failed synthesis as finished', file: SYNTH,
      find: "if (result.status === 'error') {", replace: "if (result.status === 'never') {" },
    { id: 'C5', what: 'stop waiting as soon as the section has text', file: SYNTH,
      find: "if (result.status !== 'drafting') {", replace: "if (result.status !== 'drafting' || result.content) {" },
    { id: 'C5', what: 'load the resolved copy of the old text when new text arrives', file: EDITOR,
      find: 'if (resolvedContent === null || resolvedFor !== content) {', replace: 'if (resolvedContent === null) {' },
    // Regressions for the fix in 0.1.15: how the section editor knows the parking lot.
    { id: 'U11', what: 'find the parking lot by its exact title again, as before 0.1.15', file: SYNTH,
      find: 'const isUnassigned = node.is_unassigned || node.title.includes("Unassigned / For Review");',
      replace: 'const isUnassigned = node.title === "Unassigned / For Review";' },
    { id: 'U12', what: 'trust only the flag, so older projects lose their parking lot', file: SYNTH,
      find: 'const isUnassigned = node.is_unassigned || node.title.includes("Unassigned / For Review");',
      replace: 'const isUnassigned = node.is_unassigned;' },
    { id: 'C6', what: 'leave the table block out of the editor', file: EDITOR,
      find: '            MarkdownTable,\n', replace: '' },
    { id: 'N1', what: 'let loading text count as an edit', file: EDITOR,
      find: 'editor.commands.setContent(newHtml, { emitUpdate: false });', replace: 'editor.commands.setContent(newHtml);' },
    { id: 'N2', what: 'write a table block back as nothing', file: EDITOR,
      find: "filter: node => node.nodeName === 'DIV' && tableMarkdownOf(node as HTMLElement) !== null,",
      replace: 'filter: () => false,' },
    // The extraction review screen.
    { id: 'X1', what: 'show the decided pieces in To review', file: REVIEW,
      find: 'api.getExtractionQueue(t)', replace: "api.getExtractionQueue('decided')" },
    { id: 'X1', what: 'list the queue in reverse, so warnings come last', file: REVIEW,
      find: '{filtered.map(p => (', replace: '{[...filtered].reverse().map(p => (' },
    { id: 'X2', what: 'preselect the first type, not the suggestion', file: REVIEW,
      find: "setChosen(WARNING_TYPES.includes(d.piece.suggested_type as never) ? d.piece.suggested_type! : 'warning');",
      replace: "setChosen('warning');" },
    { id: 'X2', what: 'send the suggested type as the chosen one', file: REVIEW,
      find: "chosen_type: status === 'approved' && isProposedWarning(piece) ? chosen : null,",
      replace: "chosen_type: status === 'approved' && isProposedWarning(piece) ? piece.suggested_type : null," },
    { id: 'X3', what: 'keep the keys live inside inputs', file: REVIEW,
      find: "if (t && (['INPUT', 'SELECT', 'TEXTAREA'].includes(t.tagName) || t.isContentEditable)) return;", replace: '' },
    { id: 'X3', what: 'make J go to the previous piece', file: REVIEW,
      find: "else if (k === 'j') moveRef.current(1);", replace: "else if (k === 'j') moveRef.current(-1);" },
    { id: 'X4', what: 'leave Approve enabled when the source changed', file: REVIEW,
      find: "(piece?.source_changed ? 'The source changed since this piece was found; it can be rejected, not approved.' : null)",
      replace: 'null' },
    { id: 'X4', what: "don't show the source-changed banner", file: REVIEW,
      find: '{piece.source_changed && (\n                                    <div data-testid="source-changed"',
      replace: '{false && (\n                                    <div data-testid="source-changed"' },
    { id: 'X5', what: 'show the history oldest first', file: REVIEW,
      find: '[...(detail?.history ?? [])].reverse().map(', replace: '[...(detail?.history ?? [])].map(' },
    { id: 'X5', what: 'drop the reason from the verdict', file: REVIEW,
      find: 'note: note.trim(),', replace: "note: ''," },
    { id: 'X6', what: 'do not reload the queue after a verdict', file: REVIEW,
      find: 'const rows = await loadList(tab);\n            if (rows && rows.some(p => keyOf(p) === keyOf(piece))) {',
      replace: 'const rows = list;\n            if (rows && rows.some(p => keyOf(p) === keyOf(piece))) {' },
    { id: 'X7', what: 'do not reload the piece after a 409', file: REVIEW,
      find: 'if (httpError(err).status === 409) {', replace: 'if (false) {' },
    { id: 'X7', what: "hide the server's refusal", file: REVIEW,
      find: "setError(errorText(err, 'The verdict failed.'));", replace: '' },
    { id: 'X8', what: 'ignore writes_enabled', file: REVIEW,
      find: 'const canWrite = access.writes_enabled && access.ledger !== null;', replace: 'const canWrite = access.ledger !== null;' },
    { id: 'X8', what: 'ignore a missing ledger', file: REVIEW,
      find: 'const canWrite = access.writes_enabled && access.ledger !== null;', replace: 'const canWrite = access.writes_enabled;' },
    { id: 'X9', what: "don't open the screen at /extraction-review", file: TOPBAR,
      find: "if (shown && window.location.pathname === '/extraction-review') setExtractionOpen(true);", replace: '' },
    { id: 'X10', what: 'show the entry to a user with no scope', file: TOPBAR,
      find: 'const shown = a.enabled && a.scopes.length > 0;', replace: 'const shown = a.enabled;' },
];

const only = process.argv.slice(2);
const todo = only.length ? CHECKS.filter(c => only.includes(c.id)) : CHECKS;
const run = (cmd, args, env = {}) => spawnSync(cmd, args, { cwd: root, env: { ...process.env, ...env }, encoding: 'utf8' });

let restore = () => {};
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => { restore(); process.exit(130); });

const results = [];
for (const c of todo) {
    const file = path.join(root, c.file);
    const original = readFileSync(file, 'utf8');
    const hits = original.split(c.find).length - 1;
    if (hits !== 1) {
        results.push({ ...c, outcome: `NOT RUN: the text to change occurs ${hits} times in ${c.file}` });
        continue;
    }
    restore = () => writeFileSync(file, original);
    let build;
    try {
        writeFileSync(file, original.replace(c.find, c.replace));
        build = run('npx', ['vite', 'build', '--outDir', OUT, '--emptyOutDir', '--logLevel', 'error']);
    } finally {
        restore();
        restore = () => {};
    }
    if (build.status !== 0) {
        results.push({ ...c, outcome: 'NOT RUN: the broken source did not build' });
        continue;
    }
    const t = run('npx', ['playwright', 'test', '-g', `${c.id}:`, '--reporter=line'], { E2E_DIST: OUT });
    const ran = /\b1 (passed|failed)/.test(t.stdout);
    results.push({ ...c, outcome: !ran ? 'NOT RUN: the test did not run' : t.status === 0 ? 'MISSED: the test still passed' : 'caught' });
    console.log(`${c.id.padEnd(4)} ${results.at(-1).outcome.padEnd(8)} ${c.what}`);
}

const bad = results.filter(r => r.outcome !== 'caught');
console.log(`\n${results.length - bad.length} of ${results.length} breaks caught.`);
for (const r of bad) console.log(`  ${r.id}: ${r.outcome}`);
process.exit(bad.length ? 1 : 0);
