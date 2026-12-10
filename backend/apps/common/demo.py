"""
Original demonstration examinations for local development and review.

All content here was written for Paperline; it is clearly labelled
"(demo)" in titles so it is never mistaken for real examination data.
Figures are drawn with Pillow at seed time, so the repository holds no
binary images and the drawings stay consistent with the question text.

    python manage.py seed_demo      # accounts + these examinations (idempotent)

Three published examinations are created:

1. *Foundations of Mechanics & Electricity — mixed practice* — window mode,
   free navigation, every response type, a shared passage, images, an
   image-only question, partial credit (JEE Advanced MSQ, proportional MSQ,
   numerical partial range, per-pair matching).
2. *Quantitative Aptitude — timed sections* — CAT-style: individual timing,
   three sequential sections each with its own fixed window.
3. *Units & Measurement — synchronised sprint* — global start tomorrow
   (shows the *Upcoming* state and late-entry rules).
4. *Motion and forces — practice round (results released)* — both demo
   students have already submitted (simulated yesterday), the exam is closed
   and scores and solutions are released, so the result, review, rank and
   cohort screens have real data to show.
"""

from __future__ import annotations

import io
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from PIL import Image, ImageDraw, ImageFont

from apps.common import clock
from apps.exams import services as exam_services
from apps.exams.models import Exam, NodeKind, SectionNode
from apps.grading.models import GradingPreset
from apps.questions.assets import store_image
from apps.questions.models import PassageGroup, Question

# --- Figures ---------------------------------------------------------------------------

INK = (37, 42, 40)
GRID = (210, 214, 208)
ACCENT = (39, 72, 102)
SHADE = (200, 216, 232)


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow without scalable default font
        return ImageFont.load_default()


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def velocity_time_graph(shade: bool = False) -> bytes:
    """v–t graph: 0→12 m/s over 0–4 s, then constant 12 m/s until 6 s."""
    w, h, left, bottom, top, right = 560, 340, 70, 290, 30, 530
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    f, f_small = _font(16), _font(14)
    sx = (right - left) / 7  # 0..7 s
    sy = (bottom - top) / 15  # 0..15 m/s

    def pt(t, v):
        return left + t * sx, bottom - v * sy

    for t in range(8):
        d.line([pt(t, 0), pt(t, 15)], fill=GRID)
        d.text((pt(t, 0)[0] - 4, bottom + 6), str(t), fill=INK, font=f_small)
    for v in range(0, 16, 3):
        d.line([pt(0, v), pt(7, v)], fill=GRID)
        d.text((left - 28, pt(0, v)[1] - 8), str(v), fill=INK, font=f_small)
    if shade:
        d.polygon([pt(0, 0), pt(4, 12), pt(6, 12), pt(6, 0)], fill=SHADE)
        d.text((pt(1.6, 3)), "area = distance", fill=ACCENT, font=f_small)
    d.line([pt(0, 0), pt(7, 0)], fill=INK, width=2)
    d.line([pt(0, 0), pt(0, 15)], fill=INK, width=2)
    d.line([pt(0, 0), pt(4, 12), pt(6, 12)], fill=ACCENT, width=3)
    d.text((right - 40, bottom + 24), "t (s)", fill=INK, font=f)
    d.text((left - 60, top - 24), "v (m/s)", fill=INK, font=f)
    return _png(img)


def _resistor(d: ImageDraw.ImageDraw, x0: float, y: float, x1: float, label: str, f) -> None:
    """Horizontal zig-zag resistor between x0 and x1 with a value label."""
    n, amp = 6, 9
    zig_start, zig_end = x0 + (x1 - x0) * 0.25, x0 + (x1 - x0) * 0.75
    d.line([(x0, y), (zig_start, y)], fill=INK, width=2)
    step = (zig_end - zig_start) / n
    pts = [(zig_start, y)]
    for i in range(n):
        pts.append((zig_start + step * (i + 0.5), y + (amp if i % 2 == 0 else -amp)))
    pts.append((zig_end, y))
    d.line(pts, fill=INK, width=2)
    d.line([(zig_end, y), (x1, y)], fill=INK, width=2)
    d.text(((x0 + x1) / 2 - 18, y - 30), label, fill=INK, font=f)


