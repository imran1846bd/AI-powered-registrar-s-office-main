import pytest

from registrar_agent.shared.errors import AccessDenied, ToolNotPermitted
from registrar_agent.shared.models import Role
from registrar_agent.tools.base import InvalidToolArguments


def test_agent_cannot_use_tool_outside_its_allow_list(system, rc_for):
    rc = rc_for("S1001", Role.STUDENT)
    with pytest.raises(ToolNotPermitted):
        system.agents["scheduling"].use(rc, "enroll_student", student_id="S1001",
                                        section_id="SP2027-CS410-01")


def test_tool_layer_denies_and_audits_unauthorized_reads(system, rc_for):
    rc = rc_for("S1002", Role.STUDENT)
    with pytest.raises(AccessDenied):
        system.agents["records"].use(rc, "get_student_profile", student_id="S1001")
    [entry] = system.audit.recent(student_id="S1001")
    assert (entry["actor_id"], entry["outcome"]) == ("S1002", "denied")


def test_disclosure_to_advisor_is_audited_but_self_access_is_not(system, rc_for):
    system.agents["records"].use(rc_for("S1001", Role.STUDENT), "get_student_profile",
                                 student_id="S1001")
    assert system.audit.recent(student_id="S1001") == []

    system.agents["records"].use(rc_for("F2001", Role.FACULTY), "get_student_profile",
                                 student_id="S1001")
    [entry] = system.audit.recent(student_id="S1001")
    assert entry["basis"].startswith("academic advisor")


@pytest.mark.parametrize("arguments", [
    {},                                          # missing required argument
    {"student_id": "S1001", "extra": "x"},       # unknown argument
])
def test_model_arguments_are_validated(system, rc_for, arguments):
    with pytest.raises(InvalidToolArguments):
        system.agents["records"].use(rc_for("S1001", Role.STUDENT), "get_holds", **arguments)


def test_model_arguments_are_coerced_to_declared_types(system, rc_for):
    entries = system.agents["compliance"].use(rc_for("A9001", Role.ADMIN), "read_audit_log",
                                              limit="2")
    assert isinstance(entries, list)


def test_every_tool_offered_to_a_model_has_a_valid_schema(system):
    for agent in system.agents.values():
        for schema in system.tools.schemas(agent.tools):
            fn = schema["function"]
            assert fn["description"] and fn["parameters"]["type"] == "object"
            assert set(fn["parameters"]["required"]) <= set(fn["parameters"]["properties"])
