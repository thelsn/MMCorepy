import unittest

from mmcore_compact import CMMCore, installDemoAdapter
from tests.compact.support import RecordingCallback, build_ready_core, wait_for


class CompactCallbackTests(unittest.TestCase):
    def test_device_loaded_and_unloaded_notifications_fire(self):
        core = installDemoAdapter(CMMCore())
        recorder = RecordingCallback()
        core.registerCallback(recorder)

        core.loadDevice("cam", "DemoAdapter", "MockCamera")
        core.initializeDevice("cam")
        core.unloadDevice("cam")

        self.assertIn("deviceLoaded", recorder.names())
        self.assertIn("deviceUnloaded", recorder.names())
        self.assertEqual(recorder.payloads("deviceLoaded")[0]["label"], "cam")

    def test_set_shutter_open_notifies(self):
        core = build_ready_core()
        recorder = RecordingCallback()
        core.registerCallback(recorder)

        core.setShutterOpen(True)

        self.assertEqual(recorder.count("shutterOpenChanged"), 1)
        self.assertEqual(recorder.payloads("shutterOpenChanged")[0]["label"], "sh")
        self.assertTrue(recorder.payloads("shutterOpenChanged")[0]["open"])

    def test_config_and_snap_notifications_fire(self):
        core = build_ready_core()
        recorder = RecordingCallback()
        core.registerCallback(recorder)
        core.defineConfig("Imaging", "Fast", "cam", "Exposure", "5.0")

        core.setConfig("Imaging", "Fast")
        core.snapImage()

        self.assertIn("configSet", recorder.names())
        self.assertIn("imageSnapped", recorder.names())
        self.assertEqual(recorder.payloads("configSet")[0]["group"], "Imaging")

    def test_sequence_start_frame_and_stop_notifications_fire(self):
        core = build_ready_core()
        recorder = RecordingCallback()
        core.registerCallback(recorder)

        core.startSequenceAcquisition(1000, intervalMs=5, stopOnOverflow=True)
        wait_for(lambda: recorder.count("frameReady") > 0, message="no frameReady event observed")
        core.stopSequenceAcquisition()

        self.assertIn("sequenceStarted", recorder.names())
        self.assertIn("sequenceStopped", recorder.names())
        self.assertGreaterEqual(recorder.count("frameReady"), 1)

    def test_reset_fires_reset_and_system_configuration_loaded(self):
        core = build_ready_core(load_processor=True)
        recorder = RecordingCallback()
        core.registerCallback(recorder)

        core.reset()

        self.assertIn("systemConfigurationLoaded", recorder.names())
        self.assertIn("reset", recorder.names())


if __name__ == "__main__":
    unittest.main(verbosity=2)