def circuit_question_image() -> bytes:
    """Image-only question: the full question text is part of the picture.

    Units are written as "ohm" because Pillow's built-in font has no Greek
    glyphs and the container image ships no system fonts."""
    img = Image.new("RGB", (620, 330), "white")
    d = ImageDraw.Draw(img)
    f, f_text = _font(16), _font(17)
    d.text((20, 16), "Two 6 ohm resistors are connected in parallel, and the pair is", fill=INK, font=f_text)
    d.text((20, 40), "connected in series with a 2 ohm resistor between A and B.", fill=INK, font=f_text)
    d.text((20, 64), "Find the equivalent resistance between A and B (in ohms).", fill=INK, font=f_text)
    y_top, y_bot, y_mid = 140, 240, 190
    d.ellipse([46, y_mid - 5, 56, y_mid + 5], outline=INK, width=2)
    d.text((40, y_mid + 10), "A", fill=INK, font=f)
    d.line([(56, y_mid), (110, y_mid)], fill=INK, width=2)
    d.line([(110, y_top), (110, y_bot)], fill=INK, width=2)
    _resistor(d, 110, y_top, 300, "6 ohm", f)
    _resistor(d, 110, y_bot, 300, "6 ohm", f)
    d.line([(300, y_top), (300, y_bot)], fill=INK, width=2)
    d.line([(300, y_mid), (340, y_mid)], fill=INK, width=2)
    _resistor(d, 340, y_mid, 540, "2 ohm", f)
    d.ellipse([540, y_mid - 5, 550, y_mid + 5], outline=INK, width=2)
    d.text((540, y_mid + 10), "B", fill=INK, font=f)
    return _png(img)


def bar_chart_image() -> bytes:
    """Data-interpretation chart: quarterly units sold by two shops."""
    data = {"Q1": (40, 30), "Q2": (55, 45), "Q3": (35, 50), "Q4": (70, 60)}
    img = Image.new("RGB", (560, 320), "white")
    d = ImageDraw.Draw(img)
    f = _font(14)
    left, bottom, top = 60, 270, 30
    scale = (bottom - top) / 80
    for v in range(0, 81, 20):
        y = bottom - v * scale
        d.line([(left, y), (530, y)], fill=GRID)
        d.text((left - 30, y - 8), str(v), fill=INK, font=f)
    for i, (q, (a, b)) in enumerate(data.items()):
        x = left + 20 + i * 115
        d.rectangle([x, bottom - a * scale, x + 38, bottom], fill=ACCENT)
        d.rectangle([x + 42, bottom - b * scale, x + 80, bottom], fill=(150, 170, 160), outline=INK)
        d.text((x + 30, bottom + 8), q, fill=INK, font=f)
    d.line([(left, bottom), (530, bottom)], fill=INK, width=2)
    d.rectangle([380, 10, 392, 22], fill=ACCENT)
    d.text((398, 8), "Shop P", fill=INK, font=f)
    d.rectangle([460, 10, 472, 22], fill=(150, 170, 160), outline=INK)
    d.text((478, 8), "Shop Q", fill=INK, font=f)
    d.text((8, 8), "Units sold", fill=INK, font=f)
    return _png(img)


# --- Helpers ---------------------------------------------------------------------------


def preset(key: str):
    return GradingPreset.objects.get(key=key).latest_version()


def opts(*pairs: tuple[str, str]) -> dict:
    return {"options": [{"id": i, "content_md": text} for i, text in pairs]}


def q(external_id: str, qtype: str, preset_key: str, content: str, definition: dict, answer_key: dict,
      solution: str, **extra) -> Question:
    question, _ = Question.objects.update_or_create(
        external_id=external_id,
        defaults=dict(
            type=qtype,
            title=extra.pop("title", ""),
            content_md=content,
            definition=definition,
            answer_key=answer_key,
            solution_md=solution,
            preset_version=preset(preset_key),
            **extra,
        ),
    )
    return question


def node(exam: Exam, title: str, parent: SectionNode | None = None, **fields) -> SectionNode:
    kind = NodeKind.SUBSECTION if parent else NodeKind.SECTION
    return exam_services.add_node(exam, kind=kind, title=title, parent=parent, **fields)


