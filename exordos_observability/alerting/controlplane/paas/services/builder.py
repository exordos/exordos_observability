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

import logging
import typing as tp
import uuid as sys_uuid

import bazooka
from gcl_sdk.agents.universal.dm import models as ua_models
from gcl_sdk.paas.services import builder
from restalchemy.storage import exceptions as storage_exceptions

from exordos_observability.alerting import constants as c
from exordos_observability.alerting.controlplane.dm import models as cp_models
from exordos_observability.alerting.controlplane.paas.dm import models
from exordos_observability.common.client import create_core_client

LOG = logging.getLogger(__name__)


class AlertingInstanceBuilder(builder.PaaSBuilder):
    def __init__(
        self,
        core_username: str,
        core_password: str,
        core_api_base_url: str,
        project_id: sys_uuid.UUID,
        instance_model: type[models.AlertingInstance] = models.AlertingInstance,
    ):
        super().__init__(instance_model)
        # The Core artifact registry belongs to the nil project.
        self._cclient = create_core_client(
            core_username=core_username,
            core_password=core_password,
            core_api_base_url=core_api_base_url,
            project_id=project_id,
            use_project_scope=False,
        )
        self._http = bazooka.Client(default_timeout=5)

    def _actualize_rule_sets(
        self,
        instance: models.AlertingInstance,
        actual: models.AlertingInstanceNode | None,
    ) -> dict[str, dict]:
        # Load every source before changing any child state.
        loaded = [
            (item, item.source.load_groups(self._cclient, self._http, item.resolved))
            for item in instance.get_rule_sets()
        ]
        rule_sets = {}
        for item, (groups, resolved) in loaded:
            uid = str(item.uuid)
            rule_set = {"groups": groups}
            status = cp_models.Status.IN_PROGRESS.value
            if actual is not None and actual.rule_sets.get(uid) == rule_set:
                status = cp_models.Status.ACTIVE.value
            item.resolved = resolved
            item.status = status
            item.update_without_notifying_parent()
            rule_sets[uid] = rule_set
        return rule_sets

    def _actualize_receivers(
        self,
        instance: models.AlertingInstance,
        actual: models.AlertingInstanceNode | None,
    ) -> dict[str, dict]:
        receivers = {}
        for item in instance.get_receivers():
            uid = str(item.uuid)
            receiver = item.delivery.to_dp()
            receivers[uid] = receiver
            status = cp_models.Status.IN_PROGRESS.value
            if actual is not None and actual.receivers.get(uid) == receiver:
                status = cp_models.Status.ACTIVE.value
            item.status = status
            item.update_without_notifying_parent()
        return receivers

    @staticmethod
    def agent_uuid_by_node(node_uuid: sys_uuid.UUID) -> sys_uuid.UUID:
        return sys_uuid.uuid5(node_uuid, c.ELEMENT)

    def schedule_paas_objects(
        self,
        instance: ua_models.InstanceWithDerivativesMixin,
        paas_objects: tp.Collection[ua_models.TargetResourceKindAwareMixin],
    ) -> dict[sys_uuid.UUID, tp.Collection[ua_models.TargetResourceKindAwareMixin]]:
        return {entity.uuid: [entity] for entity in paas_objects}

    def _build_paas_objects(
        self,
        instance: models.AlertingInstance,
        paas_collection: builder.PaaSCollection,
    ) -> tp.Collection[models.AlertingInstanceNode]:
        try:
            nodeset = instance.get_actual_nodeset()
        except storage_exceptions.RecordNotFound:
            LOG.debug("Nodeset for alerting instance %s is not ready", instance.uuid)
            return []

        node_uuid = next(iter(nodeset.nodes), None)
        if node_uuid is None:
            return []

        agent_uuid = self.agent_uuid_by_node(sys_uuid.UUID(str(node_uuid)))
        actual = next(
            (
                pair.actual
                for pair in paas_collection.paas_objects
                if pair.target.uuid == agent_uuid
            ),
            None,
        )
        rule_sets = self._actualize_rule_sets(instance, actual)
        receivers = self._actualize_receivers(instance, actual)
        return [
            models.AlertingInstanceNode(
                uuid=agent_uuid,
                metrics={
                    "url": instance.metrics_url,
                    "username": instance.metrics_auth.username,
                    "password": instance.metrics_auth.password,
                },
                rule_sets=rule_sets,
                receivers=receivers,
            )
        ]

    def create_paas_objects(
        self, instance: models.AlertingInstance
    ) -> tp.Collection[models.AlertingInstanceNode]:
        return self._build_paas_objects(
            instance, builder.PaaSCollection(paas_objects=())
        )

    def actualize_paas_objects(
        self,
        instance: models.AlertingInstance,
        paas_collection: builder.PaaSCollection,
    ) -> tp.Collection[models.AlertingInstanceNode]:
        return self._build_paas_objects(instance, paas_collection)

    def actualize_paas_objects_source_master(
        self,
        instance: models.AlertingInstance,
        master_instance: ua_models.InstanceWithDerivativesMixin,
        paas_collection: builder.PaaSCollection,
    ) -> tp.Collection[models.AlertingInstanceNode]:
        # Rebuild and reschedule the derivative when the NodeSet replaces its node.
        return self.actualize_paas_objects(instance, paas_collection)
