import pytest

from apps.grading import api
from apps.grading.builtin import BUILTIN_PRESETS, ensure_builtin_presets
from apps.grading.models import GradingPreset, GradingPresetVersion

EXPECTED_KEYS = {
    "mcq-4-1", "mcq-3-1", "mcq-1-0", "gate-mcq-1", "gate-mcq-2", "true-false-1", "msq-exact-no-penalty",
    "msq-exact-penalty", "msq-jee-advanced", "msq-proportional", "msq-weighted", "msq-correct-minus-incorrect",
    "msq-combination", "msq-rules-example", "numerical-no-penalty", "numerical-penalty", "text-exact",
    "matching-all-or-nothing", "matching-per-pair", "ordering-all-or-nothing", "ordering-per-position",
    "multi-numeric-per-field",
    # V2 additions
    "numerical-sigfig-4-0", "numerical-decimals-4-1", "msq-pick-2-correct-minus-incorrect",
    "msq-threshold-example", "msq-groups-example",
}  # fmt: skip


def test_all_builtin_keys_are_defined():
    assert {p[0] for p in BUILTIN_PRESETS} == EXPECTED_KEYS


@pytest.mark.parametrize("key,name,description,strategy,params", BUILTIN_PRESETS)
def test_builtin_presets_validate_cleanly(key, name, description, strategy, params):
    assert api.validate_strategy_params(strategy, params) == []
    assert api.marking_summary(__import__("apps.grading.strategies", fromlist=["x"]).get_strategy(strategy).types[0], strategy, params)


@pytest.mark.django_db
def test_presets_exist_after_migrate_and_ensure_is_idempotent():
    assert set(GradingPreset.objects.filter(is_builtin=True).values_list("key", flat=True)) == EXPECTED_KEYS
    assert ensure_builtin_presets() == 0
    assert GradingPresetVersion.objects.filter(preset__is_builtin=True).count() == len(EXPECTED_KEYS)
    v = GradingPresetVersion.objects.get(preset__key="mcq-4-1", version=1)
    assert (v.strategy, v.params) == ("fixed", {"correct": "4", "incorrect": "-1", "unanswered": "0"})


@pytest.mark.django_db
def test_missing_builtin_is_recreated_but_existing_untouched():
    GradingPresetVersion.objects.filter(preset__key="text-exact").delete()
    GradingPreset.objects.filter(key="text-exact").delete()
    GradingPreset.objects.filter(key="mcq-4-1").update(name="Renamed by admin")
    assert ensure_builtin_presets() == 1
    assert GradingPreset.objects.get(key="mcq-4-1").name == "Renamed by admin"


@pytest.mark.django_db
def test_versions_are_immutable():
    version = GradingPresetVersion.objects.get(preset__key="mcq-4-1", version=1)
    version.params = {"correct": "9"}
    with pytest.raises(RuntimeError):
        version.save()
