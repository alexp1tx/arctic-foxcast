#!/usr/bin/env python3
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import traceback
import xml.etree.ElementTree as ET
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import UUID

VENDOR_ID = 0x5542
PRODUCT_ID = 0x0001
OPEN_EXISTING = 3
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ_WRITE = 0x00000003
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
HID_DEVICE_INTERFACE_GUID = UUID("4d1e55b2-f16f-11cf-88cb-001111000030")

WEATHERAPI_CODES = [
    1000, 1003, 1006, 1009, 1030, 1063, 1066, 1069, 1072, 1087,
    1114, 1117, 1135, 1147, 1150, 1153, 1168, 1171, 1180, 1183,
    1186, 1189, 1192, 1195, 1198, 1201, 1204, 1207, 1210, 1213,
    1216, 1219, 1222, 1225, 1237, 1240, 1243, 1246, 1249, 1252,
    1255, 1258, 1261, 1264, 1273, 1276, 1279, 1282,
]

BASE_PAYLOAD = bytes([
    0x1c, 0x02, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x01,
    0xa5, 0xfe, 0x00, 0x08, 0x00, 0x02, 0x01, 0x0e,
    0x01, 0x26, 0x00, 0xed, 0xd4, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
])

setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
hid = ctypes.WinDLL("hid", use_last_error=True)

class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]

    @classmethod
    def from_uuid(cls, value):
        raw = value.bytes_le
        return cls(
            int.from_bytes(raw[0:4], "little"),
            int.from_bytes(raw[4:6], "little"),
            int.from_bytes(raw[6:8], "little"),
            (wintypes.BYTE * 8).from_buffer_copy(raw[8:16]),
        )


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.ULONG),
        ("VendorID", wintypes.USHORT),
        ("ProductID", wintypes.USHORT),
        ("VersionNumber", wintypes.USHORT),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


setupapi.SetupDiGetClassDevsW.argtypes = [
    ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD
]
setupapi.SetupDiGetClassDevsW.restype = wintypes.HANDLE
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
    wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
]
setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]
setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
hid.HidD_GetAttributes.restype = wintypes.BOOL
hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
hid.HidD_GetPreparsedData.restype = wintypes.BOOL
hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
hid.HidD_FreePreparsedData.restype = wintypes.BOOL
hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidP_GetCaps.restype = ctypes.c_long

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.WriteFile.argtypes = [
    wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
]
kernel32.WriteFile.restype = wintypes.BOOL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE


def read_clipboard_text():
    if not user32.OpenClipboard(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        clipboard_data = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not clipboard_data:
            return ""
        locked_data = kernel32.GlobalLock(clipboard_data)
        if not locked_data:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.wstring_at(locked_data)
        finally:
            kernel32.GlobalUnlock(clipboard_data)
    finally:
        user32.CloseClipboard()


def prompt_for_api_key():
    entered = prompt_text(
        "WeatherAPI key (paste with Ctrl+V, then press Enter; Q aborts): "
    )
    if not entered:
        entered = read_clipboard_text().strip()
    return entered


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
crypt32.CryptProtectData.argtypes = [
    ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(DATA_BLOB),
    ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(DATA_BLOB),
]
crypt32.CryptProtectData.restype = wintypes.BOOL
crypt32.CryptUnprotectData.argtypes = crypt32.CryptProtectData.argtypes
crypt32.CryptUnprotectData.restype = wintypes.BOOL
kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
kernel32.LocalFree.restype = wintypes.HLOCAL
kernel32.GetConsoleWindow.argtypes = []
kernel32.GetConsoleWindow.restype = wintypes.HWND
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ND104Weather"
CONFIG_PATH = CONFIG_DIR / "settings.json"
LOG_PATH = CONFIG_DIR / "scheduled.log"
WEATHER_TASK_NAME = "ND104 Weather Sync"
TIME_TASK_NAME = "ND104 Time Sync"
LEGACY_TASK_NAMES = (
    "ND104Weather Hourly Sync",
    "ND104Weather Scheduled Sync",
)
TASK_CONFIG = {
    "weather": (WEATHER_TASK_NAME, "--scheduled-weather"),
    "time": (TIME_TASK_NAME, "--scheduled-time"),
}


def protect_text(value):
    raw = value.encode("utf-8")
    input_buffer = ctypes.create_string_buffer(raw)
    input_blob = DATA_BLOB(len(raw), ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_byte)))
    output_blob = DATA_BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(input_blob), None, None, None, None, 1, ctypes.byref(output_blob)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        protected = ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)
    return base64.b64encode(protected).decode("ascii")


