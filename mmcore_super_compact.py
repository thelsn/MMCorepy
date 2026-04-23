"""Compact Python recreation of Micro-Manager's MMCore (stdlib only)."""
from collections import deque
from dataclasses import dataclass, field
from threading import Event, RLock, Thread, current_thread
import time

class MMCoreError(RuntimeError): pass
def _err(m): raise MMCoreError(m)

@dataclass(frozen=True)
class PropertySetting:
    deviceLabel: str; propertyName: str; value: str; readOnly: bool = False
    @property
    def key(self): return self.deviceLabel, self.propertyName

class Configuration:
    def __init__(self, settings=()):
        self._s = {}
        for s in settings: self._s[s.key] = s
    def addSetting(self, s): self._s[s.key] = s
    def deleteSetting(self, d, p): self._s.pop((d, p), None)
    def isPropertyIncluded(self, d, p): return (d, p) in self._s
    def getSetting(self, d, p):
        if (d, p) not in self._s: _err(f"Missing setting {d}.{p}")
        return self._s[(d, p)]
    def values(self): return list(self._s.values())
    def copy(self): return Configuration(self.values())
    def __iter__(self): return iter(self._s.values())
    def __len__(self): return len(self._s)

@dataclass
class Frame:
    pixels: bytes; width: int; height: int; byteDepth: int
    metadata: dict = field(default_factory=dict)

