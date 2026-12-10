/** Settings sections added in V2: attempts, sections, timers, section choice, fullscreen. */
import { useState } from 'react';
import { Checkbox, SelectField, TextField } from '@/components/ui';
import type { ExamPolicies, TimingMode, Tree } from '../types';
import { DEFAULT_ATTEMPTS, DEFAULT_SECTIONS, attemptMode, carryForwardBlocked, parseMilestones, type AttemptMode } from './policySupport';

type Setter = (policies: ExamPolicies) => void;

export function AttemptsSection({ policies, onChange, timing }: { policies: ExamPolicies; onChange: Setter; timing: TimingMode }) {
  const a = { ...DEFAULT_ATTEMPTS, ...(policies.attempts ?? {}) };
  const mode = attemptMode(a.max_attempts);
  const set = (patch: Partial<typeof a>) => onChange({ ...policies, attempts: { ...a, ...patch } });
  const setMode = (m: AttemptMode) => set({ max_attempts: m === 'one' ? 1 : m === 'unlimited' ? null : Math.max(2, a.max_attempts ?? 2) });
  return (
    <>
      <legend className="mb-2 text-lg font-semibold">Attempts and retakes</legend>
      <div className="grid gap-3 sm:grid-cols-2">
        <SelectField label="Attempts per student" value={mode} onChange={(e) => setMode(e.target.value as AttemptMode)}>
          <option value="one">One attempt</option>
          <option value="limited">A limited number</option>
          <option value="unlimited">Unlimited (practice)</option>
        </SelectField>
        {mode === 'limited' && (
          <TextField label="Maximum attempts" type="number" min={2} max={100} value={String(a.max_attempts ?? 2)} onChange={(e) => set({ max_attempts: Math.max(1, Math.trunc(Number(e.target.value)) || 2) })} />
        )}
        {mode !== 'one' && (
          <>
            <SelectField
              label="Which attempt counts for ranking"
              value={a.ranking}
              hint="Used for ranks and cohort statistics only. It never changes who may start another attempt."
              onChange={(e) => set({ ranking: e.target.value as typeof a.ranking })}
            >
              <option value="first">The first submitted attempt</option>
              <option value="latest">The latest submitted attempt</option>
              <option value="highest">The highest scoring attempt</option>
            </SelectField>
            <TextField label="Wait between attempts (minutes)" type="number" min={0} max={100000} hint="Counted from the moment the previous attempt was submitted. 0 means no wait." value={String(a.cooldown_minutes)} onChange={(e) => set({ cooldown_minutes: Math.max(0, Math.trunc(Number(e.target.value)) || 0) })} />
          </>
        )}
      </div>
      {mode === 'unlimited' && <p className="text-xs text-mute">Unlimited attempts on an <em>untimed</em> examination count as practice: students can keep retaking it even after answers are released. A timed one cannot be retaken once answers are released.</p>}
      {mode !== 'one' && timing === 'global' && (
        <p className="notice notice-warning">With a synchronised start a retake is only possible during the late-entry period, so most students will not be able to use extra attempts. Consider window or individual timing.</p>
      )}
      {mode !== 'one' && <p className="text-xs text-mute">Every retake gets a new random draw of pooled questions and a new shuffle.</p>}
    </>
  );
}

