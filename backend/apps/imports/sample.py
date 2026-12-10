"""
Builder for the sample ZIP (``GET sample.zip`` and ``manage.py build_sample_zip``).

The sample (format 1.1) is original content written for Paperline, and doubles
as the reference for the format: it uses every question type, a passage group,
a subsection and questions directly under a section, an image-only question, a
solution image, JEE-style partial marking, one custom preset shipped in
``presets.json``, a question *pool* with a pinned question and interchangeable
variants (``variant_key``), an optional / response-limited section, and
verification metadata (``verification_status``, ``source``, ``generated_by``). Images are drawn with Pillow at build time, so the
repository stores no binary fixtures.
"""

from __future__ import annotations

import io
import json
import math

from PIL import Image, ImageDraw, ImageFont

from .archive import build_zip
from .schemas import FORMAT_NAME, FORMAT_VERSION

_INK = (31, 41, 55)
_GRID = (226, 232, 240)
_ACCENT = (37, 99, 235)
_FILL = (191, 219, 254)


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)  # scalable when Pillow has FreeType
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def velocity_time_graph(shade: bool = False) -> bytes:
    """v-t graph: 0->4 m/s in 2 s, constant until 5 s, back to 0 at 7 s (area = 20 m)."""
    w, h, left, right, top, bottom = 640, 400, 70, 610, 40, 340
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    small, label = _font(14), _font(16)

    def px(t: float, v: float) -> tuple[float, float]:
        return left + (right - left) * t / 7, bottom - (bottom - top) * v / 5

    for t in range(8):
        d.line([px(t, 0), px(t, 5)], fill=_GRID)
        d.text((px(t, 0)[0] - 4, bottom + 8), str(t), fill=_INK, font=small)
    for v in range(6):
        d.line([px(0, v), px(7, v)], fill=_GRID)
        d.text((left - 24, px(0, v)[1] - 8), str(v), fill=_INK, font=small)
    points = [px(0, 0), px(2, 4), px(5, 4), px(7, 0)]
    if shade:
        d.polygon(points, fill=_FILL)
        d.text((px(0.7, 0)[0], px(0, 1.2)[1]), "A1", fill=_INK, font=label)
        d.text((px(3.2, 0)[0], px(0, 2.2)[1]), "A2", fill=_INK, font=label)
        d.text((px(5.8, 0)[0] - 6, px(0, 1.0)[1]), "A3", fill=_INK, font=label)
    d.line([px(0, 0), px(7, 0)], fill=_INK, width=2)
    d.line([px(0, 0), px(0, 5)], fill=_INK, width=2)
    d.line(points, fill=_ACCENT, width=4)
    d.text((right - 40, bottom + 28), "t (s)", fill=_INK, font=label)
    d.text((left - 60, top - 28), "v (m/s)", fill=_INK, font=label)
    return _png(img)


def _zigzag(d: ImageDraw.ImageDraw, x0: int, x1: int, y: int) -> None:
    n, amp = 6, 12
    step = (x1 - x0) / n
    pts = [(x0, y)] + [(x0 + step * (i + 0.5), y + (amp if i % 2 == 0 else -amp)) for i in range(n)] + [(x1, y)]
    d.line(pts, fill=_INK, width=3)


