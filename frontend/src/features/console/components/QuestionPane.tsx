import { useEffect, useRef } from 'react';
import { Markdown } from '@/components/Markdown';
import type { PaperQuestion } from '@/lib/types';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import type { ConsoleController } from '../hooks/useConsole';
import { ResponseInput } from '../inputs/ResponseInput';
import { selectionLimits } from '../inputs/ChoiceInput';
import { QuestionTimer } from './QuestionTimer';

const HINTS: Record<PaperQuestion['type'], string> = {
  mcq: 'Choose one option.',
  msq: 'Choose all correct options (one or more).',
  true_false: 'Choose True or False.',
  numerical: 'Type a number.',
  text: 'Type a short answer.',
  matching: 'Match every item on the left with one on the right.',
  ordering: 'Arrange the items in the correct order.',
  multi_numerical: 'Type a number in each field.',
};

function hintFor(q: PaperQuestion): string {
  if (q.type !== 'msq') return HINTS[q.type];
  const { min, max } = selectionLimits(q);
  if (max !== null && min !== null) return `Choose between ${min} and ${max} options.`;
  if (max !== null) return `Choose at most ${max} ${max === 1 ? 'option' : 'options'}.`;
  if (min !== null) return `Choose at least ${min} ${min === 1 ? 'option' : 'options'}.`;
  return HINTS.msq;
}

export function QuestionPane({ c }: { c: ConsoleController }) {
  const q = c.currentQuestion!;
  const group = q.group_id ? c.paper!.groups[q.group_id] : null;
  const resp = c.responseOf(q.key);
  const lock = c.lockOf(q.key);
  const disabled = !!lock;
  const scrollRef = useRef<HTMLDivElement>(null);

  // A new question starts at the top of its own scroll area.
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: 0 });
  }, [q.key]);

  const question = (
    <>
      {lock && lock.reason !== 'paused' && (
        <p className={`cbt-lockednote ${lock.reason === 'limit' ? 'is-limit' : ''}`} role="note">
          {lock.message}
        </p>
      )}
      <div className="cbt-stem">
        <Markdown source={q.content_md} />
      </div>
      <ResponseInput
        key={`${q.key}:${c.clearNonce[q.key] ?? 0}`}
        question={q}
        payload={resp.payload}
        disabled={disabled}
        onChange={(payload, debounce) => c.queue.edit(q.key, { payload }, { debounceMs: debounce })}
      />
    </>
  );

  return (
    <div className="cbt-qwrap" key={q.key}>
      <div className="cbt-qhead">
        <h2 id="cbt-qtitle">Question {q.number}</h2>
        <span className="cbt-qmark">
          Marks: <strong>{q.marking_summary}</strong>
        </span>
        <QuestionTimer c={c} qkey={q.key} />
        <span className="cbt-qtype">
          {QUESTION_TYPE_LABELS[q.type]} — {hintFor(q)}
        </span>
      </div>
      {group ? (
        <div className="cbt-split">
          <section className="cbt-passage" aria-label="Passage" tabIndex={0}>
            {group.title && <h3>{group.title}</h3>}
            <Markdown source={group.content_md} />
          </section>
          <section aria-labelledby="cbt-qtitle" ref={scrollRef as React.RefObject<HTMLElement>} tabIndex={0}>
            {question}
          </section>
        </div>
      ) : (
        <div className="cbt-qbody" ref={scrollRef} aria-labelledby="cbt-qtitle" role="region" tabIndex={0}>
          {question}
        </div>
      )}
    </div>
  );
}
