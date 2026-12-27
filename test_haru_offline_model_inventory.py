import json, pathlib, subprocess, sys, unittest
sys.path.insert(0, str(pathlib.Path(__file__).parent/"personal-agent/server"))
from offline_model_inventory import inventory


def snapshots():
    return {"catalogs":[{"provider":"groq","payload":{"data":[{"id":"same"},{"id":"same"},{"id":"other"}]}},
                        {"provider":"openrouter","payload":{"data":[{"id":"same"}],"has_more":True}}]}


class OfflineInventory(unittest.TestCase):
    def test_distinct_routes_not_identity(self):
        out=inventory(snapshots())
        self.assertEqual(out["observed_route_count"],3)
        self.assertEqual(out["provider_route_counts"],{"groq":2,"openrouter":1})
        self.assertEqual(len(out["unmapped_routes"]),3)
        self.assertEqual(out["pagination_pending"],["openrouter"])
        self.assertIsNone(out["confirmed_unique_models"])
        self.assertFalse(out["execution_authorized"])
        self.assertFalse(out["free_verified"])

    def test_explicit_aliases_are_not_verified(self):
        doc=snapshots();doc["declared_aliases"]=[{"provider":"groq","model":"same","canonical":"example-v1"},
                                                {"provider":"openrouter","model":"same","canonical":"example-v1"}]
        out=inventory(doc)
        self.assertEqual(len(out["declared_alias_groups"]),1)
        self.assertEqual(len(out["declared_alias_groups"][0]["routes"]),2)
        self.assertFalse(out["cross_provider_identity_verified"])
        self.assertIsNone(out["confirmed_unique_models"])

    def test_duplicate_provider_rejected(self):
        doc=snapshots();doc["catalogs"].append(doc["catalogs"][0])
        with self.assertRaises(ValueError):inventory(doc)

    def test_invalid_alias_rejected(self):
        for a in ({"provider":"groq","model":"not-there","canonical":"a"},
                  {"provider":"groq","model":"same","canonical":" "},
                  {"provider":["groq"],"model":"same","canonical":"a"}):
            doc=snapshots();doc["declared_aliases"]=[a]
            with self.assertRaises(ValueError):inventory(doc)
        d=snapshots();a={"provider":"groq","model":"same","canonical":"a"};d["declared_aliases"]=[a,a]
        with self.assertRaises(ValueError):inventory(d)

    def test_cli_real(self):
        path=pathlib.Path(__file__).parent/"personal-agent/server/offline_model_inventory.py"
        r=subprocess.run([sys.executable,str(path)],input=json.dumps(snapshots()).encode(),capture_output=True,check=True)
        self.assertEqual(json.loads(r.stdout)["inference_calls"],0)
        bad=subprocess.run([sys.executable,str(path)],input=b'{"catalogs":[],"catalogs":[]}',capture_output=True)
        self.assertEqual(bad.returncode,2)
        self.assertFalse(bad.stdout)
