"""Compact single-file Micro-Manager MMCore reimplementation (stdlib only)."""
from collections import deque
from contextlib import contextmanager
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
    def __contains__(self, key): return tuple(key) in self._s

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
        self.properties = {}; self.allowedValues = {}; self.readOnly = set()
        self.limits = {}; self.types = {}; self.sequenceable = {}
        self._loadedSeq = {}; self._runningSeq = set(); self.core = None
    def attach(self, core, label, moduleName):
        self.core, self.label, self.moduleName = core, label, moduleName
    def addProperty(self, name, value, *, readOnly=False, allowed=None, limits=None, ptype="String"):
        self.properties[name] = str(value); self.types[name] = ptype
        if readOnly: self.readOnly.add(name)
        if allowed is not None: self.allowedValues[name] = list(allowed)
        if limits is not None: self.limits[name] = (float(limits[0]), float(limits[1]))
    def initialize(self): self.initialized = True
    def shutdown(self): self.initialized = False
    def busy(self): return False
    def getDescription(self): return f"Mock {type(self).__name__}"
    def requireInitialized(self):
        if not self.initialized: _err(f"Device {self.label or self.name} is not initialized")
    def getProperty(self, name):
        if name not in self.properties: _err(f"{self.label}: unknown property {name}")
        return self.properties[name]
    def setProperty(self, name, value):
        if name in self.readOnly: _err(f"{self.label}: property {name} is read-only")
        if name not in self.properties: _err(f"{self.label}: unknown property {name}")
        v = str(value); allowed = self.allowedValues.get(name)
        if allowed and v not in allowed: _err(f"{self.label}: {name} must be one of {allowed}")
        if name in self.limits:
            try: f = float(v)
            except ValueError: _err(f"{self.label}: {name} expects numeric value")
            lo, hi = self.limits[name]
            if not lo <= f <= hi: _err(f"{self.label}: {name}={f} out of range [{lo},{hi}]")
        self.properties[name] = v
        if self.core: self.core._onPropertyChanged(self.label, name, v)
    def getPropertyNames(self): return list(self.properties)
    def setSequenceable(self, name, maxLength):
        if name not in self.properties: _err(f"{self.label}: unknown property {name}")
        self.sequenceable[name] = max(0, int(maxLength))
    def isPropertySequenceable(self, name): return name in self.sequenceable
    def getPropertySequenceMaxLength(self, name): return self.sequenceable.get(name, 0)
    def loadPropertySequence(self, name, values):
        if name not in self.sequenceable: _err(f"{self.label}: {name} is not sequenceable")
        seq = [str(v) for v in values]
        if len(seq) > self.sequenceable[name]: _err(f"{self.label}: sequence too long for {name}")
        self._loadedSeq[name] = seq
    def startPropertySequence(self, name):
        if name not in self._loadedSeq: _err(f"{self.label}: no sequence loaded for {name}")
        self._runningSeq.add(name)
    def stopPropertySequence(self, name): self._runningSeq.discard(name)
    def isPropertySequenceRunning(self, name): return name in self._runningSeq

