"""Tests for the extended compact MMCore feature set."""
from __future__ import annotations

import time
import unittest

from mmcore_compact import (
    AutoFocusDevice,
    CameraDevice,
    CMMCore,
    Configuration,
    DeviceAdapter,
    ImageProcessorDevice,
    MMCoreError,
    PropertySetting,
    ShutterDevice,
    StageDevice,
    StateDevice,
    XYStageDevice,
    installDemoAdapter,
)
from tests.compact.support import RecordingCallback, build_ready_core, wait_for


def fully_loaded_core() -> CMMCore:
    core = installDemoAdapter(CMMCore())
    core.loadDevice("cam", "DemoAdapter", "MockCamera")
    core.loadDevice("sh", "DemoAdapter", "MockShutter")
    core.loadDevice("xy", "DemoAdapter", "MockXYStage")
    core.loadDevice("focus", "DemoAdapter", "MockStage")
    core.loadDevice("filter", "DemoAdapter", "MockState")
    core.loadDevice("af", "DemoAdapter", "MockAutoFocus")
    core.loadDevice("proc", "DemoAdapter", "InvertProcessor")
    core.initializeAllDevices()
    return core


class CameraROIAndExposureTests(unittest.TestCase):
    def test_default_roi_matches_full_sensor(self):
        core = build_ready_core()
        self.assertEqual(core.getROI(), (0, 0, 64, 64))

    def test_set_roi_changes_image_dimensions(self):
        core = build_ready_core()
        core.setROI(8, 8, 16, 32)
        self.assertEqual(core.getROI(), (8, 8, 16, 32))
        self.assertEqual(core.getImageWidth(), 16)
        self.assertEqual(core.getImageHeight(), 32)
        core.snapImage()
        self.assertEqual(len(core.getImage()), 16 * 32)

    def test_clear_roi_restores_full(self):
        core = build_ready_core()
        core.setROI(0, 0, 8, 8)
        core.clearROI()
        self.assertEqual(core.getROI(), (0, 0, 64, 64))

    def test_invalid_roi_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.setROI(0, 0, 0, 8)
        with self.assertRaises(MMCoreError):
            core.setROI(60, 60, 32, 32)

    def test_exposure_round_trip_via_core(self):
        core = build_ready_core()
        core.setExposure(42.5)
        self.assertAlmostEqual(core.getExposure(), 42.5)

    def test_exposure_limit_enforced(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.setProperty("cam", "Exposure", "999999")

    def test_sequence_metadata_includes_roi_and_exposure(self):
        core = build_ready_core()
        core.setROI(0, 0, 16, 16)
        core.setExposure(12.0)
        core.startSequenceAcquisition(1, intervalMs=0, stopOnOverflow=True)
        wait_for(lambda: not core.isSequenceRunning())
        _, md = core.getLastImageMD()
        self.assertEqual(md["ROI"], (0, 0, 16, 16))
        self.assertAlmostEqual(md["exposureMs"], 12.0)


class StageMotionTests(unittest.TestCase):
    def test_focus_stage_move_and_relative(self):
        core = fully_loaded_core()
        core.setFocusDevice("focus")
        core.setPosition(25.0)
        self.assertAlmostEqual(core.getPosition(), 25.0)
        core.setRelativePosition(5.0)
        self.assertAlmostEqual(core.getPosition(), 30.0)

    def test_focus_stage_origin_and_home(self):
        core = fully_loaded_core()
        core.setFocusDevice("focus")
        core.setPosition(10.0)
        core.setOrigin()
        self.assertEqual(core.getPosition(), 0.0)
        core.setPosition(7.5)
        core.home()
        self.assertEqual(core.getPosition(), 0.0)

    def test_focus_direction_round_trip(self):
        core = fully_loaded_core()
        core.setFocusDirection("focus", -1)
        self.assertEqual(core.getFocusDirection("focus"), -1)

    def test_position_via_explicit_label(self):
        core = fully_loaded_core()
        core.setPosition("focus", 11.0)
        self.assertAlmostEqual(core.getPosition("focus"), 11.0)

    def test_no_focus_device_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.getPosition()

    def test_setting_property_updates_position(self):
        core = fully_loaded_core()
        core.setProperty("focus", "PositionUm", "3.25")
        self.assertAlmostEqual(core.getPosition("focus"), 3.25)


class XYStageTests(unittest.TestCase):
    def test_default_xy_role_assigned(self):
        core = fully_loaded_core()
        self.assertEqual(core.getXYStageDevice(), "xy")

    def test_set_get_xy_position(self):
        core = fully_loaded_core()
        core.setXYPosition(1.5, 2.5)
        self.assertEqual(core.getXYPosition(), (1.5, 2.5))
        self.assertEqual(core.getXPosition(), 1.5)
        self.assertEqual(core.getYPosition(), 2.5)

    def test_relative_xy(self):
        core = fully_loaded_core()
        core.setXYPosition(10.0, 20.0)
        core.setRelativeXYPosition(0.5, -1.0)
        self.assertEqual(core.getXYPosition(), (10.5, 19.0))

    def test_home_xy_resets_position(self):
        core = fully_loaded_core()
        core.setXYPosition(5.0, 5.0)
        core.homeXYStage()
        self.assertEqual(core.getXYPosition(), (0.0, 0.0))

    def test_xy_role_validation(self):
        core = fully_loaded_core()
        with self.assertRaises(MMCoreError):
            core.setXYStageDevice("focus")


class StateDeviceTests(unittest.TestCase):
    def test_state_set_get(self):
        core = fully_loaded_core()
        core.setState("filter", 2)
        self.assertEqual(core.getState("filter"), 2)
        self.assertEqual(core.getStateLabel("filter"), "State-2")

    def test_define_and_use_label(self):
        core = fully_loaded_core()
        core.defineStateLabel("filter", 1, "DAPI")
        core.setStateLabel("filter", "DAPI")
        self.assertEqual(core.getState("filter"), 1)
        self.assertEqual(core.getStateLabel("filter"), "DAPI")
        self.assertEqual(core.getStateFromLabel("filter", "DAPI"), 1)

    def test_state_labels_listing(self):
        core = fully_loaded_core()
        labels = core.getStateLabels("filter")
        self.assertEqual(len(labels), core.getNumberOfStates("filter"))

    def test_invalid_state_raises(self):
        core = fully_loaded_core()
        with self.assertRaises(MMCoreError):
            core.setState("filter", 999)

    def test_unknown_label_raises(self):
        core = fully_loaded_core()
        with self.assertRaises(MMCoreError):
            core.setStateLabel("filter", "Nope")

    def test_state_property_round_trip(self):
        core = fully_loaded_core()
        core.setProperty("filter", "State", "3")
        self.assertEqual(core.getState("filter"), 3)


class AutoFocusTests(unittest.TestCase):
    def test_full_focus_sets_score(self):
        core = fully_loaded_core()
        core.setAutoFocusDevice("af")
        core.fullFocus()
        self.assertEqual(core.getLastFocusScore(), 1.0)

    def test_continuous_focus_state(self):
        core = fully_loaded_core()
        core.setAutoFocusDevice("af")
        core.enableContinuousFocus(True)
        self.assertTrue(core.isContinuousFocusEnabled())
        core.fullFocus()
        self.assertTrue(core.isContinuousFocusLocked())
        core.enableContinuousFocus(False)
        self.assertFalse(core.isContinuousFocusEnabled())

    def test_offset_round_trip(self):
        core = fully_loaded_core()
        core.setAutoFocusDevice("af")
        core.setAutoFocusOffset(2.5)
        self.assertAlmostEqual(core.getAutoFocusOffset(), 2.5)

    def test_autofocus_callback(self):
        core = fully_loaded_core()
        core.setAutoFocusDevice("af")
        recorder = RecordingCallback()
        core.registerCallback(recorder)
        core.fullFocus()
        core.enableContinuousFocus(True)
        self.assertGreaterEqual(recorder.count("autoFocusCompleted"), 1)
        self.assertGreaterEqual(recorder.count("continuousFocusChanged"), 1)


class PropertyMetadataTests(unittest.TestCase):
    def test_property_type(self):
        core = fully_loaded_core()
        self.assertEqual(core.getPropertyType("cam", "Exposure"), "Float")
        self.assertEqual(core.getPropertyType("cam", "Binning"), "Integer")
        self.assertEqual(core.getPropertyType("cam", "PixelType"), "String")

    def test_property_limits(self):
        core = fully_loaded_core()
        self.assertTrue(core.hasPropertyLimits("cam", "Exposure"))
        self.assertGreater(core.getPropertyUpperLimit("cam", "Exposure"), 0)

    def test_read_only_detection(self):
        core = fully_loaded_core()
        self.assertTrue(core.isPropertyReadOnly("proc", "Mode"))
        self.assertFalse(core.isPropertyReadOnly("cam", "Exposure"))

    def test_read_only_write_raises(self):
        core = fully_loaded_core()
        with self.assertRaises(MMCoreError):
            core.setProperty("proc", "Mode", "Identity")

    def test_unknown_property_read_only_check_raises(self):
        core = fully_loaded_core()
        with self.assertRaises(MMCoreError):
            core.isPropertyReadOnly("cam", "Nope")


class PropertyChangedCallbackTests(unittest.TestCase):
    def test_property_changed_fires(self):
        core = build_ready_core()
        recorder = RecordingCallback()
        core.registerCallback(recorder)
        core.setProperty("cam", "Exposure", "8.0")
        events = recorder.payloads("propertyChanged")
        self.assertTrue(any(e["label"] == "cam" and e["property"] == "Exposure" for e in events))


class ConfigGroupManagementTests(unittest.TestCase):
    def test_define_empty_group(self):
        core = build_ready_core()
        core.defineConfigGroup("Channels")
        self.assertTrue(core.isGroupDefined("Channels"))
        self.assertIn("Channels", core.getAvailableConfigGroups())

    def test_list_configs(self):
        core = build_ready_core()
        core.defineConfig("G", "A", "cam", "Exposure", "1.0")
        core.defineConfig("G", "B", "cam", "Exposure", "2.0")
        self.assertCountEqual(core.getAvailableConfigs("G"), ["A", "B"])

    def test_delete_config_clears_active(self):
        core = build_ready_core()
        core.defineConfig("G", "A", "cam", "Exposure", "1.0")
        core.setConfig("G", "A")
        core.deleteConfig("G", "A")
        self.assertNotIn("A", core.getAvailableConfigs("G"))
        self.assertEqual(core.getCurrentConfig("G"), "")

    def test_delete_group(self):
        core = build_ready_core()
        core.defineConfig("G", "A", "cam", "Exposure", "1.0")
        core.deleteConfig("G")
        self.assertFalse(core.isGroupDefined("G"))

    def test_rename_config_keeps_active_pointer(self):
        core = build_ready_core()
        core.defineConfig("G", "A", "cam", "Exposure", "1.0")
        core.setConfig("G", "A")
        core.renameConfig("G", "A", "Renamed")
        self.assertEqual(core.getCurrentConfig("G"), "Renamed")
        self.assertIn("Renamed", core.getAvailableConfigs("G"))

    def test_delete_setting_from_config(self):
        core = build_ready_core()
        core.defineConfig("G", "A", "cam", "Exposure", "1.0")
        core.defineConfig("G", "A", "cam", "Binning", "2")
        core.deleteConfig("G", "A", "cam", "Exposure")
        cfg = core.getConfigState("G", "A")
        self.assertFalse(cfg.isPropertyIncluded("cam", "Exposure"))
        self.assertTrue(cfg.isPropertyIncluded("cam", "Binning"))

    def test_wait_for_config(self):
        core = build_ready_core()
        core.defineConfig("G", "A", "cam", "Exposure", "1.0")
        core.waitForConfig("G", "A")  # cam not busy => returns immediately

    def test_get_current_config_default(self):
        core = build_ready_core()
        self.assertEqual(core.getCurrentConfig("Nope"), "")


class PixelSizeConfigTests(unittest.TestCase):
    def test_define_set_get(self):
        core = build_ready_core()
        core.definePixelSizeConfig("Px40x", "cam", "Binning", "1")
        core.setPixelSizeUm("Px40x", 0.16)
        core.setPixelSizeConfig("Px40x")
        self.assertEqual(core.getCurrentPixelSizeConfig(), "Px40x")
        self.assertAlmostEqual(core.getPixelSizeUm(), 0.16)

    def test_pixel_size_callback_fires(self):
        core = build_ready_core()
        recorder = RecordingCallback()
        core.registerCallback(recorder)
        core.definePixelSizeConfig("Px", "cam", "Binning", "1")
        core.setPixelSizeUm("Px", 0.5)
        core.setPixelSizeConfig("Px")
        self.assertEqual(recorder.count("pixelSizeChanged"), 1)
        self.assertAlmostEqual(recorder.payloads("pixelSizeChanged")[0]["um"], 0.5)

    def test_listing_and_delete(self):
        core = build_ready_core()
        core.definePixelSizeConfig("A", "cam", "Binning", "1")
        core.definePixelSizeConfig("B", "cam", "Binning", "2")
        self.assertCountEqual(core.getAvailablePixelSizeConfigs(), ["A", "B"])
        core.deletePixelSizeConfig("A")
        self.assertNotIn("A", core.getAvailablePixelSizeConfigs())

    def test_unknown_pixel_size_raises(self):
        core = build_ready_core()
        with self.assertRaises(MMCoreError):
            core.setPixelSizeConfig("missing")
        with self.assertRaises(MMCoreError):
            core.setPixelSizeUm("missing", 0.5)


class ChannelGroupTests(unittest.TestCase):
    def test_set_get_channel_group(self):
        core = build_ready_core()
        core.setChannelGroup("Channels")
        self.assertEqual(core.getChannelGroup(), "Channels")


class ContextManagerAndAcquisitionTests(unittest.TestCase):
    def test_core_context_manager_resets(self):
        with installDemoAdapter(CMMCore()) as core:
            core.loadDevice("cam", "DemoAdapter", "MockCamera")
            core.initializeAllDevices()
        self.assertEqual(core.getLoadedDevices(), [])

    def test_acquisition_context_stops_sequence(self):
        core = build_ready_core()
        with core.acquisition(1000, intervalMs=5, stopOnOverflow=True):
            time.sleep(0.02)
        self.assertFalse(core.isSequenceRunning())


class SystemBusyAndSleepTests(unittest.TestCase):
    def test_system_busy_false_for_idle(self):
        core = fully_loaded_core()
        self.assertFalse(core.systemBusy())
        self.assertFalse(core.deviceBusy("cam"))

    def test_sleep_advances_time(self):
        start = time.time()
        CMMCore().sleep(5)
        self.assertGreaterEqual(time.time() - start, 0.004)


class RoleAndAdapterTests(unittest.TestCase):
    def test_xy_and_focus_default_roles_assigned(self):
        core = fully_loaded_core()
        self.assertEqual(core.getXYStageDevice(), "xy")
        self.assertEqual(core.getFocusDevice(), "focus")
        self.assertEqual(core.getAutoFocusDevice(), "af")

    def test_unload_clears_xy_and_focus_roles(self):
        core = fully_loaded_core()
        core.unloadDevice("xy")
        core.unloadDevice("focus")
        self.assertEqual(core.getXYStageDevice(), "")
        self.assertEqual(core.getFocusDevice(), "")

    def test_allowed_role_values_now_include_xy_and_autofocus(self):
        core = fully_loaded_core()
        self.assertIn("xy", core.getAllowedPropertyValues("Core", "XYStage"))
        self.assertIn("af", core.getAllowedPropertyValues("Core", "AutoFocus"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
