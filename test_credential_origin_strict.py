import unittest
from credential_policy import origin, Grant, authorize

class CredentialOriginStrict(unittest.TestCase):
    def permitted(self, site, destination, **kwargs):
        g=Grant("u","a","ref",site,"login",100,**kwargs)
        return authorize(g,user_id="u",account_id="a",destination=destination,purpose="login",now=1,approved=True)
    def test_distinct_browser_domains_never_equated(self):
        self.assertFalse(self.permitted("https://fass.example","https://faß.example"))
        self.assertFalse(self.permitted("https://example.com","https://example.com."))
        self.assertFalse(self.permitted("https://example.com","https://example.com:0"))
    def test_noncanonical_address_spellings_fail_closed(self):
        for host in ("localhost","a.localhost","local.local","127.1","2130706433","0x7f000001","0177.0.0.1","127.0.0.01","127.0.0.1.","example.123","%31%32%37.0.0.1","[fe80::1%25en0]"):
            with self.subTest(host=host):
                self.assertIsNone(origin("https://"+host))
                self.assertIsNone(origin("https://"+host,allow_loopback=True))
    def test_invalid_authorities_and_port_are_rejected(self):
        for url in ("https://exa mple.com","https://example.com\\evil.com","https://example.com:0","https://example.com:","https://example.com..","https://example.com\n","https://-example.com","https://example..com","https://example.com:65536"):
            with self.subTest(url=url):self.assertIsNone(origin(url))
    def test_unicode_authority_never_silently_lowercases_to_ascii(self):
        self.assertIsNone(origin("https://K.example"))
        self.assertFalse(self.permitted("https://k.example","https://K.example"))
    def test_exact_normalized_ascii_and_port_still_work(self):
        self.assertTrue(self.permitted("https://EXAMPLE.com","https://example.com:443/path"))
        self.assertTrue(self.permitted("https://xn--mnchen-3ya.de","https://xn--mnchen-3ya.de/"))
        self.assertFalse(self.permitted("https://example.com","https://example.com:444"))
    def test_loopback_opt_in_only_canonical_literal(self):
        self.assertTrue(self.permitted("https://127.0.0.1","https://127.0.0.1",allow_loopback=True))
        self.assertFalse(self.permitted("https://127.0.0.1","https://127.1",allow_loopback=True))
        self.assertFalse(self.permitted("https://127.0.0.1","https://127.0.0.1"))