def fresh_exam(title: str, template: str, actor) -> Exam | None:
    """Create an empty exam from a template, or None when it already exists."""
    if Exam.objects.filter(title=title).exists():
        return None
    exam = exam_services.create_exam(title=title, template_key=template, actor=actor)
    exam.nodes.all().delete()  # the demo builds its own structure
    return exam


# --- Examination 1: mixed practice -----------------------------------------------------------


def build_mechanics_exam(actor) -> str:
    title = "Foundations of Mechanics & Electricity — mixed practice (demo)"
    exam = fresh_exam(title, "custom", actor)
    if exam is None:
        return f"exists: {title}"
    now = clock.now()
    vt = store_image(velocity_time_graph(), "velocity-time-graph.png", actor)
    vt_shaded = store_image(velocity_time_graph(shade=True), "velocity-time-area.png", actor)
    circuit = store_image(circuit_question_image(), "parallel-series-circuit.png", actor)

    exam.description = "Demonstration paper covering every response type, a shared data passage and partial credit."
    exam.timing_mode = "window"
    exam.duration_seconds = 45 * 60
    exam.opens_at = now - timedelta(days=1)
    exam.closes_at = now + timedelta(days=90)
    exam.policies = {
        "navigation": {"mode": "free", "lock_on_commit": False},
        "shuffle": {"sections": False, "subsections": False, "questions": False, "options": True},
        "integrity": {"tab_switch_limit": 3, "on_exceed": "log", "debounce_ms": 1500},
        "warnings": {"halfway": True, "final_minutes": 5},
        "calculator": "scientific",
    }
    exam.save()

    kin = node(exam, "Kinematics", instructions_md="Take $g = 9.8\\ \\text{m s}^{-2}$ wherever needed.")
    kin_single = node(exam, "Single correct option", kin)
    kin_multi = node(exam, "One or more correct options", kin)
    elec = node(exam, "Electricity")
    recall = node(exam, "Units, order and recall")

    q1 = q("demo-mech-01", "mcq", "mcq-4-1",
           "A car starts from rest and accelerates uniformly to $20\\ \\text{m s}^{-1}$ in $8\\ \\text{s}$. "
           "What is its acceleration?",
           opts(("a", "$1.5\\ \\text{m s}^{-2}$"), ("b", "$2.5\\ \\text{m s}^{-2}$"),
                ("c", "$4.0\\ \\text{m s}^{-2}$"), ("d", "$160\\ \\text{m s}^{-2}$")),
           {"correct": ["b"]},
           "Uniform acceleration: $a = \\dfrac{v-u}{t} = \\dfrac{20-0}{8} = 2.5\\ \\text{m s}^{-2}$.",
           title="Uniform acceleration from rest", difficulty="easy", topics=["kinematics"], estimated_time_seconds=60)
    q2 = q("demo-mech-02", "mcq", "mcq-4-1",
           f"The velocity–time graph of a cyclist is shown.\n\n![Velocity–time graph](asset:{vt.id})\n\n"
           "How far does the cyclist travel in the first $6\\ \\text{s}$?",
           opts(("a", "$36\\ \\text{m}$"), ("b", "$48\\ \\text{m}$"), ("c", "$60\\ \\text{m}$"), ("d", "$72\\ \\text{m}$")),
           {"correct": ["b"]},
           f"Distance is the area under the graph.\n\n![Shaded area under the graph](asset:{vt_shaded.id})\n\n"
           "$\\tfrac12 \\times 4 \\times 12 + 2 \\times 12 = 24 + 24 = 48\\ \\text{m}$.",
           title="Area under a v–t graph", difficulty="medium", topics=["kinematics", "graphs"], estimated_time_seconds=90)
    q3 = q("demo-mech-03", "msq", "msq-jee-advanced",
           "Which of the following are **vector** quantities?",
           opts(("a", "Displacement"), ("b", "Speed"), ("c", "Momentum"), ("d", "Work done")),
           {"correct": ["a", "c"]},
           "Displacement and momentum have direction. Speed is the magnitude of velocity and work is a scalar "
           "(a dot product), so (b) and (d) are scalars.",
           title="Vectors and scalars", difficulty="easy", topics=["kinematics", "vectors"], estimated_time_seconds=60)
    q4 = q("demo-mech-04", "numerical", "numerical-no-penalty",
           "A ball is thrown vertically upward with a speed of $14.7\\ \\text{m s}^{-1}$. "
           "After how many seconds does it reach its highest point? Give your answer to two decimal places.",
           {"unit": "s"},
           {"accepted": [{"type": "tolerance", "value": "1.5", "absolute": "0.01"}],
            "partial": [{"match": {"type": "range", "min": "1.4", "max": "1.6", "min_inclusive": True,
                                   "max_inclusive": True}, "fraction": "1/2"}]},
           "At the top $v = 0$: $t = \\dfrac{u}{g} = \\dfrac{14.7}{9.8} = 1.50\\ \\text{s}$. Answers within "
           "$\\pm 0.01$ score full marks; answers between 1.4 and 1.6 score half.",
           title="Time to the highest point", difficulty="easy", topics=["kinematics", "projectiles"],
           estimated_time_seconds=90)
    exam_services.add_items(exam, kin, [q4.id])
    exam_services.add_items(exam, kin_single, [q1.id, q2.id])
    exam_services.add_items(exam, kin_multi, [q3.id])

    group, _ = PassageGroup.objects.update_or_create(
        external_id="demo-ohm-passage",
        defaults=dict(
            title="Measurements on a resistor",
            content_md=(
                "A student applies different voltages across a resistor and records the current.\n\n"
                "| Voltage $V$ (V) | Current $I$ (A) |\n|---:|---:|\n| 2.0 | 0.50 |\n| 4.0 | 1.00 |\n| 6.0 | 1.50 |\n\n"
                "Assume the resistor obeys Ohm's law."
            ),
            created_by=actor,
        ),
    )
    q5 = q("demo-elec-01", "numerical", "numerical-penalty",
           "Using the table, what is the resistance of the resistor in ohms?",
           {"unit": "Ω"}, {"accepted": [{"type": "tolerance", "value": "4", "absolute": "0.05"}]},
           "$R = V/I = 2.0/0.50 = 4.0\\ \\Omega$ (the same ratio holds for every row).",
           title="Resistance from data", group=group, topics=["electricity", "data interpretation"],
           difficulty="easy", estimated_time_seconds=60)
    q6 = q("demo-elec-02", "mcq", "mcq-4-1",
           "If the voltage across the same resistor is raised to $10\\ \\text{V}$, what current flows?",
           opts(("a", "$2.5\\ \\text{A}$"), ("b", "$4.0\\ \\text{A}$"), ("c", "$0.4\\ \\text{A}$"), ("d", "$40\\ \\text{A}$")),
           {"correct": ["a"]},
           "$I = V/R = 10/4 = 2.5\\ \\text{A}$.",
           title="Predicting current", group=group, topics=["electricity", "data interpretation"],
           difficulty="easy", estimated_time_seconds=45)
    q7 = q("demo-elec-03", "true_false", "true-false-1",
           "In a series circuit, the same current flows through every resistor.",
           {}, {"correct": True},
           "True. A series circuit has a single path, so charge flows through each component at the same rate.",
           title="Current in series", topics=["electricity"], difficulty="easy", estimated_time_seconds=20)
    q8 = q("demo-elec-04", "matching", "matching-per-pair",
           "Match each quantity with its SI unit. One unit is not used.",
           {"left": [{"id": "l1", "content_md": "Electric charge"}, {"id": "l2", "content_md": "Resistance"},
                     {"id": "l3", "content_md": "Potential difference"}, {"id": "l4", "content_md": "Power"}],
            "right": [{"id": "r1", "content_md": "volt"}, {"id": "r2", "content_md": "coulomb"},
                      {"id": "r3", "content_md": "watt"}, {"id": "r4", "content_md": "ohm"},
                      {"id": "r5", "content_md": "tesla"}]},
           {"pairs": {"l1": "r2", "l2": "r4", "l3": "r1", "l4": "r3"}},
           "Charge — coulomb; resistance — ohm; potential difference — volt; power — watt. The tesla measures "
           "magnetic flux density.",
           title="Quantities and units", topics=["electricity", "units"], difficulty="easy", estimated_time_seconds=60)
    q9 = q("demo-elec-05", "numerical", "numerical-no-penalty",
           f"![Circuit question: two 6 ohm resistors in parallel, in series with 2 ohms](asset:{circuit.id})",
           {"unit": "Ω"}, {"accepted": [{"type": "exact", "value": "5"}]},
           "Parallel pair: $\\dfrac{6 \\times 6}{6 + 6} = 3\\ \\Omega$. In series with $2\\ \\Omega$: "
           "$3 + 2 = 5\\ \\Omega$.",
           title="Equivalent resistance (image-only question)", topics=["electricity", "circuits"],
           difficulty="medium", estimated_time_seconds=90)
    exam_services.add_items(exam, elec, [q5.id, q6.id, q7.id, q8.id, q9.id])

    q10 = q("demo-rec-01", "ordering", "ordering-per-position",
            "Arrange these SI prefixes from the **smallest** to the **largest** factor.",
            {"items": [{"id": "i1", "content_md": "milli ($10^{-3}$)"}, {"id": "i2", "content_md": "centi"},
                       {"id": "i3", "content_md": "kilo"}, {"id": "i4", "content_md": "mega"}]},
            {"order": ["i1", "i2", "i3", "i4"]},
            "milli $10^{-3}$ < centi $10^{-2}$ < kilo $10^{3}$ < mega $10^{6}$.",
            title="Ordering SI prefixes", topics=["units"], difficulty="easy", estimated_time_seconds=45)
    q11 = q("demo-rec-02", "text", "text-exact",
            "Name the SI unit of force (a single word or its symbol).",
            {"max_length": 40},
            {"accepted": ["newton", "N"], "case_sensitive": False, "normalize_whitespace": True},
            "The newton (N): $1\\ \\text{N} = 1\\ \\text{kg m s}^{-2}$.",
            title="Unit of force", topics=["units"], difficulty="easy", estimated_time_seconds=20)
    q12 = q("demo-rec-03", "multi_numerical", "multi-numeric-per-field",
            "A $2\\ \\text{kg}$ trolley moves at $3\\ \\text{m s}^{-1}$. Enter (a) its momentum and "
            "(b) its kinetic energy.",
            {"fields": [{"id": "p", "label": "(a) Momentum", "unit": "kg m/s"},
                        {"id": "ke", "label": "(b) Kinetic energy", "unit": "J"}]},
            {"fields": {"p": {"accepted": [{"type": "exact", "value": "6"}]},
                        "ke": {"accepted": [{"type": "exact", "value": "9"}]}}},
            "$p = mv = 2 \\times 3 = 6\\ \\text{kg m s}^{-1}$; "
            "$E_k = \\tfrac12 m v^2 = \\tfrac12 \\times 2 \\times 9 = 9\\ \\text{J}$.",
            title="Momentum and kinetic energy", topics=["kinematics", "energy"], difficulty="medium",
            estimated_time_seconds=90)
    q13 = q("demo-rec-04", "msq", "msq-proportional",
            "Which of the following are SI **base** units? Partial credit is given in proportion to the correct "
            "options chosen, but any incorrect option scores zero.",
            opts(("a", "metre"), ("b", "newton"), ("c", "kelvin"), ("d", "joule"), ("e", "mole")),
            {"correct": ["a", "c", "e"]},
            "The seven SI base units are the metre, kilogram, second, ampere, kelvin, mole and candela. "
            "The newton and joule are derived units.",
            title="SI base units", topics=["units"], difficulty="medium", estimated_time_seconds=60)
    exam_services.add_items(exam, recall, [q10.id, q11.id, q12.id, q13.id])

    exam_services.publish(exam.id, actor)
    return f"published: {title}"


