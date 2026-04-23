import unittest

from mmcore_compact import MMCoreError
from tests.compact.support import build_busy_core, build_core, build_ready_core


class CompactLifecycleTests(unittest.TestCase):
    def test_duplicate_load_label_raises(self):
        core = build_core(initialize=False)
        with self.assertRaises(MMCoreError):
            core.loadDevice("cam", "DemoAdapter", "MockShutter")

    def test_unload_device_clears_assigned_role(self):
        core = build_ready_core()
        core.unloadDevice("cam")

        self.assertEqual(core.getCameraDevice(), "")
        self.assertNotIn("cam", core.getLoadedDevices())

    def test_unload_all_devices_clears_roles_and_configs(self):
        core = build_ready_core(load_processor=True, load_stage=True)
        core.defineConfig("Imaging", "Fast", "cam", "Exposure", "5.0")
        core.setConfig("Imaging", "Fast")

        core.unloadAllDevices()

        self.assertEqual(core.getLoadedDevices(), [])
        self.assertEqual(core.activeConfigs, {})
        self.assertEqual(core.getCameraDevice(), "")
        self.assertEqual(core.getShutterDevice(), "")

    def test_reset_clears_devices_and_configs(self):
        core = build_ready_core(load_processor=True)
        core.defineConfig("Imaging", "Fast", "cam", "Exposure", "5.0")
        core.setConfig("Imaging", "Fast")

        core.reset()

        self.assertEqual(core.getLoadedDevices(), [])
        self.assertEqual(core.configGroups, {})
        self.assertEqual(core.getImageProcessorDevice(), "")

    def test_start_sequence_without_current_camera_raises(self):
        core = build_core()
        core.setCameraDevice("")
        with self.assertRaises(MMCoreError):
            core.startSequenceAcquisition(3)

    def test_start_sequence_twice_raises(self):
        core = build_ready_core()
        core.startSequenceAcquisition(1000, intervalMs=5, stopOnOverflow=True)
        with self.assertRaises(MMCoreError):
            core.startSequenceAcquisition(1)
        core.stopSequenceAcquisition()

    def test_wait_for_device_respects_timeout(self):
        core, label = build_busy_core(0.05)
        core.setTimeoutMs(1)
        with self.assertRaises(MMCoreError):
            core.waitForDevice(label)

    def test_unknown_core_property_raises(self):
        core = build_core()
        with self.assertRaises(MMCoreError):
            core.getProperty("Core", "NoSuchProperty")


if __name__ == "__main__":
    unittest.main(verbosity=2)