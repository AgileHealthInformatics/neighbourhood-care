"""DO-02 to DO-04, DO-10 to DO-12: non-compensatory decision rules."""
from catalogue import decision_engine as D
from catalogue import content as C


def A(i, crit, outcome, mitigation=""):
    return D.Assessed(i, crit, outcome, mitigation=mitigation)


def test_mandatory_failure_cannot_be_compensated():  # DO-02
    items = [A("R1", "mandatory", D.PASS), A("R2", "mandatory", D.FAIL)] + [A(f"R{i}", "desirable", D.PASS) for i in range(3, 20)]
    d = D.decide(items)
    assert d.status == D.UNSUPPORTED and [b.id for b in d.blocking] == ["R2"]


def test_conditional_needs_a_defined_alternative():  # DO-03
    assert D.decide([A("R1", "mandatory", D.PASS), A("R2", "conditional", D.FAIL, "Phone the team")]).status == D.CONDITIONALLY
    assert D.decide([A("R1", "mandatory", D.PASS), A("R2", "conditional", D.FAIL)]).status == D.UNSUPPORTED


def test_unknown_unavailable_and_stale_never_pass():  # DO-04
    for o in (D.UNKNOWN, D.UNAVAILABLE, D.STALE, D.NOT_ASSESSED, D.ERROR):
        assert D.decide([A("R1", "mandatory", D.PASS), A("R2", "mandatory", o)]).status == D.NOT_ASSURED


def test_fail_dominates_unavailable():
    assert D.decide([A("R1", "mandatory", D.UNAVAILABLE), A("R2", "mandatory", D.FAIL)]).status == D.UNSUPPORTED


def test_zero_records_is_not_applicable():  # DO-10
    assert D.quantitative(0, 0, 95) == D.NOT_APPLICABLE
    assert D.decide([A("R1", "mandatory", D.NOT_APPLICABLE)]).status == D.D_NOT_APPLICABLE


def test_threshold_uses_unrounded_value():  # DO-11
    # 1899 of 2000 is 94.95%, which rounds to 95.0 for display but does not meet 95
    assert round(100 * 1899 / 2000, 1) == 95.0
    assert D.quantitative(1899, 2000, 95) == D.FAIL


def test_unknown_instances_are_neither_passes_nor_failures():
    assert D.quantitative(96, 100, 95, unknown=3) == D.PASS  # passes whatever the unknowns turn out to be
    assert D.quantitative(90, 100, 95, unknown=3) == D.FAIL  # fails whatever the unknowns turn out to be
    assert D.quantitative(93, 100, 95, unknown=5, cause=D.UNAVAILABLE) == D.UNAVAILABLE


def test_every_requirement_has_explicit_criticality():  # DO-01
    for dc in C.DECISION_CONTEXTS:
        for q in dc.requirements:
            assert q.criticality in ("mandatory", "conditional", "desirable"), (dc.id, q.id)
            if q.criticality == "conditional":
                assert q.mitigation, f"{dc.id} {q.id} is conditional without an alternative"


def test_supported_is_not_safety_certification():  # DO-12
    assert "not a clinical safety assessment" in D.SAFETY_NOTE