# --- Examination 2: sectional (CAT-style) ----------------------------------------------------


def build_aptitude_exam(actor) -> str:
    title = "Quantitative Aptitude — timed sections (demo)"
    exam = fresh_exam(title, "cat", actor)
    if exam is None:
        return f"exists: {title}"
    now = clock.now()
    chart = store_image(bar_chart_image(), "units-sold-bar-chart.png", actor)
    exam.description = "Three sections with their own 8-minute windows, taken in order. Demonstrates locked sections."
    exam.timing_mode = "individual"
    exam.sectional_timing = True
    exam.opens_at = now - timedelta(days=1)
    exam.latest_start_at = now + timedelta(days=90)
    exam.save()

    arith = node(exam, "Arithmetic", duration_seconds=8 * 60)
    di = node(exam, "Data interpretation", duration_seconds=8 * 60)
    lr = node(exam, "Logical reasoning", duration_seconds=8 * 60)

    a1 = q("demo-apt-01", "numerical", "numerical-no-penalty",
           "A shopkeeper marks an article $25\\%$ above its cost price and then allows a discount of $10\\%$ on "
           "the marked price. What is the profit percentage?",
           {"unit": "%"}, {"accepted": [{"type": "exact", "value": "12.5"}]},
           "Selling price $= 1.25 \\times 0.90 = 1.125$ times the cost, so the profit is $12.5\\%$.",
           title="Mark-up and discount", topics=["percentages"], difficulty="medium", estimated_time_seconds=120)
    a2 = q("demo-apt-02", "mcq", "mcq-3-1",
           "If $3x + 5 = 20$, what is the value of $x^2 - x$?",
           opts(("a", "$15$"), ("b", "$20$"), ("c", "$25$"), ("d", "$30$")),
           {"correct": ["b"]},
           "$3x = 15 \\Rightarrow x = 5$, so $x^2 - x = 25 - 5 = 20$.",
           title="Linear equation", topics=["algebra"], difficulty="easy", estimated_time_seconds=60)
    exam_services.add_items(exam, arith, [a1.id, a2.id])

    group, _ = PassageGroup.objects.update_or_create(
        external_id="demo-sales-chart",
        defaults=dict(
            title="Quarterly sales of two shops",
            content_md=f"The chart shows units sold by shops P and Q in four quarters.\n\n![Bar chart](asset:{chart.id})",
            created_by=actor,
        ),
    )
    d1 = q("demo-apt-03", "numerical", "numerical-no-penalty",
           "What is the total number of units sold by shop P in the year?", {}, {"accepted": [{"type": "exact", "value": "200"}]},
           "$40 + 55 + 35 + 70 = 200$.", title="Annual total", group=group, topics=["data interpretation"],
           difficulty="easy", estimated_time_seconds=60)
    d2 = q("demo-apt-04", "mcq", "mcq-3-1",
           "In which quarter did shop Q sell more units than shop P?",
           opts(("a", "Q1"), ("b", "Q2"), ("c", "Q3"), ("d", "Q4")), {"correct": ["c"]},
           "Only in Q3: Q sold 50 units against P's 35.", title="Comparing quarters", group=group,
           topics=["data interpretation"], difficulty="easy", estimated_time_seconds=45)
    exam_services.add_items(exam, di, [d1.id, d2.id])

    l1 = q("demo-apt-05", "mcq", "mcq-3-1",
           "What is the next term of the sequence $2, 6, 12, 20, 30, \\ldots$?",
           opts(("a", "$40$"), ("b", "$42$"), ("c", "$44$"), ("d", "$48$")), {"correct": ["b"]},
           "The terms are $n(n+1)$ for $n = 1, 2, 3, \\ldots$; the sixth term is $6 \\times 7 = 42$.",
           title="Number sequence", topics=["sequences"], difficulty="easy", estimated_time_seconds=60)
    l2 = q("demo-apt-06", "msq", "msq-exact-no-penalty",
           "All squares are rectangles. Some rectangles are not squares. Which statements **must** be true?",
           opts(("a", "Every square has four right angles."), ("b", "Some rectangles are squares."),
                ("c", "No rectangle is a square."), ("d", "Every rectangle is a square.")),
           {"correct": ["a", "b"]},
           "Squares are rectangles, so (a) holds and some rectangles (the squares) are squares, so (b) holds. "
           "(c) and (d) contradict the premises.",
           title="Syllogism", topics=["logic"], difficulty="medium", estimated_time_seconds=90)
    exam_services.add_items(exam, lr, [l1.id, l2.id])
    exam_services.publish(exam.id, actor)
    return f"published: {title}"