class CircularBuffer:
    def __init__(self, mb=25):
        self.memorySizeMB = mb; self.width = self.height = self.byteDepth = 0
        self.overwriteData = True; self.overflow = False
        self._frames = deque(); self._capacity = 0; self._lock = RLock()
    def Initialize(self, w, h, b):
        if min(w, h, b) <= 0: return False
        with self._lock:
            self.width, self.height, self.byteDepth = w, h, b
            self._capacity = max(1, self.memorySizeMB * 1024 * 1024 // max(1, w * h * b))
            self._frames.clear(); self.overflow = False
            return True
    def SetOverwriteData(self, v): self.overwriteData = v
    def GetSize(self): return self._capacity
    def GetFreeSize(self): return max(0, self._capacity - self.GetRemainingImageCount())
    def GetRemainingImageCount(self):
        with self._lock: return len(self._frames)
    def Clear(self):
        with self._lock: self._frames.clear(); self.overflow = False
    def InsertImage(self, pixels, w, h, b, metadata=None):
        if not self._capacity and not self.Initialize(w, h, b): return False
        if (w, h, b) != (self.width, self.height, self.byteDepth):
            _err("Image dimensions do not match buffer initialization")
        with self._lock:
            if len(self._frames) >= self._capacity:
                self.overflow = True
                if not self.overwriteData: return False
                self._frames.popleft()
            self._frames.append(Frame(bytes(pixels), w, h, b, metadata or {}))
            return True
    def _peek(self):
        with self._lock: return self._frames[-1] if self._frames else None
    def _pop(self):
        with self._lock: return self._frames.popleft() if self._frames else None
    def GetTopImage(self): f = self._peek(); return f.pixels if f else None
    def GetTopImageBuffer(self): return self._peek()
    def GetNextImage(self): f = self._pop(); return f.pixels if f else None
    def GetNextImageBuffer(self): return self._pop()

class Device:
    deviceType = "Generic"
    def __init__(self, name=None):
        self.name = name or type(self).__name__
        self.label = ""; self.moduleName = ""; self.initialized = False
        self.properties = {}; self.allowedValues = {}; self.readOnly = set(); self.core = None
    def attach(self, core, label, moduleName):
        self.core, self.label, self.moduleName = core, label, moduleName
    def initialize(self): self.initialized = True
    def shutdown(self): self.initialized = False
    def busy(self): return False
    def requireInitialized(self):
        if not self.initialized: _err(f"Device {self.label or self.name} is not initialized")
    def getProperty(self, name):
        if name not in self.properties: _err(f"{self.label}: unknown property {name}")
        return self.properties[name]
    def setProperty(self, name, value):
        if name in self.readOnly: _err(f"{self.label}: property {name} is read-only")
        if name not in self.properties: _err(f"{self.label}: unknown property {name}")
        allowed = self.allowedValues.get(name)
        if allowed and value not in allowed: _err(f"{self.label}: {name} must be one of {allowed}")
        self.properties[name] = str(value)
    def getPropertyNames(self): return list(self.properties)

class CameraDevice(Device):
    deviceType = "Camera"
    def __init__(self, width=64, height=64, byteDepth=1):
        super().__init__("MockCamera")
        self.width, self.height, self.byteDepth = width, height, byteDepth
        self.bitDepth = byteDepth * 8
        self.properties.update({"Exposure": "10.0", "Binning": "1", "PixelType": f"{self.bitDepth}bit"})
        self._image = bytes(width * height * byteDepth); self._frameId = 0
        self._capturing = False; self._stop = Event(); self._thread = None
    def _make_image(self):
        base = self._frameId % 256; self._frameId += 1
        self._image = bytes((base + i) & 0xFF for i in range(self.width * self.height * self.byteDepth))
        return self._image
    def snapImage(self): self.requireInitialized(); self._make_image()
    def getImageBuffer(self): self.requireInitialized(); return self._image
    def getImageWidth(self): return self.width
    def getImageHeight(self): return self.height
    def getImageBytesPerPixel(self): return self.byteDepth
    def getBitDepth(self): return self.bitDepth
    def isCapturing(self): return self._capturing
    def startSequenceAcquisition(self, numImages, intervalMs, sink):
        self.requireInitialized()
        if self._capturing: _err("Camera already capturing")
        self._capturing = True; self._stop.clear()
        def worker():
            sent = 0
            try:
                while numImages < 0 or sent < numImages:
                    if self._stop.is_set(): break
                    pixels = self._make_image()
                    md = {"camera": self.label, "frame": self._frameId - 1, "timestamp": time.time()}
                    if not sink(self, pixels, md): break
                    sent += 1
                    if intervalMs > 0 and self._stop.wait(intervalMs / 1000.0): break
            finally: self._capturing = False
        self._thread = Thread(target=worker, daemon=True); self._thread.start()
    def stopSequenceAcquisition(self):
        self._stop.set()
        if self._thread and self._thread.is_alive() and self._thread is not current_thread():
            self._thread.join(timeout=1)
        self._capturing = False

class ShutterDevice(Device):
    deviceType = "Shutter"
    def __init__(self):
        super().__init__("MockShutter"); self.open = False
        self.properties["State"] = "0"; self.allowedValues["State"] = ["0", "1"]
    def setOpen(self, state):
        self.requireInitialized(); self.open = bool(state)
        self.properties["State"] = "1" if self.open else "0"
    def getOpen(self): self.requireInitialized(); return self.open
    def setProperty(self, name, value):
        super().setProperty(name, value)
        if name == "State": self.open = value == "1"

class StageDevice(Device):
    deviceType = "Stage"
    def __init__(self): super().__init__("MockStage"); self.properties["PositionUm"] = "0.0"

class ImageProcessorDevice(Device):
    deviceType = "ImageProcessor"
    def __init__(self):
        super().__init__("InvertProcessor"); self.readOnly.add("Mode"); self.properties["Mode"] = "Invert"
    def process(self, pixels, w, h, b): self.requireInitialized(); return bytes(255 - x for x in pixels)

class DeviceAdapter:
    def __init__(self, name, factories): self.name, self.factories = name, factories
    def availableDevices(self): return list(self.factories)
    def createDevice(self, deviceName):
        if deviceName not in self.factories: _err(f"Adapter {self.name} has no device named {deviceName}")
        return self.factories[deviceName]()

class PluginManager:
    def __init__(self): self.searchPaths = []; self.adapters = {}
    def SetSearchPaths(self, *paths): self.searchPaths = list(paths)
    def RegisterAdapter(self, a): self.adapters[a.name] = a
    def GetAvailableDeviceAdapters(self): return list(self.adapters)
    def GetDeviceAdapter(self, name):
        if name not in self.adapters: _err(f"Unknown device adapter {name}")
        return self.adapters[name]

class DeviceManager:
    def __init__(self): self.devices = {}
    def LoadDevice(self, adapter, deviceName, label, core):
        if label in self.devices: _err(f"Device label {label} already exists")
        dev = adapter.createDevice(deviceName); dev.attach(core, label, adapter.name)
        self.devices[label] = dev; return dev
    def UnloadDevice(self, label): self.GetDevice(label).shutdown(); del self.devices[label]
    def UnloadAllDevices(self):
        for label in list(self.devices): self.UnloadDevice(label)
    def GetDevice(self, label):
        if label not in self.devices: _err(f"Unknown device label {label}")
        return self.devices[label]
    def GetDeviceList(self, deviceType=None):
        return [l for l, d in self.devices.items() if deviceType in (None, "Any", d.deviceType)]

class CMMCore:
    ROLE_TYPES = {"Camera": "Camera", "Shutter": "Shutter", "Focus": "Stage", "XYStage": "Stage",
                  "AutoFocus": "Stage", "ImageProcessor": "ImageProcessor",
                  "SLM": "Generic", "Galvo": "Generic"}
    _ROLE_DEFAULTS = {"Camera": "Camera", "Shutter": "Shutter", "Stage": "Focus", "ImageProcessor": "ImageProcessor"}

    def __init__(self):
        self.pluginManager = PluginManager(); self.deviceManager = DeviceManager()
        self.configGroups = {}; self.activeConfigs = {}
        self.cbuf = CircularBuffer(25); self.stateCache = Configuration()
        self.callback = None; self.timeoutMs = 5000; self.autoShutter = True
        self.everSnapped = False; self._lastImage = None
        self._roles = {n: "" for n in self.ROLE_TYPES}
        self._coreProps = {"Initialize": "0", **self._roles, "AutoShutter": "1",
                           "ChannelGroup": "", "TimeoutMs": "5000"}
        self._refreshStateCache()

    def registerAdapter(self, a): self.pluginManager.RegisterAdapter(a)
    def registerCallback(self, cb): self.callback = cb
    def _notify(self, event, **payload):
        if self.callback: self.callback(event, payload)
    def _refreshStateCache(self):
        cfg = Configuration()
        for n, v in self._coreProps.items(): cfg.addSetting(PropertySetting("Core", n, v))
        for label in self.getLoadedDevices():
            d = self.deviceManager.GetDevice(label)
            for p, v in d.properties.items():
                cfg.addSetting(PropertySetting(label, p, v, p in d.readOnly))
        self.stateCache = cfg
    def _setCoreProperty(self, n, v):
        self._coreProps[n] = v; self.stateCache.addSetting(PropertySetting("Core", n, v))
    def _getRoleDevice(self, role):
        label = self._roles[role]
        return self.deviceManager.GetDevice(label) if label else None
    def _setRole(self, role, label):
        if label:
            d = self.deviceManager.GetDevice(label); expected = self.ROLE_TYPES[role]
            if expected != "Generic" and d.deviceType != expected:
                _err(f"{label} is {d.deviceType}, not {expected}")
        self._roles[role] = label; self._setCoreProperty(role, label)
    def _assignDefaultRole(self, d):
        role = self._ROLE_DEFAULTS.get(d.deviceType)
        if role and not self._roles[role]: self._setRole(role, d.label)

    def loadDevice(self, label, moduleName, deviceName):
        d = self.deviceManager.LoadDevice(self.pluginManager.GetDeviceAdapter(moduleName), deviceName, label, self)
        self._assignDefaultRole(d); self._refreshStateCache()
        self._notify("deviceLoaded", label=label, module=moduleName, device=deviceName, type=d.deviceType)
    def unloadDevice(self, label):
        for role, rl in list(self._roles.items()):
            if rl == label: self._setRole(role, "")
        self.deviceManager.UnloadDevice(label); self._refreshStateCache()
        self._notify("deviceUnloaded", label=label)
    def unloadAllDevices(self):
        for role in self._roles: self._setRole(role, "")
        self.deviceManager.UnloadAllDevices()
        self.configGroups.clear(); self.activeConfigs.clear()
        self._refreshStateCache(); self._notify("systemConfigurationLoaded")
    def initializeDevice(self, label):
        d = self.deviceManager.GetDevice(label); d.initialize()
        self._assignDefaultRole(d); self._refreshStateCache()
    def initializeAllDevices(self):
        for label in self.getLoadedDevices(): self.initializeDevice(label)
    def getDeviceInitializationState(self, label):
        return "InitializedSuccessfully" if self.deviceManager.GetDevice(label).initialized else "Uninitialized"
    def reset(self): self.stopSequenceAcquisition(); self.unloadAllDevices(); self._notify("reset")

    def getLoadedDevices(self): return self.deviceManager.GetDeviceList()
    def getLoadedDevicesOfType(self, t): return self.deviceManager.GetDeviceList(t)
    def getDeviceType(self, label):
        return "Core" if label == "Core" else self.deviceManager.GetDevice(label).deviceType
    def getDeviceAdapterNames(self): return self.pluginManager.GetAvailableDeviceAdapters()
    def getAvailableDevices(self, library): return self.pluginManager.GetDeviceAdapter(library).availableDevices()
    def getDevicePropertyNames(self, label):
        return list(self._coreProps) if label == "Core" else self.deviceManager.GetDevice(label).getPropertyNames()
    def hasProperty(self, label, p):
        return p in (self._coreProps if label == "Core" else self.deviceManager.GetDevice(label).properties)

    def getProperty(self, label, p):
        if label == "Core":
            if p not in self._coreProps: _err(f"Unknown Core property {p}")
            return self._coreProps[p]
        v = self.deviceManager.GetDevice(label).getProperty(p)
        self.stateCache.addSetting(PropertySetting(label, p, v)); return v
    def setProperty(self, label, p, value):
        v = str(value)
        if label == "Core":
            if p in self.ROLE_TYPES: self._setRole(p, v)
            elif p == "AutoShutter":
                if v not in {"0", "1"}: _err("AutoShutter must be 0 or 1")
                self.autoShutter = v == "1"; self._setCoreProperty(p, v)
            elif p == "TimeoutMs":
                t = int(v)
                if t <= 0: _err("TimeoutMs must be > 0")
                self.timeoutMs = t; self._setCoreProperty(p, str(t))
            elif p in self._coreProps: self._setCoreProperty(p, v)
            else: _err(f"Unknown Core property {p}")
        else:
            self.deviceManager.GetDevice(label).setProperty(p, v)
            self.stateCache.addSetting(PropertySetting(label, p, v))
    def getAllowedPropertyValues(self, label, p):
        if label == "Core" and p in self.ROLE_TYPES:
            expected = self.ROLE_TYPES[p]
            return [""] + [x for x in self.getLoadedDevices()
                           if expected == "Generic" or self.getDeviceType(x) == expected]
        if label == "Core": return ["0", "1"] if p == "AutoShutter" else []
        return self.deviceManager.GetDevice(label).allowedValues.get(p, [])

    def getSystemState(self): self._refreshStateCache(); return self.stateCache.copy()
    def getSystemStateCache(self): return self.stateCache.copy()
    def setSystemState(self, conf):
        for s in conf: self.setProperty(s.deviceLabel, s.propertyName, s.value)

    def defineConfig(self, group, config, device, prop, value):
        self.configGroups.setdefault(group, {}).setdefault(config, Configuration()).addSetting(
            PropertySetting(device, prop, str(value)))
    def isConfigDefined(self, group, config): return config in self.configGroups.get(group, {})
    def getConfigState(self, group, config):
        if group not in self.configGroups or config not in self.configGroups[group]:
            _err(f"Unknown config {group}/{config}")
        return self.configGroups[group][config].copy()
    def setConfig(self, group, config):
        self.setSystemState(self.getConfigState(group, config))
        self.activeConfigs[group] = config; self._notify("configSet", group=group, config=config)
    def getConfigGroupState(self, group):
        return self.getConfigState(group, self.activeConfigs[group]) if group in self.activeConfigs else Configuration()

    def waitForDevice(self, label):
        d = self.deviceManager.GetDevice(label); deadline = time.time() + self.timeoutMs / 1000.0
        while d.busy():
            if time.time() >= deadline: _err(f"Timed out waiting for {label}")
            time.sleep(0.001)
    def waitForSystem(self):
        for label in self.getLoadedDevices(): self.waitForDevice(label)

    def setAutoShutter(self, state): self.setProperty("Core", "AutoShutter", "1" if state else "0")
    def getAutoShutter(self): return self.autoShutter
    def setTimeoutMs(self, t):
        if t > 0: self.setProperty("Core", "TimeoutMs", str(t))
    def getTimeoutMs(self): return self.timeoutMs

    def setCameraDevice(self, label): self._setRole("Camera", label)
    def getCameraDevice(self): return self._roles["Camera"]
    def setShutterDevice(self, label): self._setRole("Shutter", label)
    def getShutterDevice(self): return self._roles["Shutter"]
    def setImageProcessorDevice(self, label): self._setRole("ImageProcessor", label)
    def getImageProcessorDevice(self): return self._roles["ImageProcessor"]

    def setShutterOpen(self, state):
        sh = self._getRoleDevice("Shutter")
        if isinstance(sh, ShutterDevice):
            sh.setOpen(state)
            self.stateCache.addSetting(PropertySetting(sh.label, "State", "1" if state else "0"))
            self._notify("shutterOpenChanged", label=sh.label, open=state)
    def getShutterOpen(self):
        sh = self._getRoleDevice("Shutter")
        return bool(isinstance(sh, ShutterDevice) and sh.getOpen())

    def _currentCamera(self):
        cam = self._getRoleDevice("Camera")
        if not isinstance(cam, CameraDevice): _err("No current camera")
        return cam
    def _applyImageProcessor(self, frame):
        proc = self._getRoleDevice("ImageProcessor")
        if not isinstance(proc, ImageProcessorDevice): return frame
        return Frame(proc.process(frame.pixels, frame.width, frame.height, frame.byteDepth),
                     frame.width, frame.height, frame.byteDepth, dict(frame.metadata))

    def snapImage(self):
        cam = self._currentCamera()
        if cam.isCapturing(): _err("Snap not allowed during sequence acquisition")
        sh = self._getRoleDevice("Shutter")
        if self.autoShutter and isinstance(sh, ShutterDevice): sh.setOpen(True)
        cam.snapImage()
        if self.autoShutter and isinstance(sh, ShutterDevice): sh.setOpen(False)
        self.everSnapped = True
        self._lastImage = Frame(cam.getImageBuffer(), cam.getImageWidth(), cam.getImageHeight(),
                                cam.getImageBytesPerPixel(),
                                {"camera": cam.label, "frame": "snap", "timestamp": time.time()})
        self._notify("imageSnapped", camera=cam.label)
    def getImage(self):
        if not self.everSnapped or not self._lastImage: _err("No snapped image available")
        return self._applyImageProcessor(self._lastImage).pixels

    def initializeCircularBuffer(self):
        cam = self._currentCamera()
        if not self.cbuf.Initialize(cam.getImageWidth(), cam.getImageHeight(), cam.getImageBytesPerPixel()):
            _err("Failed to initialize circular buffer")
        self.cbuf.Clear()
    def _insertImage(self, cam, pixels, md):
        ok = self.cbuf.InsertImage(pixels, cam.getImageWidth(), cam.getImageHeight(),
                                   cam.getImageBytesPerPixel(), md)
        if ok: self._notify("frameReady", camera=cam.label, count=self.cbuf.GetRemainingImageCount())
        return ok
    def startSequenceAcquisition(self, numImages, intervalMs=0.0, stopOnOverflow=False):
        cam = self._currentCamera()
        if cam.isCapturing(): _err("Sequence acquisition already running")
        self.initializeCircularBuffer(); self.cbuf.SetOverwriteData(not stopOnOverflow)
        cam.startSequenceAcquisition(numImages, intervalMs, self._insertImage)
        self._notify("sequenceStarted", camera=cam.label, frames=numImages)
    def stopSequenceAcquisition(self):
        cam = self._getRoleDevice("Camera")
        if isinstance(cam, CameraDevice) and cam.isCapturing():
            cam.stopSequenceAcquisition(); self._notify("sequenceStopped", camera=cam.label)
    def isSequenceRunning(self):
        cam = self._getRoleDevice("Camera")
        return bool(isinstance(cam, CameraDevice) and cam.isCapturing())

    @staticmethod
    def _require(frame):
        if frame is None: _err("Circular buffer is empty")
        return frame
    def getLastImage(self): return self._require(self.cbuf.GetTopImage())
    def getLastImageMD(self):
        f = self._require(self.cbuf.GetTopImageBuffer()); return f.pixels, dict(f.metadata)
    def popNextImage(self): return self._require(self.cbuf.GetNextImage())
    def popNextImageMD(self):
        f = self._require(self.cbuf.GetNextImageBuffer()); return f.pixels, dict(f.metadata)
    def getRemainingImageCount(self): return self.cbuf.GetRemainingImageCount()
    def getImageWidth(self): return self._currentCamera().getImageWidth()
    def getImageHeight(self): return self._currentCamera().getImageHeight()
    def getImageBitDepth(self): return self._currentCamera().getBitDepth()


def installDemoAdapter(core):
    core.registerAdapter(DeviceAdapter("DemoAdapter", {
        "MockCamera": lambda: CameraDevice(64, 64, 1), "MockShutter": ShutterDevice,
        "MockStage": StageDevice, "InvertProcessor": ImageProcessorDevice}))
    return core


def main():
    core = installDemoAdapter(CMMCore())
    core.loadDevice("cam", "DemoAdapter", "MockCamera")
    core.loadDevice("sh", "DemoAdapter", "MockShutter")
    core.loadDevice("proc", "DemoAdapter", "InvertProcessor")
    core.initializeAllDevices()
    core.setCameraDevice("cam"); core.setShutterDevice("sh"); core.setImageProcessorDevice("proc")
    core.defineConfig("Imaging", "Fast", "cam", "Exposure", "5.0")
    core.defineConfig("Imaging", "Bright", "cam", "Exposure", "50.0")
    core.setConfig("Imaging", "Fast"); core.snapImage()
    print("snap-bytes", len(core.getImage()), "camera", core.getCameraDevice())
    core.startSequenceAcquisition(5, intervalMs=2, stopOnOverflow=True)
    while core.isSequenceRunning(): time.sleep(0.01)
    pixels, md = core.getLastImageMD()
    print("buffered", core.getRemainingImageCount(), "last-frame", md.get("frame"), "bytes", len(pixels))


if __name__ == "__main__":
    main()
