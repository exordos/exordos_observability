#    Copyright 2026 Genesis Corporation.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

import re


# MetricsQL accepts numeric seconds and compound durations such as 1h30m.
_DURATION_PARTS = re.compile(
    r"(?:-?[0-9]+(?:\.[0-9]*)?(?:ms|[smhdwyi]))+(?:\$__interval)?|\$__interval",
    re.IGNORECASE | re.ASCII,
)


def _validate_duration(field: str, value: object) -> None:
    if isinstance(value, str) and value and value == value.strip():
        if _DURATION_PARTS.fullmatch(value):
            return
        if value[-1] in "0123456789.":
            try:
                float(value)
                return
            except ValueError:
                pass
    raise ValueError(f"{field} must be a duration string, for example 30s or 5m")


def validate_groups(groups: object) -> list[dict]:
    if not isinstance(groups, list) or not groups:
        raise ValueError("groups must contain at least one rule group")
    names = set()
    for group in groups:
        if not isinstance(group, dict) or group.keys() - {"name", "interval", "rules"}:
            raise ValueError("a group supports name, interval and rules")
        name = group.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError(
                "group names must be nonempty and unique within a rule set"
            )
        names.add(name)
        if "interval" in group:
            _validate_duration("interval", group["interval"])
        rules = group.get("rules")
        if not isinstance(rules, list) or not rules:
            raise ValueError("a group must contain at least one alerting rule")
        for rule in rules:
            _validate_rule(rule)
    return groups


def _validate_rule(rule: object) -> None:
    if not isinstance(rule, dict) or rule.keys() - {
        "alert",
        "expr",
        "for",
        "labels",
        "annotations",
    }:
        raise ValueError("a rule supports alert, expr, for, labels and annotations")
    for field in ("alert", "expr"):
        if not isinstance(rule.get(field), str) or not rule[field].strip():
            raise ValueError(f"{field} must be a nonempty string")
    if "for" in rule:
        _validate_duration("for", rule["for"])
    for field in ("labels", "annotations"):
        values = rule.get(field, {})
        if not isinstance(values, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in values.items()
        ):
            raise ValueError(f"{field} must map strings to strings")
    if {"alertname", "alertgroup", "__name__"} & rule.get("labels", {}).keys():
        raise ValueError("alertname, alertgroup and __name__ are reserved labels")
