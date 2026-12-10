/** /admin/exams/:id/settings — details, timing, navigation, shuffling, integrity, warnings. */
import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';
import { ExamTabs } from '../../shared/ExamTabs';
import { Checkbox, ErrorNotice, Loading, SelectField, TextAreaField, TextField } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { examApi } from '../client';
import { MarkdownField } from '../editor/MarkdownField';
import { SaveStatus } from '../editor/common';
import { TIMING_LABELS, describeExtras, describeSchedule, fromLocalInput, toLocalInput, userTimeZone } from '../timing';
import type { Exam, ExamPolicies, TimingMode, Tree } from '../types';
import { AccommodationsPanel } from './AccommodationsPanel';
import { AttemptsSection, ChoiceSection, FullscreenField, SectionsSection } from './PolicySections';
import { DEFAULT_ATTEMPTS, DEFAULT_SECTIONS, liveChoice } from './policySupport';
import { SaveTemplateDialog } from './SaveTemplateDialog';

interface Form {
  title: string;
  description: string;
  instructions_md: string;
  timing_mode: TimingMode;
  duration_min: string;
  opens_at: string;
  closes_at: string;
  late_entry_min: string;
  latest_start_at: string;
  allow_shortened_attempts: boolean;
  sectional_timing: boolean;
  hard_close: boolean;
  policies: ExamPolicies;
}

const toForm = (e: Exam): Form => ({
  title: e.title,
  description: e.description,
  instructions_md: e.instructions_md,
  timing_mode: e.timing_mode,
  duration_min: e.duration_seconds != null ? String(e.duration_seconds / 60) : '',
  opens_at: toLocalInput(e.opens_at),
  closes_at: toLocalInput(e.closes_at),
  late_entry_min: e.late_entry_seconds != null ? String(e.late_entry_seconds / 60) : '',
  latest_start_at: toLocalInput(e.latest_start_at),
  allow_shortened_attempts: e.allow_shortened_attempts,
  sectional_timing: e.sectional_timing,
  hard_close: Boolean(e.hard_close),
  policies: {
    ...e.policies,
    attempts: { ...DEFAULT_ATTEMPTS, ...(e.policies.attempts ?? {}) },
    sections: { ...DEFAULT_SECTIONS, ...(e.policies.sections ?? {}) },
    section_choice: e.policies.section_choice ?? null,
    question_timer_seconds: e.policies.question_timer_seconds ?? null,
  },
});

const minutes = (s: string): number | null => (s.trim() === '' || Number.isNaN(Number(s)) ? null : Math.round(Number(s) * 60));

/** Request body: only the fields that matter for the chosen timing mode are kept. */
function toBody(f: Form, revision: number) {
  const mode = f.timing_mode;
  return {
    title: f.title,
    description: f.description,
    instructions_md: f.instructions_md,
    timing_mode: mode,
    duration_seconds: mode === 'untimed' || f.sectional_timing ? null : minutes(f.duration_min),
    opens_at: fromLocalInput(f.opens_at),
    closes_at: fromLocalInput(f.closes_at),
    hard_close: mode === 'untimed' ? false : f.hard_close,
    late_entry_seconds: mode === 'global' ? minutes(f.late_entry_min) ?? 0 : null,
    latest_start_at: mode === 'individual' ? fromLocalInput(f.latest_start_at) : null,
    allow_shortened_attempts: mode === 'window' ? f.allow_shortened_attempts : false,
    sectional_timing: mode === 'untimed' ? false : f.sectional_timing,
    policies: f.policies,
    base_revision: revision,
  };
}

