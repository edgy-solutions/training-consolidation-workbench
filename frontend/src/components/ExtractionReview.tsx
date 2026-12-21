import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Check, Loader2, Undo2, X } from 'lucide-react';
import clsx from 'clsx';
import { api, httpError } from '../api';
import type { ExtractionPiece, ExtractionReviewAccess, ExtractionSourceLine, LedgerEntry } from '../api';

interface Props {
    access: ExtractionReviewAccess;
    onClose: () => void;
}

type Tab = 'open' | 'decided';
type Detail = { piece: ExtractionPiece; source_lines: ExtractionSourceLine[]; history: LedgerEntry[] };

const WARNING_TYPES = ['warning', 'caution', 'note'] as const;

const errorText = (e: unknown, fallback: string) => {
    const { status, detail } = httpError(e);
    if (typeof detail === 'string') return detail;
    return status ? `${fallback} (HTTP ${status})` : fallback;
};

const keyOf = (p: { doc_id: string; piece_id: string }) => `${p.doc_id}|${p.piece_id}`;
const isProposedWarning = (p: ExtractionPiece) => p.kind === 'warning' && p.type === 'proposed';
const kindLabel = (p: ExtractionPiece) => (isProposedWarning(p) ? 'proposed warning' : p.kind);
const span = (p: ExtractionPiece) => `${p.repo}/${p.path}:${p.lines[0]}-${p.lines[1]}`;

const historyLine = (e: LedgerEntry) =>
    `${e.status}${e.chosen_type ? ` as ${e.chosen_type}` : ''}${e.suggested_type ? ` (suggested ${e.suggested_type})` : ''}`
    + ` · ${e.reviewer_id} (${e.reviewer_role}) · ${e.reviewed_at}${e.note ? ` · ${e.note}` : ''}`;

