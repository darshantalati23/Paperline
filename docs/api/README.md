# Paperline REST API

The API is split by audience so student-facing and administrator-facing
response schemas never mix.

| Prefix | Audience | Reference |
|---|---|---|
| `/api/auth/` | everyone | [authoring.md](authoring.md#authentication--apiauth) |
| `/api/admin/questions`, `groups`, `assets`, `exams` (authoring) | admin | [authoring.md](authoring.md) |
| `/api/admin/grading/` | admin | [../GRADING.md](../GRADING.md) |
| `/api/admin/imports/` | admin | [imports.md](imports.md) |
| `/api/admin/exams/{id}/monitor`, `close`, `release`, `results` | admin | [live-exams.md](live-exams.md) |
| `/api/student/` | student | [live-exams.md](live-exams.md) and ARCHITECTURE §8 |
| `/api/assets/{id}` | both (permission-checked) | [authoring.md](authoring.md#private-images--apiassetsid) |

Conventions: JSON bodies; session cookie + `X-CSRFToken` for unsafe methods;
attempt writes also send `X-Attempt-Session`; times are ISO 8601 UTC; marks
are exact strings (`"4"`, `"-1/3"`) with display strings alongside; errors are
`{"error": {"code", "message", "details"}}` with stable codes.