class CameraDevice(Device):
    deviceType = "Camera"
    def __init__(self, width=64, height=64, byteDepth=1):
        super().__init__("MockCamera")
        self._fullW, self._fullH, self.byteDepth = width, height, byteDepth
        self.bitDepth = byteDepth * 8
        self.roi = (0, 0, width, height)
        self.addProperty("Exposure", "10.0", limits=(0.001, 10000.0), ptype="Float")
        self.addProperty("Binning", "1", allowed=["1", "2", "4", "8"], ptype="Integer")
        self.addProperty("PixelType", f"{self.bitDepth}bit")
        self.setSequenceable("Exposure", 64)
        self._image = bytes(self._size()); self._frameId = 0
        self._capturing = False; self._stop = Event(); self._thread = None
    def _size(self): return self.roi[2] * self.roi[3] * self.byteDepth
    def setROI(self, x, y, w, h):
        if w <= 0 or h <= 0: _err("ROI width/height must be positive")
        if x < 0 or y < 0 or x + w > self._fullW or y + h > self._fullH: _err("ROI out of bounds")
        self.roi = (int(x), int(y), int(w), int(h)); self._image = bytes(self._size())
    def getROI(self): return self.roi
    def clearROI(self): self.setROI(0, 0, self._fullW, self._fullH)
    def _make_image(self):
        base = self._frameId % 256; self._frameId += 1
        self._image = bytes((base + i) & 0xFF for i in range(self._size()))
        return self._image
    def snapImage(self): self.requireInitialized(); self._make_image()
    def getImageBuffer(self): self.requireInitialized(); return self._image
    def getImageWidth(self): return self.roi[2]
    def getImageHeight(self): return self.roi[3]
    def getImageBytesPerPixel(self): return self.byteDepth
    def getBitDepth(self): return self.bitDepth
    def getExposure(self): return float(self.properties["Exposure"])
    def setExposure(self, ms): self.setProperty("Exposure", f"{float(ms)}")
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
                    md = {"camera": self.label, "frame": self._frameId - 1,
                          "timestamp": time.time(), "ROI": self.roi, "exposureMs": self.getExposure()}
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
        self.addProperty("State", "0", allowed=["0", "1"], ptype="Integer")
    def setOpen(self, state):
        self.requireInitialized(); self.open = bool(state)
        self.properties["State"] = "1" if self.open else "0"
    def getOpen(self): self.requireInitialized(); return self.open
    def setProperty(self, name, value):
        super().setProperty(name, value)
        if name == "State": self.open = self.properties["State"] == "1"

class StageDevice(Device):
    deviceType = "Stage"
    def __init__(self):
        super().__init__("MockStage")
        self.position = 0.0; self.origin = 0.0; self.focusDirection = 0
        self.stageSeq = []; self.stageSeqMax = 64; self.stageSeqRunning = False
        self.addProperty("PositionUm", "0.0", ptype="Float")
    def _sync(self):
        v = f"{self.position}"; self.properties["PositionUm"] = v
        if self.core: self.core.stateCache.addSetting(PropertySetting(self.label, "PositionUm", v))
    def setPosition(self, p): self.requireInitialized(); self.position = float(p); self._sync()
    def getPosition(self): self.requireInitialized(); return self.position
    def setRelativePosition(self, d): self.setPosition(self.position + float(d))
    def setOrigin(self): self.origin = self.position; self.position = 0.0; self._sync()
    def home(self): self.setPosition(0.0)
    def stop(self): pass
    def isStageSequenceable(self): return True
    def getStageSequenceMaxLength(self): return self.stageSeqMax
    def loadStageSequence(self, positions):
        seq = [float(p) for p in positions]
        if len(seq) > self.stageSeqMax: _err(f"{self.label}: stage sequence too long")
        self.stageSeq = seq
    def startStageSequence(self):
        if not self.stageSeq: _err(f"{self.label}: no stage sequence loaded")
        self.stageSeqRunning = True
    def stopStageSequence(self): self.stageSeqRunning = False
    def setProperty(self, name, value):
        super().setProperty(name, value)
        if name == "PositionUm":
            try: self.position = float(self.properties["PositionUm"])
            except ValueError: pass

