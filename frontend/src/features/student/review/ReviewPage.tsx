import { SolutionsView } from './SolutionsView';
import { useParams } from 'react-router';

/** `/results/:attemptId/review`: the full-page form of the Solutions tab. */
export function ReviewPage() {
  const { attemptId = '' } = useParams();
  return <SolutionsView attemptId={attemptId} standalone />;
}
