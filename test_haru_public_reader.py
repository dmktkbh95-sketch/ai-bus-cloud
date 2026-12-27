import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
import oss_public_reader as r

SITE = frozenset({"https://example.com"})


def dns(*args, **kwargs):
    return [(2,1,6,"",("93.184.216.34",443))]


class PublicReaderTests(unittest.TestCase):
    def test_default_disabled(self):
        with patch.dict(os.environ, {"HARU_PUBLIC_READER_ENABLED":"0"}), patch.object(r,"browse") as browse:
            with self.assertRaises(r.ReaderError):
                r.read("https://example.com/")
            browse.assert_not_called()

    def test_explicit_and_scoped_url(self):
        self.assertEqual(r.explicit_url("웹 탐색: https://example.com/"), "https://example.com/")
        self.assertIsNone(r.explicit_url("예시 웹 탐색: https://example.com/"))
        for url in ("https://other.example/", "https://example.com/?secret=x",
                    "https://example.com/logout", "https://example.com/%6Cogout"):
            with self.assertRaises(r.ReaderError):
                r._validate_url(url,SITE)

    def test_public_ip_required_for_every_dns_answer(self):
        for ip in ("127.0.0.1","10.0.0.1","169.254.169.254","::1","224.0.0.1","::ffff:93.184.216.34"):
            with self.subTest(ip=ip), self.assertRaises(r.ReaderError):
                r._public_ip("example.com", lambda *a, **kw: dns()+[(2,1,6,"",(ip,443))])

    def fixture(self, status=200, data=b"<html>fixture</html>", headers=None):
        factory=Mock()
        response=factory.return_value.urlopen.return_value
        response.status=status
        response.headers=headers if headers is not None else {"Content-Type":"text/html"}
        response.read.return_value=data
        return factory,response

    def fetch(self,factory,resolve=dns):
        return r.fetch_public_html("https://example.com/about",max_bytes=1024,timeout=5,
            allow_redirects=False,allowed=SITE,resolve=resolve,pool_factory=factory)

    def test_pinned_ip_tls_hostname_and_no_redirect(self):
        factory,response=self.fixture()
        self.assertEqual(self.fetch(factory),"<html>fixture</html>")
        self.assertEqual(factory.call_args.args,("93.184.216.34",))
        self.assertEqual(factory.call_args.kwargs["server_hostname"],"example.com")
        self.assertEqual(factory.call_args.kwargs["assert_hostname"],"example.com")
        args=factory.return_value.urlopen.call_args
        self.assertEqual(args.args,("GET","/about"))
        self.assertFalse(args.kwargs["redirect"])
        self.assertFalse(args.kwargs["retries"])
        response.close.assert_called_once()
        factory.return_value.close.assert_called_once()

    def test_redirect_compression_and_large_body_denied(self):
        for opts in ({"status":302},{"data":b"x"*1025},
                     {"headers":{"Content-Type":"text/html","Content-Encoding":"gzip"}},
                     {"headers":{"Content-Type":"application/json"}}):
            factory,response=self.fixture(**opts)
            with self.assertRaises(r.ReaderError):
                self.fetch(factory)
            response.close.assert_called_once()

    def test_private_dns_does_not_connect(self):
        factory,_=self.fixture()
        with self.assertRaises(r.ReaderError):
            self.fetch(factory,lambda *a,**kw:[(2,1,6,"",("127.0.0.1",443))])
        factory.assert_not_called()

    def test_malformed_or_scoped_dns_answer_does_not_connect(self):
        for address in ("fe80::1%eth0", "invalid"):
            factory, _ = self.fixture()
            with self.subTest(address=address), self.assertRaisesRegex(r.ReaderError, "reader_dns_denied"):
                self.fetch(factory, lambda *a, **kw: [(2, 1, 6, "", (address, 443))])
            factory.assert_not_called()

    def test_identity_encoding_is_case_and_whitespace_insensitive(self):
        factory, _ = self.fixture(headers={"Content-Type": "text/html",
                                           "Content-Encoding": " Identity "})
        self.assertEqual(self.fetch(factory), "<html>fixture</html>")

    def test_read_reuses_existing_browse_only_one_page(self):
        with patch.dict(os.environ, {"HARU_PUBLIC_READER_ENABLED":"1","HARU_PUBLIC_READER_ORIGINS":"https://example.com"}), patch.object(r,"_last",None), patch.object(r,"browse",return_value={"pages":[],"formSubmissionAuthorized":False}) as browse:
            result=r.read("https://example.com/")
            self.assertTrue(result["liveRetrieved"])
            self.assertEqual(browse.call_args.kwargs["max_pages"],1)
            self.assertFalse(result["formSubmissionAuthorized"])

if __name__=="__main__":
    unittest.main()
