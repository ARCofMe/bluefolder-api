"""Regression tests for safe retry handling of BlueFolder's POST transport."""
from types import SimpleNamespace

import pytest
import requests

from bluefolder_api.base import BlueFolderBase
from bluefolder_api.exceptions import BlueFolderRequestError


class Domain(BlueFolderBase):
    def __init__(self):
        super().__init__("serviceRequests")


@pytest.mark.parametrize("action", ["get", "list", "getHistory", "getAssignmentList",
                                    "customers/getLocation.aspx", "download"])
def test_only_known_reads_are_retryable(action):
    assert Domain()._is_retryable_action(action)


@pytest.mark.parametrize("action", ["add", "editMaterial", "deleteAssignment", "completeAssignment",
                                    "serviceRequests/addComment.aspx", "unknown", ""])
def test_writes_and_unknown_actions_never_retry_even_with_legacy_flag(monkeypatch, action):
    monkeypatch.setenv("BLUEFOLDER_RETRY_MUTATIONS", "true")
    assert not Domain()._is_retryable_action(action)


def test_transport_adapter_never_replays_posts():
    domain = Domain()
    for scheme in ("https://", "http://"):
        assert domain.session.get_adapter(scheme).max_retries.total == 0


@pytest.mark.parametrize("action", ["addMaterial", "unknown"])
def test_ambiguous_timeout_is_not_replayed(monkeypatch, action):
    domain = Domain()
    calls = []
    def fail(*args, **kwargs):
        calls.append(kwargs)
        raise requests.exceptions.ReadTimeout("synthetic")
    monkeypatch.setattr(domain.session, "post", fail)
    monkeypatch.setenv("BLUEFOLDER_RETRY_MUTATIONS", "true")
    with pytest.raises(requests.exceptions.ReadTimeout):
        domain._post(action, {})
    assert len(calls) == 1
    assert calls[0]["allow_redirects"] is False


def test_read_timeout_can_retry_and_succeed(monkeypatch):
    domain = Domain()
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise requests.exceptions.ReadTimeout("synthetic")
        return SimpleNamespace(status_code=200, content=b'<response status="ok"/>', headers={})
    monkeypatch.setattr(domain.session, "post", post)
    monkeypatch.setattr("bluefolder_api.base.time.sleep", lambda *_: None)
    monkeypatch.setenv("BLUEFOLDER_RETRY_TOTAL", "2")
    assert domain._post("get", {}).get("status") == "ok"
    assert len(calls) == 2


def test_write_http_failure_is_not_replayed(monkeypatch):
    domain = Domain()
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status_code=503, headers={}, text="synthetic", content=b"synthetic")
    monkeypatch.setattr(domain.session, "post", post)
    monkeypatch.setenv("BLUEFOLDER_RETRY_TOTAL", "3")
    with pytest.raises(BlueFolderRequestError):
        domain._post("editMaterial", {})
    assert len(calls) == 1


def test_redirect_is_not_followed(monkeypatch):
    domain = Domain()
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status_code=307, headers={"Location": "/other"}, text="", content=b"")
    monkeypatch.setattr(domain.session, "post", post)
    with pytest.raises(BlueFolderRequestError):
        domain._post("add", {})
    assert len(calls) == 1 and calls[0]["allow_redirects"] is False