export const ExtractionReview: React.FC<Props> = ({ access, onClose }) => {
    const [tab, setTab] = useState<Tab>('open');
    const [list, setList] = useState<ExtractionPiece[] | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [fDoc, setFDoc] = useState('');
    const [fKind, setFKind] = useState('');
    const [fRepo, setFRepo] = useState('');
    const [selected, setSelected] = useState<string | null>(null);
    const [detail, setDetail] = useState<Detail | null>(null);
    const [chosen, setChosen] = useState<string>('warning');
    const [note, setNote] = useState('');
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);

    const wanted = useRef<string | null>(null);
    const canWrite = access.writes_enabled && access.ledger !== null;
    const whyNot = !access.writes_enabled
        ? 'Read-only: writes are off on this deployment, so verdicts can\'t be saved.'
        : access.ledger === null ? 'No review ledger is configured, so verdicts can\'t be saved.' : null;

    const loadList = useCallback(async (t: Tab): Promise<ExtractionPiece[] | null> => {
        try {
            const rows = await api.getExtractionQueue(t);
            setList(rows);
            setLoadError(null);
            return rows;
        } catch (err) {
            console.error('Failed to load the queue', err);
            setLoadError(errorText(err, 'Could not load the queue.'));
            return null;
        }
    }, []);

    useEffect(() => {
        setList(null);
        setSelected(null);
        setDetail(null);
        setError(null);
        void loadList(tab);
    }, [tab, loadList]);

    const filtered = useMemo(() => (list ?? []).filter(p =>
        (!fDoc || p.doc_id === fDoc) && (!fKind || kindLabel(p) === fKind) && (!fRepo || p.repo === fRepo)), [list, fDoc, fKind, fRepo]);
    const options = (f: (p: ExtractionPiece) => string) => [...new Set((list ?? []).map(f))].sort();

    // Keep a selection that is on the list; otherwise take the first row.
    useEffect(() => {
        if (list === null) return;
        if (selected && filtered.some(p => keyOf(p) === selected)) return;
        setSelected(filtered.length ? keyOf(filtered[0]) : null);
    }, [list, filtered, selected]);

    const loadDetail = useCallback(async (key: string, rows: ExtractionPiece[]) => {
        const row = rows.find(p => keyOf(p) === key);
        if (!row) return;
        wanted.current = key;
        try {
            const d = await api.getExtractionPiece(row.doc_id, row.piece_id);
            if (wanted.current !== key) return; // a later selection replaced this one
            setDetail(d);
            setChosen(WARNING_TYPES.includes(d.piece.suggested_type as never) ? d.piece.suggested_type! : 'warning');
            setNote('');
        } catch (err) {
            setDetail(null);
            setError(errorText(err, 'Could not load the piece.'));
        }
    }, []);

    useEffect(() => {
        setError(null);
        if (!selected || !list) { setDetail(null); return; }
        void loadDetail(selected, list);
        // Reload on a change of selection only; a refreshed list is handled where it is fetched.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selected]);

    const piece = detail?.piece ?? null;
    const approveWhyNot = whyNot ?? (piece?.source_changed ? 'The source changed since this piece was found; it can be rejected, not approved.' : null);

    const send = async (status: 'approved' | 'rejected' | 'unreviewed') => {
        if (!piece || busy || !canWrite) return;
        if (status === 'approved' && approveWhyNot) return;
        const idx = filtered.findIndex(p => keyOf(p) === keyOf(piece));
        const next = filtered[idx + 1] ?? filtered[idx - 1] ?? null;
        setBusy(true);
        setError(null);
        try {
            await api.postExtractionVerdict({
                doc_id: piece.doc_id, piece_id: piece.piece_id, text_sha256: piece.text_sha256, status,
                chosen_type: status === 'approved' && isProposedWarning(piece) ? chosen : null,
                note: note.trim(),
            });
            const rows = await loadList(tab);
            if (rows && rows.some(p => keyOf(p) === keyOf(piece))) {
                await loadDetail(keyOf(piece), rows);
            } else {
                setSelected(next ? keyOf(next) : null);
            }
        } catch (err) {
            setError(errorText(err, 'The verdict failed.'));
            if (httpError(err).status === 409) {
                const rows = await loadList(tab);
                if (rows) await loadDetail(keyOf(piece), rows);
            }
        } finally {
            setBusy(false);
        }
    };

    const sendRef = useRef(send);
    sendRef.current = send;
    const move = (by: number) => {
        const idx = filtered.findIndex(p => keyOf(p) === selected);
        const to = filtered[Math.min(filtered.length - 1, Math.max(0, idx + by))];
        if (to) setSelected(keyOf(to));
    };
    const moveRef = useRef(move);
    moveRef.current = move;

    useEffect(() => {
        const onKey = (e: KeyboardEvent) => {
            const t = e.target as HTMLElement | null;
            if (t && (['INPUT', 'SELECT', 'TEXTAREA'].includes(t.tagName) || t.isContentEditable)) return;
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            const k = e.key.toLowerCase();
            if (k === 'a') void sendRef.current('approved');
            else if (k === 'r') void sendRef.current('rejected');
            else if (k === 'j') moveRef.current(1);
            else if (k === 'k') moveRef.current(-1);
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, []);

    const decided = piece?.latest && piece.latest.status !== 'unreviewed';
    const lock = busy || !canWrite;

    return (
        <div className="fixed inset-0 z-[100] bg-black/50 flex items-center justify-center p-4" onClick={onClose}>
            <div
                role="dialog"
                aria-modal="true"
                aria-label="Extraction review"
                className="bg-white rounded-xl shadow-2xl w-full max-w-6xl h-[92vh] flex flex-col text-slate-800"
                onClick={e => e.stopPropagation()}
            >
                <div className="flex items-start justify-between gap-4 px-5 py-3 border-b border-slate-200">
                    <div className="min-w-0">
                        <h2 className="text-lg font-semibold">Extraction review</h2>
                        <p className="text-sm text-slate-600">Pieces of playbooks the model found. Keys: A approve, R reject, J next, K previous.</p>
                    </div>
                    <button type="button" aria-label="Close" onClick={onClose} className="text-slate-500 hover:text-slate-800">
                        <X size={18} />
                    </button>
                </div>

                <div className="flex-1 min-h-0 flex">
                    <div className="w-2/5 border-r border-slate-200 flex flex-col min-h-0">
                        <div role="tablist" className="flex border-b border-slate-200">
                            {(['open', 'decided'] as const).map(t => (
                                <button
                                    key={t}
                                    role="tab"
                                    aria-selected={tab === t}
                                    onClick={() => setTab(t)}
                                    className={clsx('flex-1 px-3 py-2 text-sm', tab === t ? 'border-b-2 border-brand-teal font-medium' : 'text-slate-500')}
                                >
                                    {t === 'open' ? 'To review' : 'Decided'}
                                </button>
                            ))}
                        </div>
                        <div className="flex gap-2 px-3 py-2 border-b border-slate-200 text-xs">
                            <select aria-label="Filter by document" value={fDoc} onChange={e => setFDoc(e.target.value)} className="min-w-0 flex-1 border border-slate-300 rounded px-1 py-1">
                                <option value="">All documents</option>
                                {options(p => p.doc_id).map(v => <option key={v} value={v}>{v}</option>)}
                            </select>
                            <select aria-label="Filter by kind" value={fKind} onChange={e => setFKind(e.target.value)} className="min-w-0 flex-1 border border-slate-300 rounded px-1 py-1">
                                <option value="">All kinds</option>
                                {options(kindLabel).map(v => <option key={v} value={v}>{v}</option>)}
                            </select>
                            <select aria-label="Filter by repository" value={fRepo} onChange={e => setFRepo(e.target.value)} className="min-w-0 flex-1 border border-slate-300 rounded px-1 py-1">
                                <option value="">All repositories</option>
                                {options(p => p.repo).map(v => <option key={v} value={v}>{v}</option>)}
                            </select>
                        </div>
                        <div className="flex-1 min-h-0 overflow-y-auto" data-testid="queue">
                            {loadError && (
                                <div className="m-3 flex items-center gap-2 text-sm text-red-800 bg-red-50 border border-red-200 rounded-md px-3 py-2" role="alert">
                                    <AlertTriangle size={14} /> {loadError}
                                </div>
                            )}
                            {!loadError && list === null && (
                                <p className="p-3 flex items-center gap-2 text-sm text-slate-500"><Loader2 size={14} className="animate-spin" /> Loading</p>
                            )}
                            {!loadError && list !== null && filtered.length === 0 && (
                                <p className="p-3 text-sm text-slate-500">{tab === 'open' ? 'Nothing to review.' : 'Nothing decided yet.'}</p>
                            )}
                            {filtered.map(p => (
                                <button
                                    key={keyOf(p)}
                                    type="button"
                                    data-testid="queue-row"
                                    aria-current={keyOf(p) === selected}
                                    onClick={() => setSelected(keyOf(p))}
                                    className={clsx('block w-full text-left px-3 py-2 border-b border-slate-100 hover:bg-slate-50',
                                        keyOf(p) === selected && 'bg-slate-100')}
                                >
                                    <div className="text-xs font-medium text-slate-600">
                                        {kindLabel(p)}
                                        {tab === 'decided' && p.latest && (
                                            <span className="ml-2 text-slate-800">
                                                {p.latest.status}{p.latest.chosen_type ? ` as ${p.latest.chosen_type}` : ''}
                                            </span>
                                        )}
                                    </div>
                                    <div className="text-sm truncate">{p.text}</div>
                                    <div className="text-xs text-slate-500 truncate">{span(p)}</div>
                                </button>
                            ))}
                        </div>
                    </div>

                    <div className="flex-1 min-w-0 overflow-y-auto p-5 space-y-4">
                        {!piece && <p className="text-sm text-slate-500">Select a piece.</p>}
                        {piece && (
                            <>
                                {piece.source_changed && (
                                    <div data-testid="source-changed" className="text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-md px-3 py-2" role="status">
                                        The source changed since this piece was found.
                                    </div>
                                )}
                                <div>
                                    <div className="text-xs font-medium text-slate-600">{kindLabel(piece)}</div>
                                    <blockquote data-testid="piece-text" className="mt-1 text-base border-l-4 border-slate-300 pl-3">{piece.text}</blockquote>
                                    <div className="mt-2 text-xs text-slate-600 space-y-0.5">
                                        <div>Model: {piece.model ?? 'not recorded'}</div>
                                        <div>Prompt version: {piece.prompt_version ?? 'not recorded'}</div>
                                        <div data-testid="containment">{piece.contained ? 'text found in source' : 'text not found in source'}</div>
                                    </div>
                                </div>

                                <div>
                                    <div className="text-xs font-mono text-slate-600 mb-1" data-testid="source-label">
                                        {`${piece.repo}/${piece.path}@${piece.commit}:${piece.lines[0]}-${piece.lines[1]}`}
                                    </div>
                                    <pre className="text-xs border border-slate-200 rounded-md overflow-x-auto">
                                        {(detail?.source_lines ?? []).map(l => (
                                            <div key={l.n} data-testid={l.hit ? 'source-span' : 'source-line'} className={clsx('px-2', l.hit && 'bg-yellow-100')}>
                                                <span className="inline-block w-8 text-slate-400 select-none">{l.n}</span>{l.text}
                                            </div>
                                        ))}
                                    </pre>
                                </div>

                                {isProposedWarning(piece) && (
                                    <div className="flex items-center gap-3 text-sm">
                                        <label htmlFor="warning-type" className="font-medium">Type</label>
                                        <select
                                            id="warning-type"
                                            data-testid="warning-type"
                                            value={chosen}
                                            onChange={e => setChosen(e.target.value)}
                                            className="border border-slate-300 rounded-md px-2 py-1.5"
                                        >
                                            {WARNING_TYPES.map(t => <option key={t} value={t}>{t}</option>)}
                                        </select>
                                        <span className="text-slate-600">Suggested: {piece.suggested_type ?? 'none'}</span>
                                    </div>
                                )}

                                <div className="flex items-center gap-3 text-sm">
                                    <label htmlFor="verdict-note" className="font-medium">Reason</label>
                                    <input
                                        id="verdict-note"
                                        type="text"
                                        maxLength={500}
                                        value={note}
                                        onChange={e => setNote(e.target.value)}
                                        placeholder="optional, one line"
                                        className="flex-1 border border-slate-300 rounded-md px-2 py-1.5"
                                    />
                                </div>

                                {whyNot && (
                                    <div className="text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-md px-3 py-2" role="status" data-testid="verdict-disabled-why">{whyNot}</div>
                                )}
                                <div className="flex items-center gap-2">
                                    <button
                                        data-testid="verdict-approve"
                                        disabled={lock || !!approveWhyNot}
                                        title={approveWhyNot ?? undefined}
                                        onClick={() => void send('approved')}
                                        className="flex items-center gap-2 px-3 py-1.5 text-sm rounded-md bg-brand-teal text-white hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed"
                                    >
                                        {busy ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                                        Approve
                                    </button>
                                    <button
                                        data-testid="verdict-reject"
                                        disabled={lock}
                                        title={whyNot ?? undefined}
                                        onClick={() => void send('rejected')}
                                        className="px-3 py-1.5 text-sm rounded-md border border-slate-300 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed"
                                    >
                                        Reject
                                    </button>
                                    {decided && (
                                        <button
                                            data-testid="verdict-withdraw"
                                            disabled={lock}
                                            title={whyNot ?? undefined}
                                            onClick={() => void send('unreviewed')}
                                            className="flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md border border-slate-300 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed"
                                        >
                                            <Undo2 size={14} /> Withdraw
                                        </button>
                                    )}
                                </div>
                                {error && <div data-testid="verdict-error" role="alert" className="text-sm text-red-800">{error}</div>}

                                <div>
                                    <h3 className="text-sm font-medium mb-1">History</h3>
                                    <ul data-testid="verdict-history" className="text-sm space-y-1">
                                        {[...(detail?.history ?? [])].reverse().map(h => <li key={h.seq}>{historyLine(h)}</li>)}
                                    </ul>
                                    {!detail?.history.length && <p className="text-sm text-slate-500">No verdicts yet.</p>}
                                </div>
                            </>
                        )}
                        {!piece && error && <div data-testid="verdict-error" role="alert" className="text-sm text-red-800">{error}</div>}
                    </div>
                </div>
            </div>
        </div>
    );
};
