#!/usr/bin/env python3
"""Tests for validate_values.py and the chart's values schema.

    python3 -m unittest tools/test_validate_values.py -v

The schema tests need the `jsonschema` package; they skip without it.
Helm enforces the same schema in CI, so a skip here loses nothing there.
"""

import copy
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import validate_values as vv

ROOT = pathlib.Path(__file__).resolve().parent.parent


def prod_values():
    return vv.load_environment(ROOT / "environments" / "prod" / "values.yaml")


class QuantityParsingTest(unittest.TestCase):
    def test_cpu(self):
        self.assertEqual(vv.parse_cpu("500m"), 0.5)
        self.assertEqual(vv.parse_cpu("1"), 1.0)
        self.assertEqual(vv.parse_cpu(2), 2.0)

    def test_memory(self):
        self.assertEqual(vv.parse_memory("256Mi"), 256 * 1024**2)
        self.assertEqual(vv.parse_memory("1Gi"), 1024**3)
        self.assertGreater(vv.parse_memory("1Gi"), vv.parse_memory("512Mi"))
        with self.assertRaises(ValueError):
            vv.parse_memory("lots")


class CrossFieldChecksTest(unittest.TestCase):
    def test_shipped_environments_pass(self):
        for label, path in [
            ("default", None),
            ("dev", ROOT / "environments" / "dev" / "values.yaml"),
            ("prod", ROOT / "environments" / "prod" / "values.yaml"),
        ]:
            with self.subTest(environment=label):
                self.assertEqual(vv.check(vv.load_environment(path)), [])

    def test_pdb_at_replica_floor_blocks_drains(self):
        values = prod_values()  # HPA floor is 3 in prod
        values["podDisruptionBudget"]["minAvailable"] = 3
        self.assertTrue(any("minAvailable" in e for e in vv.check(values)))

    def test_pdb_percentage_is_left_to_kubernetes(self):
        values = prod_values()
        values["podDisruptionBudget"]["minAvailable"] = "50%"
        self.assertEqual(vv.check(values), [])

    def test_hpa_min_above_max(self):
        values = prod_values()
        values["autoscaling"]["minReplicas"] = 99
        self.assertTrue(any("maxReplicas" in e for e in vv.check(values)))

    def test_requests_above_limits(self):
        values = prod_values()
        values["resources"]["requests"]["memory"] = "1Gi"
        self.assertTrue(any("requests.memory" in e for e in vv.check(values)))

    def test_latest_tag_rejected(self):
        values = prod_values()
        values["image"]["tag"] = "latest"
        self.assertTrue(any("latest" in e for e in vv.check(values)))

    def test_ingress_without_host(self):
        values = prod_values()
        values["ingress"]["host"] = ""
        self.assertTrue(any("ingress.host" in e for e in vv.check(values)))


class ValuesSchemaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import jsonschema
        except ImportError:
            raise unittest.SkipTest("jsonschema not installed")
        cls.jsonschema = jsonschema
        schema_path = ROOT / "charts" / "sample-app" / "values.schema.json"
        cls.schema = json.loads(schema_path.read_text())

    def validate(self, values):
        self.jsonschema.validate(values, self.schema)

    def test_shipped_environments_match_schema(self):
        for path in [
            None,
            ROOT / "environments" / "dev" / "values.yaml",
            ROOT / "environments" / "prod" / "values.yaml",
        ]:
            self.validate(vv.load_environment(path))

    def test_typo_key_rejected(self):
        values = prod_values()
        values["autoscalng"] = {"enabled": True}
        with self.assertRaises(self.jsonschema.ValidationError):
            self.validate(values)

    def test_out_of_range_cpu_target_rejected(self):
        values = copy.deepcopy(prod_values())
        values["autoscaling"]["targetCPUUtilizationPercentage"] = 150
        with self.assertRaises(self.jsonschema.ValidationError):
            self.validate(values)

    def test_unquoted_numeric_tag_rejected(self):
        # tag: 1.27 parses as a float; the schema forces quoting, which
        # also stops tags like 1.10 silently becoming 1.1.
        values = prod_values()
        values["image"]["tag"] = 1.27
        with self.assertRaises(self.jsonschema.ValidationError):
            self.validate(values)


if __name__ == "__main__":
    unittest.main()
