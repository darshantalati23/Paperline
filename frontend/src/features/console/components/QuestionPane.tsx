import { useEffect, useRef } from 'react';
import { Markdown } from '@/components/Markdown';
import type { PaperQuestion } from '@/lib/types';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import type { ConsoleController } from '../hooks/useConsole';
import { ResponseInput } from '../inputs/ResponseInput';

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

export function QuestionPane({ c }: { c: ConsoleController }) {
  const q = c.currentQuestion!;
  const group = q.group_id ? c.paper!.groups[q.group_id] : null;
  const resp = c.responseOf(q.key);
  const locked = resp.locked;
  const scrollRef = useRef<HTMLDivElement>(null);

  // A new question starts at the top of its own scroll area.
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: 0 });
  }, [q.key]);

  const question = (
    <>
      {locked && (
        <p className="cbt-lockednote" role="note">
          This answer has been submitted and is locked. It can no longer be changed.
        </p>
      )}
      <div className="cbt-stem">
        <Markdown source={q.content_md} />
      </div>
      <ResponseInput
        key={`${q.key}:${c.clearNonce[q.key] ?? 0}`}
        question={q}
        payload={resp.payload}
        disabled={locked}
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
        <span className="cbt-qtype">
          {QUESTION_TYPE_LABELS[q.type]} — {HINTS[q.type]}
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