def unprotect_text(value):
    raw = base64.b64decode(value)
    input_buffer = ctypes.create_string_buffer(raw)
    input_blob = DATA_BLOB(len(raw), ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_byte)))
    output_blob = DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(input_blob), None, None, None, None, 1, ctypes.byref(output_blob)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData).decode("utf-8")
    finally:
        kernel32.LocalFree(output_blob.pbData)


def save_settings(api_key, location):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps({
        "api_key_protected": protect_text(api_key),
        "location": location,
    }), encoding="utf-8")


def load_settings():
    if not CONFIG_PATH.exists():
        return {}, None
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return {"api_key": unprotect_text(data["api_key_protected"])}, data["location"]
    except (KeyError, ValueError, OSError) as error:
        raise RuntimeError(f"Could not read saved ND104 settings: {error}") from error


def clear_settings():
    try:
        CONFIG_PATH.unlink()
    except FileNotFoundError:
        pass


def settings_summary():
    saved_settings, saved_location = load_settings()
    return {
        "has_api_key": bool(saved_settings.get("api_key")),
        "location": saved_location,
        "path": CONFIG_PATH,
    }


def rotate_log(path, limit):
    if path.exists() and path.stat().st_size > limit:
        path.replace(path.with_name(path.name + ".1"))


def append_log(message):
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        rotate_log(LOG_PATH, ERROR_LOG_LIMIT)
        timestamp = datetime.now().isoformat(timespec="seconds")
        with LOG_PATH.open("a", encoding="utf-8") as log_file:
            log_file.write(f"{timestamp} {message}\n")
    except OSError:
        pass


ERROR_LOG_PATH = CONFIG_DIR / "errors.log"
ERROR_LOG_LIMIT = 256 * 1024


def redact(text):
    return re.sub(r"(?i)(key=)[^&\s\"']+", r"\1***", str(text))


def log_error(source, error, level="ERROR", details="", with_traceback=False):
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        rotate_log(ERROR_LOG_PATH, ERROR_LOG_LIMIT)
        stamp = datetime.now().isoformat(timespec="seconds")
        lines = [f"{stamp} {level} [{source}] {redact(error)}"]
        details = " | ".join(part for part in (details, getattr(error, "details", "")) if part)
        if details:
            lines.append(f"    {redact(details)}")
        if with_traceback and isinstance(error, BaseException):
            trace = redact("".join(traceback.format_exception(error))).rstrip()
            lines.extend("    " + line for line in trace.splitlines())
        with ERROR_LOG_PATH.open("a", encoding="utf-8") as log_file:
            log_file.write("\n".join(lines) + "\n")
    except OSError:
        pass


def read_error_log(max_lines=300):
    try:
        text = ERROR_LOG_PATH.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-max_lines:])


def clear_error_log():
    for path in (ERROR_LOG_PATH, ERROR_LOG_PATH.with_name(ERROR_LOG_PATH.name + ".1")):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    log_error("app", "Error log cleared by the user", level="INFO")


def hide_console():
    console_window = kernel32.GetConsoleWindow()
    if console_window:
        user32.ShowWindow(console_window, 0)


