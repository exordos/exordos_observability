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

import importlib
import types
import uuid
from unittest import mock

import pytest
from gcl_sdk.paas.services import builder as paas_builder
from restalchemy.dm import models as ra_models

from exordos_observability.alerting import constants, definition
from exordos_observability.alerting.controlplane.api import routes
from exordos_observability.alerting.controlplane.dm import (
    auth,
    delivery,
    models,
    sources,
)
from exordos_observability.alerting.controlplane.infra.dm import models as infra_models
from exordos_observability.alerting.controlplane.paas.dm import models as paas_models
from exordos_observability.alerting.controlplane.paas.services import builder
from exordos_observability.alerting.dataplane import driver


@pytest.fixture
def instance():
    return paas_models.AlertingInstance(
        name="alerting",
        project_id=uuid.uuid4(),
        cpu=1,
        ram=1024,
        version_ref="urn:exordos:alerting:version:image",
        metrics_url="http://metrics:8428",
        metrics_auth=auth.BasicAuth(username="reader", password="secret"),
    )


@pytest.fixture
def instance_builder(instance, monkeypatch):
    monkeypatch.setattr(builder.client, "create_core_client", mock.Mock())
    return builder.AlertingInstanceBuilder(
        core_username="builder",
        core_password="secret",
        core_api_base_url="http://core",
        project_id=instance.project_id,
    )


def test_plugin_registers_nested_resources():
    plugin = definition.AlertingDefinition()
    assert plugin.get_type_route() is routes.AlertingRoute
    registered_models = {}
    for path, model_ref in plugin.get_agent_models().items():
        module_name, class_name = model_ref.split(":")
        registered_models[path] = getattr(
            importlib.import_module(module_name), class_name
        )
    assert registered_models == {
        "versions": models.AlertingVersion,
        "instances": infra_models.AlertingInstance,
        "instances.rule_sets": models.AlertRuleSet,
        "instances.receivers": models.AlertReceiver,
    }


def test_resolves_new_artifact_and_reuses_saved_content(
    instance, instance_builder, monkeypatch
):
    client = instance_builder._cclient
    client.filter.return_value = [{"uri": "http://repo/alerts.yaml"}]
    instance_builder._http = mock.Mock()
    instance_builder._http.get.return_value.text = """
groups:
  - name: availability
    rules:
      - alert: TargetDown
        expr: up == 0
"""
    urn = f"urn:artifacts:{uuid.uuid4()}"
    rule_set = models.AlertRuleSet(
        instance=instance,
        project_id=instance.project_id,
        source=sources.ArtifactRules(urn=urn),
    )
    monkeypatch.setattr(
        paas_models.AlertingInstance, "get_rule_sets", lambda _: [rule_set]
    )
    monkeypatch.setattr(
        models.AlertRuleSet, "update_without_notifying_parent", mock.Mock()
    )
    rule_sets = instance_builder._actualize_rule_sets(instance, None)
    assert instance_builder._actualize_rule_sets(instance, None) == rule_sets
    client.filter.assert_called_once_with("/v1/repo/artifacts/", urn=urn)
    instance_builder._http.get.assert_called_once_with("http://repo/alerts.yaml")

    new_urn = f"urn:artifacts:{uuid.uuid4()}"
    rule_set.source = sources.ArtifactRules(urn=new_urn)
    instance_builder._http.get.return_value.text = "groups: [invalid]"
    with pytest.raises(ValueError, match="a group supports name, interval and rules"):
        instance_builder._actualize_rule_sets(instance, None)
    assert rule_set.resolved == {"urn": urn, **rule_sets[str(rule_set.uuid)]}


def test_reconciliation_retries_missing_artifact(
    instance, instance_builder, monkeypatch
):
    urn = f"urn:artifacts:{uuid.uuid4()}"
    rule_set = models.AlertRuleSet(
        instance=instance,
        project_id=instance.project_id,
        source=sources.ArtifactRules(urn=urn),
        status=models.Status.IN_PROGRESS.value,
    )
    save = mock.Mock()
    update_instance = mock.Mock()
    monkeypatch.setattr(ra_models.ModelWithTimestamp, "update", save)
    monkeypatch.setattr(paas_models.AlertingInstance, "update", update_instance)
    nodeset = types.SimpleNamespace(nodes={str(uuid.uuid4()): {}})
    monkeypatch.setattr(
        paas_models.AlertingInstance, "get_actual_nodeset", lambda _: nodeset
    )
    monkeypatch.setattr(
        paas_models.AlertingInstance, "get_rule_sets", lambda _: [rule_set]
    )
    monkeypatch.setattr(paas_models.AlertingInstance, "get_receivers", lambda _: [])
    client = instance_builder._cclient
    client.filter.side_effect = [[], [{"uri": "http://repo/alerts.yaml"}]]
    instance_builder._http = mock.Mock()
    instance_builder._http.get.return_value.text = """
groups:
  - name: availability
    rules:
      - alert: TargetDown
        expr: up == 0
"""
    collection = paas_builder.PaaSCollection(())
    with pytest.raises(LookupError, match="artifact is missing"):
        instance_builder.actualize_paas_objects(instance, collection)
    assert rule_set.resolved == {}
    save.assert_not_called()

    (target,) = instance_builder.actualize_paas_objects(instance, collection)
    assert target.rule_sets[str(rule_set.uuid)] == {
        "groups": rule_set.resolved["groups"]
    }
    assert rule_set.resolved["urn"] == urn
    assert client.filter.call_count == 2
    assert rule_set.status == models.Status.IN_PROGRESS.value
    save.assert_called_once_with()
    update_instance.assert_not_called()


