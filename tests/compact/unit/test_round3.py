"""Round 3 feature tests: descriptions, channels, image synchro, snapBatch."""
from __future__ import annotations

import unittest

from mmcore_compact import CMMCore, MMCoreError, installDemoAdapter
from tests.compact.support import build_ready_core


class DeviceDescriptionTests(unittest.TestCase):
    def test_description_format(self):
        core = build_ready_core()
        self.assertEqual(core.getDeviceDescription("cam"), "Mock CameraDevice")
        self.assertEqual(core.getDeviceDescription("sh"), "Mock ShutterDevice")


class CameraChannelTests(unittest.TestCase):
    def test_single_channel(self):
        core = build_ready_core()
        self.assertEqual(core.getNumberOfCameraChannels(), 1)
        self.assertEqual(core.getCameraChannelName(0), "")


class ImageSynchroTests(unittest.TestCase):
    def test_assign_remove_image_synchro(self):
        core = build_ready_core()
        core.assignImageSynchro("sh")
        self.assertIn("sh", core.getImageSynchro())
        # idempotent
        core.assignImageSynchro("sh")
        self.assertEqual(core.getImageSynchro().count("sh"), 1)
        core.removeImageSynchro("sh")
        self.assertNotIn("sh", core.getImageSynchro())

    def test_remove_all(self):
        core = build_ready_core(load_processor=True)
        core.assignImageSynchro("sh")
        core.assignImageSynchro("proc")
        core.removeImageSynchroAll()
        self.assertEqual(core.getImageSynchro(), [])

    def test_unknown_device_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.assignImageSynchro("nope")

    def test_snap_with_synchro_works(self):
        core = build_ready_core()
        core.assignImageSynchro("sh")
        core.snapImage()
        self.assertGreater(len(core.getImage()), 0)


class SnapBatchTests(unittest.TestCase):
    def test_batch_fills_buffer(self):
        core = build_ready_core()
        n = core.snapBatch(5, intervalMs=0)
        self.assertEqual(n, 5)
        self.assertEqual(core.getRemainingImageCount(), 5)
        for expected in range(5):
            _, md = core.popNextImageMD()
            self.assertEqual(md["frame"], expected)

    def test_batch_during_sequence_raises(self):
        core = build_ready_core()
        core.startSequenceAcquisition(100, intervalMs=5, stopOnOverflow=False)
        try:
            with self.assertRaises(MMCoreError):
                core.snapBatch(2)
        finally:
            core.stopSequenceAcquisition()


class PrepareSequenceAcquisitionTests(unittest.TestCase):
    def test_prepare_initializes_buffer(self):
        core = build_ready_core()
        core.prepareSequenceAcquisition()
        self.assertGreaterEqual(core.cbuf.GetSize(), 1)
        self.assertEqual(core.getRemainingImageCount(), 0)


class CircularBufferQueryTests(unittest.TestCase):
    def test_capacity_and_free(self):
        core = build_ready_core()
        core.prepareSequenceAcquisition()
        cap = core.getBufferTotalCapacity()
        self.assertGreater(cap, 0)
        self.assertEqual(core.getBufferFreeCapacity(), cap)

    def test_clear_buffer(self):
        core = build_ready_core()
        core.snapBatch(3)
        core.clearCircularBuffer()
        self.assertEqual(core.getRemainingImageCount(), 0)

    def test_memory_footprint_round_trip(self):
        core = build_ready_core()
        core.setCircularBufferMemoryFootprint(50)
        self.assertEqual(core.getCircularBufferMemoryFootprint(), 50)

    def test_overflow_flag(self):
        core = build_ready_core()
        self.assertFalse(core.isBufferOverflowed())


if __name__ == "__main__":
    unittest.main(verbosity=2)