def register_hourly_task(kind, interval_hours):
    if kind not in TASK_CONFIG:
        raise RuntimeError(f"Unknown scheduled update type: {kind}")
    if not 1 <= interval_hours <= 23:
        raise RuntimeError("Sync interval must be between 1 and 23 hours")

    task_name, action_argument = TASK_CONFIG[kind]
    executable = str(Path(sys.executable).resolve())
    start_time = datetime.now().strftime("%H:%M")
    task_action = f'"{executable}" {action_argument}'
    result = subprocess.run([
        "schtasks", "/Create", "/TN", task_name,
        "/SC", "HOURLY", "/MO", str(interval_hours), "/ST", start_time,
        "/TR", task_action,
        "/F", "/IT", "/RL", "LIMITED",
    ], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Task creation failed")

    catchup_script = (
        f"$settings=(Get-ScheduledTask -TaskName '{task_name}').Settings; "
        "$settings.StartWhenAvailable=$true; "
        f"Set-ScheduledTask -TaskName '{task_name}' -Settings $settings"
    )
    result = subprocess.run([
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", catchup_script,
    ], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            "Task was created, but missed-run catch-up could not be enabled: "
            + (result.stderr.strip() or result.stdout.strip() or "PowerShell failed")
        )


def remove_scheduled_task(kind):
    if kind == "all":
        task_names = [
            *(name for name, _ in TASK_CONFIG.values()),
            *LEGACY_TASK_NAMES,
        ]
    elif kind in TASK_CONFIG:
        task_names = [TASK_CONFIG[kind][0]]
    else:
        raise RuntimeError(f"Unknown scheduled update type: {kind}")

    errors = []
    removed = []
    for task_name in task_names:
        result = subprocess.run(
            ["schtasks", "/Delete", "/TN", task_name, "/F"],
            capture_output=True,
            text=True,
        )
        output = result.stderr + result.stdout
        if result.returncode == 0:
            removed.append(task_name)
        elif "cannot find" not in output.lower() and "the system cannot find" not in output.lower():
            errors.append(result.stderr.strip() or result.stdout.strip())
    if errors:
        raise RuntimeError("; ".join(errors) or "Task removal failed")
    return removed


def list_hid_paths():
    hid_guid = GUID.from_uuid(HID_DEVICE_INTERFACE_GUID)
    device_list = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(hid_guid), None, None, 0x00000010
    )
    if device_list == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())

    paths = []
    try:
        index = 0
        while True:
            interface = SP_DEVICE_INTERFACE_DATA()
            interface.cbSize = ctypes.sizeof(interface)
            if not setupapi.SetupDiEnumDeviceInterfaces(
                device_list, None, ctypes.byref(hid_guid), index, ctypes.byref(interface)
            ):
                error = ctypes.get_last_error()
                if error == 259:  # ERROR_NO_MORE_ITEMS
                    break
                raise ctypes.WinError(error)

            required = wintypes.DWORD()
            setupapi.SetupDiGetDeviceInterfaceDetailW(
                device_list, ctypes.byref(interface), None, 0, ctypes.byref(required), None
            )
            detail = ctypes.create_string_buffer(required.value)
            ctypes.cast(detail, ctypes.POINTER(wintypes.DWORD))[0] = 8
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                device_list,
                ctypes.byref(interface),
                detail,
                required.value,
                None,
                None,
            ):
                raise ctypes.WinError(ctypes.get_last_error())

            paths.append(ctypes.wstring_at(ctypes.addressof(detail) + 4))
            index += 1
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(device_list)

    return paths


def inspect_device(device_path, problems=None):
    handle = kernel32.CreateFileW(device_path, 0, 3, None, OPEN_EXISTING, 0, None)
    if handle == INVALID_HANDLE_VALUE:
        if problems is not None and re.search(r"vid_5542.*pid_0001", device_path, re.IGNORECASE):
            problems.append(f"could not open an ND104 interface (Windows error {ctypes.get_last_error()})")
        return None

    try:
        attributes = HIDD_ATTRIBUTES()
        attributes.Size = ctypes.sizeof(attributes)
        if not hid.HidD_GetAttributes(handle, ctypes.byref(attributes)):
            return None
        if attributes.VendorID != VENDOR_ID or attributes.ProductID != PRODUCT_ID:
            return None

        preparsed = ctypes.c_void_p()
        if not hid.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            capabilities = HIDP_CAPS()
            status = hid.HidP_GetCaps(preparsed, ctypes.byref(capabilities))
            if status != 0x00110000:
                raise RuntimeError(f"HidP_GetCaps failed with 0x{status:08x}")
        finally:
            hid.HidD_FreePreparsedData(preparsed)

        return {
            "path": device_path,
            "version": attributes.VersionNumber,
            "usage_page": capabilities.UsagePage,
            "usage": capabilities.Usage,
            "input_report_bytes": capabilities.InputReportByteLength,
            "output_report_bytes": capabilities.OutputReportByteLength,
            "feature_report_bytes": capabilities.FeatureReportByteLength,
        }
    finally:
        kernel32.CloseHandle(handle)


def detect_nd104(problems=None):
    devices = []
    for path in list_hid_paths():
        if not re.search(r"vid_5542.*pid_0001", path, re.IGNORECASE):
            continue
        device = inspect_device(path, problems)
        if device:
            devices.append(device)
    return devices


