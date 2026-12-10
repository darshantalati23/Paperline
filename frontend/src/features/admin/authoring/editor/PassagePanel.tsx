/** Shared-passage (question group) selector and editor. Edits to a passage affect every question in it. */
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '@/lib/api';
import { SelectField, TextField } from '@/components/ui';
import { questionApi } from '../client';
import type { PassageGroup } from '../types';
import { MarkdownField } from './MarkdownField';

export function PassagePanel({ groupId, onSelect }: { groupId: string | null; onSelect: (id: string | null) => void }) {
  const [groups, setGroups] = useState<PassageGroup[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [state, setState] = useState<'idle' | 'dirty' | 'saving' | 'saved'>('idle');
  const timer = useRef<number | undefined>(undefined);
  const latest = useRef({ title: '', content: '' });

  const group = groups.find((g) => g.id === groupId) ?? null;

  useEffect(() => {
    questionApi.groups().then(setGroups, (e) => setError(errorMessage(e)));
  }, []);
  useEffect(() => {
    // Switching group (or question) loads that group's text.
    setTitle(group?.title ?? '');
    setContent(group?.content_md ?? '');
    latest.current = { title: group?.title ?? '', content: group?.content_md ?? '' };
    setState('idle');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groupId, groups.length]);

  const save = async (id: string) => {
    setState('saving');
    try {
      const saved = await questionApi.patchGroup(id, { title: latest.current.title, content_md: latest.current.content });
      setGroups((gs) => gs.map((g) => (g.id === id ? saved : g)));
      setState('saved');
    } catch (e) {
      setError(errorMessage(e));
      setState('dirty');
    }
  };
  const edit = (patch: Partial<{ title: string; content: string }>) => {
    if (!group) return;
    latest.current = { ...latest.current, ...patch };
    if (patch.title !== undefined) setTitle(patch.title);
    if (patch.content !== undefined) setContent(patch.content);
    setState('dirty');
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void save(group.id), 800);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const create = async () => {
    try {
      const g = await questionApi.createGroup({ title: 'New passage', content_md: '' });
      setGroups((gs) => [g, ...gs]);
      onSelect(g.id);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <details className="rounded-[5px] border border-line bg-white" open={Boolean(groupId)}>
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
        Shared passage {group ? <span className="font-normal text-soft">· {group.title || 'Untitled'}</span> : <span className="font-normal text-mute">· none</span>}
      </summary>
      <div className="grid gap-3 border-t border-line p-3">
        <div className="flex flex-wrap items-end gap-2">
          <SelectField label="Passage" className="min-w-[200px] flex-1" value={groupId ?? ''} onChange={(e) => onSelect(e.target.value || null)}>
            <option value="">No passage</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>{g.title || 'Untitled passage'} ({g.question_ids.length})</option>
            ))}
          </SelectField>
          <button type="button" className="btn btn-sm" onClick={create}>New passage</button>
        </div>
        {group && (
          <>
            {group.question_ids.length > 1 && (
              <p className="notice notice-info">This passage is shared by {group.question_ids.length} questions; edits apply to all of them. Keep them next to each other in one section.</p>
            )}
            <TextField label="Passage title" value={title} onChange={(e) => edit({ title: e.target.value })} />
            <MarkdownField label="Passage text" rows={6} value={content} onChange={(v) => edit({ content: v })} />
            <span className="text-xs text-mute" role="status">{state === 'saving' ? 'Saving passage…' : state === 'dirty' ? 'Passage has unsaved changes' : state === 'saved' ? 'Passage saved' : ''}</span>
          </>
        )}
        {error && <p className="field-error" role="alert">{error}</p>}
      </div>
    </details>
  );
}
