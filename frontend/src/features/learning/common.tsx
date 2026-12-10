import { NavLink } from 'react-router';
import { Markdown } from '@/components/Markdown';
import type { ResponsePayload } from '@/lib/types';
import { describeResponse, type NotebookEntry } from './api';

export function LearnNav() {
  return (
    <nav className="lrn-subnav" aria-label="Learning">
      <NavLink to="/learning" end>Mistake notebook</NavLink>
      <NavLink to="/learning/practice">Practice</NavLink>
    </nav>
  );
}

export const FORMATIVE_NOTE = 'Practice is for learning only: it never changes your grades, ranks or results.';

export function Passage({ group }: { group: { title: string; content_md: string } | null | undefined }) {
  if (!group) return null;
  return (
    <div className="lrn-passage">
      <div className="lrn-label">{group.title || 'Passage'}</div>
      <Markdown source={group.content_md} className="lrn-exam" />
    </div>
  );
}

export function entryResponse(e: NotebookEntry): string {
  return describeResponse(e.type, e.definition, e.your_response as ResponsePayload);
}