def get_weather(api_key, location):
    query = urlencode({
        "key": api_key,
        "q": location,
        "days": "1",
        "aqi": "no",
        "alerts": "no",
    })
    url = f"https://api.weatherapi.com/v1/forecast.json?{query}"

    try:
        with urlopen(url, timeout=20) as response:
            data = json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"WeatherAPI returned HTTP {error.code}. Check your key and location.") from None
    except (URLError, TimeoutError):
        raise RuntimeError("Could not reach WeatherAPI. Check your connection and try again.") from None

    if "error" in data:
        raise RuntimeError("WeatherAPI rejected the request. Check your key and location.")

    try:
        current = data["current"]
        day = data["forecast"]["forecastday"][0]["day"]
        return {
            "location": f"{data['location']['name']}, {data['location']['country']}",
            "timezone": data["location"].get("tz_id", ""),
            "last_updated": current["last_updated"],
            "condition": current["condition"]["text"],
            "condition_code": int(current["condition"]["code"]),
            "is_day": bool(int(current.get("is_day", 1))),
            "temp_c": float(current["temp_c"]),
            "temp_f": float(current["temp_f"]),
            "feelslike_c": float(current["feelslike_c"]),
            "feelslike_f": float(current["feelslike_f"]),
            "humidity": int(current["humidity"]),
            "wind_mph": float(current["wind_mph"]),
            "wind_dir": current["wind_dir"],
            "gust_mph": float(current["gust_mph"]),
            "precip_in": float(current["precip_in"]),
            "pressure_in": float(current["pressure_in"]),
            "vis_miles": float(current["vis_miles"]),
            "cloud": int(current["cloud"]),
            "uv": float(current["uv"]),
            "chance_of_rain": int(current["chance_of_rain"]),
            "max_temp_c": float(day["maxtemp_c"]),
            "min_temp_c": float(day["mintemp_c"]),
        }
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise RuntimeError("WeatherAPI returned an unexpected response") from error


def crc16_chilkey(data):
    crc = 0xffff
    for value in data:
        crc ^= value << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xffff
            else:
                crc = (crc << 1) & 0xffff
    return crc


def build_time_payload(current_time=None):
    current_time = current_time or datetime.now()
    payload = bytearray(32)
    payload[0] = 28
    payload[1] = 3
    payload[5] = 15
    payload[8] = 0xa5
    payload[9] = 0x38
    payload[11] = 10
    payload[13] = 1
    payload[14] = (current_time.year >> 8) & 0xff
    payload[15] = current_time.year & 0xff
    payload[16] = current_time.month
    payload[17] = current_time.day
    payload[18] = current_time.hour
    payload[19] = current_time.minute
    payload[20] = current_time.second
    payload[21] = (current_time.weekday() + 1) % 7
    payload[22] = (sum(payload[9:]) ^ 0xff) & 0xff

    checksum = crc16_chilkey(payload)
    payload[6] = checksum & 0xff
    payload[7] = (checksum >> 8) & 0xff
    return bytes(payload)


def set_temperature(payload, offset, temp_c):
    tenths = round(temp_c * 10) & 0xffff
    payload[offset] = (tenths >> 8) & 0xff
    payload[offset + 1] = tenths & 0xff


def nd104_weather_icon_index(condition_code, is_day=True):
    if condition_code == 1000:
        return 0 if is_day else 6
    if condition_code == 1003:
        return 2 if is_day else 7

    if condition_code in {1006, 1009}:
        return 1 if condition_code == 1009 else 3
    if condition_code in {1030, 1135, 1147}:
        return 8

    if condition_code in {
        1063, 1072, 1150, 1153, 1168, 1171, 1180, 1183, 1186,
        1189, 1192, 1195, 1198, 1201, 1240, 1243, 1246,
    }:
        return 4
    if condition_code in {
        1066, 1069, 1114, 1117, 1204, 1207, 1210, 1213, 1216,
        1219, 1222, 1225, 1249, 1252, 1255, 1258, 1279, 1282,
    }:
        return 5
    if condition_code in {1087, 1273, 1276}:
        return 9
    if condition_code in WEATHERAPI_CODES:
        return 0
    raise RuntimeError(f"Unsupported WeatherAPI condition code: {condition_code}")


def build_payload(weather):
    try:
        weather_index = nd104_weather_icon_index(
            weather["condition_code"],
            weather.get("is_day", True) is not False,
        )
    except KeyError as error:
        raise RuntimeError("Unsupported WeatherAPI weather payload") from error

    payload = bytearray(BASE_PAYLOAD)
    payload[0x0d] = weather_index
    set_temperature(payload, 0x0e, weather["temp_c"])
    set_temperature(payload, 0x10, weather["max_temp_c"])
    set_temperature(payload, 0x12, weather["min_temp_c"])
    payload[0x14] = (0x01 - sum(payload[0x0a:0x14])) & 0xff

    if sum(payload[0x0a:0x15]) & 0xff != 0x01:
        raise RuntimeError("ND104 payload checksum is invalid")

    return bytes(payload), weather_index


