import pytest

from accessproof.urlguard import check_public_url


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/demo/v1/login",
        "http://localhost/admin",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ],
)
def test_private_or_unsupported_addresses_are_refused(url):
    with pytest.raises(ValueError):
        check_public_url(url)


def test_own_host_is_allowed_even_when_private():
    check_public_url("http://127.0.0.1:7860/demo/v2/login", {"127.0.0.1"})


def test_public_ip_is_allowed():
    check_public_url("https://1.1.1.1/")
