"""Tests for sequencing, property blocks, cached values and snap helpers."""
from __future__ import annotations

import time
import unittest

from mmcore_compact import CMMCore, MMCoreError, installDemoAdapter
from tests.compact.support import build_ready_core, wait_for


def loaded_core() -> CMMCore:
    core = installDemoAdapter(CMMCore())
    core.loadDevice("cam", "DemoAdapter", "MockCamera")
    core.loadDevice("sh", "DemoAdapter", "MockShutter")
    core.loadDevice("xy", "DemoAdapter", "MockXYStage")
    core.loadDevice("focus", "DemoAdapter", "MockStage")
    core.initializeAllDevices()
    return core


class PropertySequencingTests(unittest.TestCase):
    def test_camera_exposure_is_sequenceable(self):
        core = loaded_core()
        self.assertTrue(core.isPropertySequenceable("cam", "Exposure"))
        self.assertEqual(core.getPropertySequenceMaxLength("cam", "Exposure"), 64)

    def test_load_start_stop_property_sequence(self):
        core = loaded_core()
        core.loadPropertySequence("cam", "Exposure", ["1.0", "2.0", "3.0"])
        core.startPropertySequence("cam", "Exposure")
        self.assertTrue(core.deviceManager.GetDevice("cam").isPropertySequenceRunning("Exposure"))
        core.stopPropertySequence("cam", "Exposure")
        self.assertFalse(core.deviceManager.GetDevice("cam").isPropertySequenceRunning("Exposure"))

    def test_overlong_property_sequence_raises(self):
        core = loaded_core()
        with self.assertRaises(MMCoreError):
            core.loadPropertySequence("cam", "Exposure", [str(i) for i in range(65)])

    def test_non_sequenceable_load_raises(self):
        core = loaded_core()
        with self.assertRaises(MMCoreError):
            core.loadPropertySequence("cam", "Binning", ["1", "2"])

    def test_start_without_load_raises(self):
        core = loaded_core()
        with self.assertRaises(MMCoreError):
            core.startPropertySequence("cam", "Exposure")


class StageSequencingTests(unittest.TestCase):
    def test_stage_sequenceable_and_load(self):
        core = loaded_core()
        core.setFocusDevice("focus")
        self.assertTrue(core.isStageSequenceable())
        core.loadStageSequence([0.0, 1.0, 2.0])
        core.startStageSequence()
        self.assertTrue(core.deviceManager.GetDevice("focus").stageSeqRunning)
        core.stopStageSequence()

    def test_stage_sequence_overflow_raises(self):
        core = loaded_core()
        core.setFocusDevice("focus")
        with self.assertRaises(MMCoreError):
            core.loadStageSequence([float(i) for i in range(100)])

    def test_xy_stage_sequence(self):
        core = loaded_core()
        self.assertTrue(core.isXYStageSequenceable())
        core.loadXYStageSequence([1.0, 2.0], [3.0, 4.0])
        core.startXYStageSequence()
        self.assertTrue(core.deviceManager.GetDevice("xy").xySeqRunning)
        core.stopXYStageSequence()

    def test_xy_sequence_length_mismatch_raises(self):
        core = loaded_core()
        with self.assertRaises(MMCoreError):
            core.loadXYStageSequence([1.0, 2.0], [3.0])


class PropertyBlockTests(unittest.TestCase):
    def test_define_and_read_block(self):
        core = build_ready_core()
        core.definePropertyBlock("ChannelDAPI", "Exposure", "5.0")
        core.definePropertyBlock("ChannelDAPI", "Binning", "1")
        data = core.getPropertyBlockData("ChannelDAPI")
        self.assertEqual(data, {"Exposure": "5.0", "Binning": "1"})
        self.assertIn("ChannelDAPI", core.getAvailablePropertyBlocks())

    def test_unknown_block_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.getPropertyBlockData("Nope")

    def test_delete_block(self):
        core = build_ready_core()
        core.definePropertyBlock("X", "A", "1")
        core.deletePropertyBlock("X")
        self.assertNotIn("X", core.getAvailablePropertyBlocks())


class CachedStateTests(unittest.TestCase):
    def test_cached_property_reads_state_cache(self):
        core = loaded_core()
        core.setProperty("cam", "Exposure", "9.5")
        self.assertEqual(core.getCachedProperty("cam", "Exposure"), "9.5")

    def test_cached_xy_position(self):
        core = loaded_core()
        core.setXYPosition(3.0, 4.0)
        self.assertEqual(core.getCachedXYPosition(), (3.0, 4.0))

    def test_cached_focus_position(self):
        core = loaded_core()
        core.setFocusDevice("focus")
        core.setPosition(7.5)
        self.assertEqual(core.getCachedPosition(), 7.5)

    def test_cached_xy_without_role_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.getCachedXYPosition()


class SnapHelpersTests(unittest.TestCase):
    def test_snap_returns_image_bytes(self):
        core = build_ready_core()
        image = core.snap()
        self.assertEqual(len(image), core.getImageWidth() * core.getImageHeight())

    def test_snap_image_md_returns_metadata(self):
        core = build_ready_core()
        pixels, md = core.snapImageMD()
        self.assertGreater(len(pixels), 0)
        self.assertEqual(md["camera"], "cam")
        self.assertEqual(md["frame"], "snap")

    def test_pop_next_image_wait_returns_buffered_frame(self):
        core = build_ready_core()
        core.startSequenceAcquisition(1, intervalMs=0, stopOnOverflow=True)
        wait_for(lambda: not core.isSequenceRunning())
        pixels = core.popNextImageWait(timeoutMs=200)
        self.assertGreater(len(pixels), 0)

    def test_pop_next_image_wait_times_out(self):
        core = build_ready_core()
        core.initializeCircularBuffer()
        with self.assertRaises(MMCoreError):
            core.popNextImageWait(timeoutMs=10)


class DeviceIdentityTests(unittest.TestCase):
    def test_device_library_and_name(self):
        core = build_ready_core()
        self.assertEqual(core.getDeviceLibrary("cam"), "DemoAdapter")
        self.assertEqual(core.getDeviceName("cam"), "MockCamera")


if __name__ == "__main__":
    unittest.main(verbosity=2)
