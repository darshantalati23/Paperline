import { ChoiceInput, TrueFalseInput } from './ChoiceInput';
import { MatchingInput } from './MatchingInput';
import { MultiNumericalInput, NumericInput, TextInput } from './NumericInput';
import { OrderingInput } from './OrderingInput';
import type { InputProps } from './types';

/** Picks the input widget for the question type (payload shapes: ARCHITECTURE §4). */
export function ResponseInput(props: InputProps) {
  switch (props.question.type) {
    case 'mcq':
    case 'msq':
      return <ChoiceInput {...props} />;
    case 'true_false':
      return <TrueFalseInput {...props} />;
    case 'numerical':
      return <NumericInput {...props} />;
    case 'text':
      return <TextInput {...props} />;
    case 'matching':
      return <MatchingInput {...props} />;
    case 'ordering':
      return <OrderingInput {...props} />;
    case 'multi_numerical':
      return <MultiNumericalInput {...props} />;
    default:
      return <p>Unsupported question type.</p>;
  }
}
