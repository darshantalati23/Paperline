/** Centre pane: question text, type-specific answer editor, solution, shared passage. */
import { TextField } from '@/components/ui';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { TYPE_HINTS } from '../defaults';
import type { QuestionDraft } from '../useQuestionDraft';
import { ChoiceEditor } from './ChoiceEditor';
import { MarkdownField } from './MarkdownField';
import { PassagePanel } from './PassagePanel';
import {
  MatchingEditor, MultiNumericalEditor, NumericalEditor, OrderingEditor, TextEditor, TrueFalseEditor,
} from './SimpleEditors';

export function QuestionEditor({ draft }: { draft: QuestionDraft }) {
  const { question, fields, update } = draft;
  if (!question || !fields) return null;
  const setContent = (definition: Record<string, unknown>, answer_key: Record<string, unknown>) =>
    update({ definition, answer_key });
  const common = { definition: fields.definition, answerKey: fields.answer_key, onChange: setContent };

  let answer;
  switch (question.type) {
    case 'mcq':
    case 'msq':
      answer = (
        <ChoiceEditor
          multi={question.type === 'msq'}
          definition={fields.definition}
          answerKey={fields.answer_key}
          contentMd={fields.content_md}
          onChange={setContent}
          onContent={(content_md) => update({ content_md })}
        />
      );
      break;
    case 'true_false': answer = <TrueFalseEditor {...common} />; break;
    case 'numerical': answer = <NumericalEditor {...common} />; break;
    case 'text': answer = <TextEditor {...common} />; break;
    case 'matching': answer = <MatchingEditor {...common} />; break;
    case 'ordering': answer = <OrderingEditor {...common} />; break;
    case 'multi_numerical': answer = <MultiNumericalEditor {...common} />; break;
  }

  return (
    <div className="grid gap-5">
      <section aria-labelledby="q-text" className="grid gap-3">
        <h2 id="q-text" className="sr-only">Question content</h2>
        <TextField
          label="Title"
          hint="Shown in the paper tree and question bank. Students do not see it."
          value={fields.title}
          onChange={(e) => update({ title: e.target.value })}
        />
        <PassagePanel groupId={fields.group_id} onSelect={(group_id) => update({ group_id })} />
        <MarkdownField label="Question text" rows={6} value={fields.content_md} onChange={(content_md) => update({ content_md })} />
      </section>

      <section aria-labelledby="q-answer" className="au-group grid gap-3">
        <div>
          <h2 id="q-answer" className="text-base">Answer · {QUESTION_TYPE_LABELS[question.type]}</h2>
          <p className="text-xs text-mute">{TYPE_HINTS[question.type]}</p>
        </div>
        {answer}
      </section>

      <section aria-labelledby="q-solution" className="au-group grid gap-3">
        <div>
          <h2 id="q-solution" className="text-base">Solution</h2>
          <p className="text-xs text-mute">Shown to students only after solutions are released. Images are stored separately from the question.</p>
        </div>
        <MarkdownField label="Detailed solution" rows={5} value={fields.solution_md} onChange={(solution_md) => update({ solution_md })} />
      </section>
    </div>
  );
}
