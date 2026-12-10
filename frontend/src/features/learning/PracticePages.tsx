import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { Markdown } from '@/components/Markdown';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { formatDateTime, formatScore, pluralize } from '@/lib/format';
import type { PaperQuestion, ResponsePayload } from '@/lib/types';
import { ResponseInput } from '@/features/console/inputs/ResponseInput';
import '@/features/console/console.css';
import { useLoad } from '@/features/student/hooks';
import { CLASS_LABEL, learningApi, type Feedback, type PracticeQuestion, type PracticeSession } from './api';
import { FORMATIVE_NOTE, LearnNav, Passage } from './common';
import './learning.css';

/* ------------------------------------------------------------------ list */

export function PracticeListPage() {
  const navigate = useNavigate();
  const list = useLoad((s) => learningApi.practiceList(s), []);
  const topics = useLoad((s) => learningApi.topics(s), []);
  const [count, setCount] = useState(10);
  const [topic, setTopic] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = topic ? { topics: [topic], count } : { count };
      const session = await learningApi.practiceCreate(body);
      navigate(`/learning/practice/${session.id}`);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };

  const rows = list.data?.results ?? [];
  return (
    <div className="lrn-page">
      <PageHeader title="Practice" description={FORMATIVE_NOTE} />
      <LearnNav />

      <form className="lrn-start" onSubmit={start} aria-labelledby="start-h">
        <h2 id="start-h">Start a new session</h2>
        <div className="lrn-start-row">
          <label>Questions
            <input className="input" type="number" min={1} max={30} value={count}
              onChange={(e) => setCount(Math.max(1, Math.min(30, Number(e.target.value) || 1)))} />
          </label>
          <label>Draw from
            <select className="select" value={topic} onChange={(e) => setTopic(e.target.value)}>
              <option value="">All open mistakes</option>
              {(topics.data?.topics ?? []).filter((t) => t.topic !== '(untagged)').map((t) => (
                <option key={t.topic} value={t.topic}>{t.topic} ({t.open_entries} open)</option>
              ))}
            </select>
          </label>
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Starting…' : 'Start practice'}</button>
        </div>
        <p className="lrn-dim">Up to 30 questions, taken only from questions already released to you. To choose particular questions, select them in the <Link to="/learning">notebook</Link>.</p>
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </form>

      <h2 className="lrn-h2">Your sessions</h2>
      {list.loading && !list.data && <Loading label="Loading sessions…" />}
      {list.message && <ErrorNotice message={list.message} onRetry={list.reload} />}
      {list.data && rows.length === 0 && (
        <EmptyState title="No practice sessions yet">
          Collect mistakes in your <Link to="/learning">notebook</Link>, then start a session above.
        </EmptyState>
      )}
      {rows.length > 0 && (
        <ul className="lrn-list">
          {rows.map((r) => (
            <li key={r.id} className="lrn-entry lrn-session">
              <div>
                <Link to={`/learning/practice/${r.id}`} className="lrn-title">{r.title}</Link>
                <div className="lrn-entry-meta">
                  <span>{formatDateTime(r.created_at)}</span>
                  <span>{r.answered} of {pluralize(r.questions, 'question')} answered</span>
                </div>
              </div>
              <div className="lrn-session-side">
                <progress className="lrn-progress" max={r.questions || 1} value={r.answered} aria-label={`${r.answered} of ${r.questions} answered`} />
                <span className={`tag ${r.completed_at ? 'tag-success' : ''}`}>{r.completed_at ? 'Finished' : 'In progress'}</span>
                <Link className="btn btn-sm" to={`/learning/practice/${r.id}`}>{r.completed_at ? 'Review' : 'Continue'}<span className="sr-only"> {r.title}</span></Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/* --------------------------------------------------------------- session */

function toPaperQuestion(q: PracticeQuestion): PaperQuestion {
  return {
    key: q.ref, number: q.number, type: q.type!, content_md: q.content_md ?? '',
    definition: q.definition ?? ({} as PaperQuestion['definition']), marking_summary: q.marking_summary ?? '',
    max_score: '', group_id: null, section_id: '', subsection_id: null,
  };
}

function FeedbackPanel({ fb, changed }: { fb: Feedback; changed: boolean }) {
  const tone = fb.classification === 'correct' ? 'notice-success' : fb.classification === 'partial' ? 'notice-warning' : 'notice-danger';
  return (
    <div className="lrn-feedback" role="status" aria-live="polite">
      <div className={`notice ${tone}`}>
        <strong>{CLASS_LABEL[fb.classification] ?? fb.classification}</strong>
        {' · '}{formatScore(fb.score_display)} of {formatScore(fb.max_score_display)}
        <span className="lrn-dim"> · {pluralize(fb.tries, 'try', 'tries')}</span>
        {changed && <div className="lrn-dim">Your answer has changed since this check. Check it again to see new feedback.</div>}
      </div>
      {fb.explanation && <p className="lrn-explain">{fb.explanation}</p>}
      <dl className="lrn-answers"><div><dt>Correct answer</dt><dd>{fb.correct_answer || '—'}</dd></div></dl>
      {fb.solution_md && (
        <div className="lrn-solution">
          <div className="lrn-label">Solution</div>
          <Markdown source={fb.solution_md} className="lrn-exam" />
        </div>
      )}
    </div>
  );
}

function Summary({ session, onOpen }: { session: PracticeSession; onOpen: (i: number) => void }) {
  const qs = session.questions;
  const answered = qs.filter((q) => q.feedback);
  const correct = answered.filter((q) => q.feedback!.classification === 'correct').length;
  return (
    <section aria-labelledby="sum-h" className="lrn-summary">
      <h2 id="sum-h">Summary</h2>
      <p>
        {answered.length} of {pluralize(qs.length, 'question')} answered; {correct} marked correct on the latest check.
        Counts are for your own revision only.
      </p>
      <div className="table-wrap">
        <table className="table">
          <caption className="sr-only">Practice results by question</caption>
          <thead><tr><th scope="col">Question</th><th scope="col">Latest result</th><th scope="col" className="num">Tries</th></tr></thead>
          <tbody>
            {qs.map((q, i) => (
              <tr key={q.ref}>
                <th scope="row" className="stu-plain-th">
                  <button type="button" className="lrn-link" onClick={() => onOpen(i)}>{q.number}<span className="sr-only">, open question</span></button>
                </th>
                <td>{q.unavailable ? 'No longer available' : q.feedback ? `${CLASS_LABEL[q.feedback.classification] ?? q.feedback.classification} (${formatScore(q.feedback.score_display)}/${formatScore(q.feedback.max_score_display)})` : 'Not answered'}</td>
                <td className="num">{q.feedback?.tries ?? 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="lrn-actions">
        <Link className="btn btn-primary" to="/learning/practice">Back to practice</Link>
        <Link className="btn" to="/learning">Notebook</Link>
      </p>
    </section>
  );
}

export function PracticeSessionPage() {
  const { sessionId = '' } = useParams();
  const { data, loading, message, reload } = useLoad((s) => learningApi.practice(sessionId, s), [sessionId]);
  const [session, setSession] = useState<PracticeSession | null>(null);
  const [index, setIndex] = useState(0);
  const [drafts, setDrafts] = useState<Record<string, ResponsePayload>>({});
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<'question' | 'summary'>('question');

  useEffect(() => {
    if (!data) return;
    setSession(data);
    setView(data.completed_at ? 'summary' : 'question');
    const d: Record<string, ResponsePayload> = {};
    data.questions.forEach((q) => { if (q.feedback) d[q.ref] = q.feedback.payload; });
    setDrafts(d);
    const firstOpen = data.questions.findIndex((q) => !q.feedback && !q.unavailable);
    setIndex(firstOpen >= 0 ? firstOpen : 0);
  }, [data]);

  const q = session?.questions[index];
  const paperQ = useMemo(() => (q && !q.unavailable ? toPaperQuestion(q) : null), [q]);

  if (loading && !session) return <div className="lrn-page"><Loading label="Loading practice session…" /></div>;
  if (message && !session) return <div className="lrn-page"><ErrorNotice message={message} onRetry={reload} /></div>;
  if (!session || !q) return null;

  const payload = drafts[q.ref] ?? null;
  const fb = q.feedback ?? null;
  const changed = !!fb && JSON.stringify(fb.payload) !== JSON.stringify(payload);
  const finished = !!session.completed_at;

  const check = async () => {
    setChecking(true);
    setError(null);
    try {
      const result = await learningApi.answer(session.id, q.ref, payload);
      setSession((s) => s && { ...s, questions: s.questions.map((x) => (x.ref === q.ref ? { ...x, feedback: result } : x)) });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setChecking(false);
    }
  };

  const finish = async () => {
    setError(null);
    try {
      const done = await learningApi.complete(session.id);
      setSession((s) => s && { ...s, completed_at: done.completed_at });
      setView('summary');
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const unanswered = session.questions.filter((x) => !x.feedback && !x.unavailable).length;

  return (
    <div className="lrn-page lrn-session-page">
      <PageHeader
        back={<Link to="/learning/practice">← All practice sessions</Link>}
        title={session.title}
        description={session.formative_note || FORMATIVE_NOTE}
        actions={
          view === 'summary'
            ? <button type="button" className="btn" onClick={() => setView('question')}>Back to questions</button>
            : <button type="button" className="btn" onClick={() => setView('summary')}>{finished ? 'Summary' : 'Finish…'}</button>
        }
      />

      <nav aria-label="Questions in this session" className="lrn-qnav">
        {session.questions.map((x, i) => (
          <button key={x.ref} type="button" className="lrn-qbtn"
            aria-current={view === 'question' && i === index ? 'true' : undefined}
            data-state={x.unavailable ? 'na' : x.feedback ? x.feedback.classification : 'open'}
            onClick={() => { setIndex(i); setView('question'); setError(null); }}>
            <span className="sr-only">Question </span>{x.number}
            <span className="sr-only">{x.unavailable ? ', unavailable' : x.feedback ? `, ${CLASS_LABEL[x.feedback.classification] ?? x.feedback.classification}` : ', not answered'}</span>
          </button>
        ))}
      </nav>

      {error && <div className="notice notice-danger" role="alert">{error}</div>}

      {view === 'summary' ? (
        <>
          {!finished && (
            <div className="notice notice-info lrn-finish">
              {unanswered > 0 ? `${pluralize(unanswered, 'question')} not answered yet. ` : 'All questions answered. '}
              Finishing closes the session summary; you can still reopen it to review.
              <div className="lrn-actions"><button type="button" className="btn btn-primary" onClick={finish}>Finish session</button></div>
            </div>
          )}
          <Summary session={session} onOpen={(i) => { setIndex(i); setView('question'); }} />
        </>
      ) : q.unavailable ? (
        <div className="notice notice-warning">Question {q.number} is no longer available for practice (its answers may have been withdrawn).</div>
      ) : (
        <article className="lrn-question" aria-label={`Question ${q.number}`}>
          <div className="lrn-dim">Question {q.number} of {session.questions.length} · from {q.exam_title}</div>
          <Passage group={q.group} />
          <Markdown source={q.content_md} className="lrn-exam" />
          {q.marking_summary && <p className="lrn-dim">{q.marking_summary}</p>}
          {paperQ && (
            <div className="lrn-input">
              <ResponseInput question={paperQ} payload={payload} disabled={checking}
                onChange={(p) => setDrafts((d) => ({ ...d, [q.ref]: p }))} />
            </div>
          )}
          <div className="lrn-actions">
            <button type="button" className="btn btn-primary" onClick={check} disabled={checking || payload == null}>
              {checking ? 'Checking…' : fb ? 'Check again' : 'Check answer'}
            </button>
            <button type="button" className="btn" disabled={index === 0} onClick={() => { setIndex(index - 1); setError(null); }}>Previous</button>
            {index < session.questions.length - 1
              ? <button type="button" className="btn" onClick={() => { setIndex(index + 1); setError(null); }}>Next</button>
              : <button type="button" className="btn" onClick={() => setView('summary')}>{finished ? 'Summary' : 'Finish…'}</button>}
          </div>
          {payload == null && !fb && <p className="lrn-dim">Give an answer to enable checking. Retries are allowed.</p>}
          {fb && <FeedbackPanel fb={fb} changed={changed} />}
        </article>
      )}
    </div>
  );
}
