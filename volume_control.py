"""
Cross‑platform volume control for a specific audio **output** device by name.
This version demonstrates usage inline instead of requiring command‑line arguments.

Features
- Reads AUDIO_DEVICE_NAME from a .env file (optional)
- Lists available output devices at startup
- Warns and falls back to the current system default device if no env var is set
- Adjusts volume up/down by an increment X (clamped 0–100)

OS Support
- Windows: `pycaw` and `comtypes`
- Linux: `pulsectl`
- macOS: default device via AppleScript

Install
    pip install python-dotenv
    # Windows
    pip install pycaw comtypes
    # Linux
    pip install pulsectl

Usage
    from volume_control import list_output_devices, resolve_target_device, adjust_volume

    list_output_devices()               # show devices
    resolve_target_device()             # show target device
    adjust_volume("up", 5)              # volume up 5%
    adjust_volume("down", 10)           # volume down 10%
"""
from __future__ import annotations
import os
import platform
import subprocess
from dataclasses import dataclass
from typing import List, Optional, Tuple

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None

OS = platform.system()

@dataclass
class DeviceInfo:
    name: str
    id: str
    is_default: bool
    extra: dict

def _pct_to_scalar(pct: float) -> float:
    return max(0.0, min(1.0, pct / 100.0))

def list_output_devices() -> List[DeviceInfo]:
    if OS == 'Windows':
        return _win_list_output_devices()
    elif OS == 'Linux':
        return _linux_list_output_devices()
    elif OS == 'Darwin':
        return _mac_list_output_devices()
    else:
        print("Unsupported OS.")
        return []

def resolve_target_device(env_var: str = 'AUDIO_DEVICE_NAME') -> Tuple[str, Optional[DeviceInfo]]:
    if load_dotenv:
        load_dotenv()
    requested = os.getenv(env_var, '').strip()
    devices = list_output_devices()
    chosen = None
    if requested:
        for d in devices:
            if requested.lower() in d.name.lower():
                chosen = d
                break
    if not chosen and devices:
        chosen = next((d for d in devices if d.is_default), devices[0])
    if not chosen:
        print("[warn] No devices found; using system default.")
        return '(default)', None
    if not requested:
        print(f"[warn] No {env_var} defined. Using {chosen.name}.")
    return chosen.name, chosen

def adjust_volume(direction: str, step_pct: float, env_var: str = 'AUDIO_DEVICE_NAME') -> None:
    direction = direction.lower()
    if direction not in {"up", "down"}:
        raise ValueError("direction must be 'up' or 'down'")
    name, dev = resolve_target_device(env_var)
    if OS == 'Windows':
        _adjust_windows(dev, direction, step_pct)
    elif OS == 'Linux':
        _adjust_linux(dev, direction, step_pct)
    elif OS == 'Darwin':
        _adjust_macos(dev, direction, step_pct)
    else:
        print("Unsupported OS.")
    print(f"Adjusted {direction} by {step_pct}% on {name}.")

# ----- Windows implementation -----

def _win_list_output_devices():
    try:
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities
        devices = AudioUtilities.GetAllDevices()  # returns AudioDevice wrappers
        speakers = AudioUtilities.GetSpeakers()   # IMMDevice (default)
        default_id = speakers.GetId()
        out = []
        for d in devices:
            name = getattr(d, 'FriendlyName', 'Unknown')
            dev_id = getattr(d, 'id', None)
            if not dev_id:
                # Fallback: skip if no id field
                continue
            out.append(DeviceInfo(name, dev_id, dev_id == default_id, {}))
        print("Available output devices:")
        for d in out:
            mark = "*" if d.is_default else "-"
            print(f"  {mark} {d.name}")
        return out
    except Exception as e:
        print(f"Error listing Windows devices: {e}")
        return []

def _adjust_windows(dev, direction, step_pct):
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    # Obtain an IMMDevice: default via GetSpeakers(), or lookup by ID using the enumerator
    if dev is None:
        device = AudioUtilities.GetSpeakers()
    else:
        try:
            enumerator = AudioUtilities.CreateDeviceEnumerator()  # IMMDeviceEnumerator
            device = enumerator.GetDevice(dev.id)                 # IMMDevice for the given ID
        except Exception:
            # Fallback to default if lookup fails
            device = AudioUtilities.GetSpeakers()

    endpoint = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    volume = endpoint.QueryInterface(IAudioEndpointVolume)
    cur = float(volume.GetMasterVolumeLevelScalar())
    step = _pct_to_scalar(step_pct)
    new = max(0.0, min(1.0, cur + (step if direction == 'up' else -step)))
    volume.SetMasterVolumeLevelScalar(new, None)

# ----- Linux implementation -----



def _linux_list_output_devices():
    try:
        import pulsectl
        with pulsectl.Pulse('volume-control') as pulse:
            default_name = pulse.server_info().default_sink_name
            devices = [DeviceInfo(s.description or s.name, s.name, s.name == default_name, {}) for s in pulse.sink_list()]
            print("Available output devices:")
            for d in devices:
                mark = "*" if d.is_default else "-"
                print(f"  {mark} {d.name}")
            return devices
    except Exception as e:
        print(f"Error listing Linux devices: {e}")
        return []

