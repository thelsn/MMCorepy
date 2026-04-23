import inspect
import unittest

from mmcore_compact import CMMCore, MMCoreError
from tests.compact.support import build_ready_core


class CompactLimitTests(unittest.TestCase):
    def test_native_plugin_search_path_apis_are_not_ported(self):
        core = CMMCore()
        self.assertFalse(hasattr(core, "getDeviceAdapterSearchPaths"))
        self.assertFalse(hasattr(core, "setDeviceAdapterSearchPaths"))
        self.assertFalse(hasattr(core, "unloadLibrary"))

    def test_logging_and_feature_management_apis_are_not_ported(self):
        core = CMMCore()
        self.assertFalse(hasattr(core, "setPrimaryLogFile"))
        self.assertFalse(hasattr(core, "setPrimaryLogLevel"))
        self.assertFalse(hasattr(core, "enableFeature"))
        self.assertFalse(hasattr(core, "isFeatureEnabled"))

    def test_system_configuration_file_io_is_not_ported(self):
        core = CMMCore()
        self.assertFalse(hasattr(core, "saveSystemConfiguration"))
        self.assertFalse(hasattr(core, "loadSystemConfiguration"))
        self.assertFalse(hasattr(core, "saveSystemState"))
        self.assertFalse(hasattr(core, "loadSystemState"))

    def test_demo_adapters_must_be_registered_in_process(self):
        core = CMMCore()
        self.assertEqual(core.getDeviceAdapterNames(), [])
        with self.assertRaises(MMCoreError):
            core.loadDevice("cam", "DemoAdapter", "MockCamera")

    def test_acquisition_api_is_reduced_to_single_default_camera_surface(self):
        self.assertFalse(hasattr(CMMCore, "startContinuousSequenceAcquisition"))
        self.assertEqual(
            list(inspect.signature(CMMCore.startSequenceAcquisition).parameters),
            ["self", "numImages", "intervalMs", "stopOnOverflow"],
        )
        self.assertEqual(list(inspect.signature(CMMCore.getImage).parameters), ["self"])

    def test_metadata_api_is_reduced_to_single_tuple_form(self):
        core = build_ready_core()
        core.startSequenceAcquisition(1, intervalMs=0, stopOnOverflow=True)
        while core.isSequenceRunning():
            pass

        pixels, metadata = core.getLastImageMD()
        self.assertIsInstance(pixels, bytes)
        self.assertIsInstance(metadata, dict)
        with self.assertRaises(TypeError):
            core.getLastImageMD(0, 0)
        with self.assertRaises(TypeError):
            core.popNextImageMD(0, 0)

    def test_device_type_coverage_is_intentionally_small(self):
        core = build_ready_core(load_processor=True, load_stage=True)
        supported_types = {core.getDeviceType(label) for label in core.getLoadedDevices()}
        self.assertEqual(supported_types, {"Camera", "Shutter", "ImageProcessor", "Stage"})
        self.assertNotIn("XYStage", supported_types)
        self.assertNotIn("SLM", supported_types)
        self.assertNotIn("Galvo", supported_types)


if __name__ == "__main__":
    unittest.main(verbosity=2)
