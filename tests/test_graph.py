import json

import pytest
import requests
import responses

from m365_mailer.graph import Attachment, GraphError, GraphMailer, build_message

URL = "https://graph.microsoft.com/v1.0/users/sender%40contoso.com/sendMail"


@pytest.fixture
def mailer():
    sleeps = []
    m = GraphMailer(lambda: "TOKEN", "sender@contoso.com", max_retries=3, sleep=sleeps.append)
    m.sleeps = sleeps
    return m


def msg():
    return build_message("ada@example.com", "Ada Lovelace", "Hi", "<p>Hi</p>")


@responses.activate
def test_send_posts_expected_payload(mailer):
    responses.post(URL, status=202)
    assert mailer.send(msg()) == 0
    call = responses.calls[0]
    assert call.request.headers["Authorization"] == "Bearer TOKEN"
    body = json.loads(call.request.body)
    assert body["saveToSentItems"] is True
    assert body["message"]["toRecipients"][0]["emailAddress"] == {
        "address": "ada@example.com",
        "name": "Ada Lovelace",
    }
    assert body["message"]["body"] == {"contentType": "HTML", "content": "<p>Hi</p>"}


@responses.activate
def test_retries_429_honoring_retry_after(mailer):
    responses.post(
        URL,
        status=429,
        headers={"Retry-After": "7"},
        json={"error": {"code": "TooManyRequests", "message": "slow down"}},
    )
    responses.post(URL, status=503)
    responses.post(URL, status=202)
    assert mailer.send(msg()) == 2
    assert mailer.sleeps[0] == 7.0
    assert len(responses.calls) == 3


@responses.activate
def test_gives_up_after_max_retries(mailer):
    for _ in range(4):
        responses.post(
            URL, status=429, json={"error": {"code": "TooManyRequests", "message": "slow down"}}
        )
    with pytest.raises(GraphError) as exc:
        mailer.send(msg())
    assert exc.value.status == 429
    assert len(responses.calls) == 4


@responses.activate
def test_does_not_retry_client_errors(mailer):
    responses.post(
        URL,
        status=403,
        json={"error": {"code": "ErrorAccessDenied", "message": "Access is denied."}},
    )
    with pytest.raises(GraphError) as exc:
        mailer.send(msg())
    assert exc.value.code == "ErrorAccessDenied"
    assert len(responses.calls) == 1


@responses.activate
def test_retries_network_errors(mailer):
    responses.post(URL, body=requests.ConnectionError("reset"))
    responses.post(URL, status=202)
    assert mailer.send(msg()) == 1


def test_build_message_options(tmp_path):
    f = tmp_path / "agenda.pdf"
    f.write_bytes(b"%PDF-1.4 hi")
    m = build_message(
        "a@x.com",
        "",
        "S",
        "B",
        "Text",
        reply_to="help@x.com",
        attachments=[Attachment.from_path(f)],
    )
    assert m["toRecipients"][0]["emailAddress"]["name"] == "a@x.com"
    assert m["replyTo"] == [{"emailAddress": {"address": "help@x.com"}}]
    att = m["attachments"][0]
    assert att["@odata.type"] == "#microsoft.graph.fileAttachment"
    assert att["name"] == "agenda.pdf" and att["contentType"] == "application/pdf"


def test_attachment_too_large(tmp_path):
    f = tmp_path / "big.bin"
    f.write_bytes(b"0" * (3 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="under 3 MB"):
        Attachment.from_path(f)
