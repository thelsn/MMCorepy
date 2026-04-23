import unittest

from mmcore_compact import Configuration, MMCoreError, PropertySetting
from tests.compact.support import build_ready_core


class CompactConfigurationTests(unittest.TestCase):
    def test_define_and_apply_device_configuration(self):
        core = build_ready_core()
        core.defineConfig("Imaging", "Fast", "cam", "Exposure", "5.0")
        core.defineConfig("Imaging", "Bright", "cam", "Exposure", "50.0")
        core.setConfig("Imaging", "Bright")

        self.assertEqual(core.getProperty("cam", "Exposure"), "50.0")
        self.assertEqual(core.getConfigGroupState("Imaging").getSetting("cam", "Exposure").value, "50.0")

    def test_get_config_state_returns_copy(self):
        core = build_ready_core()
        core.defineConfig("Imaging", "Fast", "cam", "Exposure", "5.0")

        config = core.getConfigState("Imaging", "Fast")
        config.addSetting(PropertySetting("cam", "Binning", "4"))

        original = core.getConfigState("Imaging", "Fast")
        self.assertFalse(original.isPropertyIncluded("cam", "Binning"))

    def test_set_system_state_applies_core_and_device_values(self):
        core = build_ready_core()
        state = Configuration(
            [
                PropertySetting("Core", "AutoShutter", "0"),
                PropertySetting("cam", "Exposure", "22.5"),
            ]
        )

        core.setSystemState(state)

        self.assertFalse(core.getAutoShutter())
        self.assertEqual(core.getProperty("cam", "Exposure"), "22.5")

    def test_system_state_cache_contains_core_and_device_settings(self):
        core = build_ready_core(load_processor=True)
        cache = core.getSystemStateCache()

        self.assertTrue(cache.isPropertyIncluded("Core", "Camera"))
        self.assertTrue(cache.isPropertyIncluded("cam", "Exposure"))
        self.assertTrue(cache.isPropertyIncluded("proc", "Mode"))

    def test_get_config_group_state_tracks_last_applied_config(self):
        core = build_ready_core()
        core.defineConfig("Mode", "One", "Core", "AutoShutter", "0")
        core.defineConfig("Mode", "Two", "Core", "AutoShutter", "1")
        core.setConfig("Mode", "Two")

        self.assertEqual(core.getConfigGroupState("Mode").getSetting("Core", "AutoShutter").value, "1")

    def test_unknown_config_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.getConfigState("Missing", "Nope")
        with self.assertRaises(MMCoreError):
            core.setConfig("Missing", "Nope")


if __name__ == "__main__":
    unittest.main(verbosity=2)