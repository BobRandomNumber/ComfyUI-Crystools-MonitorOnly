import glob
import torch
import comfy.model_management
from ..core import logger
import os
import platform


def _read_text(path, default=None):
    try:
        with open(path, 'r') as f:
            return f.read().strip()
    except Exception:
        return default


def _read_int(path, default=None):
    v = _read_text(path)
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


class CGPUInfo:
    """
    This class is responsible for getting information from GPU (ONLY).

    Two backends:
      * NVIDIA - NVML via pynvml (the original behaviour).
      * AMD    - the amdgpu kernel sysfs interface (/sys/class/drm/cardN/device),
                 the same source rocm-smi reads. No extra package needed.
    The backend follows the device torch is actually using: ROCm builds
    (torch.version.hip) prefer the AMD backend, CUDA builds prefer NVML.
    A machine with both vendors installed (this box: R9700 + 4060 Ti) therefore
    reports the card that is rendering, not the other one.
    """
    cuda = False
    pynvmlLoaded = False
    amdLoaded = False
    cudaAvailable = False
    torchDevice = 'cpu'
    cudaDevice = 'cpu'
    cudaDevicesFound = 0
    switchGPU = True
    switchVRAM = True
    switchTemperature = True
    gpus = []
    gpusUtilization = []
    gpusVRAM = []
    gpusTemperature = []

    def __init__(self):
        self.backend = None          # 'amd' | 'nvidia' | None
        self.amdCards = []
        self.amd = False

        # --- AMD first: is torch a ROCm build and are the sysfs cards there?
        try:
            if getattr(torch.version, 'hip', None) and torch.cuda.is_available():
                self.amdCards = self._enum_amd_cards()
                if self.amdCards:
                    self.amdLoaded = True
                    logger.info('ROCm (AMD) initialized: %d card(s), HIP %s.' % (
                        len(self.amdCards), torch.version.hip))
        except Exception as e:
            logger.error('Could not init AMD/ROCm monitoring. ' + str(e))

        # --- NVIDIA: NVML via pynvml (original path)
        try:
            import pynvml
            self.pynvml = pynvml
            self.pynvml.nvmlInit()
            self.pynvmlLoaded = True
            logger.info('nvidia-ml-py (NVIDIA) initialized.')
        except ImportError as e:
            logger.error('pynvml is not installed. ' + str(e))
        except Exception as e:
            logger.error('Could not init pynvml (NVIDIA). ' + str(e))

        # Prefer the vendor torch is using (ROCm build -> AMD, CUDA build -> NVML)
        if self.amdLoaded and getattr(torch.version, 'hip', None):
            self.backend = 'amd'
        elif self.pynvmlLoaded:
            self.backend = 'nvidia'
        elif self.amdLoaded:
            self.backend = 'amd'

        self.anygpuLoaded = self.backend is not None

        try:
            self.torchDevice = comfy.model_management.get_torch_device_name(comfy.model_management.get_torch_device())
        except Exception as e:
            logger.error('Could not pick default device. ' + str(e))

        # Cache device handles - they are stable for the driver lifetime
        self.gpuHandles = []

        if self.anygpuLoaded and not self.deviceGetCount():
            logger.warning('No GPU detected, disabling GPU monitoring.')
            self.anygpuLoaded = False
            self.backend = None

        if self.anygpuLoaded:
            if self.deviceGetCount() > 0:
                self.cudaDevicesFound = self.deviceGetCount()

                for deviceIndex in range(self.cudaDevicesFound):
                    deviceHandle = self.deviceGetHandleByIndex(deviceIndex)
                    self.gpuHandles.append(deviceHandle)

                    gpuName = self.deviceGetName(deviceHandle, deviceIndex)

                    self.gpus.append({
                        'index': deviceIndex,
                        'name': gpuName,
                    })

                    # Same index as gpus, with default values
                    self.gpusUtilization.append(True)
                    self.gpusVRAM.append(True)
                    self.gpusTemperature.append(True)

                self.cuda = True
            else:
                logger.warning('No GPU with CUDA detected.')
        else:
            logger.warning('No GPU monitoring libraries available.')

        self.cudaDevice = 'cpu' if self.torchDevice == 'cpu' else 'cuda'
        self.cudaAvailable = torch.cuda.is_available()

        if self.cuda and self.cudaAvailable and self.torchDevice == 'cpu':
            logger.warning('CUDA is available, but torch is using CPU.')

    # ---------------------------------------------------------------- AMD sysfs

    @staticmethod
    def _enum_amd_cards():
        """One dict per AMD DRM card that exposes VRAM counters, ordered the way
        torch numbers its devices (by PCI slot)."""
        cards = []
        for dev in sorted(glob.glob('/sys/class/drm/card[0-9]*/device')):
            vendor = _read_text(os.path.join(dev, 'vendor'))
            if vendor is None or vendor.lower() != '0x1002':
                continue
            if not os.path.exists(os.path.join(dev, 'mem_info_vram_total')):
                continue
            slot = ''
            for line in (_read_text(os.path.join(dev, 'uevent'), '') or '').splitlines():
                if line.startswith('PCI_SLOT_NAME='):
                    slot = line.split('=', 1)[1].strip()
            temps = sorted(glob.glob(os.path.join(dev, 'hwmon', 'hwmon*', 'temp*_input')))
            cards.append({'path': dev, 'slot': slot, 'temp': temps[0] if temps else None})
        cards.sort(key=lambda c: c.get('slot', ''))

        # Align with torch's device indices by PCI slot when torch reports it
        try:
            matched = []
            used = set()
            for i in range(torch.cuda.device_count()):
                try:
                    p = torch.cuda.get_device_properties(i)
                    slot = '%04x:%02x:%02x.0' % (
                        getattr(p, 'pci_domain_id', 0), getattr(p, 'pci_bus_id', 0),
                        getattr(p, 'pci_device_id', 0))
                except Exception:
                    slot = None
                hit = next((c for n, c in enumerate(cards) if n not in used and slot and c['slot'] == slot), None)
                if hit is not None:
                    used.add(cards.index(hit))
                    matched.append(hit)
            for n, c in enumerate(cards):
                if n not in used:
                    matched.append(c)
            if matched:
                return matched
        except Exception:
            pass
        return cards

    def _amd_stat(self, handle, name):
        return _read_int(os.path.join(handle['path'], name))

    # ------------------------------------------------------------------ public

    def getInfo(self):
        logger.debug('Getting GPUs info...')
        return self.gpus

    def getStatus(self):
        gpus = []

        if self.cudaDevice == 'cpu':
            gpus.append({
                'gpu_utilization': -1,
                'gpu_temperature': -1,
                'vram_total': -1,
                'vram_used': -1,
                'vram_used_percent': -1,
            })
            return {
                'device_type': 'cpu',
                'gpus': gpus,
            }

        if self.anygpuLoaded and self.cuda and self.cudaAvailable:
            for deviceIndex in range(self.cudaDevicesFound):
                gpuUtilization = -1
                vramPercent = -1
                vramUsed = -1
                vramTotal = -1
                gpuTemperature = -1

                # Use cached handle instead of querying the driver each time
                deviceHandle = self.gpuHandles[deviceIndex]

                # GPU Utilization
                if self.switchGPU and self.gpusUtilization[deviceIndex]:
                    try:
                        gpuUtilization = self.deviceGetUtilizationRates(deviceHandle)
                    except Exception as e:
                        logger.error('Could not get GPU utilization. ' + str(e))
                        logger.error('Monitor of GPU is turning off.')
                        self.switchGPU = False

                if self.switchVRAM and self.gpusVRAM[deviceIndex]:
                    try:
                        memory = self.deviceGetMemoryInfo(deviceHandle)
                        vramUsed = memory['used']
                        vramTotal = memory['total']

                        if vramTotal and vramTotal != 0:
                            vramPercent = vramUsed / vramTotal * 100
                    except Exception as e:
                        logger.error('Could not get GPU memory info. ' + str(e))
                        self.switchVRAM = False

                # Temperature
                if self.switchTemperature and self.gpusTemperature[deviceIndex]:
                    try:
                        gpuTemperature = self.deviceGetTemperature(deviceHandle)
                    except Exception as e:
                        logger.error('Could not get GPU temperature. Turning off this feature. ' + str(e))
                        self.switchTemperature = False

                gpus.append({
                    'gpu_utilization': gpuUtilization,
                    'gpu_temperature': gpuTemperature,
                    'vram_total': vramTotal,
                    'vram_used': vramUsed,
                    'vram_used_percent': vramPercent,
                })

        return {
            'device_type': self.cudaDevice,
            'gpus': gpus,
        }

    def deviceGetCount(self):
        if self.backend == 'amd':
            return len(self.amdCards)
        if self.backend == 'nvidia':
            return self.pynvml.nvmlDeviceGetCount()
        return 0

    def deviceGetHandleByIndex(self, index):
        if self.backend == 'amd':
            c = dict(self.amdCards[index])
            c['index'] = index
            return c
        if self.backend == 'nvidia':
            return self.pynvml.nvmlDeviceGetHandleByIndex(index)
        return 0

    def deviceGetName(self, deviceHandle, deviceIndex):
        if self.backend == 'amd':
            try:
                return torch.cuda.get_device_name(deviceIndex)
            except Exception:
                return 'AMD GPU %d' % deviceIndex
        if self.backend == 'nvidia':
            gpuName = 'Unknown GPU'

            try:
                gpuName = self.pynvml.nvmlDeviceGetName(deviceHandle)
                try:
                    gpuName = gpuName.decode('utf-8', errors='ignore')
                except AttributeError:
                    pass

            except UnicodeDecodeError as e:
                gpuName = 'Unknown GPU (decoding error)'
                logger.error(f"UnicodeDecodeError: {e}")

            return gpuName
        return ''

    def systemGetDriverVersion(self):
        if self.backend == 'amd':
            ver = _read_text('/sys/module/amdgpu/version')
            if ver:
                return 'AMD driver: %s (HIP %s)' % (ver, torch.version.hip)
            return 'ROCm: HIP %s' % torch.version.hip
        if self.backend == 'nvidia':
            return f'NVIDIA Driver: {self.pynvml.nvmlSystemGetDriverVersion()}'
        return 'Driver unknown'

    def deviceGetUtilizationRates(self, deviceHandle):
        if self.backend == 'amd':
            v = self._amd_stat(deviceHandle, 'gpu_busy_percent')
            return v if v is not None else 0
        if self.backend == 'nvidia':
            return self.pynvml.nvmlDeviceGetUtilizationRates(deviceHandle).gpu
        return 0

    def deviceGetMemoryInfo(self, deviceHandle):
        if self.backend == 'amd':
            total = self._amd_stat(deviceHandle, 'mem_info_vram_total')
            used = self._amd_stat(deviceHandle, 'mem_info_vram_used')
            if total is None or used is None:
                try:
                    free, total = torch.cuda.mem_get_info(deviceHandle['index'])
                    used = total - free
                except Exception:
                    return {'total': 1, 'used': 1}
            return {'total': total, 'used': used}
        if self.backend == 'nvidia':
            mem = self.pynvml.nvmlDeviceGetMemoryInfo(deviceHandle)
            return {'total': mem.total, 'used': mem.used}
        return {'total': 1, 'used': 1}

    def deviceGetTemperature(self, deviceHandle):
        if self.backend == 'amd':
            t = _read_int(deviceHandle.get('temp')) if deviceHandle.get('temp') else None
            return int(round(t / 1000.0)) if t is not None else 0
        if self.backend == 'nvidia':
            return self.pynvml.nvmlDeviceGetTemperature(deviceHandle, self.pynvml.NVML_TEMPERATURE_GPU)
        return 0

    def close(self):
        pass
