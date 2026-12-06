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

import subprocess
import uuid

import pytest
import yaml

from exordos_observability.alerting import constants as c
from exordos_observability.alerting.controlplane.paas.dm import models as paas_models
from exordos_observability.alerting.dataplane import driver as dp


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "AGENT_DIR", tmp_path / "agent")
    monkeypatch.setattr(c, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(c, "SERVICE_USER", None)
    validation = []
    actions = []

    def validate(binary, args, content):
        validation.append((binary, content))
        invalid = "INVALID_EXPRESSION" in content
        return subprocess.CompletedProcess(
            args, int(invalid), "", "invalid query" if invalid else ""
        )

    monkeypatch.setattr(dp, "_run_validation", validate)
    monkeypatch.setattr(
        dp, "_systemctl", lambda action, unit: actions.append((action, unit))
    )
    return validation, actions


def configuration(**kwargs):
    return dp.AlertingInstance(
        uuid=uuid.uuid4(),
        metrics={
            "url": "http://metrics:8428",
            "username": "reader",
            "password": "secret",
        },
        **kwargs,
    )


def bundle(expression):
    return {
        "groups": [
            {"name": "health", "rules": [{"alert": "NodeDown", "expr": expression}]}
        ]
    }


def test_dump_restore_and_diff(runtime):
    validation, actions = runtime
    uid = str(uuid.uuid4())
    other_uid = str(uuid.uuid4())
    instance = configuration(
        rule_sets={uid: bundle("up == 0"), other_uid: bundle("nginx_up == 0")}
    )
    instance.dump_to_dp()
    assert actions == [("reload-or-restart", c.ALERTMANAGER), ("restart", c.VMALERT)]
    data = yaml.safe_load((c.CONFIG_DIR / "rules.yaml").read_text())
    assert {group["name"] for group in data["groups"]} == {
        f"{uid}/health",
        f"{other_uid}/health",
    }

    restored = dp.AlertingInstance(uuid=instance.uuid)
    restored.restore_from_dp()
    assert restored.rule_sets == instance.rule_sets
    assert restored.metrics == instance.metrics
    assert restored.receivers == instance.receivers
    assert restored.status == "ACTIVE"

    before = validation.copy(), actions.copy()
    instance.dump_to_dp()
    assert (validation, actions) == before

    instance.rule_sets = {uid: bundle("up == 0")}
    instance.dump_to_dp()
    assert actions[-1] == ("reload-or-restart", c.VMALERT)
    assert other_uid not in (c.CONFIG_DIR / "rules.yaml").read_text()


@pytest.mark.parametrize(
    "content", [None, "groups: [", "groups: {}", "groups: [{name: unmanaged}]"]
)
def test_unreadable_rules_with_empty_target(runtime, content):
    instance = configuration()
    instance.dump_to_dp()
    path = c.CONFIG_DIR / "rules.yaml"
    if content is None:
        path.unlink()
    else:
        path.write_text(content)
    instance.restore_from_dp()
    assert instance.rule_sets == {}
    assert not instance.configured
    instance.dump_to_dp()
    assert instance.configured


def test_invalid_replacement_fails_every_attempt_before_any_write(runtime):
    validation, actions = runtime
    configuration(rule_sets={"first": bundle("up == 0")}).dump_to_dp()
    previous_files = {p: p.read_bytes() for p in c.CONFIG_DIR.iterdir()}
    actions.clear()
    validation.clear()
    candidate = {
        "first": bundle("INVALID_EXPRESSION"),
        "second": bundle("nginx_up == 0"),
    }
    for attempt in (1, 2):
        with pytest.raises(ValueError, match="invalid query"):
            configuration(rule_sets=candidate).dump_to_dp()
        assert (
            validation == [("/usr/bin/vmalert", dp._render_rules(candidate))] * attempt
        )
        assert {p: p.read_bytes() for p in previous_files} == previous_files
        assert not actions


def test_removing_last_rule_set_applies_empty_rules(runtime):
    validation, actions = runtime
    configuration(rule_sets={"first": bundle("up == 0")}).dump_to_dp()
    validation.clear()
    configuration().dump_to_dp()
    assert not validation
    assert yaml.safe_load((c.CONFIG_DIR / "rules.yaml").read_text()) == {"groups": []}
    assert actions[-1] == ("reload-or-restart", c.VMALERT)


def test_failed_reload_reinstates_previous_rules(runtime, monkeypatch):
    _, actions = runtime
    configuration(rule_sets={"first": bundle("up == 0")}).dump_to_dp()

    def reload(action, service):
        actions.append((action, service))
        if action == "reload-or-restart":
            raise subprocess.CalledProcessError(1, "systemctl")

    monkeypatch.setattr(dp, "_systemctl", reload)
    with pytest.raises(subprocess.CalledProcessError):
        configuration(rule_sets={"first": bundle("up > 0")}).dump_to_dp()
    assert "up == 0" in (c.CONFIG_DIR / "rules.yaml").read_text()
    assert actions[-1] == ("restart", c.VMALERT)


def test_webhook_receivers_round_trip_and_reload(runtime):
    _, actions = runtime
    receivers = {
        "authenticated": {
            "kind": "webhook",
            "url": "https://alerts.example/first",
            "bearer_token": "secret",
        },
        "public": {
            "kind": "webhook",
            "url": "https://alerts.example/second",
            "bearer_token": None,
        },
    }
    instance = configuration(receivers=receivers)
    instance.dump_to_dp()
    config_path = c.CONFIG_DIR / "alertmanager.yaml"
    config = yaml.safe_load(config_path.read_text())
    assert config["route"]["routes"] == [
        {"receiver": name, "continue": True} for name in receivers
    ]
    hooks = {
        receiver["name"]: receiver["webhook_configs"][0]
        for receiver in config["receivers"]
        if "webhook_configs" in receiver
    }
    assert hooks["authenticated"] == {
        "url": "https://alerts.example/first",
        "send_resolved": True,
        "timeout": "10s",
        "http_config": {
            "follow_redirects": False,
            "authorization": {"credentials": "secret"},
        },
    }
    assert hooks["public"]["url"] == "https://alerts.example/second"
    assert hooks["public"]["http_config"] == {"follow_redirects": False}

    restored = dp.AlertingInstance(uuid=instance.uuid)
    restored.restore_from_dp()
    assert restored.receivers == receivers
    assert restored.configured is True

    actions.clear()
    instance.dump_to_dp()
    assert not actions

    instance.receivers = {"public": receivers["public"]}
    instance.dump_to_dp()
    assert actions == [("reload-or-restart", c.ALERTMANAGER)]
    config = yaml.safe_load(config_path.read_text())
    assert config["route"]["routes"] == [{"receiver": "public", "continue": True}]
    assert {receiver["name"] for receiver in config["receivers"]} == {
        "discard",
        "public",
    }


def test_reprovisions_runtime_files_after_image_replacement(runtime):
    _, actions = runtime
    configuration(rule_sets={"first": bundle("up == 0")}).dump_to_dp()
    for path in c.CONFIG_DIR.iterdir():
        path.unlink()
    actions.clear()

    instance = configuration(rule_sets={"first": bundle("up == 0")})
    instance.restore_from_dp()
    assert instance.status == "ERROR"
    configuration(rule_sets={"first": bundle("up == 0")}).dump_to_dp()
    assert actions == [("reload-or-restart", c.ALERTMANAGER), ("restart", c.VMALERT)]


def test_sdk_reconciles_meta_and_working_files(runtime):
    _, actions = runtime
    node = paas_models.AlertingInstanceNode(
        uuid=uuid.uuid4(),
        metrics={
            "url": "http://metrics",
            "username": "reader",
            "password": "db-secret",
        },
        rule_sets={"first": bundle("up == 0")},
        receivers={
            "hook": {
                "kind": "webhook",
                "url": "https://example.org",
                "bearer_token": "hook-secret",
            },
            "public": {
                "kind": "webhook",
                "url": "https://example.org/public",
                "bearer_token": None,
            },
        },
    )
    target = node.to_ua_resource(master=uuid.uuid4())
    driver = dp.AlertingCapabilityDriver()
    assert driver.create(target).hash == target.hash
    driver.finalize()
    meta_path = c.AGENT_DIR / "alerting_meta.json"
    stored = meta_path.read_text()
    assert "db-secret" not in stored and "hook-secret" not in stored

    driver._storage.load()
    assert driver.list(c.NODE_KIND)[0].hash == target.hash

    rules = c.CONFIG_DIR / "rules.yaml"
    original_rules = rules.read_text()
    rules.write_text("# local comment\n" + original_rules)
    assert driver.list(c.NODE_KIND)[0].hash == target.hash
    rules.write_text(original_rules.replace("up == 0", "up == 1"))
    actual = driver.list(c.NODE_KIND)[0]
    assert actual.value["rule_sets"] == {"first": bundle("up == 1")}
    assert actual.hash != target.hash
    assert driver.update(target).hash == target.hash

    extra_uid = str(uuid.uuid4())
    extra_rules = bundle("up > 0")
    document = yaml.safe_load(original_rules)
    document["groups"].append(
        {**extra_rules["groups"][0], "name": f"{extra_uid}/health"}
    )
    rules.write_text(yaml.safe_dump(document))
    actual = driver.list(c.NODE_KIND)[0]
    assert actual.value["rule_sets"] == {**node.rule_sets, extra_uid: extra_rules}
    assert actual.value["configured"] is True
    assert actual.hash != target.hash
    assert driver.update(target).hash == target.hash
    assert rules.read_text() == original_rules

    alertmanager = c.CONFIG_DIR / "alertmanager.yaml"
    document = yaml.safe_load(alertmanager.read_text())
    reordered = {"route": document["route"], "receivers": document["receivers"]}
    alertmanager.write_text(
        "# local comment\n" + yaml.safe_dump(reordered, sort_keys=False)
    )
    assert driver.list(c.NODE_KIND)[0].hash == target.hash

    document["route"]["group_wait"] = "5m"
    alertmanager.write_text(yaml.safe_dump(document))
    actual = driver.list(c.NODE_KIND)[0]
    assert actual.value["receivers"] == node.receivers
    assert actual.value["configured"] is False
    assert actual.hash != target.hash
    assert driver.update(target).hash == target.hash
    assert yaml.safe_load(alertmanager.read_text())["route"]["group_wait"] == "30s"

    for name, old, new in [
        ("metrics-password", "db-secret", "other-password"),
        ("metrics.json", "reader", "someone"),
    ]:
        path = c.CONFIG_DIR / name
        original = path.read_text()
        path.write_text(original.replace(old, new))
        assert driver.list(c.NODE_KIND)[0].hash != target.hash
        assert driver.update(target).hash == target.hash
        assert path.read_text() == original

    # Files may already match if the process died immediately before reload.
    dp._reload_pending().touch()
    actions.clear()
    assert driver.list(c.NODE_KIND)[0].hash != target.hash
    assert driver.update(target).hash == target.hash
    assert actions == [("reload-or-restart", c.ALERTMANAGER), ("restart", c.VMALERT)]
    driver.delete(target)
    assert not list(c.CONFIG_DIR.iterdir())
    assert driver.list(c.NODE_KIND) == []
