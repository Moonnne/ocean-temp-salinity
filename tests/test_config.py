from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from server import config


class ConfigRepairTests(unittest.TestCase):
    def test_unregistered_model_is_rejected_without_rewriting_config(self):
        original = self.text.replace("global-temperature: [zlb-v2]", "global-temperature: [zlb-v1]")
        original = original.replace("global-salinity: [zlb-v2]", "global-salinity: []")
        self.path.write_text(original, encoding="utf-8")
        before = self.path.read_bytes()
        with self.assertRaises(config.ConfigError):
            config.get_settings()
        self.assertEqual(self.path.read_bytes(), before)

    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = directory / "config.yaml"
        template = directory / "example.yaml"
        self.text = config.CONFIG_TEMPLATE.read_text(encoding="utf-8").replace(
            "check_interval_minutes: 60", "check_interval_minutes: 37")
        self.defaults = yaml.safe_load(self.text)
        template.write_text(self.text, encoding="utf-8", newline="\n")
        self.enterContext(patch.object(config, "CONFIG_FILE", self.path))
        self.enterContext(patch.object(config, "CONFIG_TEMPLATE", template))

    def test_new_file_and_missing_section(self):
        config.get_settings()
        self.assertEqual(self.path.read_bytes(), config.CONFIG_TEMPLATE.read_bytes())
        self.path.write_text("server: {port: 7891}\ndatabase: {password: private}\n", encoding="utf-8")
        settings = config.startup_settings()
        self.assertEqual(settings.server.port, 7891)
        self.assertEqual(settings.database.password.get_secret_value(), "private")
        self.assertEqual(yaml.safe_load(self.path.read_bytes())["copernicus"], self.defaults["copernicus"])

    def test_nested_field_and_explicit_selections(self):
        self.path.write_text("copernicus:\n  auto_sync: false\n  depths_m: [0]\n"
                             "  variables: {global-temperature: custom}\n", encoding="utf-8")
        config.get_settings()
        values = yaml.safe_load(self.path.read_bytes())["copernicus"]
        self.assertEqual(values["check_interval_minutes"], 37)
        self.assertEqual(values["depths_m"], [0])
        self.assertEqual(values["variables"], {**self.defaults["copernicus"]["variables"],
                                               "global-temperature": "custom"})
        before = self.path.stat().st_mtime_ns
        with patch.object(config, "NamedTemporaryFile", side_effect=AssertionError):
            config.get_settings()
        self.assertEqual(self.path.stat().st_mtime_ns, before)

    def test_invalid_values_and_syntax_are_not_overwritten(self):
        for original in (b"server: [", b"server: {port: invalid}"):
            with self.subTest(original=original):
                self.path.write_bytes(original)
                with self.assertRaises(config.ConfigError):
                    config.get_settings()
                self.assertEqual(self.path.read_bytes(), original)

    def test_exact_template_layout_and_extra_keys(self):
        self.path.write_text('server: {port: 7891, custom: 12}\n'
                             'database: {password: "hello: #world"}\nextra: true\n', encoding="utf-8")
        settings = config.get_settings()
        self.assertEqual(settings.database.password.get_secret_value(), "hello: #world")
        expected = self.text.replace("port: 8000", "port: 7891\n  custom: 12", 1).replace(
            'password: ""', 'password: "hello: #world"', 1) + "extra: true\n"
        self.assertEqual(self.path.read_bytes(), expected.encode())

    def test_first_copy_preserves_template_bytes(self):
        data = b"\xef\xbb\xbf" + self.text.replace("\n", "\r\n").encode()
        config.CONFIG_TEMPLATE.write_bytes(data)
        config.startup_settings()
        self.assertEqual(data, self.path.read_bytes())

    def test_complete_config_with_extras_is_untouched(self):
        data = (self.text+"extra: 100  # custom\n").encode()
        self.path.write_bytes(data)
        config.get_settings()
        self.assertEqual(data, self.path.read_bytes())

    def test_repair_preserves_crlf_and_nested_extra_comments(self):
        template = self.text.replace("\n", "\r\n").encode()
        config.CONFIG_TEMPLATE.write_bytes(template)
        self.path.write_text('database:\n  custom: "01"  # keep\ncopernicus:\n'
                             '  variables:\n    experimental: mine\n', encoding="utf-8")
        settings = config.get_settings()
        self.assertNotIn("experimental", settings.copernicus.variables)
        expected = self.text.replace('\n\nassistant:', '\n  custom: "01"  # keep\n\nassistant:')
        self.assertEqual(self.path.read_bytes(),
                         (expected + "    experimental: mine\n").replace("\n", "\r\n").encode())
