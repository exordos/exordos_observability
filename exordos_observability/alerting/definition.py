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

from exordos_metapaas.registry import PaaSDefinition

from exordos_observability.alerting import constants
from exordos_observability.migrations import MIGRATIONS_PATH


class AlertingDefinition(PaaSDefinition):
    slug = constants.SLUG
    element_name = constants.ELEMENT

    def get_type_route(self):
        from exordos_observability.alerting.controlplane.api import routes

        return routes.AlertingRoute

    def get_migrations_path(self):
        return MIGRATIONS_PATH

    def get_builders(self, core_username, core_password, core_api_base_url, project_id):
        from exordos_observability.alerting.controlplane.infra.dm.models import (
            AlertingInstance as InfraAlertingInstance,
        )
        from exordos_observability.alerting.controlplane.infra.services.builder import (
            CoreInfraBuilder,
        )
        from exordos_observability.alerting.controlplane.paas.dm.models import (
            AlertingInstance as PaaSAlertingInstance,
        )
        from exordos_observability.alerting.controlplane.paas.services.builder import (
            AlertingInstanceBuilder,
        )

        return [
            CoreInfraBuilder(
                core_username=core_username,
                core_password=core_password,
                core_api_base_url=core_api_base_url,
                project_id=project_id,
                instance_model=InfraAlertingInstance,
            ),
            AlertingInstanceBuilder(
                core_username=core_username,
                core_password=core_password,
                core_api_base_url=core_api_base_url,
                project_id=project_id,
                instance_model=PaaSAlertingInstance,
            ),
        ]

    def get_agent_models(self):
        package = "exordos_observability.alerting.controlplane"
        return {
            "versions": f"{package}.dm.models:AlertingVersion",
            "instances": f"{package}.infra.dm.models:AlertingInstance",
            "instances.rule_sets": f"{package}.dm.models:AlertRuleSet",
            "instances.receivers": f"{package}.dm.models:AlertReceiver",
        }

    def get_agent_filters(self):
        return {
            "versions": "description",
            "instances": "project_id",
            "instances.rule_sets": "project_id",
            "instances.receivers": "project_id",
        }