# --- Examination 3: global synchronised start (upcoming) ---------------------------------------


def build_global_exam(actor) -> str:
    title = "Units & Measurement — synchronised sprint (demo)"
    exam = fresh_exam(title, "gate", actor)
    if exam is None:
        return f"exists: {title}"
    now = clock.now()
    start = (now + timedelta(days=1)).replace(hour=4, minute=30, second=0, microsecond=0)
    exam.description = "Everyone starts together tomorrow; late entry closes 10 minutes after the start."
    exam.timing_mode = "global"
    exam.duration_seconds = 20 * 60
    exam.opens_at = start
    exam.late_entry_seconds = 10 * 60
    exam.save()
    sec = node(exam, "Measurement")
    m1 = q("demo-meas-01", "mcq", "gate-mcq-1",
           "Which instrument is most suitable for measuring the diameter of a thin wire?",
           opts(("a", "Metre rule"), ("b", "Vernier calipers"), ("c", "Screw gauge"), ("d", "Measuring tape")),
           {"correct": ["c"]},
           "A screw gauge typically resolves $0.01\\ \\text{mm}$, far finer than the alternatives.",
           title="Choosing an instrument", topics=["measurement"], difficulty="easy", estimated_time_seconds=45)
    m2 = q("demo-meas-02", "numerical", "numerical-no-penalty",
           "How many significant figures are there in $0.004050$?", {"integer_only": True},
           {"accepted": [{"type": "exact", "value": "4"}]},
           "Leading zeros are not significant; the digits 4, 0, 5 and the trailing 0 are: four figures.",
           title="Significant figures", topics=["measurement"], difficulty="medium", estimated_time_seconds=45)
    exam_services.add_items(exam, sec, [m1.id, m2.id])
    exam_services.publish(exam.id, actor)
    return f"published: {title}"