def write_payload(device, payload):
    report_length = device["output_report_bytes"]
    if report_length < len(payload) + 1:
        raise RuntimeError(
            f"ND104 output report is too short: {report_length} bytes needed, "
            f"at least {len(payload) + 1} available"
        )

    report = (bytes([0]) + payload).ljust(report_length, b"\x00")
    handle = kernel32.CreateFileW(
        device["path"],
        GENERIC_WRITE,
        FILE_SHARE_READ_WRITE,
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if handle == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        report_buffer = ctypes.create_string_buffer(report)
        written = wintypes.DWORD()
        if not kernel32.WriteFile(
            handle,
            report_buffer,
            len(report),
            ctypes.byref(written),
            None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if written.value != len(report):
            raise RuntimeError(
                f"Incomplete ND104 write: {written.value}/{len(report)} bytes"
            )
    finally:
        kernel32.CloseHandle(handle)


class DeviceNotFoundError(RuntimeError):
    def __init__(self, message, details=""):
        super().__init__(message)
        self.details = details


def select_screen_interface():
    problems = []
    devices = detect_nd104(problems)
    screens = [
        device for device in devices
        if device["usage_page"] == 0xff60 and device["usage"] == 0x0061
    ]
    if screens:
        return screens[0]
    if problems:
        details = (
            "Windows can see the ND104 but could not open it (" + "; ".join(problems)
            + "). Another program, such as the ND104 Configurator open in a browser, may be using it."
        )
    elif devices:
        seen = ", ".join(f"0x{d['usage_page']:04x}:0x{d['usage']:04x}" for d in devices)
        details = f"The ND104 is visible to Windows but only exposes interfaces {seen}."
    else:
        details = (
            f"No USB device {VENDOR_ID:04x}:{PRODUCT_ID:04x} is visible to Windows. "
            "The keyboard may be asleep, unplugged, or in Bluetooth or 2.4 GHz mode."
        )
    raise DeviceNotFoundError("ND104 screen interface 0xff60:0x0061 was not found", details)


def print_device(device):
    print("ND104 keyboard information:")
    print("  screen interface: detected")
    print(f"  vendor ID: 0x{VENDOR_ID:04x} ({VENDOR_ID})")
    print(f"  product ID: 0x{PRODUCT_ID:04x} ({PRODUCT_ID})")
    print(f"  HID version: 0x{device['version']:04x}")
    print(f"  usage page: 0x{device['usage_page']:04x}")
    print(f"  usage: 0x{device['usage']:04x}")
    print(f"  input report bytes: {device['input_report_bytes']}")
    print(f"  output report bytes: {device['output_report_bytes']}")
    print(f"  feature report bytes: {device['feature_report_bytes']}")
    print(f"  Windows device path: {device['path']}")


def keyboard_information_menu():
    try:
        print_device(select_screen_interface())
    except (OSError, RuntimeError) as error:
        print(f"ND104 keyboard not available: {error}")
        print("Check the USB/wireless connection and try again.")


def prompt_text(prompt):
    value = input(prompt).strip()
    if value.lower() in ("a", "abort", "q", "quit", "cancel"):
        raise KeyboardInterrupt
    return value


def menu_choice(prompt):
    return input(prompt).strip().lower()


def prompt_interval(kind):
    while True:
        value = prompt_text(f"{kind.title()} sync interval in hours (1-23): ")
        try:
            interval = int(value)
            if 1 <= interval <= 23:
                return interval
        except ValueError:
            pass
        print("Please enter a whole number from 1 to 23, or Q to abort.")


def parse_task_interval(value):
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?", value or "")
    if not match:
        return value or "not repeating"
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    if minutes == 0 and hours:
        return f"every {hours} hour" + ("s" if hours != 1 else "")
    return f"every {hours}h {minutes}m" if hours else f"every {minutes} minute(s)"


def get_scheduled_tasks():
    tasks = []
    known_tasks = list(TASK_CONFIG.items()) + [
        ("legacy", (name, "")) for name in LEGACY_TASK_NAMES
    ]
    def query(item):
        return subprocess.run(
            ["schtasks", "/Query", "/TN", item[1][0], "/XML", "ONE"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    with ThreadPoolExecutor(len(known_tasks)) as pool:
        results = list(pool.map(query, known_tasks))
    for (kind, (task_name, _)), result in zip(known_tasks, results):
        if result.returncode != 0:
            continue
        try:
            root = ET.fromstring(result.stdout)
            interval_node = root.find(".//{*}Repetition/{*}Interval")
            action_node = root.find(".//{*}Action/{*}Exec/{*}Command")
            enabled_node = root.find(".//{*}Enabled")
            tasks.append({
                "kind": kind,
                "name": task_name,
                "interval": parse_task_interval(
                    interval_node.text if interval_node is not None else ""
                ),
                "enabled": enabled_node is None or enabled_node.text.lower() == "true",
                "command": action_node.text if action_node is not None else "unknown",
            })
        except ET.ParseError as error:
            raise RuntimeError(f"Could not read scheduled task {task_name}: {error}") from error
    return tasks


def get_last_runs():
    names = [config[0] for config in TASK_CONFIG.values()] + list(LEGACY_TASK_NAMES)
    quoted = ",".join("'" + name.replace("'", "''") + "'" for name in names)
    script = (
        f"{quoted} | ForEach-Object {{ Get-ScheduledTaskInfo -TaskName $_ -ErrorAction SilentlyContinue }} | "
        "ForEach-Object { [pscustomobject]@{ n = $_.TaskName; t = $_.LastRunTime.ToString('yyyy-MM-ddTHH:mm:ss'); r = $_.LastTaskResult } } | "
        "ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        data = json.loads(result.stdout) if result.stdout.strip() else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    runs = {}
    for item in [data] if isinstance(data, dict) else data:
        try:
            when = datetime.fromisoformat(item["t"])
            runs[item["n"]] = {"when": when if when.year >= 2000 else None, "result": int(item["r"])}
        except (KeyError, TypeError, ValueError):
            continue
    return runs


def last_logged_update():
    newest = None
    for path in (LOG_PATH, LOG_PATH.with_name(LOG_PATH.name + ".1")):
        found = _last_update_in(path)
        if found and (newest is None or found > newest):
            newest = found
    return newest


def _last_update_in(path):
    try:
        with path.open("rb") as log_file:
            log_file.seek(0, os.SEEK_END)
            log_file.seek(max(0, log_file.tell() - 16384))
            lines = log_file.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        stamp, _, message = line.partition(" ")
        if message.startswith("Updated "):
            try:
                return datetime.fromisoformat(stamp)
            except ValueError:
                continue
    return None


def show_scheduled_tasks():
    tasks = get_scheduled_tasks()
    if not tasks:
        print("No ND104 tasks are currently scheduled.")
        return []
    print("Scheduled ND104 tasks:")
    for index, task in enumerate(tasks, 1):
        state = "enabled" if task["enabled"] else "disabled"
        print(f"  {index}. {task['name']} - {task['interval']} ({state})")
    return tasks


def perform_time_update(silent=False):
    device = select_screen_interface()
    time_payload = build_time_payload()
    write_payload(device, time_payload)
    if not silent:
        print("ND104 time synchronized with this computer's local time.")
        print(f"Time payload: {time_payload.hex(' ')}")


def resolve_weather_credentials(api_key=None, location=None, allow_prompt=True):
    saved_settings, saved_location = load_settings()
    api_key = api_key or os.environ.get("WEATHER_API_KEY") or saved_settings.get("api_key")
    if not api_key and allow_prompt:
        api_key = prompt_for_api_key()
    if not api_key:
        raise RuntimeError("WeatherAPI key is required; run the app interactively to configure it")

    location = location or os.environ.get("WEATHER_LOCATION") or saved_location
    if not location and allow_prompt:
        location = prompt_text("Weather location (for example: Katy, Texas, USA): ")
    if not location:
        raise RuntimeError("Weather location is required")
    return api_key, location


def perform_weather_update(api_key=None, location=None, silent=False, dry_run=False, allow_prompt=True):
    api_key, location = resolve_weather_credentials(api_key, location, allow_prompt)
    device = select_screen_interface()
    weather = get_weather(api_key, location)
    if not dry_run:
        save_settings(api_key, location)
    payload, weather_index = build_payload(weather)
    if not dry_run:
        write_payload(device, payload)
    if not silent:
        print("Preview only; keyboard was not changed." if dry_run else "ND104 weather updated.")
        print_weather_summary(weather, weather_index, payload)
    return api_key, location, weather


def print_weather_summary(weather, weather_index, payload):
    print(f"Location: {weather['location']}")
    print(f"Condition: {weather['condition']} (WeatherAPI {weather['condition_code']}, ND104 {weather_index})")
    print(f"Temperature: {weather['temp_f']:.1f} F / {weather['temp_c']:.1f} C")
    print(f"Feels like: {weather['feelslike_f']:.1f} F / {weather['feelslike_c']:.1f} C")
    print(f"High/low: {weather['max_temp_c']:.1f}/{weather['min_temp_c']:.1f} C")
    print(f"Humidity: {weather['humidity']}%")
    print(f"Wind: {weather['wind_mph']:.1f} mph {weather['wind_dir']} (gusts {weather['gust_mph']:.1f} mph)")
    print(f"Precipitation: {weather['precip_in']:.2f} in; rain chance: {weather['chance_of_rain']}%")
    print(f"Pressure: {weather['pressure_in']:.2f} inHg")
    print(f"Visibility: {weather['vis_miles']:.1f} miles")
    print(f"Cloud cover: {weather['cloud']}%; UV: {weather['uv']:.1f}")
    print(f"Updated: {weather['last_updated']}")
    print(f"Weather payload: {payload.hex(' ')}")


def schedule_one(kind, interval_hours=None, api_key=None, location=None):
    interval_hours = interval_hours or prompt_interval(kind)
    credentials = None
    if kind == "weather":
        credentials = resolve_weather_credentials(api_key, location)
        save_settings(*credentials)
    register_hourly_task(kind, interval_hours)
    task_name = TASK_CONFIG[kind][0]
    print(f"Created '{task_name}' to sync {kind} every {interval_hours} hour(s).")
    print(f"Scheduled log: {LOG_PATH}")
    return task_name


def view_tasks_menu():
    tasks = show_scheduled_tasks()
    if tasks:
        change = menu_choice("\nChange or delete these schedules? [y/N]: ")
        if change in ("y", "yes"):
            return manage_tasks_menu(tasks)
    else:
        create = menu_choice("Set up an automatic schedule now? [y/N]: ")
        if create in ("y", "yes"):
            return manage_tasks_menu([])
    return completion_choice()


def manage_tasks_menu(tasks=None):
    tasks = show_scheduled_tasks() if tasks is None else tasks
    print("\nSchedule actions:")
    print("  1. Create or replace weather schedule")
    print("  2. Create or replace time schedule")
    print("  3. Create or replace both schedules")
    if tasks:
        print("  4. Delete weather schedule")
        print("  5. Delete time schedule")
        print("  6. Delete all ND104 schedules")
    print("  B. Back")
    print("  Q. Close application")
    choice = menu_choice("Choice: ")
    if choice == "1":
        schedule_one("weather")
    elif choice == "2":
        schedule_one("time")
    elif choice == "3":
        schedule_one("weather")
        schedule_one("time")
    elif choice == "4" and tasks:
        removed = remove_scheduled_task("weather")
        print("Deleted weather schedule." if removed else "No weather schedule was present.")
    elif choice == "5" and tasks:
        removed = remove_scheduled_task("time")
        print("Deleted time schedule." if removed else "No time schedule was present.")
    elif choice == "6" and tasks:
        removed = remove_scheduled_task("all")
        print("Deleted: " + (", ".join(removed) if removed else "no schedules were present"))
    elif choice == "b" or not choice:
        return True
    elif choice == "q":
        return False
    else:
        print("Unknown choice. Please try again.")
        return True
    return completion_choice()


def completion_choice():
    print("\n[Enter] Main menu    [C] Close application")
    return menu_choice("Choice: ") not in ("c", "q")


def configure_saved_weather_settings():
    summary = settings_summary()
    if not summary["has_api_key"]:
        print("Saved weather settings: not configured")
    else:
        print("Saved weather settings:")
        print("  WeatherAPI key: saved and protected")
        print(f"  Location: {summary['location'] or 'not set'}")
    print(f"  Settings file: {summary['path']}")
    print("\nSettings actions:")
    print("  1. Enter or replace WeatherAPI key")
    print("  2. Change location")
    print("  3. Clear saved key and location")
    print("  B. Back")
    print("  Q. Close application")
    choice = menu_choice("Choice: ")
    if choice == "1":
        api_key = prompt_for_api_key()
        if not api_key:
            raise RuntimeError("WeatherAPI key cannot be empty")
        location = summary["location"]
        if not location:
            location = prompt_text("Weather location (for example: Katy, Texas, USA): ")
        get_weather(api_key, location)
        save_settings(api_key, location)
        print("WeatherAPI key and location were verified and saved.")
    elif choice == "2":
        if not summary["has_api_key"]:
            raise RuntimeError("Save a WeatherAPI key first")
        saved_settings, _ = load_settings()
        location = prompt_text("New weather location: ")
        get_weather(saved_settings["api_key"], location)
        save_settings(saved_settings["api_key"], location)
        print(f"Location saved: {location}")
    elif choice == "3":
        confirm = menu_choice("Clear the saved API key and location? [y/N]: ")
        if confirm in ("y", "yes"):
            clear_settings()
            print("Saved weather settings cleared.")
        else:
            print("Nothing changed.")
    elif choice in ("b", ""):
        return True
    elif choice == "q":
        return False
    else:
        print("Unknown choice. Please try again.")
        return True
    return completion_choice()


def interactive_menu():
    while True:
        print("\nND104 Weather and Clock")
        print("  1. Update weather now")
        print("  2. Update time now")
        print("  3. Update weather and time now")
        print("  4. View scheduled tasks")
        print("  5. Create, replace, or delete schedules")
        print("  6. Weather settings (API key and location)")
        print("  7. Keyboard information")
        print("  Q. Close application")
        try:
            choice = menu_choice("Choice: ")
            if choice == "1":
                perform_weather_update()
            elif choice == "2":
                perform_time_update()
            elif choice == "3":
                perform_weather_update()
                perform_time_update()
            elif choice == "4":
                if not view_tasks_menu():
                    return 0
                continue
            elif choice == "5":
                if not manage_tasks_menu():
                    return 0
                continue
            elif choice == "6":
                if not configure_saved_weather_settings():
                    return 0
                continue
            elif choice == "7":
                keyboard_information_menu()
            elif choice in ("q", "", "0"):
                return 0
            else:
                print("Unknown choice. Enter 1 through 7, or Q.")
                continue

            if not completion_choice():
                return 0
        except KeyboardInterrupt:
            print("\nOperation aborted. Returning to the main menu.")
            continue
        except (EOFError, OSError, RuntimeError) as error:
            print(f"\nCould not complete that operation: {error}")
            try:
                print("[Enter] Return to menu    [Q] Close")
                if prompt_text("Choice: ").lower() == "q":
                    return 1
            except (EOFError, KeyboardInterrupt):
                return 1


def run_command(args):
    if args.remove_hourly:
        removed = remove_scheduled_task("all")
        print("Deleted: " + (", ".join(removed) if removed else "no schedules were present"))
        return 0
    if args.detect:
        print_device(select_screen_interface())
        return 0
    if args.sync_time:
        perform_time_update()
        return 0
    if args.scheduled_time:
        perform_time_update(silent=True)
        append_log("Updated ND104 time")
        return 0

    scheduled = args.scheduled_weather or args.scheduled
    if scheduled:
        hide_console()
    api_key, location, weather = perform_weather_update(
        api_key=args.api_key,
        location=args.location,
        silent=scheduled,
        dry_run=args.dry_run,
        allow_prompt=not scheduled,
    )
    if args.scheduled:
        perform_time_update(silent=True)
    if args.setup_hourly:
        save_settings(api_key, location)
        register_hourly_task("weather", args.interval_hours)
        print(f"Created '{WEATHER_TASK_NAME}' to sync weather every {args.interval_hours} hour(s).")
    if scheduled:
        append_log(f"Updated {weather['location']} weather ({weather['temp_f']:.1f} F, {weather['condition']})")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Update the ND104 weather screen and clock from Windows")
    parser.add_argument("--detect", action="store_true", help="detect the ND104 without writing data")
    parser.add_argument("--api-key", help="WeatherAPI key; otherwise use WEATHER_API_KEY")
    parser.add_argument("--location", help="weather location; otherwise use WEATHER_LOCATION")
    parser.add_argument("--dry-run", action="store_true", help="fetch weather and build the payload without writing")
    parser.add_argument("--sync-time", action="store_true", help="synchronize only the ND104 clock")
    parser.add_argument("--setup-hourly", action="store_true", help="save settings and create a weather task")
    parser.add_argument("--interval-hours", type=int, default=1, help="scheduled sync interval in whole hours (1-23)")
    parser.add_argument("--remove-hourly", action="store_true", help="remove all automatic ND104 tasks")
    parser.add_argument("--scheduled-weather", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--scheduled-time", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if len(sys.argv) == 1:
        return interactive_menu()

    scheduled = args.scheduled or args.scheduled_weather or args.scheduled_time
    source = "scheduled-time" if args.scheduled_time else "scheduled-weather" if args.scheduled_weather else "scheduled" if args.scheduled else "cli"
    if scheduled:
        hide_console()
    try:
        return run_command(args)
    except KeyboardInterrupt:
        print("\nOperation aborted.")
        return 130
    except (EOFError, OSError, RuntimeError) as error:
        log_error(source, error, with_traceback=not isinstance(error, RuntimeError))
        if scheduled:
            append_log(f"Error: {error}")
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        log_error(source, error, with_traceback=True)
        if scheduled:
            append_log(f"Error: unexpected {type(error).__name__}; see errors.log")
        print(f"Error: unexpected {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
