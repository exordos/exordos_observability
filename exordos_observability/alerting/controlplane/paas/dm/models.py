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

import typing as tp

from gcl_sdk.agents.universal.dm import models as ua_models
from gcl_sdk.infra.dm import models as sdk_models
from restalchemy.dm import filters, properties, types
from restalchemy.dm import models as ra_models

from exordos_observability.alerting import constants as c
from exordos_observability.alerting.controlplane.dm import models
from exordos_observability.alerting.controlplane.infra.dm import models as infra_models


class AlertingInstanceNode(
    ra_models.ModelWithUUID, ua_models.TargetResourceKindAwareMixin
):
    status = properties.property(
        types.Enum([status.value for status in models.Status]),
        default=models.Status.NEW.value,
    )
    metrics = properties.property(types.Dict(), default=dict)
    rule_sets = properties.property(types.Dict(), default=dict)
    receivers = properties.property(types.Dict(), default=dict)
    configured = properties.property(types.Boolean(), default=True)

    @classmethod
    def get_resource_kind(cls) -> str:
        return c.NODE_KIND

    def get_resource_target_fields(self) -> tp.Collection[str]:
        return frozenset(("uuid", "metrics", "rule_sets", "receivers", "configured"))


class AlertingInstance(
    models.AlertingInstance,
    ua_models.InstanceWithDerivativesMixin,
    ua_models.DependenciesActiveReadinessMixin,
):
    __master_model__ = sdk_models.NodeSet
    __derivative_model_map__ = {c.NODE_KIND: AlertingInstanceNode}

    @classmethod
    def get_resource_kind(cls) -> str:
        return "alerting_instance"

    def get_readiness_dependencies(self) -> tp.Collection[ua_models.RI]:
        return (
            ua_models.RI(infra_models.AlertingInstance.get_resource_kind(), self.uuid),
        )

    def get_resource_target_fields(self) -> tp.Collection[str]:
        return models.INSTANCE_TARGET_FIELDS

    def get_actual_nodeset(self) -> sdk_models.NodeSet:
        resource = ua_models.Resource.objects.get_one(
            filters={
                "uuid": filters.EQ(self.uuid),
                "kind": filters.EQ(self.__master_model__.get_resource_kind()),
            }
        )
        return self.__master_model__.from_ua_resource(resource)

    def get_rule_sets(self):
        return models.AlertRuleSet.objects.get_all(
            filters={"instance": filters.EQ(self)}
        )

    def get_receivers(self):
        return models.AlertReceiver.objects.get_all(
            filters={"instance": filters.EQ(self)}
        )
