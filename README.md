# Compact MMCore

## What It Is

Two single-file Python recreations of the central `CMMCore` control flow from Micro-Manager, both stdlib-only.

| File | Lines | Purpose |
|------|-------|---------|
| [mmcore_compact.py](mmcore_compact.py) | 778 | Full-featured port — all device types, property metadata, sequencing, pixel size, property blocks, ROI, cached state, image synchro, and more. Backed by the full test suite. |
| [mmcore_super_compact.py](mmcore_super_compact.py) | 409 | Minimal core — camera, shutter, stage, image processor, configuration groups, and acquisition only. Verified via `main()` demo. |

## What mmcore_compact.py Can Do

- Load mock devices via `DeviceAdapter` factories and assign default roles automatically.
- Full device type coverage: `Camera`, `Shutter`, `Stage`, `XYStage`, `State`, `AutoFocus`, `ImageProcessor`, plus `Generic` (SLM, Galvo).
- Set and query `Core` properties including role assignments, `AutoShutter`, and `TimeoutMs`.
- Property metadata: read-only enforcement, allowed-value lists, numeric limits, and type tags (`String`/`Integer`/`Float`).
- Property sequencing: load, start, and stop named property sequences on devices.
- Configuration groups: define, apply, rename, and delete configs and groups; track active config per group.
- Pixel size configs: define named configs with associated µm values, fire `pixelSizeChanged` callback.
- Channel group tracking via `setChannelGroup`/`getChannelGroup`.
- Single-image snap with auto-shutter, image synchro wait, and image processor pipeline.
- Finite sequence acquisition into a circular buffer with overflow control.
- Stage motion: absolute, relative, origin, home, focus direction; stage sequencing.
- XY stage motion: absolute, relative, home; XY sequencing.
- State device: named states and labels; label↔index lookup.
- AutoFocus: `fullFocus`, `incrementalFocus`, continuous focus, offset, and focus score.
- Image synchro device list: `assignImageSynchro`, `removeImageSynchro`, `removeImageSynchroAll`.
- `snapBatch`, `snapImageMD`, `popNextImageWait`, `prepareSequenceAcquisition`.
- Property blocks: define, read, list, and delete named key/value blocks.
- Cached state reads: `getCachedProperty`, `getCachedPosition`, `getCachedXYPosition`.
- Device identity: `getDeviceLibrary`, `getDeviceName`, `getDeviceDescription`.
- Circular buffer queries: capacity, free size, overflow flag, memory footprint.
- Context manager (`with CMMCore()`) and `acquisition()` context manager.
- Event notifications for all major state changes.

## What mmcore_super_compact.py Can Do

- Load `Camera`, `Shutter`, `Stage`, and `ImageProcessor` devices.
- Snap images, apply image processor pipeline, and drain a circular buffer via sequence acquisition.
- Configuration groups and active config tracking.
- System state cache and role-based property management.
- Event notifications for device load, snap, sequence, config, and shutter events.

## What Neither Can Do

Compared to the real MMCore, both versions intentionally omit:

- Native plugin or DLL loading from search paths.
- Adapter library unload support.
- Log file management, log rotation, or feature toggles.
- Save/load of system configuration files.
- Continuous acquisition entry point (`startContinuousSequenceAcquisition`).
- Multi-channel or slice-aware metadata API.
- Real hardware adapters or OS-level module loading.

## Where The Limits Are Tested

[tests/compact/limits/test_limitations.py](tests/compact/limits/test_limitations.py) documents the intentionally reduced surface by asserting that certain full-core APIs are absent or simplified.

## Running The Tests

List suites:

```powershell
& .\.venv\Scripts\python.exe .\run_test_suites.py --list
```

Run only compact limitation tests:

```powershell
& .\.venv\Scripts\python.exe .\run_test_suites.py compact-limits
```

Run everything (134 tests against `mmcore_compact.py`):

```powershell
& .\.venv\Scripts\python.exe .\run_test_suites.py
```

Verify `mmcore_super_compact.py` directly:

```powershell
python mmcore_super_compact.py
```
