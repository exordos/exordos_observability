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

from gcl_iam.api import controllers as iam
from restalchemy.api import (
    constants,
    controllers,
    field_permissions,
    packers,
    resources,
)
from restalchemy.common import exceptions

from exordos_observability.alerting.controlplane.dm import models


class AlertingController(controllers.RoutesListController):
    __TARGET_PATH__ = "/v1/types/alerting/"


class AlertingCredentialsPacker(packers.MultipartPacker):
    _credential_fields = frozenset(("metrics_auth", "delivery"))

    def pack_resource(self, obj):
        result = super().pack_resource(obj)
        if isinstance(result, dict):
            return {
                name: value
                for name, value in result.items()
                if name not in self._credential_fields
            }
        return result

    def _parse_value(self, name, value, prop):
        try:
            return super()._parse_value(name, value, prop)
        except (exceptions.RestAlchemyException, TypeError, ValueError):
            if name in self._credential_fields:
                # Kind-model parse errors can include the input value.
                raise exceptions.ParseError(value=f"invalid {name}") from None
            raise


def resource(model, *, read_only=(), hidden=(), write_only=()):
    permissions = field_permissions.Permissions
    fields = {name: {constants.ALL: permissions.RO} for name in read_only}
    fields.update({name: {constants.ALL: permissions.HIDDEN} for name in hidden})
    fields.update(
        {
            name: {
                constants.ALL: permissions.HIDDEN,
                constants.CREATE: permissions.RW,
                constants.UPDATE: permissions.RW,
            }
            for name in write_only
        }
    )
    return resources.ResourceByRAModel(
        model_class=model,
        convert_underscore=False,
        process_filters=True,
        fields_permissions=field_permissions.FieldsPermissions(
            default=permissions.RW,
            fields=fields,
        ),
    )


class VersionController(
    iam.PolicyBasedWithoutProjectController, controllers.BaseResourceControllerPaginated
):
    __policy_service_name__ = "exordos_observability"
    __policy_name__ = "alerting_version"
    __resource__ = resource(models.AlertingVersion, read_only=("version_ref",))


class MetricsAuthRequired(exceptions.ValidationErrorException):
    message = "Provide metrics_auth when updating metrics_url."


class InstanceController(
    iam.PolicyBasedController, controllers.BaseResourceControllerPaginated
):
    __policy_service_name__ = "exordos_observability"
    __policy_name__ = "alerting_instance"
    __packer__ = AlertingCredentialsPacker
    __resource__ = resource(
        models.AlertingInstance,
        read_only=("status", "ipsv4"),
        write_only=("metrics_auth",),
    )

    def update(self, uuid, **kwargs):
        if "metrics_url" in kwargs and kwargs.get("metrics_auth") is None:
            raise MetricsAuthRequired()
        return super().update(uuid, **kwargs)


class RuleSetController(
    iam.NestedPolicyBasedController, controllers.BaseNestedResourceControllerPaginated
):
    __policy_service_name__ = "exordos_observability"
    __policy_name__ = "alert_rule_set"
    __pr_name__ = "instance"
    __resource__ = resource(
        models.AlertRuleSet, read_only=("status",), hidden=("resolved",)
    )


class ReceiverController(
    iam.NestedPolicyBasedController, controllers.BaseNestedResourceControllerPaginated
):
    __policy_service_name__ = "exordos_observability"
    __policy_name__ = "alert_receiver"
    __packer__ = AlertingCredentialsPacker
    __pr_name__ = "instance"
    __resource__ = resource(
        models.AlertReceiver, read_only=("status",), write_only=("delivery",)
    )
