from __future__ import annotations

from app.agents.specs import AGENT_SPECS


def test_agent_specs_ids_match_dict_keys():
    for key, spec in AGENT_SPECS.items():
        assert spec.id == key


def test_agent_specs_have_non_empty_tool_names():
    for spec in AGENT_SPECS.values():
        assert spec.tool_names


def test_agent_specs_have_name_description_and_system_prompt():
    for spec in AGENT_SPECS.values():
        assert spec.name
        assert spec.description
        assert spec.system_prompt


def test_expected_specialized_agents_exist():
    assert {"coding", "research", "files", "system"}.issubset(AGENT_SPECS.keys())