# --- Examination 4: completed and released -----------------------------------------------------


@contextmanager
def simulated_clock(start):
    """Temporarily move ``clock.now`` to a controllable time.

    Used only to replay the demo students' attempts "yesterday" with realistic
    gaps between questions, so time-spent analytics show plausible numbers.
    Every timing rule still runs through the normal services.
    """
    state = {"now": start}
    original = clock.now
    clock.now = lambda: state["now"]
    try:
        yield state
    finally:
        clock.now = original


def build_released_exam(actor) -> str:
    from apps.accounts.models import User
    from apps.attempts import services as attempt_services
    from apps.results import services as result_services

    title = "Motion and forces — practice round (demo, results released)"
    exam = fresh_exam(title, "custom", actor)
    if exam is None:
        return f"exists: {title}"
    real_now = clock.now()
    exam.description = "Already taken by three demo students; closed with scores and solutions released."
    exam.timing_mode = "window"
    exam.duration_seconds = 30 * 60
    exam.opens_at = real_now - timedelta(days=3)
    exam.closes_at = real_now + timedelta(days=30)
    exam.save()
    forces = node(exam, "Forces and motion")

    f1 = q("demo-rel-01", "mcq", "mcq-4-1",
           "A net force of $12\\ \\text{N}$ acts on a $3\\ \\text{kg}$ mass. What is its acceleration?",
           opts(("a", "$0.25\\ \\text{m s}^{-2}$"), ("b", "$4\\ \\text{m s}^{-2}$"),
                ("c", "$9\\ \\text{m s}^{-2}$"), ("d", "$36\\ \\text{m s}^{-2}$")),
           {"correct": ["b"]}, "$a = F/m = 12/3 = 4\\ \\text{m s}^{-2}$.",
           title="Newton's second law", topics=["dynamics"], difficulty="easy", estimated_time_seconds=45)
    f2 = q("demo-rel-02", "msq", "msq-jee-advanced",
           "A book rests on a table. Which statements are correct?",
           opts(("a", "The weight of the book and the normal force on it are equal in size."),
                ("b", "The weight and the normal force form a Newton's third-law pair."),
                ("c", "The net force on the book is zero."),
                ("d", "The book pushes down on the table with a force equal to its weight.")),
           {"correct": ["a", "c", "d"]},
           "(a), (c), (d) are correct. Weight and normal force act on the *same* body, so they are not a "
           "third-law pair; the pair of the normal force is the book's push on the table.",
           title="Forces on a resting book", topics=["dynamics"], difficulty="medium", estimated_time_seconds=90)
    f3 = q("demo-rel-03", "numerical", "numerical-penalty",
           "A stone falls from rest for $2\\ \\text{s}$ ($g = 9.8\\ \\text{m s}^{-2}$). How far does it fall, "
           "in metres?",
           {"unit": "m"}, {"accepted": [{"type": "tolerance", "value": "19.6", "absolute": "0.05"}]},
           "$s = \\tfrac12 g t^2 = \\tfrac12 \\times 9.8 \\times 4 = 19.6\\ \\text{m}$.",
           title="Free fall distance", topics=["kinematics"], difficulty="easy", estimated_time_seconds=60)
    f4 = q("demo-rel-04", "true_false", "true-false-1",
           "An object moving at constant velocity must have zero net force acting on it.",
           {}, {"correct": True},
           "True — by Newton's first law, constant velocity means no acceleration, so the net force is zero.",
           title="Constant velocity", topics=["dynamics"], difficulty="easy", estimated_time_seconds=20)
    f5 = q("demo-rel-05", "text", "text-exact",
           "What name is given to the tendency of a body to resist changes in its state of motion?",
           {"max_length": 40}, {"accepted": ["inertia"], "case_sensitive": False, "normalize_whitespace": True},
           "Inertia.", title="Inertia", topics=["dynamics"], difficulty="easy", estimated_time_seconds=20)
    questions = [f1, f2, f3, f4, f5]
    exam_services.add_items(exam, forces, [x.id for x in questions])
    exam_services.publish(exam.id, actor)

    # Each student's answers: (payload, marked_for_review, seconds spent before moving on).
    scripts = {
        "a@paperline.com": [({"selected": "b"}, False, 40), ({"selected": ["a", "c"]}, True, 110),
                            ({"value": "19.6"}, False, 75), ({"value": True}, False, 15), ({"value": "Inertia"}, False, 25)],
        "b@paperline.com": [({"selected": "b"}, False, 70), ({"selected": ["a", "b"]}, False, 95),
                            ({"value": "39.2"}, False, 120), ({"value": True}, False, 30), (None, False, 10)],
        # Student C: third distinct pattern (wrong option, partly right multi-select, right number, wrong T/F, wrong text).
        "c@paperline.com": [({"selected": "d"}, True, 55), ({"selected": ["c", "d"]}, False, 140),
                            ({"value": "19.6"}, False, 85), ({"value": False}, True, 25), ({"value": "Momentum"}, False, 20)],
    }
    for offset, (email, answers) in enumerate(scripts.items()):
        student = User.objects.get(email__iexact=email)
        with simulated_clock(real_now - timedelta(days=1, hours=2 - offset)) as sim:
            started = attempt_services.start_attempt(user=student, exam_id=exam.id, acknowledged=True)
            attempt_id, token = started["attempt_id"], started["session_token"]
            for question, (payload, marked, seconds) in zip(questions, answers):
                key = str(question.id)
                attempt_services.navigate(student, attempt_id, token, key, uuid4().hex)
                if payload is not None or marked:
                    attempt_services.save_response(
                        student, attempt_id, token, key,
                        data={"base_revision": 0, "op_id": uuid4().hex, "commit": False,
                              "payload": payload, "marked_for_review": marked},
                    )
                sim["now"] += timedelta(seconds=seconds)
            attempt_services.submit_by_student(student, attempt_id, token)
    attempt_services.close_exam(exam.id, actor)
    result_services.set_release(exam.id, actor, scores=True, solutions=True)
    return f"published, attempted, closed and released: {title}"


def seed_demo_exams() -> list[str]:
    from apps.accounts.models import User

    actor = User.objects.get(email__iexact="admin@paperline.com")
    lines = []
    for builder in (build_mechanics_exam, build_aptitude_exam, build_global_exam, build_released_exam):
        with transaction.atomic():
            lines.append(builder(actor))
    return lines
