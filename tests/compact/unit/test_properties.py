import unittest

from mmcore_compact import MMCoreError
from tests.compact.support import build_core


class CorePropertyTests(unittest.TestCase):
    def test_core_property_names_match_expected_surface(self):
        core = build_core(load_processor=True, load_stage=True)
        self.assertCountEqual(
            core.getDevicePropertyNames("Core"),
            [
                "Initialize",
                "Camera",
                "Shutter",
                "Focus",
                "XYStage",
                "AutoFocus",
                "ImageProcessor",
                "SLM",
                "Galvo",
                "AutoShutter",
                "ChannelGroup",
                "TimeoutMs",
            ],
        )

    def test_allowed_role_values_reflect_loaded_devices(self):
        core = build_core(load_processor=True, load_stage=True)
        self.assertIn("", core.getAllowedPropertyValues("Core", "Camera"))
        self.assertIn("cam", core.getAllowedPropertyValues("Core", "Camera"))
        self.assertNotIn("sh", core.getAllowedPropertyValues("Core", "Camera"))
        self.assertIn("stage", core.getAllowedPropertyValues("Core", "Focus"))

    def test_setting_roles_updates_core_properties(self):
        core = build_core(load_processor=True, load_stage=True)
        core.setCameraDevice("cam")
        core.setShutterDevice("sh")
        core.setImageProcessorDevice("proc")
        core.setProperty("Core", "Focus", "stage")

        self.assertEqual(core.getProperty("Core", "Camera"), "cam")
        self.assertEqual(core.getProperty("Core", "Shutter"), "sh")
        self.assertEqual(core.getProperty("Core", "ImageProcessor"), "proc")
        self.assertEqual(core.getProperty("Core", "Focus"), "stage")

    def test_wrong_role_assignment_raises(self):
        core = build_core()
        with self.assertRaises(MMCoreError):
            core.setCameraDevice("sh")

    def test_timeout_and_auto_shutter_round_trip(self):
        core = build_core()
        core.setProperty("Core", "TimeoutMs", "2500")
        core.setProperty("Core", "AutoShutter", "0")

        self.assertEqual(core.getTimeoutMs(), 2500)
        self.assertFalse(core.getAutoShutter())
        with self.assertRaises(MMCoreError):
            core.setProperty("Core", "TimeoutMs", "0")
        with self.assertRaises(MMCoreError):
            core.setProperty("Core", "AutoShutter", "2")

    def test_device_property_round_trip(self):
        core = build_core()
        core.setProperty("cam", "Exposure", "7.5")
        core.setProperty("cam", "Binning", "2")

        self.assertEqual(core.getProperty("cam", "Exposure"), "7.5")
        self.assertEqual(core.getProperty("cam", "Binning"), "2")


if __name__ == "__main__":
    unittest.main(verbosity=2)