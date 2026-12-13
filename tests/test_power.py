"""Offline tests for the power audit parser and keep-awake guard."""

from __future__ import annotations

from lexbrief.power import audit
from lexbrief.power.keep_awake import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, KeepAwake

POWERCFG_SLEEP = """
Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)
  Subgroup GUID: 238c9fa8-0aad-41ed-83f4-97be242c8f20  (Sleep)
    GUID Alias: SUB_SLEEP
    Power Setting GUID: 29f6c1db-86c6-4292-9c28-d8b36df39334  (Sleep after)
      GUID Alias: STANDBYIDLE
      Current AC Power Setting Index: 0x00000000
      Current DC Power Setting Index: 0x00000000
    Power Setting GUID: 9d7815a6-7ee4-497e-8888-515a05f02364  (Hibernate after)
      GUID Alias: HIBERNATEIDLE
      Current AC Power Setting Index: 0x00278d00
      Current DC Power Setting Index: 0x0003f480
    Power Setting GUID: 94d3a615-a899-4ac5-ae2b-e4d8f634367f  (Hybrid sleep)
      GUID Alias: HYBRIDSLEEP
      Current AC Power Setting Index: 0x00000001
      Current DC Power Setting Index: 0x00000001
"""


def test_parse_settings_maps_aliases_and_hex_values():
    settings = audit.parse_settings(POWERCFG_SLEEP)

    assert settings["STANDBYIDLE"] == {"ac": 0, "dc": 0}
    assert settings["HIBERNATEIDLE"] == {"ac": 2592000, "dc": 259200}
    assert settings["HYBRIDSLEEP"] == {"ac": 1, "dc": 1}


def test_parse_settings_records_a_setting_without_an_alias():
    output = """
Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)
  Subgroup GUID: 2a737441-1930-4402-8d77-b2bebba308a3  (USB settings)
    Power Setting GUID: 48e6b7a6-50f5-4782-a5d4-53bb8f07e226  (USB selective suspend setting)
      Possible Setting Index: 000
      Current AC Power Setting Index: 0x00000001
      Current DC Power Setting Index: 0x00000001
"""

    settings = audit.parse_settings(output)

    assert settings[audit.SETTING_USBSUSPEND] == {"ac": 1, "dc": 1}


def test_evaluate_passes_when_every_desired_value_matches():
    groups: dict[str, dict[str, dict[str, int]]] = {}
    for desired in audit.DESIRED.values():
        groups.setdefault(desired["group_guid"], {})[desired["setting_guid"]] = {
            "ac": desired["ac"],
            "dc": desired["dc"],
        }

    results = audit.evaluate(groups)

    assert len(results) == len(audit.DESIRED)
    assert all(result["ok"] for result in results)


def test_evaluate_accepts_alias_keys_when_guid_is_unavailable():
    groups = {
        audit.GROUP_SLEEP: {
            "STANDBYIDLE": {"ac": 0, "dc": 0},
        }
    }

    results = {result["alias"]: result for result in audit.evaluate(groups)}

    assert results["STANDBYIDLE"]["ok"] is True


def test_evaluate_flags_a_lid_action_mismatch():
    groups: dict[str, dict[str, dict[str, int]]] = {}
    for desired in audit.DESIRED.values():
        groups.setdefault(desired["group_guid"], {})[desired["setting_guid"]] = {
            "ac": desired["ac"],
            "dc": desired["dc"],
        }
    groups[audit.GROUP_BUTTONS][audit.SETTING_LIDACTION] = {"ac": 1, "dc": 1}

    results = {result["alias"]: result for result in audit.evaluate(groups)}

    assert results["LIDACTION"]["ok"] is False
    assert results["LIDACTION"]["actual"] == {"ac": 1, "dc": 1}


def test_evaluate_flags_missing_settings():
    results = {result["alias"]: result for result in audit.evaluate({})}

    assert all(result["ok"] is False for result in results.values())
    assert results["STANDBYIDLE"]["actual"] == {"ac": None, "dc": None}


def test_keep_awake_sets_and_clears_the_request():
    calls: list[int] = []

    def recorder(flags: int) -> bool:
        calls.append(flags)
        return True

    guard = KeepAwake(recorder)
    with guard as active:
        assert active.active is True

    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]
    assert guard.active is False


def test_keep_awake_reports_unsupported_platform():
    guard = KeepAwake(lambda flags: False)

    with guard:
        assert guard.active is False

    assert guard.active is False
