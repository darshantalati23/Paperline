# Learning module (mistake notebook and practice)

Backend: `backend/apps/learning/`; routes under `/api/student/learning/`
(student role only). Nothing here changes attempts, grades, ranks or cohorts.

## Notebook

* **Collection** (`POST notebook/sync`, idempotent) scans the student's own
  *submitted* attempts whose answers are released to them
  (`answers_visible`: the results module's `visible_flags(exam, user)` when
  present — `answers` or `solutions` flag — otherwise the V1 rule
  `solutions_released_at`). It adds:
  * `incorrect` and `partial` questions;
  * `unanswered_high_time` — unanswered questions viewed for at least
    `max(60 s, 1.5 × estimated time)`, or 120 s when the setter gave no
    estimate. This is *viewing* time, not solving effort.
  * Questions whose grading is unresolved (`status = "error"`) are skipped.
* **Bookmarks** (`POST bookmarks {attempt_id, question_key}`) are allowed for
  any question of a submitted attempt once answers are released.
* Entries carry a personal note, tags, mastery (`open | mastered`) and a
  recurrence count (how many entries refer to the same bank question across
  papers/attempts). Entries are hidden again if a release is withdrawn.
* Filters: `status`, `reason`, `topic`, `exam`, `tag`; `GET topics` lists open
  entries per topic (a question with several topics counts once per topic —
  these counts are never summed into a total).

## Practice sessions

* `POST practice {entry_ids? | topics?, count?}` (max 30) draws only from the
  student's visible notebook entries. Payloads contain no answer keys or
  solutions until a question is answered.
* `POST practice/{id}/answer {ref, payload}` grades immediately with the same
  grading engine (formative), returning score, classification, explanation,
  correct answer (with the labels the student originally saw) and solution.
  Repeat tries are allowed and counted.
