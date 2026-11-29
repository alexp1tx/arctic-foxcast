# Arctic Foxcast for Chilkey ND104

Arctic Foxcast is a Windows desktop app that sends the current **weather** and **time** to the screen of a Chilkey ND104 keyboard, now or on a schedule. It is a single `.exe` file: no installer, Python, or other runtime is needed.

![Arctic Foxcast dashboard, light theme](docs/images/dashboard-light.png)

> Arctic Foxcast is an independent project. It is not affiliated with, endorsed by, or supported by Chilkey or WeatherAPI.com.

Current version: **1.0.0** (`ArcticFoxcast-v1.0.0.exe`).

## Contents

1. [What you need](#what-you-need)
2. [Install and first run](#install-and-first-run)
3. [Step 1: Get a WeatherAPI key](#step-1-get-a-weatherapi-key)
4. [Step 2: Set your location](#step-2-set-your-location)
5. [Step 3: Verify and save](#step-3-verify-and-save)
6. [Send weather and time to the keyboard](#send-weather-and-time-to-the-keyboard)
7. [Schedule automatic updates](#schedule-automatic-updates)
8. [Clock format and temperature unit](#clock-format-and-temperature-unit)
9. [Keyboard tab](#keyboard-tab)
10. [About tab](#about-tab)
11. [Error log and troubleshooting](#error-log-and-troubleshooting)
12. [Where your data is stored](#where-your-data-is-stored)
13. [Privacy](#privacy)
14. [Command line (advanced)](#command-line-advanced)
15. [Building from source](#building-from-source)
16. [Versions and archive](#versions-and-archive)
17. [License](#license)

## What you need

- A Windows PC running **Windows 10 or Windows 11**. This application is Windows-only and is not supported on Linux or macOS.
- A Chilkey ND104 keyboard connected **by USB cable**. Bluetooth and 2.4 GHz modes do not expose the screen to Windows.
- A free WeatherAPI key, for weather updates only (see [Step 1](#step-1-get-a-weatherapi-key)). Time-only updates need no key.
- Internet access for weather.

## Install and first run

### Download the executable

The easiest way to install Arctic Foxcast is to download the standalone Windows executable from the [GitHub Releases page](https://github.com/alexp1tx/arctic-foxcast/releases/latest):

1. Open **ArcticFoxcast-v1.0.0.exe** under **Assets** and download it.
2. Download `ArcticFoxcast-v1.0.0.sha256.txt` if you want to verify the file.
3. On Windows, verify the download in PowerShell:

```powershell
Get-FileHash "$env:USERPROFILE\Downloads\ArcticFoxcast-v1.0.0.exe" -Algorithm SHA256
```

The printed SHA-256 should match `0D074ADAC47D0378090E7B751003C5478456A6FBB3CB77A3E6A7142BCA703444` from the checksum file.

Do not download the source ZIP and try to run `.py` files. The executable already contains everything needed to run.

### Set up and run

1. Copy `ArcticFoxcast-v1.0.0.exe` to a **permanent folder**, for example `C:\ND104Weather`. Scheduled updates remember the exact path of the file, so do not run it from Downloads or a temporary folder.
2. Connect the ND104 by USB.
3. Double-click `ArcticFoxcast-v1.0.0.exe`.
4. If Windows SmartScreen appears, select **More info**, then **Run anyway**, if you trust where the file came from. The app is not code-signed.

Only one window runs at a time. Starting a second copy shows a message asking you to close the open one. Close older versions (Keydeck, Tempo, earlier Arctic Foxcast) before starting v1.0.0. Scheduled updates still work while the window is open.

The header shows a green dot and **ND104 connected** when the keyboard is found, and a red dot when it is not. The **Theme** menu in the header switches between Light and Dark.

![Arctic Foxcast dashboard, dark theme](docs/images/dashboard-dark.png)

The window has five tabs: **Dashboard**, **Schedules**, **Settings**, **Keyboard**, and **About**.

## Step 1: Get a WeatherAPI key

Weather comes from [WeatherAPI.com](https://www.weatherapi.com/). Its free plan is enough for this app.

1. Go to <https://www.weatherapi.com/signup> and create a free account. Confirm your email address if asked.
2. Sign in and open your dashboard at <https://www.weatherapi.com/my/>.
3. Copy the value shown as **API Key**. It is a long string of letters and numbers.
4. Keep it private. Anyone with the key can use your quota. If it is ever shared by mistake, use the **Regenerate** button next to the key on the WeatherAPI dashboard and enter the new key in the app.

How much of the free quota does the app use? One weather update makes **one** request. An hourly schedule is about 720 requests a month, far below the 100,000 a month that the free plan currently includes. Check WeatherAPI's site for the current limits.

## Step 2: Set your location

Open the **Settings** tab and fill in the two fields marked below.

![Settings tab with numbered fields](docs/images/settings-annotated.png)

1. **WeatherAPI key**: paste the key from Step 1. It is shown as `****`. Select **Show key** to check what you pasted and **Hide key** to mask it again.
2. **Location or ZIP code**: type where you want the weather from. The text is sent to WeatherAPI as typed, so any of these work:

| What to type | Example | Notes |
| --- | --- | --- |
| City, region, country | `Katy, Texas, USA` | Add the state and country to avoid mixing up cities with the same name. |
| City only | `Paris` | May match more than one place. |
| US ZIP code | `77494` | |
| UK postcode | `SW1` | Outward part works. |
| Canada postal code | `G2J` | First three characters. |
| Latitude and longitude | `29.78,-95.82` | Decimal degrees, comma between, no spaces needed. |
| Airport code | `iata:DXB` | Three-letter IATA code with the `iata:` prefix. |
| Weather station | `metar:EGLL` | METAR code with the `metar:` prefix. |
| Your IP address location | `auto:ip` | Uses where your internet connection appears to be. Less precise. |
| WeatherAPI location ID | `id:2801268` | Only if you already know it. |

If a name gives the wrong city, make it more specific or use a ZIP code or coordinates.

## Step 3: Verify and save

Select **Verify and save** (marked 3 above). The app asks WeatherAPI for the weather once. If that works, the key (encrypted) and location are saved and used for every later update.

Select **Clear key and location** to remove both from this PC.

If something is wrong, a message explains it:

| Message or code | Likely reason | What to do |
| --- | --- | --- |
| HTTP 400, no location found | WeatherAPI does not recognize the location | Try a ZIP code, add state/country, or use `lat,lon`. |
| HTTP 401, key missing or invalid | Key empty, mistyped, or regenerated | Copy it again from the WeatherAPI dashboard. |
| HTTP 403, key disabled, over quota, or restricted | Account or plan problem | Check your WeatherAPI dashboard. |
| HTTP 429, too many requests | Too many requests in a short time | Wait a moment and try again. |
| Could not reach WeatherAPI | No internet, firewall, or proxy | Check your connection. |

## Send weather and time to the keyboard

On the **Dashboard**, the three buttons update the keyboard right away:

- **Weather Only** sends the current weather.
- **Time Only** sets the keyboard clock from your PC.
- **Weather + Time** sends both.

A **Last update** line shows when the keyboard was last updated, including scheduled runs. The dashboard also shows the live time, and the weather and setup cards below it:

![Weather card with sample data](docs/images/weather-card.png)

The weather card shows the WeatherAPI icon for the current condition, with a night icon after dark. While an update runs, a progress card blocks the window so two actions cannot overlap.

Weather and time are independent. Updating weather does not change the clock, and updating time does not contact WeatherAPI.

## Schedule automatic updates

Open the **Schedules** tab to have Windows send updates for you, even when the window is closed.

![Schedules tab with sample data](docs/images/schedules.png)

1. Enter a whole number of hours, from 1 to 23, next to **Update weather every** and/or **Sync clock every**. The two can differ.
2. Select **Save schedule**. This creates a Windows Task Scheduler task (`ND104 Weather Sync` or `ND104 Time Sync`).
3. Use **Remove** to delete one schedule, or **Remove all schedules** to delete both. **Refresh list** reloads the table, which shows each task, its interval, **Last run**, and state. A run that did not succeed is marked **(failed)**.

Things to know:

- The task stores the **path of the app** that saved it. Keep the `.exe` in a permanent folder. If you move it or switch to a new version, open the new app and **Save schedule** again.
- Tasks use "Start when available": if the PC was off or asleep at the scheduled time, the update runs once Windows is available again.
- The PC must be on and the keyboard connected by USB for an update to work. A completely powered-off PC cannot send updates.
- Saving a weather schedule needs a saved key and location first.
- If Windows policy blocks per-user tasks, manual updates still work. Ask your administrator to allow per-user scheduled tasks.

## Clock format and temperature unit

In **Settings**:

- **Clock format**: 12-hour, 24-hour, or Both. Every date and time in the app uses this setting.
- **Temperature unit**: Fahrenheit or Celsius. It changes the desktop display immediately. The keyboard itself always receives Celsius.

These preferences are stored separately from your key, in `ui-settings.json`.

## Keyboard tab

![Keyboard tab](docs/images/keyboard.png)

A read-only report of the connected ND104 screen interface: vendor and product IDs, HID version, usage page and usage, report sizes, and the Windows device path. Use **Refresh details** after reconnecting. This tab never changes the keyboard.

## About tab

![About tab](docs/images/about.png)

Shows the app name and **version**, release date, what is new in this version, and privacy notes. Buttons open this **Read me**, the **License**, the **Third-party notices**, and the **Error log** in a window. The app does not check for updates online.

## Error log and troubleshooting

Open the log from **Error log** in the window footer or on the About tab.

![Error log window with sample entries](docs/images/error-log.png)

- Each entry has a date and time, a level, a source (`app`, `app-ui`, `scheduled-weather`, `scheduled-time`, or `cli`), and a reason when one is known.
- **Refresh** reloads, **Copy** puts the text on the clipboard (handy for a bug report), **Open folder** shows the file, and **Clear log** deletes the log after you confirm.
- Your API key is never written to the log. If one appears in a URL it is replaced with `key=***`.
- When `errors.log` passes 256 KB it is renamed to `errors.log.1`, replacing any older backup, and a fresh file starts. **Clear log** removes both.

### ND104 not found

The log gives the most likely cause:

- **Not visible to Windows**: the keyboard is asleep, unplugged, or in Bluetooth or 2.4 GHz mode. Plug in the USB cable and use USB mode. Try a direct port instead of a hub.
- **Visible but could not open**: another program is using the screen interface, such as Chilkey's web configurator in a browser. Close it.
- **Visible without its screen interface**: reconnect the keyboard or check it in Device Manager.

### Weather errors

See the table in [Step 3](#step-3-verify-and-save). Make sure the key was copied completely and the PC is online.

### A scheduled update did not run

- Windows must be on and you must be signed in.
- The ND104 must be connected by USB.
- Open **Schedules** and check **Last run**. If the app was moved, save the schedule again.
- Look at `errors.log` for the reason and `scheduled.log` for the latest result.

### "Already open" message

Arctic Foxcast, or an older Keydeck/Tempo window, is already running. Close it, then start the new one.

## Where your data is stored

Everything is in `%LOCALAPPDATA%\ND104Weather` (for example `C:\Users\you\AppData\Local\ND104Weather`):

| File | Contents |
| --- | --- |
| `settings.json` | Location and the WeatherAPI key, **encrypted** with Windows DPAPI so only your Windows user account can read it. |
| `ui-settings.json` | Theme, clock format, and temperature unit. |
| `errors.log`, `errors.log.1` | Error log and one earlier copy. |
| `scheduled.log` | Results of scheduled updates. |

Delete the folder to remove all saved data. Remove schedules first so Task Scheduler does not keep calling the app.

## Privacy

- No accounts, analytics, or tracking. Nothing is sent to the author of this app.
- The app contacts only WeatherAPI.com, and only to fetch your weather. WeatherAPI receives your key, your location text, and your IP address, as with any web request. See WeatherAPI's own terms and privacy policy.
- The key and location stay on your PC.

Weather data and icons are by WeatherAPI.com and are for general information only. Do not rely on them for safety decisions.

## Command line (advanced)

The older console build `ND104WeatherManager-v2.exe` is retired. Arctic Foxcast does not need it, and it is kept only in the local `archive` folder (`archive\2026-11-27\console\`). If you want it for scripting, copy it out of the archive. Its documentation is in [windows/README-console.md](windows/README-console.md).

```powershell
.\ND104WeatherManager-v2.exe --detect
.\ND104WeatherManager-v2.exe --sync-time
.\ND104WeatherManager-v2.exe --dry-run --api-key "KEY" --location "Katy, Texas, USA"
.\ND104WeatherManager-v2.exe --remove-hourly
```

## Building from source

To improve or rewrite Arctic Foxcast, install these tools on Windows:

- **Git** 2.40 or later, to clone the repository and track changes.
- **Python** 3.11 or later for Windows. The current builds use Python 3.15.
- **PowerShell**, included with Windows 10 and Windows 11.
- Build packages: `pyinstaller`, `pillow`, and `tzdata`.

Install the Python build packages from the repository directory:

```powershell
python -m pip install --upgrade pip
python -m pip install pyinstaller pillow tzdata
```

Pillow is used only for artwork generation; the packaged app includes the prebuilt icons. From the repository root in PowerShell, run:

```powershell
$r=(Get-Location).Path
$a="$r/windows/assets"
python -m PyInstaller --noconfirm --onefile --windowed --name ArcticFoxcast-v1.0.0 `
  --icon "$a/app.ico" --collect-data tzdata `
  --add-data "${a}/tundra-logo-header.png:assets" --add-data "${a}/header-banner.png:assets" `
  --add-data "${a}/title-wordmark.png:assets" --add-data "${a}/app.ico:assets" `
  --add-data "${a}/tundra-logo.png:assets" --add-data "${a}/weather:assets/weather" `
  --add-data "${r}/LICENSE:." --add-data "${r}/THIRD_PARTY_NOTICES.txt:." --add-data "${r}/README.md:." `
  --distpath "$r/dist" --workpath "$r/build/foxcast" --specpath "$r/build" "$r/windows/nd104_weather_gui.py"
```

The `LICENSE`, `THIRD_PARTY_NOTICES.txt`, and `README.md` entries are what the About tab windows display offline, and `tundra-logo.png` is the About tab logo. Run the tests with `python windows/test_app.py`.

## Versions and archive

Older builds and the files they came from are kept in the `archive` folder, with a `MANIFEST.txt` listing each file and its SHA-256 hash. The `archive` folder is a local backup and is not part of the source repository. The `dist` folder holds only the current build, `ArcticFoxcast-v1.0.0.exe`.

## License

Arctic Foxcast is released under the **MIT License with the Commons Clause License Condition** ([LICENSE](LICENSE), copyright Alexander Preskovsky). GitHub may identify the file as MIT because it contains the MIT text, but the Commons Clause condition above that text modifies the grant and prohibits selling the Software without written permission.

- You may use, copy, modify, and share it, including source changes, with the license and notices kept.
- You may **not sell** it, or offer a paid product or service whose value comes substantially from it, without the author's **written permission and approval**.
- Because of that restriction this is **source-available**, not "open source" in the strict sense.
- Some third-party components keep their own licenses and notices. See [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt), which must accompany every copy.
- The Chilkey and ND104 names and the WeatherAPI condition icons belong to their owners. They are not covered by this license and are used only to identify the compatible keyboard and the weather source.
- The Arctic tundra logo and the app icon were created for Arctic Foxcast and are covered by this license.
- The title art is set in Audiowide by Astigmatic, used under the SIL Open Font License 1.1.

The software is provided "as is", without warranty of any kind.
