# ND104 Weather Manager for Windows

`ND104WeatherManager-v2.exe` updates the Chilkey ND104 directly from Windows without requiring another runtime. This tool is retired and kept only in the local `archive\2026-11-27\console\` folder; Arctic Foxcast does not need it.

## Menu

Connect the ND104 by USB and double-click the executable. The main menu provides:

1. Update weather now
2. Update time now
3. Update weather and time now
4. View scheduled tasks
5. Create, replace, or delete schedules
6. Weather settings
7. Keyboard information

Viewing schedules is read-only. The app only opens setup or deletion options after you choose to manage them.

## Saved Weather Settings

After the first successful weather update, the app stores the WeatherAPI key and location in `%LOCALAPPDATA%\ND104Weather\settings.json`. Later weather updates reuse those values automatically.

Use **Weather settings** to:

- Replace the WeatherAPI key
- Change the location
- Clear the saved key and location

The key is never shown in the console. It is encrypted with Windows DPAPI for the current Windows user and sent only to WeatherAPI.

## Scheduled Tasks

Weather and time use separate tasks:

- `ND104 Weather Sync`
- `ND104 Time Sync`

Each task can have its own interval from 1 to 23 hours. The task view shows the name, interval, and enabled state. Schedule management can delete weather, time, or all ND104 schedules.

Scheduled updates have `Start when available` enabled so a missed update runs after the PC becomes available again. The PC must be on, signed in, and the ND104 must be connected when a task runs.

## Keyboard Information

The keyboard-information screen reports the vendor ID, product ID, HID version, usage page, usage, report sizes, and Windows device path. It is read-only and does not change the keyboard.

## Controls and Errors

Press `Q`, type `Abort`, `Quit`, or `Cancel`, or press `Ctrl+C` to abort a prompt. Errors return to the main menu. Completed actions offer a return-to-menu or close choice.

## Command Line

```powershell
.\ND104WeatherManager-v2.exe --detect
.\ND104WeatherManager-v2.exe --sync-time
.\ND104WeatherManager-v2.exe --dry-run --api-key "KEY" --location "Katy, Texas, USA"
.\ND104WeatherManager-v2.exe --remove-hourly
```