export function SectionsSection({
  policies, onChange, timing, sectional,
}: { policies: ExamPolicies; onChange: Setter; timing: TimingMode; sectional: boolean }) {
  const s = { ...DEFAULT_SECTIONS, ...(policies.sections ?? {}) };
  const blocked = carryForwardBlocked(timing, sectional);
  const set = (patch: Partial<typeof s>) => onChange({ ...policies, sections: { ...s, ...patch } });
  const [text, setText] = useState((policies.warnings.milestones_minutes ?? []).join(', '));
  const parsed = parseMilestones(text);
  return (
    <>
      <legend className="mb-2 text-lg font-semibold">Sections, timers and warnings</legend>
      <Checkbox
        label="Students may finish a section early"
        hint={sectional ? 'Off: a section stays open until its time ends. Sequential examinations need this on.' : 'Only relevant when sections are taken in order or have their own time.'}
        checked={s.early_finish}
        onChange={(v) => set({ early_finish: v })}
      />
      <SelectField
        label="Unused section time"
        value={blocked ? 'forfeit' : s.unused_time}
        disabled={Boolean(blocked) && s.unused_time === 'forfeit'}
        hint={blocked ?? (s.unused_time === 'carry_forward' ? 'Finishing early opens the next section immediately and adds the unused time to it. The overall deadline does not move.' : 'Unused time is lost when a section is finished early.')}
        onChange={(e) => set({ unused_time: e.target.value as typeof s.unused_time })}
      >
        <option value="forfeit">Forfeited</option>
        <option value="carry_forward" disabled={Boolean(blocked)}>Carried forward to the next section</option>
      </SelectField>
      {blocked && s.unused_time === 'carry_forward' && (
        <p className="notice notice-danger">Carry-forward is saved but will be rejected for this timing. {blocked}</p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          label="Extra “time left” warnings (minutes)"
          value={text}
          error={parsed.error ?? undefined}
          hint="For example 30, 10. Added to the halfway and final warnings above."
          onChange={(e) => {
            setText(e.target.value);
            const p = parseMilestones(e.target.value);
            if (!p.error) onChange({ ...policies, warnings: { ...policies.warnings, milestones_minutes: p.value } });
          }}
        />
        <TextField
          label="Default time per question (seconds)"
          type="number"
          min={5}
          max={7200}
          value={policies.question_timer_seconds ? String(policies.question_timer_seconds) : ''}
          hint="Optional. Locks each question when its time runs out. Sections can override or cancel it."
          onChange={(e) => onChange({ ...policies, question_timer_seconds: e.target.value === '' ? null : Math.trunc(Number(e.target.value)) })}
        />
      </div>
    </>
  );
}

export function ChoiceSection({ policies, tree, onChange }: { policies: ExamPolicies; tree: Tree | null; onChange: Setter }) {
  const choice = policies.section_choice ?? null;
  const sections = tree?.sections ?? [];
  const on = Boolean(choice);
  const toggle = (id: string, v: boolean) => {
    if (!choice) return;
    const ids = v ? [...new Set([...choice.section_ids, id])] : choice.section_ids.filter((x) => x !== id);
    onChange({ ...policies, section_choice: { ...choice, section_ids: ids } });
  };
  return (
    <>
      <legend className="mb-2 text-lg font-semibold">Section choice</legend>
      <Checkbox
        label="Students choose which sections to attempt"
        hint="They must pick exactly the number below from the ticked sections. The choice is final once made, and the other sections are removed from their paper."
        checked={on}
        disabled={sections.length < 2}
        onChange={(v) => onChange({ ...policies, section_choice: v ? { choose: Math.max(1, sections.length - 1), section_ids: sections.map((s) => s.id) } : null })}
      />
      {sections.length < 2 && <p className="text-xs text-mute">Add at least two sections in the paper builder to offer a choice.</p>}
      {choice && (
        <div className="grid gap-2">
          <TextField label="Sections each student must choose" type="number" className="w-48" min={1} max={Math.max(1, choice.section_ids.length)} value={String(choice.choose)} onChange={(e) => onChange({ ...policies, section_choice: { ...choice, choose: Math.max(1, Math.trunc(Number(e.target.value)) || 1) } })} />
          <fieldset className="grid gap-1 border-0 p-0">
            <legend className="field-label mb-1">Sections on offer</legend>
            {sections.map((s) => <Checkbox key={s.id} label={s.title || 'Untitled section'} checked={choice.section_ids.includes(s.id)} onChange={(v) => toggle(s.id, v)} />)}
          </fieldset>
          {choice.choose > choice.section_ids.length && <p className="notice notice-danger">You ask students to choose {choice.choose} but only {choice.section_ids.length} section{choice.section_ids.length === 1 ? ' is' : 's are'} on offer.</p>}
          <p className="text-xs text-mute">Choose sections with equal maximum marks; otherwise students could pick an easier or higher-scoring set. The Summary warns when they differ.</p>
        </div>
      )}
    </>
  );
}

export function FullscreenField({ policies, onChange }: { policies: ExamPolicies; onChange: Setter }) {
  return (
    <SelectField
      label="Full screen"
      className="max-w-sm"
      value={policies.integrity.fullscreen ?? 'off'}
      hint="Leaving full screen is only recorded as an event for review. Nobody is locked in or blocked, and a student who cannot use full screen can still sit the exam."
      onChange={(e) => onChange({ ...policies, integrity: { ...policies.integrity, fullscreen: e.target.value as 'off' | 'prompt' | 'required' } })}
    >
      <option value="off">Not requested</option>
      <option value="prompt">Suggest full screen</option>
      <option value="required">Expect full screen (log exits)</option>
    </SelectField>
  );
}