def _adjust_linux(dev, direction, step_pct):
    import pulsectl
    step = step_pct / 100.0
    with pulsectl.Pulse('volume-control') as pulse:
        sink = None
        if dev:
            sink = next((s for s in pulse.sink_list() if s.name == dev.id or s.description == dev.name), None)
        if not sink:
            sink = next((s for s in pulse.sink_list() if s.name == pulse.server_info().default_sink_name), None)
        cur = float(sum(sink.volume.values) / len(sink.volume.values))
        new = max(0.0, min(1.0, cur + (step if direction == 'up' else -step)))
        pulse.volume_set_all_chans(sink, new)

# ----- macOS implementation -----
def _mac_list_output_devices():
    print("macOS: only default device supported.")
    return [DeviceInfo('Default Output', 'default', True, {})]

def _adjust_macos(dev, direction, step_pct):
    try:
        res = subprocess.run(['osascript', '-e', 'output volume of (get volume settings)'], capture_output=True, text=True)
        cur = float(res.stdout.strip())
        new = max(0, min(100, cur + (step_pct if direction == 'up' else -step_pct)))
        subprocess.run(['osascript', '-e', f'set volume output volume {int(new)}'], check=True)
    except Exception as e:
        print(f"Error adjusting macOS volume: {e}")

# ------------------------- Media key simulation -------------------------
# Public API: media_play_pause(), media_stop(), media_next(), media_previous()

def media_play_pause():
    _media_key('play_pause')

def media_stop():
    _media_key('stop')

def media_next():
    _media_key('next')

def media_previous():
    _media_key('prev')

def _media_key(action: str) -> None:
    if OS == 'Windows':
        _media_key_windows(action)
    elif OS == 'Linux':
        _media_key_linux(action)
    elif OS == 'Darwin':
        _media_key_macos(action)
    else:
        print(f"Unsupported OS for media key: {OS}")

# ----- Windows media keys via SendInput -----

def _media_key_windows(action: str) -> None:
    import ctypes
    from ctypes import wintypes

    # Try 1: SendInput with proper INPUT union
    VK = {
        'next': 0xB0,        # VK_MEDIA_NEXT_TRACK
        'prev': 0xB1,        # VK_MEDIA_PREV_TRACK
        'stop': 0xB2,        # VK_MEDIA_STOP
        'play_pause': 0xB3,  # VK_MEDIA_PLAY_PAUSE
    }
    vk = VK.get(action)
    if vk is None:
        raise ValueError(f"Unknown action: {action}")

    # Define ULONG_PTR depending on arch
    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]

    SendInput = ctypes.windll.user32.SendInput
    KEYEVENTF_KEYUP = 0x0002
    INPUT_KEYBOARD = 1

    def press_release(vk_code: int):
        down = INPUT(INPUT_KEYBOARD, _INPUTUNION(KEYBDINPUT(vk_code, 0, 0, 0, ULONG_PTR(0))))
        up = INPUT(INPUT_KEYBOARD, _INPUTUNION(KEYBDINPUT(vk_code, 0, KEYEVENTF_KEYUP, 0, ULONG_PTR(0))))
        sent1 = SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
        sent2 = SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))
        return sent1 == 1 and sent2 == 1

    ok = press_release(vk)

    if ok:
        return

    # Try 2: WM_APPCOMMAND to the foreground window (fallback)
    WM_APPCOMMAND = 0x0319
    APPCOMMAND = {
        'next': 11,           # APPCOMMAND_MEDIA_NEXTTRACK
        'prev': 12,           # APPCOMMAND_MEDIA_PREVIOUSTRACK
        'stop': 13,           # APPCOMMAND_MEDIA_STOP
        'play_pause': 14,     # APPCOMMAND_MEDIA_PLAY_PAUSE
    }[action]

    lparam = (APPCOMMAND << 16)
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if hwnd:
        user32.SendMessageW(hwnd, WM_APPCOMMAND, hwnd, lparam)
        return
    # If no foreground window, broadcast
    HWND_BROADCAST = 0xFFFF
    user32.SendMessageW(HWND_BROADCAST, WM_APPCOMMAND, 0, lparam)

# ----- Linux media keys -----

def _media_key_linux(action: str) -> None:
    import shutil
    keymap = {
        'play_pause': 'XF86AudioPlay',
        'stop': 'XF86AudioStop',
        'next': 'XF86AudioNext',
        'prev': 'XF86AudioPrev',
    }
    xdotool = shutil.which('xdotool')
    if xdotool:
        subprocess.run([xdotool, 'key', keymap[action]], check=False)
        return
    playerctl = shutil.which('playerctl')
    if playerctl:
        cmds = {
            'play_pause': 'play-pause',
            'stop': 'stop',
            'next': 'next',
            'prev': 'previous'
        }
        subprocess.run([playerctl, cmds[action]], check=False)
        return
    print("Neither xdotool nor playerctl found.")

# ----- macOS media keys -----
def _media_key_macos(action: str) -> None:
    apple_keycode = {'prev': 98, 'play_pause': 100, 'next': 101, 'stop': 100}[action]
    script_plain = f'tell application "System Events" to key code {apple_keycode}'
    subprocess.run(['osascript', '-e', script_plain], check=False)



