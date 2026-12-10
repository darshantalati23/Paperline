import { describe, expect, it } from 'vitest';
import type { Tree, TreeItem, TreeNode } from '../types';
import { containersOf, orderOf, rangeBetween, repairGroups, splitGroups, withGroupMembers } from './layout';

const item = (id: string, group: string | null = null): TreeItem =>
  ({ item_id: id, pin_position: false, question: { id: `q${id}`, group_id: group } as TreeItem['question'] });
const node = (id: string, items: TreeItem[], subsections?: TreeNode[]): TreeNode =>
  ({ id, kind: subsections ? 'section' : 'subsection', title: id, instructions_md: '', order: 0, duration_seconds: null, settings: {}, items, subsections });
const tree = (sections: TreeNode[]): Tree => ({ exam_id: 'e', draft_revision: 1, status: 'draft', sections });

describe('passage groups', () => {
  const t = tree([node('S1', [item('a', 'g'), item('b', 'g'), item('x'), item('y')], [node('C1', [item('z')])])]);

  it('keeps a group together when a member is dragged away within the node', () => {
    const c = containersOf(t);
    c.S1 = ['a', 'x', 'y', 'b']; // b dragged to the end
    const r = repairGroups(t, c, 'b');
    expect(r.containers.S1).toEqual(['x', 'y', 'a', 'b']);
    expect(r.notes).toHaveLength(1);
  });

  it('moves the whole group into another node', () => {
    const c = containersOf(t);
    c.S1 = c.S1.filter((i) => i !== 'b');
    c.C1 = ['z', 'b'];
    const r = repairGroups(t, c, 'b');
    expect(r.containers.S1).toEqual(['x', 'y']);
    expect(r.containers.C1).toEqual(['z', 'a', 'b']);
  });

  it('allows reordering inside a group without a note', () => {
    const c = containersOf(t);
    c.S1 = ['b', 'a', 'x', 'y'];
    const r = repairGroups(t, c, 'b');
    expect(r.containers.S1).toEqual(['b', 'a', 'x', 'y']);
    expect(r.notes).toEqual([]);
  });

  it('places a loose question beside, not inside, a group', () => {
    const c = containersOf(t);
    c.S1 = ['a', 'y', 'b', 'x']; // y (from below) dropped between a and b: it goes above the passage
    const r = repairGroups(t, c, 'y');
    expect(r.containers.S1).toEqual(['y', 'a', 'b', 'x']);
  });

  it('detects split groups and expands selections to whole groups', () => {
    const broken = tree([node('S1', [item('a', 'g'), item('x'), item('b', 'g')], [])]);
    expect(splitGroups(broken)).toEqual(['g']);
    expect(splitGroups(t)).toEqual([]);
    expect(withGroupMembers(t, ['a'])).toEqual({ ids: ['a', 'b'], added: 1 });
    expect(orderOf(t)).toEqual(['a', 'b', 'x', 'y', 'z']);
  });

  it('builds ranges in either direction', () => {
    expect(rangeBetween(['1', '2', '3', '4'], '4', '2')).toEqual(['2', '3', '4']);
  });
});