export default function ExamSettingsPage() {
  const { examId = '' } = useParams();
  const [exam, setExam] = useState<Exam | null>(null);
  const [tree, setTree] = useState<Tree | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [state, setState] = useState<'saved' | 'dirty' | 'saving' | 'error' | 'conflict'>('saved');
  const [message, setMessage] = useState<string | null>(null);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [info, setInfo] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);

  const load = async () => {
    try {
      const [e, t] = await Promise.all([examApi.get(examId), examApi.tree(examId)]);
      setExam(e);
      setTree(t);
      setForm(toForm(e));
      setState('saved');
      setMessage(null);
    } catch (err) {
      setLoadError(errorMessage(err));
    }
  };
  useEffect(() => { void load(); }, [examId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (state !== 'dirty') return;
    const h = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', h);
    return () => window.removeEventListener('beforeunload', h);
  }, [state]);

  const sectionMinutes = useMemo(() => {
    if (!tree) return { total: 0, missing: 0, count: 0 };
    const durations = tree.sections.map((s) => s.duration_seconds ?? 0);
    return { total: durations.reduce((a, b) => a + b, 0) / 60, missing: durations.filter((d) => !d).length, count: durations.length };
  }, [tree]);

  if (loadError) return <div className="p-6"><ErrorNotice message={loadError} onRetry={() => void load()} /></div>;
  if (!exam || !form) return <Loading />;

  const readOnly = exam.status === 'closed';
  const set = (patch: Partial<Form>) => {
    setForm((f) => (f ? { ...f, ...patch } : f));
    setState('dirty');
  };
  const setPolicy = <K extends keyof ExamPolicies>(key: K, patch: Partial<ExamPolicies[K]>) =>
    set({ policies: { ...form.policies, [key]: { ...(form.policies[key] as object), ...patch } } });

  const save = async () => {
    setState('saving');
    setMessage(null);
    try {
      const body = toBody(form, exam.draft_revision);
      body.policies = { ...body.policies, section_choice: liveChoice(body.policies, tree) ?? null };
      const saved = await examApi.patch(examId, body);
      setExam(saved);
      setForm(toForm(saved));
      setState('saved');
    } catch (err) {
      if (err instanceof ApiError && err.code === 'stale_revision') {
        setState('conflict');
        setMessage('This examination was changed in another tab. Reload to see the latest settings; your edits here are not saved.');
      } else {
        setState('error');
        setMessage(errorMessage(err));
      }
    }
  };

  const mode = form.timing_mode;
  const timed = mode !== 'untimed';
  const scheduleExam = {
    timing_mode: mode,
    duration_seconds: minutes(form.duration_min),
    opens_at: fromLocalInput(form.opens_at),
    closes_at: fromLocalInput(form.closes_at),
    late_entry_seconds: minutes(form.late_entry_min),
    latest_start_at: fromLocalInput(form.latest_start_at),
    allow_shortened_attempts: form.allow_shortened_attempts,
    sectional_timing: form.sectional_timing && timed,
  };

  return (
    <div>
      <ExamTabs examId={exam.id} title={exam.title} status={exam.status} />
      <div className="sticky top-0 z-10 border-b border-line bg-paper/95">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-5 py-2">
          <SaveStatus state={state} error={message} onRetry={() => void save()} onReload={() => void load()} />
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="btn" disabled={state !== 'saved'} title={state === 'saved' ? 'Keep this structure and these policies for new examinations' : 'Save the settings first: only saved settings go into a template'} onClick={() => setTemplateOpen(true)}>Save as template…</button>
            <button type="button" className="btn" disabled={state === 'saved' || state === 'saving'} onClick={() => { setForm(toForm(exam)); setState('saved'); setMessage(null); setResetKey((k) => k + 1); }}>Discard changes</button>
            <button type="button" className="btn btn-primary" disabled={readOnly || state === 'saved' || state === 'saving' || state === 'conflict'} onClick={() => void save()}>Save settings</button>
          </div>
        </div>
      </div>
      <main className="mx-auto grid max-w-3xl grid-cols-[minmax(0,1fr)] gap-8 px-5 py-6">
        {readOnly && <p className="notice notice-info">This examination is closed; its settings can no longer be changed.</p>}
        {exam.status === 'published' && (
          <p className="notice notice-info">Changes here apply to the draft. The published version stays as it was until you publish again from the Summary{exam.counts.attempts ? ' (not possible once students have started)' : ''}.</p>
        )}
        {message && state !== 'dirty' && state !== 'saved' && <ErrorNotice message={message} />}
        {info && <p className="notice notice-success" role="status">{info}</p>}

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <legend className="mb-2 text-lg font-semibold">Details</legend>
          <TextField label="Title" value={form.title} maxLength={200} onChange={(e) => set({ title: e.target.value })} />
          <TextAreaField label="Short description" hint="Shown in the examination catalogue." rows={2} value={form.description} maxLength={5000} onChange={(e) => set({ description: e.target.value })} />
          <MarkdownField label="Instructions" rows={8} hint="Shown to students before they start." value={form.instructions_md} onChange={(v) => set({ instructions_md: v })} />
        </fieldset>

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <legend className="mb-2 text-lg font-semibold">Timing</legend>
          <p className="text-xs text-mute">Times are entered in your timezone ({userTimeZone}) and stored in UTC.</p>
          <SelectField label="Timing mode" value={mode} onChange={(e) => set({ timing_mode: e.target.value as TimingMode, ...(e.target.value === 'untimed' ? { sectional_timing: false } : {}) })}>
            {(Object.keys(TIMING_LABELS) as TimingMode[]).map((m) => <option key={m} value={m}>{TIMING_LABELS[m]}</option>)}
          </SelectField>
          <div className="grid gap-3 sm:grid-cols-2">
            {timed && !form.sectional_timing && (
              <TextField label="Duration (minutes)" type="number" min={1} max={1440} value={form.duration_min} onChange={(e) => set({ duration_min: e.target.value })} />
            )}
            {(mode === 'global' || mode === 'window') && (
              <TextField label="Opens at" type="datetime-local" value={form.opens_at} onChange={(e) => set({ opens_at: e.target.value })} />
            )}
            {mode === 'global' && (
              <TextField label="Late entry allowed for (minutes)" type="number" min={0} hint="0 means nobody can join after the start." value={form.late_entry_min} onChange={(e) => set({ late_entry_min: e.target.value })} />
            )}
            {mode === 'window' && (
              <TextField label="Closes at" type="datetime-local" value={form.closes_at} onChange={(e) => set({ closes_at: e.target.value })} />
            )}
            {mode === 'individual' && (
              <>
                <TextField label="Opens at (optional)" type="datetime-local" value={form.opens_at} onChange={(e) => set({ opens_at: e.target.value })} />
                <TextField label="Latest start" type="datetime-local" value={form.latest_start_at} onChange={(e) => set({ latest_start_at: e.target.value })} />
              </>
            )}
            {mode === 'untimed' && (
              <>
                <TextField label="Available from (optional)" type="datetime-local" value={form.opens_at} onChange={(e) => set({ opens_at: e.target.value })} />
                <TextField label="Available until (optional)" type="datetime-local" value={form.closes_at} onChange={(e) => set({ closes_at: e.target.value })} />
              </>
            )}
          </div>
          {mode === 'window' && (
            <Checkbox label="Allow shortened attempts" hint="Students who start late still get in, with less time, if the window closes before their full duration." checked={form.allow_shortened_attempts} disabled={form.sectional_timing} onChange={(v) => set({ allow_shortened_attempts: v })} />
          )}
          {timed && (
            <Checkbox
              label="Sectional timing"
              hint="Each section has its own fixed time window, taken in order. The total is the sum of the sections."
              checked={form.sectional_timing}
              onChange={(v) => set({ sectional_timing: v, ...(v ? { allow_shortened_attempts: false, policies: { ...form.policies, shuffle: { ...form.policies.shuffle, sections: false } } } : {}) })}
            />
          )}
          {timed && form.sectional_timing && (
            <p className={`notice ${sectionMinutes.missing ? 'notice-warning' : 'notice-info'}`}>
              {sectionMinutes.count} section{sectionMinutes.count === 1 ? '' : 's'}, total <strong>{sectionMinutes.total} min</strong>.{' '}
              {sectionMinutes.missing ? `${sectionMinutes.missing} still need a time limit. ` : ''}
              Set each section&rsquo;s time in the <Link to={`/admin/exams/${exam.id}/build`}>paper builder</Link>.
            </p>
          )}
          <p className="rounded border border-line bg-sheet px-3 py-2 text-sm" aria-live="polite">
            <span className="font-medium">In plain terms: </span>
            {describeSchedule(scheduleExam, form.sectional_timing ? sectionMinutes.total : undefined)}{' '}
            {describeExtras(scheduleExam, {
              hardClose: form.hard_close && timed,
              maxAttempts: form.policies.attempts?.max_attempts,
              cooldownMinutes: form.policies.attempts?.cooldown_minutes,
              carryForward: form.policies.sections?.unused_time === 'carry_forward',
              earlyFinish: form.policies.sections?.early_finish,
              questionTimerSeconds: form.policies.question_timer_seconds,
              choose: form.policies.section_choice?.choose,
            })}
          </p>
          {timed && (
            <div className="grid gap-3">
              <Checkbox
                label="Hard close at the closing time"
                hint="Nothing may run past the closing time: not a late start, a retake, or an accommodation's extra time. Without it, extra time can carry an individual attempt beyond the window. Closing the examination manually always ends everything."
                checked={form.hard_close}
                onChange={(v) => set({ hard_close: v })}
              />
              {(form.hard_close || mode === 'window' || form.closes_at) && mode !== 'window' && (
                <TextField label="Closing time" type="datetime-local" className="max-w-xs" hint={form.hard_close ? 'Required for a hard close.' : undefined} value={form.closes_at} onChange={(e) => set({ closes_at: e.target.value })} />
              )}
              {form.hard_close && !form.closes_at && <p className="notice notice-warning">A hard close needs a closing time{mode === 'window' ? ' (set “Closes at” above)' : ''}.</p>}
            </div>
          )}
        </fieldset>

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <legend className="mb-2 text-lg font-semibold">Navigation and shuffling</legend>
          <SelectField
            label="Navigation"
            value={form.policies.navigation.mode}
            hint={{ free: 'Students may move to any question in any open section.', sequential_sections: 'Sections are taken in order; moving on locks the previous section.', forward_only: 'Students can only move forward; questions they have passed are locked.' }[form.policies.navigation.mode]}
            onChange={(e) => setPolicy('navigation', { mode: e.target.value as ExamPolicies['navigation']['mode'] })}
          >
            <option value="free">Free</option>
            <option value="sequential_sections">Sections in order</option>
            <option value="forward_only">Forward only</option>
          </SelectField>
          <Checkbox label="Lock an answer when the student saves and moves on" hint="After Save & Next the answer cannot be changed." checked={form.policies.navigation.lock_on_commit} onChange={(v) => setPolicy('navigation', { lock_on_commit: v })} />
          <div className="grid gap-2 sm:grid-cols-2">
            <Checkbox label="Shuffle sections" disabled={form.sectional_timing} hint={form.sectional_timing ? 'Not available with sectional timing.' : undefined} checked={form.policies.shuffle.sections && !form.sectional_timing} onChange={(v) => setPolicy('shuffle', { sections: v })} />
            <Checkbox label="Shuffle subsections" checked={form.policies.shuffle.subsections} onChange={(v) => setPolicy('shuffle', { subsections: v })} />
            <Checkbox label="Shuffle questions" hint="Passages stay together; pinned questions keep their place." checked={form.policies.shuffle.questions} onChange={(v) => setPolicy('shuffle', { questions: v })} />
            <Checkbox label="Shuffle options" hint="Questions can opt out individually." checked={form.policies.shuffle.options} onChange={(v) => setPolicy('shuffle', { options: v })} />
          </div>
        </fieldset>

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <AttemptsSection policies={form.policies} timing={mode} onChange={(p) => set({ policies: p })} />
        </fieldset>

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <SectionsSection key={resetKey} policies={form.policies} timing={mode} sectional={form.sectional_timing && timed} onChange={(p) => set({ policies: p })} />
        </fieldset>

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <ChoiceSection policies={form.policies} tree={tree} onChange={(p) => set({ policies: p })} />
        </fieldset>

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <legend className="mb-2 text-lg font-semibold">Integrity</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField label="Tab switches allowed" type="number" min={0} max={100} value={String(form.policies.integrity.tab_switch_limit)} onChange={(e) => setPolicy('integrity', { tab_switch_limit: Number(e.target.value) })} />
            <SelectField label="When the limit is exceeded" value={form.policies.integrity.on_exceed} onChange={(e) => setPolicy('integrity', { on_exceed: e.target.value as 'log' | 'auto_submit' })}>
              <option value="log">Record it and warn the student</option>
              <option value="auto_submit">Submit the attempt automatically</option>
            </SelectField>
          </div>
          <FullscreenField policies={form.policies} onChange={(p) => set({ policies: p })} />
          <p className="text-xs text-mute">Browser-based checks are not tamper-proof; they are records for review, not proof of misconduct.</p>
        </fieldset>

        <fieldset disabled={readOnly} className="grid gap-4 border-0 p-0">
          <legend className="mb-2 text-lg font-semibold">Warnings and tools</legend>
          <Checkbox label="Warn at the halfway point" checked={form.policies.warnings.halfway} onChange={(v) => setPolicy('warnings', { halfway: v })} />
          <TextField label="Final warning (minutes remaining)" type="number" min={0} max={60} className="max-w-xs" hint="0 turns the final warning off." value={String(form.policies.warnings.final_minutes)} onChange={(e) => setPolicy('warnings', { final_minutes: Number(e.target.value) })} />
          <SelectField label="Calculator" className="max-w-xs" value={form.policies.calculator} onChange={(e) => set({ policies: { ...form.policies, calculator: e.target.value as ExamPolicies['calculator'] } })}>
            <option value="none">None</option>
            <option value="basic">Basic</option>
            <option value="scientific">Scientific</option>
          </SelectField>
        </fieldset>
        <AccommodationsPanel examId={exam.id} readOnly={readOnly} hardClose={Boolean(exam.hard_close)} closesAt={exam.closes_at} />
      </main>
      <SaveTemplateDialog open={templateOpen} examId={exam.id} defaultName={`${exam.title} (template)`} onClose={() => setTemplateOpen(false)} onSaved={(n) => setInfo(`Template “${n}” saved. Choose it when creating a new examination.`)} />
    </div>
  );
}
