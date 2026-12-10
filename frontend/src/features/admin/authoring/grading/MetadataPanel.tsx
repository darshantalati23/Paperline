/** Right pane, metadata half: difficulty, topics, time, shuffle, external id, usage. */
import { useEffect, useId, useState } from 'react';
import { Link } from 'react-router';
import { Checkbox, SelectField, TextField } from '@/components/ui';
import { questionApi } from '../client';
import { DIFFICULTIES, type Difficulty } from '../types';
import type { QuestionDraft } from '../useQuestionDraft';
import { Icon, ICONS } from '../editor/common';

function TagInput({ tags, onChange, suggestions }: { tags: string[]; onChange: (t: string[]) => void; suggestions: string[] }) {
  const [text, setText] = useState('');
  const listId = useId();
  const inputId = useId();
  const add = (raw: string) => {
    const value = raw.trim();
    if (value && !tags.includes(value)) onChange([...tags, value]);
    setText('');
  };
  return (
    <div className="field">
      <label className="field-label" htmlFor={inputId}>Topics</label>
      {tags.length > 0 && (
        <ul className="flex flex-wrap gap-1" aria-label="Current topics">
          {tags.map((t) => (
            <li key={t} className="tag">
              {t}
              <button type="button" className="ml-0.5 cursor-pointer border-0 bg-transparent p-0 text-mute hover:text-ink" aria-label={`Remove topic ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))}>
                <Icon d={ICONS.x} size={10} />
              </button>
            </li>
          ))}
        </ul>
      )}
      <input
        id={inputId}
        className="input"
        list={listId}
        value={text}
        placeholder="Type a topic, press Enter"
        maxLength={60}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ',') {
            e.preventDefault();
            add(text);
          } else if (e.key === 'Backspace' && !text && tags.length) onChange(tags.slice(0, -1));
        }}
        onBlur={() => add(text)}
      />
      <datalist id={listId}>{suggestions.filter((s) => !tags.includes(s)).map((s) => <option key={s} value={s} />)}</datalist>
    </div>
  );
}

export function MetadataPanel({ draft }: { draft: QuestionDraft }) {
  const { question, fields, update, state, saveError } = draft;
  const [topics, setTopics] = useState<string[]>([]);
  useEffect(() => { questionApi.topics().then(setTopics, () => undefined); }, []);
  if (!question || !fields) return null;
  const duplicateId = state === 'error' && saveError?.toLowerCase().includes('already uses id');
  const minutes = fields.estimated_time_seconds != null ? Math.round((fields.estimated_time_seconds / 60) * 100) / 100 : '';
  const canShuffle = ['mcq', 'msq', 'matching'].includes(question.type);

  return (
    <div className="grid gap-3">
      <SelectField label="Difficulty" value={fields.difficulty} onChange={(e) => update({ difficulty: e.target.value as Difficulty })}>
        {DIFFICULTIES.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
      </SelectField>
      <TagInput tags={fields.topics} onChange={(t) => update({ topics: t })} suggestions={topics} />
      <TextField
        label="Estimated solving time (minutes)"
        type="number"
        min={0}
        step={0.5}
        value={String(minutes)}
        onChange={(e) => update({ estimated_time_seconds: e.target.value === '' ? null : Math.round(Number(e.target.value) * 60) })}
      />
      {canShuffle && (
        <Checkbox
          label="Shuffle options for each student"
          hint="Applies only when the examination shuffles options."
          checked={fields.shuffle_options}
          onChange={(v) => update({ shuffle_options: v })}
        />
      )}
      <TextField
        label="External ID"
        hint="Optional stable code, e.g. from an import. Must be unique."
        value={fields.external_id}
        error={duplicateId ? saveError : null}
        maxLength={100}
        onChange={(e) => update({ external_id: e.target.value })}
      />
      {question.usage.length > 0 && (
        <div>
          <h3 className="au-section-title mb-1">Used in</h3>
          <ul className="grid gap-0.5 text-sm">
            {question.usage.map((u) => (
              <li key={u.exam_id}>
                <Link to={`/admin/exams/${u.exam_id}/build?q=${question.id}`}>{u.exam_title}</Link>
                <span className="ml-1 text-xs text-mute">{u.exam_status}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
