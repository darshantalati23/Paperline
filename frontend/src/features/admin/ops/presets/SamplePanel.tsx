import type { SampleQuestion } from '../types';

const LETTERS = 'abcdefghij';

export function defaultSample(type: 'msq' | 'mcq'): SampleQuestion {
  return { type, options: ['a', 'b', 'c', 'd'], correct: type === 'msq' ? ['a', 'c'] : ['b'] };
}

/** Option ids and the answer key of the question used to preview the policy. */
export function SamplePanel({ sample, onChange }: { sample: SampleQuestion; onChange: (s: SampleQuestion) => void }) {
  const multi = sample.type === 'msq';
  const rename = (index: number, next: string) => {
    const old = sample.options[index];
    onChange({
      ...sample,
      options: sample.options.map((o, i) => (i === index ? next : o)),
      correct: sample.correct.map((c) => (c === old ? next : c)),
    });
  };
  const toggle = (id: string) => {
    if (multi) onChange({ ...sample, correct: sample.correct.includes(id) ? sample.correct.filter((c) => c !== id) : [...sample.correct, id] });
    else onChange({ ...sample, correct: [id] });
  };
  const add = () => {
    const next = LETTERS.split('').find((l) => !sample.options.includes(l)) ?? `o${sample.options.length + 1}`;
    onChange({ ...sample, options: [...sample.options, next] });
  };
  const remove = (index: number) => {
    const id = sample.options[index];
    onChange({ ...sample, options: sample.options.filter((_, i) => i !== index), correct: sample.correct.filter((c) => c !== id) });
  };

  return (
    <section aria-labelledby="sample-title" className="ops-block">
      <h3 id="sample-title">Sample question</h3>
      <p className="ops-hint">
        The policy is checked against this {multi ? 'multiple-select' : 'single-choice'} question. Use the option ids that your real
        questions use; weights, combinations and rules refer to them.
      </p>
      <table className="table ops-compact">
        <thead>
          <tr>
            <th scope="col">Option id</th>
            <th scope="col">{multi ? 'Correct' : 'Correct (one)'}</th>
            <th scope="col" className="sr-only">Actions</th>
          </tr>
        </thead>
        <tbody>
          {sample.options.map((id, i) => (
            <tr key={i}>
              <td>
                <input className="input mono ops-narrow" aria-label={`Option ${i + 1} id`} value={id} maxLength={20} onChange={(e) => rename(i, e.target.value.trim())} />
              </td>
              <td>
                <input
                  type={multi ? 'checkbox' : 'radio'}
                  name="sample-correct"
                  aria-label={`Option ${id} is correct`}
                  checked={sample.correct.includes(id)}
                  onChange={() => toggle(id)}
                />
              </td>
              <td>
                <button type="button" className="btn btn-sm btn-quiet" disabled={sample.options.length <= 2} onClick={() => remove(i)} aria-label={`Remove option ${id}`}>
                  Remove
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="btn btn-sm mt-2" disabled={sample.options.length >= 10} onClick={add}>
        Add option
      </button>
      <span className="ops-hint ml-2">2 to 10 options.</span>
    </section>
  );
}
