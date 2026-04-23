import unittest

from mmcore_compact import CircularBuffer, MMCoreError


class CircularBufferTests(unittest.TestCase):
    def test_initialize_rejects_non_positive_dimensions(self):
        buffer = CircularBuffer(1)
        self.assertFalse(buffer.Initialize(0, 8, 1))
        self.assertFalse(buffer.Initialize(8, 0, 1))
        self.assertFalse(buffer.Initialize(8, 8, 0))

    def test_insert_rejects_dimension_changes(self):
        buffer = CircularBuffer(1)
        self.assertTrue(buffer.Initialize(8, 8, 1))
        with self.assertRaises(MMCoreError):
            buffer.InsertImage(b"x" * 128, 16, 8, 1)

    def test_overwrite_false_reports_full_buffer(self):
        buffer = CircularBuffer(0)
        buffer.Initialize(8, 8, 1)
        buffer.SetOverwriteData(False)

        self.assertTrue(buffer.InsertImage(b"a" * 64, 8, 8, 1, {"frame": 0}))
        self.assertFalse(buffer.InsertImage(b"b" * 64, 8, 8, 1, {"frame": 1}))
        self.assertTrue(buffer.overflow)
        self.assertEqual(buffer.GetRemainingImageCount(), 1)
        self.assertEqual(buffer.GetTopImageBuffer().metadata["frame"], 0)

    def test_overwrite_true_keeps_latest_frame(self):
        buffer = CircularBuffer(0)
        buffer.Initialize(8, 8, 1)
        buffer.SetOverwriteData(True)

        self.assertTrue(buffer.InsertImage(b"a" * 64, 8, 8, 1, {"frame": 0}))
        self.assertTrue(buffer.InsertImage(b"b" * 64, 8, 8, 1, {"frame": 1}))
        self.assertTrue(buffer.overflow)
        self.assertEqual(buffer.GetRemainingImageCount(), 1)
        self.assertEqual(buffer.GetTopImageBuffer().metadata["frame"], 1)

    def test_clear_resets_contents_and_overflow(self):
        buffer = CircularBuffer(0)
        buffer.Initialize(8, 8, 1)
        buffer.SetOverwriteData(False)
        buffer.InsertImage(b"a" * 64, 8, 8, 1)
        buffer.InsertImage(b"b" * 64, 8, 8, 1)

        buffer.Clear()

        self.assertEqual(buffer.GetRemainingImageCount(), 0)
        self.assertFalse(buffer.overflow)
        self.assertIsNone(buffer.GetTopImage())


if __name__ == "__main__":
    unittest.main(verbosity=2)