class XYStageDevice(Device):
    deviceType = "XYStage"
    def __init__(self):
        super().__init__("MockXYStage"); self.x = 0.0; self.y = 0.0
        self.addProperty("XPositionUm", "0.0", ptype="Float")
        self.addProperty("YPositionUm", "0.0", ptype="Float")
    def _sync(self):
        xv, yv = f"{self.x}", f"{self.y}"
        self.properties["XPositionUm"] = xv; self.properties["YPositionUm"] = yv
        if self.core:
            self.core.stateCache.addSetting(PropertySetting(self.label, "XPositionUm", xv))
            self.core.stateCache.addSetting(PropertySetting(self.label, "YPositionUm", yv))
    def setXY(self, x, y): self.requireInitialized(); self.x, self.y = float(x), float(y); self._sync()
    def getXY(self): self.requireInitialized(); return (self.x, self.y)
    def setRelativeXY(self, dx, dy): self.setXY(self.x + dx, self.y + dy)
    def home(self): self.setXY(0.0, 0.0)
    def stop(self): pass
    def isXYStageSequenceable(self): return True
    def getXYStageSequenceMaxLength(self): return 64
    def loadXYStageSequence(self, xs, ys):
        xs2, ys2 = [float(v) for v in xs], [float(v) for v in ys]
        if len(xs2) != len(ys2): _err(f"{self.label}: XY sequence length mismatch")
        if len(xs2) > 64: _err(f"{self.label}: XY sequence too long")
        self.xySeq = list(zip(xs2, ys2))
    def startXYStageSequence(self):
        if not getattr(self, "xySeq", None): _err(f"{self.label}: no XY sequence loaded")
        self.xySeqRunning = True
    def stopXYStageSequence(self): self.xySeqRunning = False

class StateDevice(Device):
    deviceType = "State"
    def __init__(self, numStates=4):
        super().__init__("MockState"); self.numStates = max(1, int(numStates)); self.state = 0
        self.labels = {i: f"State-{i}" for i in range(self.numStates)}
        self.addProperty("State", "0", allowed=[str(i) for i in range(self.numStates)], ptype="Integer")
        self.addProperty("Label", self.labels[0])
    def _sync(self):
        self.properties["State"] = str(self.state); self.properties["Label"] = self.labels[self.state]
    def setState(self, i):
        i = int(i)
        if not 0 <= i < self.numStates: _err(f"{self.label}: state {i} out of range")
        self.state = i; self._sync()
    def getState(self): return self.state
    def setLabelForState(self, i, name):
        if not 0 <= i < self.numStates: _err(f"{self.label}: state {i} out of range")
        self.labels[i] = str(name)
        if i == self.state: self.properties["Label"] = self.labels[i]
    def stateForLabel(self, name):
        for i, n in self.labels.items():
            if n == name: return i
        _err(f"{self.label}: unknown state label {name}")
    def setProperty(self, name, value):
        super().setProperty(name, value)
        if name == "State":
            self.state = int(self.properties["State"]); self.properties["Label"] = self.labels[self.state]
        elif name == "Label":
            try: self.state = self.stateForLabel(self.properties["Label"])
            except MMCoreError: pass
            else: self.properties["State"] = str(self.state)

class AutoFocusDevice(Device):
    deviceType = "AutoFocus"
    def __init__(self):
        super().__init__("MockAutoFocus")
        self.continuous = False; self.lastScore = 0.0; self.offset = 0.0
        self.addProperty("Offset", "0.0", ptype="Float")
    def fullFocus(self): self.requireInitialized(); self.lastScore = 1.0
    def incrementalFocus(self): self.requireInitialized(); self.lastScore = min(1.0, self.lastScore + 0.1)
    def setContinuousFocusEnabled(self, e): self.continuous = bool(e)
    def isContinuousFocusEnabled(self): return self.continuous
    def isContinuousFocusLocked(self): return self.continuous and self.lastScore > 0
    def getLastFocusScore(self): return self.lastScore
    def getCurrentFocusScore(self): return self.lastScore
    def setOffset(self, o): self.offset = float(o); self.properties["Offset"] = f"{self.offset}"
    def getOffset(self): return self.offset