def circuit_diagram() -> bytes:
    """A 12 V battery with R1 = 4 ohm and R2 = 2 ohm in series."""
    img = Image.new("RGB", (640, 320), "white")
    d = ImageDraw.Draw(img)
    font = _font(18)
    l, r, t, b = 90, 550, 70, 250
    d.line([(l, t), (200, t)], fill=_INK, width=3)
    _zigzag(d, 200, 340, t)
    d.line([(340, t), (r, t)], fill=_INK, width=3)
    d.line([(r, t), (r, b)], fill=_INK, width=3)
    d.line([(r, b), (340, b)], fill=_INK, width=3)
    _zigzag(d, 200, 340, b)
    d.line([(200, b), (l, b)], fill=_INK, width=3)
    d.line([(l, b), (l, 170)], fill=_INK, width=3)
    d.line([(l, 100), (l, t)], fill=_INK, width=3)
    d.line([(l - 24, 100), (l + 24, 100)], fill=_INK, width=4)  # battery: long plate (+)
    d.line([(l - 12, 125), (l + 12, 125)], fill=_INK, width=4)  # short plate (-)
    d.line([(l, 125), (l, 170)], fill=_INK, width=3)
    d.text((l + 30, 100), "12 V", fill=_INK, font=font)
    d.text((235, t - 44), "R1 = 4 ohm", fill=_INK, font=font)
    d.text((235, b + 24), "R2 = 2 ohm", fill=_INK, font=font)
    return _png(img)


def triangle_question() -> bytes:
    """An image-only question: the whole question text is part of the picture."""
    img = Image.new("RGB", (640, 380), "white")
    d = ImageDraw.Draw(img)
    font, big = _font(18), _font(20)
    a, c = (110, 320), (410, 320)
    height = 150 / math.tan(math.radians(40))
    b = (260, 320 - height)
    d.polygon([a, b, c], outline=_INK, width=3)
    for name, p, dx, dy in (("A", a, -26, 4), ("B", b, -6, -28), ("C", c, 8, 4)):
        d.text((p[0] + dx, p[1] + dy), name, fill=_INK, font=big)
    d.text((b[0] - 22, b[1] + 26), "80 deg", fill=_ACCENT, font=font)
    d.text((24, 16), "In the figure, AB = BC and angle ABC = 80 degrees.", fill=_INK, font=big)
    d.text((24, 346), "Options: (a) 40   (b) 50   (c) 60   (d) 80      Find angle BAC (degrees).", fill=_INK, font=font)
    return _png(img)


# --- Content --------------------------------------------------------------------------------------------


