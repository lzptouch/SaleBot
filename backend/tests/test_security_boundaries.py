from __future__ import annotations

import pytest

from app.api.ws import _ws_role_allowed
from app.modules.vision.chat_ocr import sign_upload_url, verify_upload_signature
from app.shared.errors import DomainError
from app.shared.metrics import Registry
from app.shared.security.url_guard import is_public_ip, validate_image_url
from app.shared.ws import ws_event


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "::1", "0.0.0.0"])
def test_non_public_ips_rejected(ip):
    assert is_public_ip(ip) is False


def test_public_ip_accepted():
    assert is_public_ip("8.8.8.8") is True


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8100/health",
    "http://localhost/secret.png",
    "http://169.254.169.254/latest/meta-data/x.png",
    "http://[::1]/x.png",
    "http://user:pass@example.com/x.png",
    "ftp://example.com/x.png",
    "http://example.com:22/x.png",
])
async def test_validate_image_url_rejects_unsafe_targets(url):
    with pytest.raises(DomainError):
        await validate_image_url(url)


def test_ws_event_ids_unique_within_same_millisecond():
    ids = {ws_event("ack")["id"] for _ in range(200)}
    assert len(ids) == 200


def test_ws_role_guard():
    assert _ws_role_allowed("agent.accept", ["user"]) is False
    assert _ws_role_allowed("review.claim", ["user"]) is False
    assert _ws_role_allowed("agent.accept", ["agent"]) is True
    assert _ws_role_allowed("message.send", ["user"]) is True


def test_histogram_buckets_and_label_escaping():
    r = Registry()
    for value in (0.01, 0.2, 0.7):
        r.observe("t_seconds", value, {"k": 'a"b\\c'}, buckets=[0.05, 0.1, 0.5, 1.0])
    text = r.render()
    assert 't_seconds_bucket{le="0.05",k="a\\"b\\\\c"} 1' in text
    assert 't_seconds_bucket{le="0.1",k="a\\"b\\\\c"} 1' in text
    assert 't_seconds_bucket{le="0.5",k="a\\"b\\\\c"} 2' in text
    assert 't_seconds_bucket{le="1",k="a\\"b\\\\c"} 3' in text


def test_upload_signature_roundtrip_and_expiry():
    url = sign_upload_url("abc.png", base_url="http://localhost:8100", ttl_seconds=60)
    assert "sig=" in url and "expires=" in url
    expires = int(url.split("expires=")[1].split("&")[0])
    sig = url.split("sig=")[1]
    assert verify_upload_signature("abc.png", expires, sig) is True
    assert verify_upload_signature("other.png", expires, sig) is False
    assert verify_upload_signature("abc.png", expires - 120, sig) is False
