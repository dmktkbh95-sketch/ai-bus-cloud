from credential_policy import origin, Grant, authorize

def test_trailing_dot_and_unicode_authority_fail_closed():
    assert origin("https://example.com./cb") is None
    assert origin("https://münchen.de") is None
    assert origin("https://xn--mnchen-3ya.de") == ("https", "xn--mnchen-3ya.de", 443)

def test_private_hosts_blocked():
    for u in ["https://127.0.0.1","https://[::1]","https://192.168.0.1",
              "https://10.0.0.5","https://169.254.1.1"]:
        assert origin(u) is None, u

def test_public_and_userinfo():
    assert origin("https://8.8.8.8") == ("https","8.8.8.8",443)
    assert origin("https://example.com@evil.com") is None
    g=Grant("u","a","ref","https://example.com","login",9999999999)
    assert not authorize(g,user_id="u",account_id="a",
                     destination="https://example.com./cb",purpose="login",
                     now=1,approved=True)

def test_loopback_opt_in_bound_to_grant():
    assert origin("https://127.0.0.1") is None
    assert origin("https://127.0.0.1", allow_loopback=True) == ("https","127.0.0.1",443)
    assert origin("https://192.168.0.1", allow_loopback=True) is None
    g = Grant("u","a","ref","https://127.0.0.1","login",9999999999)
    assert not authorize(g,user_id="u",account_id="a",
                         destination="https://127.0.0.1",purpose="login",now=1,approved=True)
    g2 = Grant("u","a","ref","https://127.0.0.1","login",9999999999,allow_loopback=True)
    assert authorize(g2,user_id="u",account_id="a",
                     destination="https://127.0.0.1",purpose="login",now=1,approved=True)
