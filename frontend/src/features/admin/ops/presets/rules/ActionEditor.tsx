import { EXPR_OPS, VARIABLES, exprKind, newExpr, type Action, type Expr } from './ruleModel';

const MAX_DEPTH = 6;
const MAX_ARGS = 8;

/** Rule outcome: a fixed score, or a bounded expression tree over constants and counts. */
export function ActionEditor({ value, onChange, name }: { value: Action; onChange: (a: Action) => void; name: string }) {
  return (
    <div className="ops-action">
      <div className="ops-row">
        <select
          className="select ops-narrow-lg"
          aria-label={`${name}: kind`}
          value={value.type}
          onChange={(e) =>
            onChange(e.target.value === 'score' ? { type: 'score', value: '0' } : { type: 'expression', expr: newExpr('op') })
          }
        >
          <option value="score">Fixed score</option>
          <option value="expression">Calculated score</option>
        </select>
        {value.type === 'score' && (
          <input
            className="input ops-narrow"
            inputMode="decimal"
            aria-label={`${name}: score`}
            placeholder="e.g. 4, -1, 1/3"
            value={value.value}
            onChange={(e) => onChange({ type: 'score', value: e.target.value })}
          />
        )}
      </div>
      {value.type === 'expression' && (
        <ExprEditor value={value.expr} name={`${name} expression`} depth={0} onChange={(expr) => onChange({ type: 'expression', expr })} />
      )}
    </div>
  );
}

function ExprEditor({ value, onChange, name, depth, onRemove }: { value: Expr; onChange: (e: Expr) => void; name: string; depth: number; onRemove?: () => void }) {
  const kind = exprKind(value);
  return (
    <div className={`ops-expr ${depth > 0 ? 'is-nested' : ''}`}>
      <div className="ops-row">
        <select
          className="select ops-narrow-lg"
          aria-label={`${name}: kind`}
          value={kind}
          onChange={(e) => onChange(newExpr(e.target.value as 'const' | 'var' | 'op'))}
        >
          <option value="const">number</option>
          <option value="var">count</option>
          <option value="op" disabled={depth >= MAX_DEPTH - 1 && kind !== 'op'}>
            operation
          </option>
        </select>
        {'const' in value && (
          <input
            className="input ops-narrow"
            inputMode="decimal"
            aria-label={`${name}: number`}
            value={value.const}
            onChange={(e) => onChange({ const: e.target.value })}
          />
        )}
        {'var' in value && (
          <select className="select" aria-label={`${name}: count`} value={value.var} onChange={(e) => onChange({ var: e.target.value })}>
            {VARIABLES.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}
              </option>
            ))}
          </select>
        )}
        {'op' in value && (
          <select className="select ops-narrow-lg" aria-label={`${name}: operation`} value={value.op} onChange={(e) => onChange({ ...value, op: e.target.value })}>
            {EXPR_OPS.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        )}
        {onRemove && (
          <button type="button" className="btn btn-sm btn-quiet" onClick={onRemove} aria-label={`Remove ${name}`}>
            Remove
          </button>
        )}
      </div>
      {'op' in value && (
        <div className="ops-children">
          {value.args.map((arg, i) => (
            <ExprEditor
              key={i}
              name={`${name} operand ${i + 1}`}
              depth={depth + 1}
              value={arg}
              onChange={(next) => onChange({ ...value, args: value.args.map((a, j) => (j === i ? next : a)) })}
              onRemove={value.args.length > 2 ? () => onChange({ ...value, args: value.args.filter((_, j) => j !== i) }) : undefined}
            />
          ))}
          <button
            type="button"
            className="btn btn-sm"
            disabled={value.args.length >= MAX_ARGS}
            onClick={() => onChange({ ...value, args: [...value.args, { const: '1' }] })}
          >
            Add operand
          </button>
          <p className="ops-hint">Division by zero gives 0. Subtraction and division need at least two operands.</p>
        </div>
      )}
    </div>
  );
}
