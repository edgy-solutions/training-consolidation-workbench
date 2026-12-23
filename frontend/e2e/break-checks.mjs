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
    { id: 'C4', what: 'save an empty slide list when a synthesis fails', file: SYNTH,
      find: "finish(`Synthesis failed: ${result.error || 'the server gave no reason.'}`);",
      replace: "void api.saveSlides(node.id, 0, []).catch(() => {});\n                    finish(`Synthesis failed: ${result.error || 'the server gave no reason.'}`);" },
    { id: 'C7', what: 'leave the cards as they were when a synthesis finishes', file: SYNTH,
      find: "if (result.status !== 'drafting') {\n                    finish(null);",
      replace: "if (result.status !== 'drafting') {\n                    setSynthesizing(false);" },
    { id: 'C7', what: 'ask for the pages again only while there are none', file: 'src/store.ts',
      find: "set({ structure: nodes, projectStatus: 'ready' });\n                    schedulePages(set, get);",
      replace: "set({ structure: nodes, projectStatus: 'ready' });\n                    if (!get().pages) schedulePages(set, get);" },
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
    // 0.1.18 slide cards
    { id: 'P1', what: 'let loading text count as an edit, so opening a section saves it', file: EDITOR,
      find: 'editor.commands.setContent(newHtml, { emitUpdate: false });', replace: 'editor.commands.setContent(newHtml);' },
    { id: 'P2', what: 'ignore Ctrl+Shift+Enter', file: EDITOR,
      find: "if (event.key === 'Enter' && event.ctrlKey && event.shiftKey && onSplitRef.current) {", replace: "if (event.key === 'Enter' && event.ctrlKey && event.shiftKey && false) {" },
    { id: 'P3', what: 'make the Split here button do nothing', file: 'src/components/SlideCards.tsx',
      find: 'onClick={() => splitRefFor(p.id).current?.()}', replace: 'onClick={() => undefined}' },
    { id: 'P4', what: 'drop the second card\'s sources when merging', file: 'src/slidePlans.ts',
      find: 'const sources = [...new Set([...a.source_slide_ids, ...b.source_slide_ids])];', replace: 'const sources = [...a.source_slide_ids];' },
    { id: 'P5', what: 'give a new card another type than the default', file: 'src/slidePlans.ts',
      find: "slide_type: defaultType, content_markdown: ''", replace: "slide_type: 'documentary', content_markdown: ''" },
    { id: 'P6', what: 'make Undo put nothing back', file: 'src/slidePlans.ts',
      find: 'return [...plans.slice(0, at), removed.plan, ...plans.slice(at)];', replace: 'return [...plans];' },
    { id: 'P7', what: 'make Move up do nothing', file: 'src/slidePlans.ts',
      find: '(i > 0 && i < plans.length ? swap(plans, i, i - 1) : [...plans])', replace: '[...plans]' },
    { id: 'P8', what: 'ignore the chosen slide type', file: 'src/slidePlans.ts',
      find: 'replaceAt(plans, i, { slide_type: type })', replace: 'replaceAt(plans, i, {})' },
    { id: 'P9', what: 'treat a stale answer like any other failure', file: 'src/store.ts',
      find: 'if (status === 409) {', replace: 'if (status === 0) {' },
    { id: 'P10', what: 'save the wrong slide target', file: 'src/store.ts',
      find: 'await api.setSlideTarget(nodeId, target);', replace: 'await api.setSlideTarget(nodeId, target === null ? null : target + 1);' },
    { id: 'P13', what: 'ignore the synthesis cap in the default target', file: SYNTH,
      find: 'const defaultTarget = capped ? cap : items.length;', replace: 'const defaultTarget = items.length;' },
    { id: 'P13', what: 'hide the cap note', file: SYNTH,
      find: '                                        {capped && (', replace: '                                        {false && capped && (' },
    { id: 'P10', what: 'show the cap note under the cap', file: SYNTH,
      find: 'const capped = cap != null && items.length > cap;', replace: 'const capped = cap != null && items.length >= 1;' },
    { id: 'P11', what: 'count the wrong number of slides in the capacity line', file: 'src/components/SlideCards.tsx',
      find: 'continues on ${mine.length} slides', replace: 'continues on ${mine.length + 1} slides' },
    { id: 'P12', what: 'synthesise over edited slides without asking', file: SYNTH,
      find: '&& !window.confirm("Re-synthesising replaces this section\'s slides, including your edits. Continue?")) return;', replace: '&& false) return;' },
    { id: 'Q1', what: 'tag each frame with the plan id, not the page id', file: 'src/components/SlideInspector.tsx',
      find: 'data-testid="page-frame" data-page-id={page.page_id}', replace: 'data-testid="page-frame" data-page-id={page.plan_id ?? \'\'}' },
    { id: 'Q2', what: 'never show the continued badge on a frame', file: 'src/components/SlideInspector.tsx',
      find: '{page.continued && (', replace: '{false && (' },
    { id: 'Q3', what: 'report every frame as documentary', file: 'src/components/SlideInspector.tsx',
      find: "data-slide-type={page.slide_type ?? 'documentary'}", replace: "data-slide-type={'documentary'}" },
    { id: 'Q4', what: 'draw a blank page with a title band', file: 'src/components/SlidePreview.tsx',
      find: "case 'blank': return <BlankLayout markdown={text} figure={figure} />", replace: "case 'blank': return <DocumentaryLayout markdown={text} figure={figure} title={title} />" },
    { id: 'Q5', what: 'put the grid figure in the second slot', file: 'src/components/SlidePreview.tsx',
      find: 'idx === 0 && figure', replace: 'idx === 1 && figure' },
    { id: 'Q6', what: 'drop the first deck row in the course view', file: 'src/components/SlideInspector.tsx',
      find: 'course.rows.map(', replace: 'course.rows.slice(1).map(' },
    { id: 'Q7', what: 'drop the api problems from the course view', file: 'src/previewPages.ts',
      find: 'problems: pages.problems', replace: 'problems: []' },
    { id: 'Q8', what: 'ask for the pages with a POST', file: 'src/api.ts',
      find: 'axios.get<PagesView', replace: 'axios.post<PagesView' },
    { id: 'Q9', what: 'alert when the pages cannot be fetched', file: 'src/store.ts',
      find: '        answer = null;\n    } finally {\n        pagesBusy', replace: "        alert('pages failed'); answer = null;\n    } finally {\n        pagesBusy" },
    { id: 'Q10', what: 'never hand the re-paginated cards to the inspector', file: 'src/components/SlideCards.tsx',
      find: '                if (answer) useAppStore.getState().setLivePages(node.id, stampSection(answer.pages, node.id));\n', replace: '' },
    { id: 'Q11', what: 'list a section in the inspector by its saved text, not its pages', file: 'src/components/SlideInspector.tsx',
      find: '.filter(n => framesFor(n.id, pages, livePages).length > 0 || n.id === activeNodeId)', replace: '.filter(n => n.content_markdown || n.id === activeNodeId)' },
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