class ImageProcessorDevice(Device):
    deviceType = "ImageProcessor"
    def __init__(self):
        super().__init__("InvertProcessor"); self.addProperty("Mode", "Invert", readOnly=True)
    def process(self, pixels, w, h, b):
        self.requireInitialized(); return bytes(255 - x for x in pixels)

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
    ROLE_TYPES = {"Camera": "Camera", "Shutter": "Shutter", "Focus": "Stage", "XYStage": "XYStage",
                  "AutoFocus": "AutoFocus", "ImageProcessor": "ImageProcessor",
                  "SLM": "Generic", "Galvo": "Generic"}
    _ROLE_DEFAULTS = {"Camera": "Camera", "Shutter": "Shutter", "Stage": "Focus",
                      "XYStage": "XYStage", "AutoFocus": "AutoFocus", "ImageProcessor": "ImageProcessor"}

    def __init__(self):
        self.pluginManager = PluginManager(); self.deviceManager = DeviceManager()
        self.configGroups = {}; self.activeConfigs = {}
        self.pixelSizeConfigs = {}; self.pixelSizeUm = {}; self.currentPixelSizeConfig = ""
        self.propertyBlocks = {}; self._imageSynchro = []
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
    def _onPropertyChanged(self, label, prop, value):
        self.stateCache.addSetting(PropertySetting(label, prop, value))
        self._notify("propertyChanged", label=label, property=prop, value=value)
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
        self.stopSequenceAcquisition()
        for role in self._roles: self._setRole(role, "")
        self.deviceManager.UnloadAllDevices()
        self.configGroups.clear(); self.activeConfigs.clear()
        self.pixelSizeConfigs.clear(); self.pixelSizeUm.clear(); self.currentPixelSizeConfig = ""
        self.propertyBlocks.clear(); self._imageSynchro.clear()
        self._refreshStateCache(); self._notify("systemConfigurationLoaded")
    def initializeDevice(self, label):
        d = self.deviceManager.GetDevice(label); d.initialize()
        self._assignDefaultRole(d); self._refreshStateCache()
    def initializeAllDevices(self):
        for label in self.getLoadedDevices(): self.initializeDevice(label)
    def getDeviceInitializationState(self, label):
        return "InitializedSuccessfully" if self.deviceManager.GetDevice(label).initialized else "Uninitialized"
    def reset(self):
        self.stopSequenceAcquisition(); self.unloadAllDevices(); self._notify("reset")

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
    def getPropertyType(self, label, p):
        return "String" if label == "Core" else self.deviceManager.GetDevice(label).types.get(p, "String")
    def isPropertyReadOnly(self, label, p):
        if label == "Core": return p == "Initialize"
        d = self.deviceManager.GetDevice(label)
        if p not in d.properties: _err(f"{label}: unknown property {p}")
        return p in d.readOnly
    def hasPropertyLimits(self, label, p):
        return False if label == "Core" else p in self.deviceManager.GetDevice(label).limits
    def getPropertyLowerLimit(self, label, p):
        return self.deviceManager.GetDevice(label).limits.get(p, (0.0, 0.0))[0]
    def getPropertyUpperLimit(self, label, p):
        return self.deviceManager.GetDevice(label).limits.get(p, (0.0, 0.0))[1]

    def getSystemState(self): self._refreshStateCache(); return self.stateCache.copy()
    def getSystemStateCache(self): return self.stateCache.copy()
    def setSystemState(self, conf):
        for s in conf: self.setProperty(s.deviceLabel, s.propertyName, s.value)

    def defineConfigGroup(self, group): self.configGroups.setdefault(group, {})
    def defineConfig(self, group, config, device="", prop="", value=""):
        cfg = self.configGroups.setdefault(group, {}).setdefault(config, Configuration())
        if device: cfg.addSetting(PropertySetting(device, prop, str(value)))
    def isConfigDefined(self, group, config): return config in self.configGroups.get(group, {})
    def isGroupDefined(self, group): return group in self.configGroups
    def getAvailableConfigGroups(self): return list(self.configGroups)
    def getAvailableConfigs(self, group): return list(self.configGroups.get(group, {}))
    def getConfigState(self, group, config):
        if group not in self.configGroups or config not in self.configGroups[group]:
            _err(f"Unknown config {group}/{config}")
        return self.configGroups[group][config].copy()
    def setConfig(self, group, config):
        self.setSystemState(self.getConfigState(group, config))
        self.activeConfigs[group] = config; self._notify("configSet", group=group, config=config)
    def getCurrentConfig(self, group): return self.activeConfigs.get(group, "")
    def getConfigGroupState(self, group):
        return self.getConfigState(group, self.activeConfigs[group]) if group in self.activeConfigs else Configuration()
    def deleteConfig(self, group, config="", device="", prop=""):
        if group not in self.configGroups: _err(f"Unknown group {group}")
        if not config:
            del self.configGroups[group]; self.activeConfigs.pop(group, None); return
        if config not in self.configGroups[group]: _err(f"Unknown config {group}/{config}")
        if device: self.configGroups[group][config].deleteSetting(device, prop)
        else:
            del self.configGroups[group][config]
            if self.activeConfigs.get(group) == config: self.activeConfigs.pop(group)
    def renameConfig(self, group, oldName, newName):
        cfgs = self.configGroups.get(group, {})
        if oldName not in cfgs: _err(f"Unknown config {group}/{oldName}")
        cfgs[newName] = cfgs.pop(oldName)
        if self.activeConfigs.get(group) == oldName: self.activeConfigs[group] = newName
    def waitForConfig(self, group, config):
        for s in self.getConfigState(group, config):
            if s.deviceLabel != "Core": self.waitForDevice(s.deviceLabel)

    def definePixelSizeConfig(self, name, device="", prop="", value=""):
        cfg = self.pixelSizeConfigs.setdefault(name, Configuration())
        if device: cfg.addSetting(PropertySetting(device, prop, str(value)))
        self.pixelSizeUm.setdefault(name, 0.0)
    def setPixelSizeUm(self, name, um):
        if name not in self.pixelSizeConfigs: _err(f"Unknown pixel size config {name}")
        self.pixelSizeUm[name] = float(um)
    def setPixelSizeConfig(self, name):
        if name not in self.pixelSizeConfigs: _err(f"Unknown pixel size config {name}")
        self.setSystemState(self.pixelSizeConfigs[name]); self.currentPixelSizeConfig = name
        self._notify("pixelSizeChanged", config=name, um=self.pixelSizeUm.get(name, 0.0))
    def getCurrentPixelSizeConfig(self): return self.currentPixelSizeConfig
    def getPixelSizeUm(self): return self.pixelSizeUm.get(self.currentPixelSizeConfig, 0.0)
    def getPixelSizeUmByID(self, name): return self.pixelSizeUm.get(name, 0.0)
    def getAvailablePixelSizeConfigs(self): return list(self.pixelSizeConfigs)
    def deletePixelSizeConfig(self, name):
        self.pixelSizeConfigs.pop(name, None); self.pixelSizeUm.pop(name, None)
        if self.currentPixelSizeConfig == name: self.currentPixelSizeConfig = ""

    def waitForDevice(self, label):
        d = self.deviceManager.GetDevice(label); deadline = time.time() + self.timeoutMs / 1000.0
        while d.busy():
            if time.time() >= deadline: _err(f"Timed out waiting for {label}")
            time.sleep(0.001)
    def waitForSystem(self):
        for label in self.getLoadedDevices(): self.waitForDevice(label)
    def deviceBusy(self, label): return self.deviceManager.GetDevice(label).busy()
    def systemBusy(self): return any(d.busy() for d in self.deviceManager.devices.values())
    def sleep(self, ms): time.sleep(max(0.0, float(ms)) / 1000.0)

    def setAutoShutter(self, state): self.setProperty("Core", "AutoShutter", "1" if state else "0")
    def getAutoShutter(self): return self.autoShutter
    def setTimeoutMs(self, t):
        if t > 0: self.setProperty("Core", "TimeoutMs", str(t))
    def getTimeoutMs(self): return self.timeoutMs
    def setChannelGroup(self, group): self.setProperty("Core", "ChannelGroup", group)
    def getChannelGroup(self): return self._coreProps["ChannelGroup"]

    def __getattr__(self, name):
        if name.startswith(("set", "get")) and name.endswith("Device"):
            role = name[3:-6]
            roles = object.__getattribute__(self, "_roles")
            if role in roles:
                if name[0] == "s": return lambda l, r=role: self._setRole(r, l)
                return lambda r=role: self._roles[r]
        raise AttributeError(name)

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

    def setExposure(self, ms): self._currentCamera().setExposure(ms)
    def getExposure(self): return self._currentCamera().getExposure()
    def setROI(self, x, y, w, h): self._currentCamera().setROI(x, y, w, h)
    def getROI(self): return self._currentCamera().getROI()
    def clearROI(self): self._currentCamera().clearROI()

    def snapImage(self):
        cam = self._currentCamera()
        if cam.isCapturing(): _err("Snap not allowed during sequence acquisition")
        for syn in self._imageSynchro: self.waitForDevice(syn)
        sh = self._getRoleDevice("Shutter")
        if self.autoShutter and isinstance(sh, ShutterDevice): sh.setOpen(True)
        cam.snapImage()
        if self.autoShutter and isinstance(sh, ShutterDevice): sh.setOpen(False)
        self.everSnapped = True
        self._lastImage = Frame(cam.getImageBuffer(), cam.getImageWidth(), cam.getImageHeight(),
                                cam.getImageBytesPerPixel(),
                                {"camera": cam.label, "frame": "snap", "timestamp": time.time(),
                                 "ROI": cam.getROI(), "exposureMs": cam.getExposure()})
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
    def getBufferTotalCapacity(self): return self.cbuf.GetSize()
    def getBufferFreeCapacity(self): return self.cbuf.GetFreeSize()
    def isBufferOverflowed(self): return self.cbuf.overflow
    def clearCircularBuffer(self): self.cbuf.Clear()
    def setCircularBufferMemoryFootprint(self, mb): self.cbuf.memorySizeMB = max(1, int(mb))
    def getCircularBufferMemoryFootprint(self): return self.cbuf.memorySizeMB
    def getImageWidth(self): return self._currentCamera().getImageWidth()
    def getImageHeight(self): return self._currentCamera().getImageHeight()
    def getImageBitDepth(self): return self._currentCamera().getBitDepth()

    def snap(self): self.snapImage(); return self.getImage()
    def snapImageMD(self):
        self.snapImage()
        return self.getImage(), dict(self._lastImage.metadata) if self._lastImage else {}
    def popNextImageWait(self, timeoutMs=None):
        deadline = time.time() + (timeoutMs if timeoutMs is not None else self.timeoutMs) / 1000.0
        while time.time() < deadline:
            if self.cbuf.GetRemainingImageCount(): return self.popNextImage()
            time.sleep(0.001)
        _err("Timed out waiting for image")

    def isPropertySequenceable(self, label, p):
        return False if label == "Core" else self.deviceManager.GetDevice(label).isPropertySequenceable(p)
    def getPropertySequenceMaxLength(self, label, p):
        return 0 if label == "Core" else self.deviceManager.GetDevice(label).getPropertySequenceMaxLength(p)
    def loadPropertySequence(self, label, p, values): self.deviceManager.GetDevice(label).loadPropertySequence(p, values)
    def startPropertySequence(self, label, p): self.deviceManager.GetDevice(label).startPropertySequence(p)
    def stopPropertySequence(self, label, p): self.deviceManager.GetDevice(label).stopPropertySequence(p)

    def isStageSequenceable(self, label=None): return self._stage(label).isStageSequenceable()
    def getStageSequenceMaxLength(self, label=None): return self._stage(label).getStageSequenceMaxLength()
    def loadStageSequence(self, label, positions=None):
        if positions is None: self._stage().loadStageSequence(label)
        else: self._stage(label).loadStageSequence(positions)
    def startStageSequence(self, label=None): self._stage(label).startStageSequence()
    def stopStageSequence(self, label=None): self._stage(label).stopStageSequence()

    def isXYStageSequenceable(self, label=None): return self._xy(label).isXYStageSequenceable()
    def loadXYStageSequence(self, *args):
        (self._xy(args[0]) if len(args) == 3 else self._xy()).loadXYStageSequence(args[-2], args[-1])
    def startXYStageSequence(self, label=None): self._xy(label).startXYStageSequence()
    def stopXYStageSequence(self, label=None): self._xy(label).stopXYStageSequence()

    def definePropertyBlock(self, blockName, propName, propValue):
        self.propertyBlocks.setdefault(blockName, {})[propName] = str(propValue)
    def getPropertyBlockData(self, blockName):
        if blockName not in self.propertyBlocks: _err(f"Unknown property block {blockName}")
        return dict(self.propertyBlocks[blockName])
    def getAvailablePropertyBlocks(self): return list(self.propertyBlocks)
    def deletePropertyBlock(self, blockName): self.propertyBlocks.pop(blockName, None)

    def getCachedProperty(self, label, p): return self.stateCache.getSetting(label, p).value
    def getCachedPosition(self, label=None):
        target = label or self._roles["Focus"]
        if not target: _err("No current focus stage")
        return float(self.getCachedProperty(target, "PositionUm"))
    def getCachedXYPosition(self, label=None):
        target = label or self._roles["XYStage"]
        if not target: _err("No current XY stage")
        return (float(self.getCachedProperty(target, "XPositionUm")),
                float(self.getCachedProperty(target, "YPositionUm")))

    def getDeviceLibrary(self, label): return self.deviceManager.GetDevice(label).moduleName
    def getDeviceName(self, label): return self.deviceManager.GetDevice(label).name
    def getDeviceDescription(self, label): return self.deviceManager.GetDevice(label).getDescription()
    def getNumberOfCameraChannels(self): return 1
    def getCameraChannelName(self, channelIndex): return ""

    def assignImageSynchro(self, label):
        self.deviceManager.GetDevice(label)
        if label not in self._imageSynchro: self._imageSynchro.append(label)
    def removeImageSynchro(self, label):
        if label in self._imageSynchro: self._imageSynchro.remove(label)
    def removeImageSynchroAll(self): self._imageSynchro.clear()
    def getImageSynchro(self): return list(self._imageSynchro)
    def prepareSequenceAcquisition(self): self.initializeCircularBuffer()

    def snapBatch(self, count, intervalMs=0.0):
        cam = self._currentCamera()
        if cam.isCapturing(): _err("Cannot snap during sequence")
        self.initializeCircularBuffer()
        for i in range(int(count)):
            self.snapImage()
            self._insertImage(cam, cam.getImageBuffer(),
                              {"camera": cam.label, "frame": i, "timestamp": time.time(),
                               "ROI": cam.getROI(), "exposureMs": cam.getExposure()})
            if intervalMs > 0 and i + 1 < count: time.sleep(intervalMs / 1000.0)
        return self.cbuf.GetRemainingImageCount()

    def _stage(self, label=None):
        target = label or self._roles["Focus"]
        if not target: _err("No current focus stage")
        d = self.deviceManager.GetDevice(target)
        if not isinstance(d, StageDevice): _err(f"{target} is not a Stage")
        return d
    def setPosition(self, *args):
        (self._stage(args[0]) if len(args) == 2 else self._stage()).setPosition(args[-1])
    def getPosition(self, label=None): return self._stage(label).getPosition()
    def setRelativePosition(self, *args):
        (self._stage(args[0]) if len(args) == 2 else self._stage()).setRelativePosition(args[-1])
    def setOrigin(self, label=None): self._stage(label).setOrigin()
    def home(self, label=None): self._stage(label).home()
    def stop(self, label=None): self._stage(label).stop()
    def setFocusDirection(self, label, direction): self._stage(label).focusDirection = int(direction)
    def getFocusDirection(self, label): return self._stage(label).focusDirection

    def _xy(self, label=None):
        target = label or self._roles["XYStage"]
        if not target: _err("No current XY stage")
        d = self.deviceManager.GetDevice(target)
        if not isinstance(d, XYStageDevice): _err(f"{target} is not an XYStage")
        return d
    def setXYPosition(self, *args):
        (self._xy(args[0]) if len(args) == 3 else self._xy()).setXY(args[-2], args[-1])
    def getXYPosition(self, label=None): return self._xy(label).getXY()
    def getXPosition(self, label=None): return self._xy(label).getXY()[0]
    def getYPosition(self, label=None): return self._xy(label).getXY()[1]
    def setRelativeXYPosition(self, *args):
        (self._xy(args[0]) if len(args) == 3 else self._xy()).setRelativeXY(args[-2], args[-1])
    def homeXYStage(self, label=None): self._xy(label).home()
    def stopXYStage(self, label=None): self._xy(label).stop()

    def _state(self, label):
        d = self.deviceManager.GetDevice(label)
        if not isinstance(d, StateDevice): _err(f"{label} is not a State device")
        return d
    def setState(self, label, state): self._state(label).setState(state)
    def getState(self, label): return self._state(label).getState()
    def getNumberOfStates(self, label): return self._state(label).numStates
    def defineStateLabel(self, label, state, name): self._state(label).setLabelForState(state, name)
    def getStateLabel(self, label): d = self._state(label); return d.labels[d.state]
    def setStateLabel(self, label, name): d = self._state(label); d.setState(d.stateForLabel(name))
    def getStateFromLabel(self, label, name): return self._state(label).stateForLabel(name)
    def getStateLabels(self, label): d = self._state(label); return [d.labels[i] for i in range(d.numStates)]

    def _af(self):
        d = self._getRoleDevice("AutoFocus")
        if not isinstance(d, AutoFocusDevice): _err("No current autofocus device")
        return d
    def fullFocus(self):
        self._af().fullFocus()
        self._notify("autoFocusCompleted", label=self._roles["AutoFocus"], score=self._af().getLastFocusScore())
    def incrementalFocus(self): self._af().incrementalFocus()
    def getLastFocusScore(self): return self._af().getLastFocusScore()
    def getCurrentFocusScore(self): return self._af().getCurrentFocusScore()
    def enableContinuousFocus(self, enable):
        self._af().setContinuousFocusEnabled(enable)
        self._notify("continuousFocusChanged", enabled=bool(enable))
    def isContinuousFocusEnabled(self): return self._af().isContinuousFocusEnabled()
    def isContinuousFocusLocked(self): return self._af().isContinuousFocusLocked()
    def setAutoFocusOffset(self, off): self._af().setOffset(off)
    def getAutoFocusOffset(self): return self._af().getOffset()

    def __enter__(self): return self
    def __exit__(self, *exc): self.reset()

    @contextmanager
    def acquisition(self, numImages, intervalMs=0.0, stopOnOverflow=True):
        self.startSequenceAcquisition(numImages, intervalMs, stopOnOverflow)
        try: yield self
        finally:
            if self.isSequenceRunning(): self.stopSequenceAcquisition()


