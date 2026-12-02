import pytest

from stacksentry.security import UnsafeTargetError, validate_target_url


def test_rejects_non_http_scheme() -> None:
    with pytest.raises(UnsafeTargetError):
        validate_target_url("file:///etc/passwd")


def test_rejects_localhost() -> None:
    with pytest.raises(UnsafeTargetError):
        validate_target_url("http://localhost:8000/health")


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.8", "192.168.1.2", "169.254.169.254", "::1"],
)
def test_rejects_non_public_ip_literals(address: str) -> None:
    with pytest.raises(UnsafeTargetError):
        validate_target_url(f"http://[{address}]/" if ":" in address else f"http://{address}/")


def test_rejects_url_credentials() -> None:
    with pytest.raises(UnsafeTargetError):
        validate_target_url("https://user:secret@example.com/")
