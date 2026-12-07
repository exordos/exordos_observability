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

import json
import uuid
from unittest import mock

import pytest
import webob
from restalchemy.api import constants, contexts
from restalchemy.common import exceptions

from exordos_observability.alerting.controlplane.api import controllers
from exordos_observability.alerting.controlplane.dm import auth, models


@pytest.fixture(autouse=True)
def iam_context(monkeypatch):
    context = mock.Mock()
    context.iam_context.introspection_info.return_value = {}
    monkeypatch.setattr(controllers.iam.contexts, "get_context", lambda: context)


@pytest.fixture(
    params=[
        (
            controllers.InstanceController,
            "metrics_auth",
            {"kind": "basic", "username": "reader", "password": "private-value"},
        ),
        (
            controllers.ReceiverController,
            "delivery",
            {
                "kind": "webhook",
                "url": "https://example.invalid/alert",
                "bearer_token": "private-value",
            },
        ),
    ],
    ids=["metrics-auth", "receiver-delivery"],
)
def credential_field(request):
    return request.param


@pytest.mark.parametrize(
    "method", [constants.CREATE, constants.UPDATE, constants.GET, constants.FILTER]
)
def test_credentials_are_write_only(credential_field, method):
    controller_type, field, value = credential_field
    request = webob.Request.blank(f"/?fields=name&fields={field}")
    request.api_context = contexts.RequestContext(request)
    request.api_context.set_active_method(method)
    controller = controller_type(request)

    kind_model = controller.get_resource().get_field(field).get_type()
    if method in (constants.CREATE, constants.UPDATE):
        packer = controller.get_packer(constants.CONTENT_TYPE_APPLICATION_JSON)
        values = packer.unpack(json.dumps({field: value}).encode())
        assert kind_model.to_simple_type(values[field]) == value
        credentials = values[field]
    else:
        credentials = kind_model.from_simple_type(value)

    instance = models.AlertingInstance(
        name="test",
        project_id=uuid.uuid4(),
        cpu=1,
        ram=1024,
        version_ref="urn:exordos:alerting:version:image",
        metrics_url="http://metrics:8428",
        metrics_auth=(
            credentials
            if field == "metrics_auth"
            else auth.BasicAuth(username="reader", password="parent-secret")
        ),
    )
    result = instance
    if field == "delivery":
        result = models.AlertReceiver(
            name="test",
            project_id=instance.project_id,
            instance=instance,
            delivery=credentials,
        )

    body = [result] if method == constants.FILTER else result
    response = controller.process_result(body)
    assert response.json == (
        [{"name": "test"}] if method == constants.FILTER else {"name": "test"}
    )
    assert b"private-value" not in response.body


@pytest.mark.parametrize("method", [constants.CREATE, constants.UPDATE])
def test_invalid_credentials_do_not_appear_in_parse_errors(credential_field, method):
    controller_type, field, value = credential_field
    request = webob.Request.blank("/")
    request.api_context = contexts.RequestContext(request)
    request.api_context.set_active_method(method)
    controller = controller_type(request)
    packer = controller.get_packer(constants.CONTENT_TYPE_APPLICATION_JSON)
    with pytest.raises(exceptions.ParseError, match=f"invalid {field}") as error:
        packer.unpack(json.dumps({field: {**value, "kind": "unknown"}}).encode())
    assert "private-value" not in str(error.value)
