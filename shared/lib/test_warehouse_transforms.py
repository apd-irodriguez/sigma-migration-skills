#!/usr/bin/env python3
"""Unit test for warehouse_transforms.py — the shared warehouse-dialect SQL
transform + connection-type detector. Stdlib only; run directly:
    python3 shared/lib/test_warehouse_transforms.py
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import warehouse_transforms as wt  # noqa: E402


class ApplyTransformsTest(unittest.TestCase):
    def test_bigquery_wraps_array_agg(self):
        out = wt.apply_transforms("SELECT ARRAY_AGG(name) FROM t", "bigquery")
        self.assertEqual(out, "SELECT array_to_string(ARRAY_AGG(name), ', ') FROM t")

    def test_bigquery_keeps_ignore_nulls_inside_the_wrap(self):
        out = wt.apply_transforms("SELECT ARRAY_AGG(x IGNORE NULLS) FROM t", "bigquery")
        self.assertEqual(out, "SELECT array_to_string(ARRAY_AGG(x IGNORE NULLS), ', ') FROM t")

    def test_snowflake_rewrites_to_listagg(self):
        out = wt.apply_transforms("SELECT ARRAY_AGG(name) FROM t", "snowflake")
        self.assertEqual(out, "SELECT LISTAGG(name, ', ') FROM t")

    def test_databricks_rewrites_collect_list(self):
        out = wt.apply_transforms("SELECT collect_list(name) FROM t", "databricks")
        self.assertEqual(out, "SELECT array_join(collect_list(name), ', ') FROM t")

    def test_redshift_and_postgres_cast_to_string_agg(self):
        expected = "SELECT STRING_AGG(CAST(name AS VARCHAR), ', ') FROM t"
        self.assertEqual(wt.apply_transforms("SELECT ARRAY_AGG(name) FROM t", "redshift"), expected)
        self.assertEqual(wt.apply_transforms("SELECT ARRAY_AGG(name) FROM t", "postgres"), expected)

    def test_athena_wraps_with_array_join(self):
        out = wt.apply_transforms("SELECT ARRAY_AGG(name) FROM t", "athena")
        self.assertEqual(out, "SELECT array_join(array_agg(name), ', ') FROM t")

    def test_case_insensitive_matching(self):
        # lower-case source function still gets rewritten
        out = wt.apply_transforms("select array_agg(name) from t", "snowflake")
        self.assertEqual(out, "select LISTAGG(name, ', ') from t")

    def test_mysql_has_no_transform_and_passes_through(self):
        sql = "SELECT ARRAY_AGG(name) FROM t"
        self.assertEqual(wt.apply_transforms(sql, "mysql"), sql)

    def test_unknown_warehouse_passes_through_untouched(self):
        sql = "SELECT ARRAY_AGG(name) FROM t"
        self.assertEqual(wt.apply_transforms(sql, "unknown"), sql)

    def test_empty_and_none_sql_short_circuit(self):
        self.assertEqual(wt.apply_transforms("", "snowflake"), "")
        self.assertIsNone(wt.apply_transforms(None, "snowflake"))

    def test_sql_without_array_agg_is_left_alone(self):
        sql = "SELECT SUM(amount) FROM t GROUP BY region"
        self.assertEqual(wt.apply_transforms(sql, "snowflake"), sql)

    def test_multiple_occurrences_all_rewritten(self):
        out = wt.apply_transforms(
            "SELECT ARRAY_AGG(a), ARRAY_AGG(b) FROM t", "snowflake")
        self.assertEqual(out, "SELECT LISTAGG(a, ', '), LISTAGG(b, ', ') FROM t")


class _FakeResp:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode()

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class DetectWarehouseTest(unittest.TestCase):
    def test_missing_args_return_unknown_without_network(self):
        # If any of base/token/connection is falsy, no request is made.
        with mock.patch.object(wt.urllib.request, "urlopen",
                               side_effect=AssertionError("should not call")):
            self.assertEqual(wt.detect_warehouse("", "tok", "conn"), "unknown")
            self.assertEqual(wt.detect_warehouse("https://x", "", "conn"), "unknown")
            self.assertEqual(wt.detect_warehouse("https://x", "tok", ""), "unknown")

    def test_type_field_maps_to_dialect(self):
        with mock.patch.object(wt.urllib.request, "urlopen",
                               return_value=_FakeResp({"type": "Snowflake"})):
            self.assertEqual(
                wt.detect_warehouse("https://api.sigma", "tok", "conn"), "snowflake")

    def test_connection_type_alias_and_postgresql_normalization(self):
        with mock.patch.object(wt.urllib.request, "urlopen",
                               return_value=_FakeResp({"connectionType": "postgresql"})):
            self.assertEqual(
                wt.detect_warehouse("https://api.sigma", "tok", "conn"), "postgres")

    def test_unrecognized_type_is_unknown(self):
        with mock.patch.object(wt.urllib.request, "urlopen",
                               return_value=_FakeResp({"type": "oracle"})):
            self.assertEqual(
                wt.detect_warehouse("https://api.sigma", "tok", "conn"), "unknown")

    def test_network_error_falls_back_to_unknown(self):
        with mock.patch.object(wt.urllib.request, "urlopen",
                               side_effect=OSError("boom")):
            self.assertEqual(
                wt.detect_warehouse("https://api.sigma", "tok", "conn"), "unknown")


if __name__ == "__main__":
    unittest.main(verbosity=2)
