import { describe, expect, it } from 'vitest';
import type { SummaryIssue } from '../types';
import { groupIssues, issueLinks } from './summarySupport';

const issue = (o: Partial<SummaryIssue>): SummaryIssue => ({ level: 'error', code: 'x', message: 'm', ...o });
const report = { sections: [{ id: 's', kind: 'section', title: 'S', question_count: 1, max_score: '1', max_score_display: '1', by_type: {}, questions: [{ item_id: 'i1', question_id: 'q1', number: 4 }], subsections: [] }] } as never;

describe('summary support', () => {
  it('groups by area in a fixed order', () => {
    const g = groupIssues([issue({ code: 'hard_close_needs_closes_at' }), issue({ code: 'pool_unequal_marks', node_id: 'n' }), issue({ code: 'duplicate_items' })]);
    expect(g.map((x) => x.area)).toEqual(['policies', 'content', 'schedule']);
  });
  it('links to questions, nodes and settings', () => {
    expect(issueLinks(issue({ code: 'variant_unequal_marks', item_ids: ['i1'] }), 'e', report)[0]).toEqual({ label: 'Question 4', to: '/admin/exams/e/build?q=q1' });
    expect(issueLinks(issue({ code: 'pool_unequal_marks', node_id: 'n9' }), 'e', report)[0].to).toBe('/admin/exams/e/build?node=n9');
    expect(issueLinks(issue({ code: 'hard_close_needs_closes_at', path: 'closes_at' }), 'e', report)[0].to).toBe('/admin/exams/e/settings');
  });
});