def installDemoAdapter(core):
    core.registerAdapter(DeviceAdapter("DemoAdapter", {
        "MockCamera": lambda: CameraDevice(64, 64, 1), "MockShutter": ShutterDevice,
        "MockStage": StageDevice, "MockXYStage": XYStageDevice, "MockState": StateDevice,
        "MockAutoFocus": AutoFocusDevice, "InvertProcessor": ImageProcessorDevice}))
    return core


def main():
    with installDemoAdapter(CMMCore()) as core:
        core.loadDevice("cam", "DemoAdapter", "MockCamera")
        core.loadDevice("sh", "DemoAdapter", "MockShutter")
        core.loadDevice("proc", "DemoAdapter", "InvertProcessor")
        core.initializeAllDevices()
        core.setCameraDevice("cam"); core.setShutterDevice("sh"); core.setImageProcessorDevice("proc")
        core.defineConfig("Imaging", "Fast", "cam", "Exposure", "5.0")
        core.defineConfig("Imaging", "Bright", "cam", "Exposure", "50.0")
        core.setConfig("Imaging", "Fast"); core.snapImage()
        print("snap-bytes", len(core.getImage()), "camera", core.getCameraDevice())
        with core.acquisition(5, intervalMs=2):
            while core.isSequenceRunning(): time.sleep(0.01)
        pixels, md = core.getLastImageMD()
        print("buffered", core.getRemainingImageCount(), "last-frame", md.get("frame"), "bytes", len(pixels))


if __name__ == "__main__":
    main()
