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

from restalchemy.api import routes

from exordos_observability.alerting.controlplane.api import controllers


class VersionRoute(routes.Route):
    __controller__ = controllers.VersionController


class RuleSetRoute(routes.Route):
    __controller__ = controllers.RuleSetController


class ReceiverRoute(routes.Route):
    __controller__ = controllers.ReceiverController


class InstanceRoute(routes.Route):
    __controller__ = controllers.InstanceController
    rule_sets = routes.route(RuleSetRoute, resource_route=True)
    receivers = routes.route(ReceiverRoute, resource_route=True)


class AlertingRoute(routes.Route):
    __controller__ = controllers.AlertingController
    __allow_methods__ = [routes.FILTER]
    instances = routes.route(InstanceRoute)
    versions = routes.route(VersionRoute)
