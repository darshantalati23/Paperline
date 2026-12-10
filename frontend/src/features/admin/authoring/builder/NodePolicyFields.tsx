/** Editable node policy defaults: every row is either "inherit" or an explicit override. */
import { useId } from 'react';
import type { FieldKey, NodeForm } from './policies';

type Errors = Partial<Record<FieldKey, string>>;

function Row({ label, help, error, children, id }: { label: string; help?: React.ReactNode; error?: string; children: React.ReactNode; id: string }) {
  return (
    <div className="grid gap-1 border-t border-line py-2 sm:grid-cols-[170px_minmax(0,1fr)] sm:gap-3">
      <label htmlFor={id} className="pt-1 text-sm font-medium">{label}</label>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">{children}</div>
        {help && <p className="mt-1 text-xs text-mute">{help}</p>}
        {error && <p className="mt-1 text-xs text-danger" role="alert">{error}</p>}
      </div>
    </div>
  );
}

const sel = 'select !h-8 !w-auto max-w-full !text-sm';

export function NodePolicyFields({
  form, onChange, errors, parentLabel, isSection,
}: { form: NodeForm; onChange: (patch: Partial<NodeForm>) => void; errors: Errors; parentLabel: string; isSection: boolean }) {
  const uid = useId();
  const id = (k: string) => `${uid}-${k}`;
  const inherit = `Inherit from ${parentLabel}`;
  return (
    <fieldset className="m-0 border-0 p-0">
      <legend className="mb-1 text-sm font-semibold">Policies for the questions in this part</legend>
      <p className="mb-1 text-xs text-mute">
        Leave a row on <em>{inherit}</em> to use the examination&rsquo;s setting. Only the rows you override are stored.
      </p>
      {errors.general && <p className="notice notice-danger mb-2" role="alert">{errors.general}</p>}

      <Row id={id('shuffle')} label="Question order" error={errors.shuffle}>
        <select id={id('shuffle')} className={sel} value={form.shuffle} onChange={(e) => onChange({ shuffle: e.target.value as NodeForm['shuffle'] })}>
          <option value="inherit">{inherit}</option>
          <option value="on">Shuffle questions</option>
          <option value="off">Keep authored order</option>
        </select>
      </Row>

      <Row
        id={id('nav')}
        label="Navigation"
        error={errors.navigation}
        help={{ inherit: '', free: 'Any question, in any order.', sequential: 'No skipping ahead: one question beyond the furthest reached may be entered. Revisits are allowed.', forward_only: 'Questions before the furthest reached inside this part are locked.' }[form.navigation]}
      >
        <select id={id('nav')} className={sel} value={form.navigation} onChange={(e) => onChange({ navigation: e.target.value as NodeForm['navigation'] })}>
          <option value="inherit">{inherit}</option>
          <option value="free">Free</option>
          <option value="sequential">Sequential (no skipping ahead)</option>
          <option value="forward_only">Forward only (no going back)</option>
        </select>
      </Row>

      <Row id={id('ro')} label="Revisiting" error={errors.read_only_revisit} help={form.readOnly === 'on' ? 'After leaving a question it can be read but not changed.' : undefined}>
        <select id={id('ro')} className={sel} value={form.readOnly} onChange={(e) => onChange({ readOnly: e.target.value as NodeForm['readOnly'] })}>
          <option value="inherit">{inherit}</option>
          <option value="on">Read-only after leaving</option>
          <option value="off">Answers stay editable</option>
        </select>
      </Row>

      <Row
        id={id('timer')}
        label="Time per question"
        error={errors.question_timer_seconds}
        help="A per-question timer locks the question when it runs out. It is measured from the moment the student opens it."
      >
        <select id={id('timer')} className={sel} value={form.timer} onChange={(e) => onChange({ timer: e.target.value as NodeForm['timer'] })}>
          <option value="inherit">{inherit}</option>
          <option value="none">No timer here</option>
          <option value="set">Set a timer</option>
        </select>
        {form.timer === 'set' && (
          <span className="inline-flex items-center gap-1 text-sm">
            <input aria-label="Seconds per question" type="number" min={5} max={7200} className="input !h-8 !w-24" value={form.timerSeconds} onChange={(e) => onChange({ timerSeconds: e.target.value })} /> seconds
          </span>
        )}
      </Row>

      <Row
        id={id('limit')}
        label="Answer limit"
        error={errors.response_limit}
        help={form.limitOn ? (form.limitMode === 'limit'
          ? <>Students may answer <strong>at most {form.limitCount || 'N'}</strong> questions in this part; the next answer is refused. Marks count for the answered ones.</>
          : <>Students may answer <strong>every</strong> question; only the <strong>best {form.limitCount || 'N'}</strong> scores count. Maximum marks are capped to the {form.limitCount || 'N'} largest questions.</>) : 'Optional. Use it for "attempt any 5 of 8" sections.'}
      >
        <label className="inline-flex items-center gap-1 text-sm"><input id={id('limit')} type="checkbox" checked={form.limitOn} onChange={(e) => onChange({ limitOn: e.target.checked })} /> Limit answers</label>
        {form.limitOn && (
          <>
            <input aria-label="Count" type="number" min={1} max={1000} className="input !h-8 !w-20" value={form.limitCount} onChange={(e) => onChange({ limitCount: e.target.value })} />
            <select aria-label="Limit mode" className={sel} value={form.limitMode} onChange={(e) => onChange({ limitMode: e.target.value as NodeForm['limitMode'] })}>
              <option value="limit">Limit: answer at most N</option>
              <option value="best_of">Best of N: all answered, best N count</option>
            </select>
          </>
        )}
      </Row>

      <Row
        id={id('pool')}
        label="Question pool"
        error={errors.pool}
        help={form.poolOn ? (
          <>
            Each student gets <strong>{form.poolDraw || 'N'}</strong> of the questions placed {isSection ? 'directly in this section (not its subsections)' : 'in this subsection'}, drawn at random but fixed for that attempt.
            Pinned questions are always included; questions sharing a variant key are alternatives (one is delivered); a passage moves as a block.
            <strong> Fairness:</strong> drawable questions need equal maximum marks (and equal passage sizes), otherwise students would sit papers worth different totals. The Summary checks this.
          </>
        ) : 'Optional. Deliver a random subset so neighbours see different papers.'}
      >
        <label className="inline-flex items-center gap-1 text-sm"><input id={id('pool')} type="checkbox" checked={form.poolOn} onChange={(e) => onChange({ poolOn: e.target.checked })} /> Draw from a pool</label>
        {form.poolOn && (
          <span className="inline-flex items-center gap-1 text-sm">
            draw <input aria-label="Questions to draw" type="number" min={1} max={1000} className="input !h-8 !w-20" value={form.poolDraw} onChange={(e) => onChange({ poolDraw: e.target.value })} /> questions
          </span>
        )}
      </Row>
    </fieldset>
  );
}
