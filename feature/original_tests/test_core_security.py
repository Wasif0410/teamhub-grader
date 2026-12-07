from teamhub.core import security


def test_hash_and_verify_password(app):
    with app.app_context():
        encoded = security.hash_password("s3cret-password")
        assert encoded.startswith("pbkdf2_sha256$1000$")
        assert security.verify_password("s3cret-password", encoded)
        assert not security.verify_password("wrong", encoded)


def test_hashes_are_salted():
    first = security.hash_password("same", iterations=1000)
    second = security.hash_password("same", iterations=1000)
    assert first != second
    assert security.verify_password("same", first)
    assert security.verify_password("same", second)


def test_verify_rejects_malformed_hashes():
    assert not security.verify_password("x", "")
    assert not security.verify_password("x", "md5$1$abc$def")
    assert not security.verify_password("x", "pbkdf2_sha256$notanumber$abc$def")


def test_needs_rehash_when_iterations_increase(app):
    weak = security.hash_password("pw", iterations=10)
    with app.app_context():
        assert security.needs_rehash(weak)
        assert not security.needs_rehash(security.hash_password("pw"))


def test_api_tokens_are_random_and_hashed():
    raw = security.generate_api_token()
    assert raw.startswith(security.TOKEN_PREFIX)
    assert raw != security.generate_api_token()
    digest = security.hash_token(raw)
    assert len(digest) == 64 and raw not in digest
    assert security.token_hint(raw) == raw[:9]


def test_safe_redirects():
    assert security.is_safe_redirect("/w/1/")
    assert not security.is_safe_redirect("//evil.example.com/")
    assert not security.is_safe_redirect("https://evil.example.com/")
    assert not security.is_safe_redirect("relative/path")
    assert not security.is_safe_redirect(None)
