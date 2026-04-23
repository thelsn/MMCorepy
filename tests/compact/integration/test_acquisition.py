import time
import unittest

from mmcore_compact import MMCoreError
from tests.compact.support import build_ready_core, wait_for


class CompactAcquisitionTests(unittest.TestCase):
    def test_snap_produces_image_and_dimensions(self):
        core = build_ready_core()
        core.snapImage()

        image = core.getImage()
        self.assertEqual(len(image), core.getImageWidth() * core.getImageHeight())
        self.assertEqual(core.getImageBitDepth(), 8)
        self.assertFalse(core.getShutterOpen())
        self.assertTrue(core.everSnapped)

    def test_image_processor_inverts_snap_output(self):
        core = build_ready_core(load_processor=True)
        core.snapImage()

        image = core.getImage()
        self.assertEqual(image[0], 255)
        self.assertEqual(image[1], 254)

    def test_get_image_before_snap_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.getImage()

    def test_sequence_acquisition_buffers_expected_frames(self):
        core = build_ready_core()
        core.startSequenceAcquisition(4, intervalMs=1, stopOnOverflow=True)
        wait_for(lambda: not core.isSequenceRunning(), message="sequence did not finish")

        pixels, metadata = core.getLastImageMD()
        self.assertEqual(core.getRemainingImageCount(), 4)
        self.assertGreater(len(pixels), 0)
        self.assertEqual(metadata["camera"], "cam")
        self.assertEqual(metadata["frame"], 3)

    def test_stop_sequence_early(self):
        core = build_ready_core()
        core.startSequenceAcquisition(1000, intervalMs=5, stopOnOverflow=True)
        time.sleep(0.03)
        core.stopSequenceAcquisition()

        self.assertFalse(core.isSequenceRunning())
        self.assertLess(core.getRemainingImageCount(), 1000)

    def test_stop_on_overflow_halts_at_capacity(self):
        core = build_ready_core()
        core.cbuf.memorySizeMB = 0
        core.startSequenceAcquisition(5, intervalMs=0, stopOnOverflow=True)
        wait_for(lambda: not core.isSequenceRunning(), message="overflow-stopped acquisition did not finish")

        self.assertEqual(core.getRemainingImageCount(), 1)
        self.assertEqual(core.getLastImageMD()[1]["frame"], 0)

    def test_overwrite_mode_keeps_latest_frame_when_full(self):
        core = build_ready_core()
        core.cbuf.memorySizeMB = 0
        core.startSequenceAcquisition(5, intervalMs=0, stopOnOverflow=False)
        wait_for(lambda: not core.isSequenceRunning(), message="overwrite acquisition did not finish")

        self.assertEqual(core.getRemainingImageCount(), 1)
        self.assertEqual(core.getLastImageMD()[1]["frame"], 4)

    def test_pop_next_image_md_drains_frames_in_order(self):
        core = build_ready_core()
        core.startSequenceAcquisition(3, intervalMs=1, stopOnOverflow=True)
        wait_for(lambda: not core.isSequenceRunning(), message="sequence did not finish")

        frames = []
        while core.getRemainingImageCount():
            _, metadata = core.popNextImageMD()
            frames.append(metadata["frame"])

        self.assertEqual(frames, [0, 1, 2])
        self.assertEqual(core.getRemainingImageCount(), 0)

    def test_get_last_image_raises_when_buffer_empty(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.getLastImage()


if __name__ == "__main__":
    unittest.main(verbosity=2)