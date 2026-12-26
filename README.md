# ComfyUI-Crystools-MonitorOnly

> **Attribution:** This project is a focused, lightweight fork of [ComfyUI-Crystools](https://github.com/crystian/comfyui-crystools) created by **[crystian](https://github.com/crystian)**. All credit for the original architecture, design, and core logic goes to them.

## Overview

This is a, "Monitor Only" version of the Crystools extension for ComfyUI. It provides the real-time system resource monitor (CPU, RAM, GPU, VRAM, HDD) within the ComfyUI interface.

The purpose of this fork is to provide the monitoring functionality without the additional node suite, or dependencies of the full package. It originally targeted **NVIDIA only**; **AMD/ROCm GPUs are now supported as well** (see section 3 below).

## Modifications & Refactoring

We have modified the codebase to isolate the monitoring features and improve stability.

### 1. The "Stripping" Process
*   **Removed Nodes:** All functional nodes (Logic Switches, Debuggers, Text utilities, JSON handlers, Metadata editors) were completely removed.
*   **Dependencies:**
    *   Removed most dependencies to reduce installation size and complexity.
    *   Replaced the older `pynvml` dependency with the updated, maintained `nvidia-ml-py` library (NVIDIA only — the AMD backend requires no extra dependency).
*   **Cleanup:** Deleted icons, assets, and legacy code.

### 2. Code Enhancements & Fixes
*   **Dynamic Pathing:** The extension now dynamically resolves its folder name. This ensures stylesheets and scripts load correctly even if the installation folder is renamed.

*   **Console Hygiene:**
    *   Reduced console log verbosity.
    *   Updated log prefixes to `[Crystools Monitor]` for clarity.
*   **UI & Settings:**
    *   Renamed the Settings category from "Crystools" to **"CrysMonitor"** to differentiate it from the full suite.

### 3. AMD/ROCm GPU Monitoring

GPU monitoring is no longer NVIDIA-only. A second backend was added to `general/gpu.py` so the monitor reports the GPU ComfyUI is actually rendering on — including on mixed-vendor machines (e.g. a Radeon next to an RTX 4060 Ti), where previously NVML would report the wrong card or nothing at all.

*   **Backend:** Reads the `amdgpu` kernel sysfs interface (`/sys/class/drm/cardN/device/`) — the same source `rocm-smi` reads. **No additional packages are required.**
*   **Reported metrics:**
    *   **Utilization:** `gpu_busy_percent`
    *   **VRAM:** `mem_info_vram_used` / `mem_info_vram_total` (falls back to `torch.cuda.mem_get_info`)
    *   **Temperature:** `hwmon/hwmon*/temp1_input`
    *   **Name:** `torch.cuda.get_device_name(i)`
    *   **Driver:** `/sys/module/amdgpu/version` + `torch.version.hip`
*   **Automatic backend selection:** The active backend follows the installed torch build. ROCm builds (`torch.version.hip` set) use the AMD backend; CUDA builds keep using NVML via `nvidia-ml-py`, so existing NVIDIA behaviour is unchanged.
*   **Multi-GPU ordering:** Device order is matched to torch device indices by PCI slot, so numbering stays consistent on multi-GPU machines.
*   **Platform:** Linux only (sysfs-based). Windows and CUDA setups are unaffected.
*   **No frontend changes:** The `getInfo` / `getStatus` payload shape is unchanged, so the monitor UI works as-is.

## Installation

1.  Navigate to your ComfyUI `custom_nodes` directory.
2.  Clone this repository:
    ```bash
    git clone https://github.com/BobRandomNumber/ComfyUI-Crystools-MonitorOnly.git
    ```
3.  Install the required dependencies:
    ```bash
    pip install -r requirements.txt
    ```

## Usage

1.  Start ComfyUI.

## Optional
2.  Open the **Settings** menu (Gear icon).
3.  Scroll down to the **CrysMonitor** category.
4.  Here you can:
    *   Enable/Disable specific monitors (CPU, RAM, GPU, etc.).
    *   Adjust the refresh rate.
    *   Change the size (width/height) of the monitor bar.

## Changelog

*   **AMD/ROCm GPU monitoring backend** via the amdgpu sysfs interface ([PR #6](https://github.com/BobRandomNumber/ComfyUI-Crystools-MonitorOnly/pull/6)). NVIDIA/NVML behaviour is unchanged and no new dependencies are added. Tested on a Radeon AI PRO R9700 (gfx1201) with ROCm 7.1 / torch 2.13.0+rocm7.1 on ComfyUI 0.48.0, alongside an RTX 4060 Ti.

---

## Official Attribution

**Original Author:** [Crystian](https://github.com/crystian)
*   **Original Repository:** [ComfyUI-Crystools](https://github.com/crystian/comfyui-crystools)

This project respects and retains the license of the original repository. Please refer to the original project for the full suite of tools.