def test_inline_recording_rules_are_rejected(instance):
    rule_set = models.AlertRuleSet(
        instance=instance,
        project_id=instance.project_id,
        source=sources.InlineRules(
            groups=[
                {"name": "capacity", "rules": [{"record": "busy", "expr": "up"}]},
            ]
        ),
    )
    with pytest.raises(ValueError, match="a rule supports"):
        rule_set.prepare()


@pytest.mark.parametrize("field", ["for", "interval"])
def test_inline_duration_validation(field):
    rule = {"alert": "Down", "expr": "up == 0"}
    group = {"name": "health", "rules": [rule]}
    owner = group if field == "interval" else rule
    owner[field] = "five minutes"
    source = sources.InlineRules(groups=[group])
    with pytest.raises(ValueError, match=field):
        source.validate_source()
    for duration in ("0", "0.5", "250ms", "1h30m"):
        owner[field] = duration
        sources.InlineRules(groups=[group]).validate_source()


def test_derived_node_reports_only_desired_values_in_target_hash():
    node = paas_models.AlertingInstanceNode(uuid=uuid.uuid4())
    target = node.to_ua_resource(master=uuid.uuid4())
    applied = driver.AlertingInstance.from_ua_resource(target)
    applied.status = "ACTIVE"
    actual = applied.to_ua_resource(target.kind)
    assert target.hash == actual.hash
    assert actual.value["status"] == "ACTIVE"


def test_reconciles_using_current_nodeset_agent(
    instance, instance_builder, monkeypatch
):
    node_uuid = uuid.uuid4()
    nodeset = types.SimpleNamespace(nodes={str(node_uuid): {}})
    rule_set = types.SimpleNamespace(
        uuid=uuid.uuid4(),
        source=sources.InlineRules(
            groups=[{"name": "health", "rules": [{"alert": "Down", "expr": "up == 0"}]}]
        ),
        resolved={},
        update_without_notifying_parent=mock.Mock(),
    )
    receiver = types.SimpleNamespace(
        uuid=uuid.uuid4(),
        project_id=instance.project_id,
        delivery=delivery.Webhook(url="http://receiver"),
        update_without_notifying_parent=mock.Mock(),
    )
    monkeypatch.setattr(
        paas_models.AlertingInstance, "get_actual_nodeset", lambda _: nodeset
    )
    monkeypatch.setattr(
        paas_models.AlertingInstance, "get_rule_sets", lambda _: [rule_set]
    )
    monkeypatch.setattr(
        paas_models.AlertingInstance, "get_receivers", lambda _: [receiver]
    )

    (previous_target,) = instance_builder.create_paas_objects(instance)
    assert previous_target.rule_sets[str(rule_set.uuid)] == {
        "groups": rule_set.source.groups
    }
    assert rule_set.resolved == {}
    instance_builder._cclient.filter.assert_not_called()
    assert rule_set.status == models.Status.IN_PROGRESS.value
    rule_set.update_without_notifying_parent.assert_called_with()
    assert receiver.status == models.Status.IN_PROGRESS.value
    receiver.update_without_notifying_parent.assert_called_with()

    replacement_uuid = uuid.uuid4()
    nodeset.nodes = {str(replacement_uuid): {}}
    old_node_data = paas_builder.PaaSCollection(
        (paas_builder.PaaSResourcePair(previous_target, previous_target),)
    )
    (target,) = instance_builder.actualize_paas_objects_source_master(
        instance, nodeset, old_node_data
    )
    assert target.uuid == uuid.uuid5(replacement_uuid, constants.ELEMENT)
    assert instance_builder.schedule_paas_objects(instance, [target]) == {
        target.uuid: [target]
    }
    assert rule_set.status == models.Status.IN_PROGRESS.value
    rule_set.update_without_notifying_parent.assert_called_with()
    assert receiver.status == models.Status.IN_PROGRESS.value
    receiver.update_without_notifying_parent.assert_called_with()

    actual = paas_models.AlertingInstanceNode(
        uuid=target.uuid,
        rule_sets=target.rule_sets,
        receivers=target.receivers,
    )
    node_data = paas_builder.PaaSCollection(
        (
            paas_builder.PaaSResourcePair(previous_target, previous_target),
            paas_builder.PaaSResourcePair(target, actual),
        )
    )
    instance_builder.actualize_paas_objects(instance, node_data)
    assert rule_set.status == models.Status.ACTIVE.value
    rule_set.update_without_notifying_parent.assert_called_with()
    assert receiver.status == models.Status.ACTIVE.value
    receiver.update_without_notifying_parent.assert_called_with()
