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

from exordos_metapaas import registry

from exordos_observability import migrations
from exordos_observability.alerting import constants


class AlertingDefinition(registry.PaaSDefinition):
    slug = constants.SLUG
    element_name = constants.ELEMENT

    def get_type_route(self):
        from exordos_observability.alerting.controlplane.api import routes

        return routes.AlertingRoute

    def get_migrations_path(self):
        return migrations.MIGRATIONS_PATH

    def get_builders(self, core_username, core_password, core_api_base_url, project_id):
        from exordos_observability.alerting.controlplane.infra.dm import (
            models as infra_models,
        )
        from exordos_observability.alerting.controlplane.infra.services import (
            builder as infra_builder,
        )
        from exordos_observability.alerting.controlplane.paas.dm import (
            models as paas_models,
        )
        from exordos_observability.alerting.controlplane.paas.services import (
            builder as paas_builder,
        )

        return [
            infra_builder.CoreInfraBuilder(
                core_username=core_username,
                core_password=core_password,
                core_api_base_url=core_api_base_url,
                project_id=project_id,
                instance_model=infra_models.AlertingInstance,
            ),
            paas_builder.AlertingInstanceBuilder(
                core_username=core_username,
                core_password=core_password,
                core_api_base_url=core_api_base_url,
                project_id=project_id,
                instance_model=paas_models.AlertingInstance,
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