def _dump(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _options(*texts: str) -> dict:
    return {"options": [{"id": chr(ord("a") + i), "content_md": t} for i, t in enumerate(texts)]}


def _question(order: int, qid: str, qtype: str, preset: str, definition: dict, answer_key: dict, **extra) -> dict:
    doc = {"id": qid, "order": order, "type": qtype}
    doc.update({k: v for k, v in extra.items() if k in ("title",)})
    doc["preset"] = preset
    doc["definition"] = definition
    doc["answer_key"] = answer_key
    doc.update({k: v for k, v in extra.items() if k not in ("title",)})
    return doc


def build_sample_files() -> dict[str, bytes | str]:
    files: dict[str, bytes | str] = {}

    def put(path: str, content: str | bytes) -> None:
        files[path] = content

    def put_question(directory: str, doc: dict, text: str, solution: str | None, assets: dict[str, bytes] | None = None):
        put(f"{directory}/question.json", _dump(doc))
        put(f"{directory}/question.md", text.strip("\n") + "\n")
        if solution:
            put(f"{directory}/solution.md", solution.strip("\n") + "\n")
        for name, data in (assets or {}).items():
            put(f"{directory}/assets/{name}", data)

    # -- exam ----------------------------------------------------------------------------------------
    put(
        "exam.json",
        _dump(
            {
                "format": FORMAT_NAME,
                "format_version": FORMAT_VERSION,
                "id": "sample-exam",
                "title": "Paperline sample examination",
                "description": "A small mixed-type paper that demonstrates the Paperline ZIP format.",
                "timing": {
                    "mode": "window",
                    "duration_minutes": 120,
                    "opens_at": "2030-01-10T04:00:00+00:00",
                    "closes_at": "2030-01-10T10:00:00+00:00",
                    "allow_shortened_attempts": False,
                    "sectional_timing": False,
                },
                "policies": {
                    "navigation": {"mode": "free", "lock_on_commit": False},
                    "shuffle": {"options": True},
                    "calculator": "scientific",
                },
            }
        ),
    )
    put(
        "instructions.md",
        "This is a **sample** paper. Answers are saved automatically.\n\n"
        "* Single-correct questions: choose one option.\n"
        "* Multiple-correct questions: choose every correct option; wrong options are penalised.\n"
        "* Numerical questions: type the value, e.g. `9.8`.\n",
    )
    put(
        "presets.json",
        _dump(
            {
                "presets": [
                    {
                        "key": "sample-numerical-3-0",
                        "version": 1,
                        "name": "Sample numerical +3 / 0",
                        "description": "3 marks for a correct value, nothing for a wrong or missing one. Range partial credit awards a fraction of 3.",
                        "strategy": "fixed",
                        "params": {"correct": "3", "incorrect": "0", "unanswered": "0"},
                    }
                ]
            }
        ),
    )

    # -- section 1: physics ------------------------------------------------------------------------------
    p = "01-physics"
    put(f"{p}/section.json", _dump({"id": "physics", "title": "Physics", "order": 1}))
    put(f"{p}/instructions.md", "Take $g = 10\\,\\text{m/s}^2$ unless stated otherwise.\n")

    put_question(
        f"{p}/001-velocity-time-graph",
        _question(
            1, "phys-vt-graph", "mcq", "mcq-4-1@1", _options("12 m", "16 m", "20 m", "24 m"), {"correct": ["c"]},
            title="Displacement from a v-t graph", difficulty="easy", topics=["kinematics", "graphs"], estimated_time_seconds=90,
        ),
        "The figure shows the velocity-time graph of a particle moving along a straight line.\n\n"
        "![Velocity-time graph](assets/vt-graph.png)\n\n"
        "The displacement of the particle from $t = 0$ to $t = 7\\,\\text{s}$ is:",
        "The displacement equals the area under the graph (see the shaded regions).\n\n"
        "![Areas under the graph](assets/vt-graph-areas.png)\n\n"
        "$$s = \\tfrac12(2)(4) + (3)(4) + \\tfrac12(2)(4) = 4 + 12 + 4 = 20\\,\\text{m}$$",
        {"vt-graph.png": velocity_time_graph(), "vt-graph-areas.png": velocity_time_graph(shade=True)},
    )

    c = f"{p}/01-choice"
    put(f"{c}/subsection.json", _dump({"id": "physics-choice", "title": "Choice questions", "order": 1}))
    put(f"{c}/instructions.md", "Questions in this part have fixed options.\n")
    put_question(
        f"{c}/001-energy",
        _question(
            1, "phys-mcq-energy", "mcq", "mcq-4-1@1",
            _options("$\\sqrt{gh}$", "$\\sqrt{2gh}$", "$2gh$", "$\\sqrt{gh/2}$"), {"correct": ["b"]},
            title="Speed of a falling ball", difficulty="easy", topics=["energy"],
            source="import", verification_status="verified",
        ),
        "A ball of mass $m$ is dropped from rest at height $h$. Neglecting air resistance, its speed just before it hits the ground is:",
        "By conservation of energy $mgh = \\tfrac12 mv^2$, so $v = \\sqrt{2gh}$.",
    )
    put_question(
        f"{c}/002-circular-motion",
        _question(
            2, "phys-msq-circular", "msq", "msq-jee-advanced@1",
            _options(
                "The speed is constant.",
                "The velocity is constant.",
                "The acceleration points towards the centre.",
                "The net work done by the centripetal force in one revolution is zero.",
            ),
            {"correct": ["a", "c", "d"]},
            title="Uniform circular motion", difficulty="medium", topics=["circular motion"],
        ),
        "A particle moves in a circle with constant speed. Which of the following statements are correct? (More than one may be correct.)",
        "Speed is constant but the velocity direction changes, so (b) is false. The acceleration is centripetal and the force is "
        "perpendicular to the displacement, so it does no work.",
    )
    put_question(
        f"{c}/003-volt",
        _question(3, "phys-tf-volt", "true_false", "true-false-1@1", {}, {"correct": True}, title="SI unit of potential"),
        "The SI unit of electric potential is the volt.",
        "One volt is one joule per coulomb.",
    )

    n = f"{p}/02-numerical"
    put(f"{n}/subsection.json", _dump({"id": "physics-numerical", "title": "Numerical value", "order": 2}))
    put_question(
        f"{n}/001-pendulum",
        _question(
            1, "phys-num-g", "numerical", "sample-numerical-3-0@1",
            {"unit": "m/s^2", "integer_only": False},
            {
                "accepted": [{"type": "tolerance", "value": "9.8", "absolute": "0.05"}],
                "partial": [{"match": {"type": "range", "min": "9.5", "max": "10.1"}, "fraction": "1/2"}],
            },
            title="g from a pendulum", difficulty="medium", topics=["oscillations"],
        ),
        "A simple pendulum of length $L = 1.00\\,\\text{m}$ has a period $T = 2.007\\,\\text{s}$. "
        "Using $T = 2\\pi\\sqrt{L/g}$, find $g$ in $\\text{m/s}^2$ (two decimal places).",
        "$g = 4\\pi^2 L / T^2 = 4\\pi^2 (1.00) / (2.007)^2 \\approx 9.80\\,\\text{m/s}^2$.\n\n"
        "Answers within $\\pm 0.05$ earn full marks; values from 9.5 to 10.1 earn half marks.",
    )
    put_question(
        f"{n}/002-projectile",
        _question(
            2, "phys-multi-projectile", "multi_numerical", "multi-numeric-per-field@1",
            {"fields": [{"id": "f1", "label": "Time of flight $T$", "unit": "s"}, {"id": "f2", "label": "Maximum height $H$", "unit": "m"}]},
            {
                "fields": {
                    "f1": {"accepted": [{"type": "exact", "value": "2"}]},
                    "f2": {"accepted": [{"type": "tolerance", "value": "5", "absolute": "0.1"}]},
                }
            },
            title="Projectile", difficulty="medium", topics=["projectiles"],
        ),
        "A projectile is launched at $20\\,\\text{m/s}$ at $30^\\circ$ above the horizontal ($g = 10\\,\\text{m/s}^2$). Find the time of flight and the maximum height.",
        "$T = 2u\\sin\\theta/g = 2$ s and $H = (u\\sin\\theta)^2/2g = 5$ m.",
    )

    g = f"{p}/03-passage"
    put(f"{g}/subsection.json", _dump({"id": "physics-passage", "title": "Comprehension", "order": 3}))
    grp = f"{g}/001-series-circuit"
    put(f"{grp}/group.json", _dump({"id": "grp-circuit", "title": "Series circuit", "order": 1}))
    put(
        f"{grp}/passage.md",
        "A $12\\,\\text{V}$ battery of negligible internal resistance is connected to two resistors in series, "
        "$R_1 = 4\\,\\Omega$ and $R_2 = 2\\,\\Omega$, as shown.\n\n![Series circuit](assets/circuit.png)\n",
    )
    put(f"{grp}/assets/circuit.png", circuit_diagram())
    put_question(
        f"{grp}/001-current",
        _question(
            1, "phys-grp-current", "numerical", "numerical-no-penalty@1", {"unit": "A", "integer_only": False},
            {"accepted": [{"type": "exact", "value": "2"}]}, title="Circuit current", topics=["circuits"],
        ),
        "Find the current in the circuit, in amperes.",
        "$I = V/(R_1 + R_2) = 12/6 = 2\\,\\text{A}$.",
    )
    put_question(
        f"{grp}/002-voltage",
        _question(
            2, "phys-grp-voltage", "mcq", "mcq-4-1@1", _options("4 V", "6 V", "8 V", "12 V"), {"correct": ["c"]},
            title="Voltage across R1", topics=["circuits"],
        ),
        "The potential difference across $R_1$ is:",
        "$V_1 = I R_1 = 2 \\times 4 = 8\\,\\text{V}$.",
    )

    # -- section 2: mathematics -----------------------------------------------------------------------------
    m = "02-mathematics"
    put(f"{m}/section.json", _dump({"id": "maths", "title": "Mathematics", "order": 2}))
    put_question(
        f"{m}/001-isosceles-triangle",
        _question(
            1, "math-img-triangle", "mcq", "mcq-4-1@1", _options("$40^\\circ$", "$50^\\circ$", "$60^\\circ$", "$80^\\circ$"),
            {"correct": ["b"]}, title="Isosceles triangle (image-only question)", topics=["geometry"],
        ),
        "![Question: find angle BAC](assets/triangle.png)",
        "Since $AB = BC$, the base angles are equal: $\\angle BAC = (180^\\circ - 80^\\circ)/2 = 50^\\circ$.",
        {"triangle.png": triangle_question()},
    )
    s = f"{m}/01-short-answers"
    put(f"{s}/subsection.json", _dump({"id": "math-short", "title": "Short answers", "order": 1}))
    put_question(
        f"{s}/001-pi",
        _question(
            1, "math-pi", "numerical", "numerical-no-penalty@1", {"integer_only": False},
            {"accepted": [{"type": "range", "min": "3.14", "max": "3.15", "min_inclusive": True, "max_inclusive": False}]},
            title="Value of pi", topics=["constants"],
        ),
        "Write the value of $\\pi$ correct to two decimal places.",
        "$\\pi = 3.14159\\ldots \\approx 3.14$.",
    )
    put_question(
        f"{s}/002-centroid",
        _question(
            2, "math-text-centroid", "text", "text-exact@1", {"max_length": 40},
            {"accepted": ["centroid", "the centroid"], "case_sensitive": False, "normalize_whitespace": True},
            title="Meeting point of medians", topics=["geometry"],
        ),
        "What is the name of the point where the three medians of a triangle meet?",
        "The medians of a triangle are concurrent at the **centroid**.",
    )
    put_question(
        f"{s}/003-derivatives",
        _question(
            3, "math-match-deriv", "matching", "matching-per-pair@1",
            {
                "left": [
                    {"id": "l1", "content_md": "$\\sin x$"},
                    {"id": "l2", "content_md": "$e^{x}$"},
                    {"id": "l3", "content_md": "$\\ln x$"},
                ],
                "right": [
                    {"id": "r1", "content_md": "$e^{x}$"},
                    {"id": "r2", "content_md": "$\\cos x$"},
                    {"id": "r3", "content_md": "$1/x$"},
                    {"id": "r4", "content_md": "$-\\sin x$"},
                ],
            },
            {"pairs": {"l1": "r2", "l2": "r1", "l3": "r3"}},
            title="Match functions with derivatives", topics=["calculus"],
        ),
        "Match each function in the left column with its derivative in the right column.",
        "$(\\sin x)' = \\cos x$, $(e^x)' = e^x$, $(\\ln x)' = 1/x$.",
    )
    put_question(
        f"{s}/004-ordering",
        _question(
            4, "math-order-numbers", "ordering", "ordering-all-or-nothing@1",
            {
                "items": [
                    {"id": "i1", "content_md": "$\\sqrt{2}$"},
                    {"id": "i2", "content_md": "$2$"},
                    {"id": "i3", "content_md": "$\\tfrac{1}{2}$"},
                    {"id": "i4", "content_md": "$\\tfrac{\\pi}{2}$"},
                ]
            },
            {"order": ["i3", "i1", "i4", "i2"]},
            title="Order numbers", topics=["number sense"],
        ),
        "Arrange the numbers in **increasing** order.",
        "$\\tfrac12 = 0.5 < \\sqrt2 \\approx 1.414 < \\tfrac{\\pi}{2} \\approx 1.571 < 2$.",
    )
    # -- section 3: a question pool (format 1.1: node policies, variant keys, pinned question) ----------------------------
    pool = "03-pool"
    put(
        f"{pool}/section.json",
        _dump({"id": "pool", "title": "Pool: 3 of 5 questions", "order": 3, "policies": {"shuffle": True, "pool": {"draw": 3}}}),
    )
    put(f"{pool}/instructions.md", "Each student receives **three** of the five questions below. The first is always included.\n")
    mcq = "mcq-4-1@1"
    put_question(
        f"{pool}/001-always-included",
        _question(
            1, "pool-always", "mcq", mcq, _options("90", "180", "270", "360"), {"correct": ["b"]},
            title="Always delivered (pinned)", topics=["geometry"], pin_position=True,
        ),
        "The interior angles of a triangle add up to how many degrees?",
        "The angle sum of a triangle in Euclidean geometry is $180^\\circ$.",
    )
    for n, (qid, txt, opts, ans) in enumerate(
        [
            ("pool-var-a1", "What is $7 \\times 8$?", ("54", "56", "58", "64"), "b"),
            ("pool-var-a2", "What is $6 \\times 9$?", ("52", "54", "56", "63"), "b"),
        ],
        start=2,
    ):
        put_question(
            f"{pool}/{n:03d}-multiplication-{n - 1}",
            _question(
                n, qid, "mcq", mcq, _options(*opts), {"correct": [ans]},
                title=f"Multiplication variant {n - 1}", topics=["arithmetic"], variant_key="pool-multiplication",
            ),
            txt,
            "Multiply and compare with the options.",
        )
    put_question(
        f"{pool}/004-prime",
        _question(
            4, "pool-prime", "mcq", mcq, _options("21", "27", "29", "33"), {"correct": ["c"]},
            title="Which number is prime?", topics=["number theory"],
            generated_by="ai", source="ai_import", verification_status="needs_review",
            verification_note="Converted by an AI assistant from a photographed worksheet; the key has not been checked by a teacher.",
        ),
        "Which of the following numbers is prime?",
        "$29$ has no divisors other than $1$ and $29$; $21 = 3 \\cdot 7$, $27 = 3^3$, $33 = 3 \\cdot 11$.",
    )
    put_question(
        f"{pool}/005-square-root",
        _question(
            5, "pool-sqrt", "mcq", mcq, _options("$\\sqrt{2}$", "$2$", "$4$", "$8$"), {"correct": ["b"]},
            title="Square root of four", topics=["arithmetic"],
        ),
        "What is the positive square root of $4$?",
        "$2^2 = 4$.",
    )

    # -- section 4: optional questions (attempt any two) -------------------------------------------------------------------
    opt = "04-optional"
    put(
        f"{opt}/section.json",
        _dump(
            {
                "id": "optional",
                "title": "Optional: attempt any two",
                "order": 4,
                "policies": {"response_limit": {"count": 2, "mode": "limit"}, "navigation": "free", "question_timer_seconds": 120},
            }
        ),
    )
    put(f"{opt}/instructions.md", "Answer **at most two** of the three questions. A third answer is not accepted.\n")
    for n, (qid, text_, value) in enumerate(
        [
            ("opt-1", "Evaluate $3 + 4$.", "7"),
            ("opt-2", "Evaluate $10 - 6$.", "4"),
            ("opt-3", "Evaluate $2 \\times 5$.", "10"),
        ],
        start=1,
    ):
        put_question(
            f"{opt}/{n:03d}-arithmetic-{n}",
            _question(
                n, qid, "numerical", "numerical-no-penalty@1", {"integer_only": True},
                {"accepted": [{"type": "exact", "value": value}]}, title=f"Optional question {n}", topics=["arithmetic"],
            ),
            text_,
            f"The result is ${value}$.",
        )
    return files


def build_sample_zip() -> bytes:
    return build_zip(build_sample_files())
