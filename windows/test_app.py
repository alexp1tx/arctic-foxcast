import io
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter, sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

import nd104_weather_gui as gui
from nd104_weather_gui import core


class AppTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(gui, 'UI_SETTINGS_PATH', directory / 'ui.json'))
        self.enterContext(patch.object(core, 'CONFIG_PATH', directory / 'settings.json'))
        self.enterContext(patch.object(gui.ND104Manager, 'refresh_all'))
        self.enterContext(patch.object(gui.ND104Manager, 'monitor_connection'))

    def close_desktop(self):
        for timer in self.app.tk.call('after', 'info'):
            self.app.after_cancel(timer)
        self.app.destroy()

    def desktop(self):
        previous = getattr(self, 'app', None)
        if previous is not None:
            self.close_desktop()
        app = gui.ND104Manager()
        if previous is None:
            self.addCleanup(self.close_desktop)
        self.app = app
        app.update()
        return app

    def test_preferences_and_packet(self):
        gui.UI_SETTINGS_PATH.write_text('{"time_format":"24","other":42}')
        app = self.desktop()
        weather = dict(condition_code=1000, temp_c=0, feelslike_c=-40, max_temp_c=12.34, min_temp_c=-5)
        packet, packet_index = core.build_payload(weather)
        self.assertEqual(packet[13], 0)
        night_packet, night_index = core.build_payload(dict(weather, is_day=False))
        self.assertEqual(night_packet[13], 6)
        self.assertNotEqual(packet_index, night_index)
        app.last_weather = weather
        app.render_temperatures()
        self.assertEqual(app.weather_temperature.get(), '32.0 °F')
        self.assertEqual(app.weather_feels_like.get(), '-40.0 °F')
        app.unit.set('C')
        app.save_unit()
        self.assertEqual(app.weather_high_low.get(), '12.3 °C / -5.0 °C')
        self.assertEqual(core.build_payload(weather)[0], packet)
        self.assertEqual(json.loads(gui.UI_SETTINGS_PATH.read_text())['other'], 42)
        restarted = self.desktop()
        self.assertEqual((restarted.unit.get(), restarted.time_format.get()), ('C', '24'))

    def test_invalid_preferences_and_missing_temperatures(self):
        for contents in ('{', '[]', '{"temperature_unit":23,"theme":[]}'):
            gui.UI_SETTINGS_PATH.write_text(contents)
            app = self.desktop()
            self.assertEqual((app.unit.get(), app.theme_name), ('F', 'light'))
            app.last_weather = {'temp_c': float('nan')}
            app.render_temperatures()
            self.assertEqual(app.weather_temperature.get(), '--')
            self.assertEqual(app.weather_high_low.get(), '-- / --')

    def test_disconnected_views_and_minimum_layout(self):
        app = self.desktop()
        app.geometry('1040x660')
        with patch.object(core, 'select_screen_interface', side_effect=RuntimeError('offline')):
            app.refresh_keyboard()
        self.assertTrue(all(button.instate(['disabled']) for button in app.action_buttons))
        self.assertEqual([button['text'] for button in app.action_buttons], ['Weather Only', 'Time Only', 'Weather + Time'])
        self.assertEqual({str(button['style']) for button in app.action_buttons}, {'TButton'})
        self.assertEqual(app.mode_menu.index('end'), 1)
        self.assertTrue(app.time_panel.winfo_manager() and app.weather_panel.winfo_manager())
        app.tabs.select(app.settings_tab)
        app.update()
        for index in (1, 0):
            app.mode_menu.invoke(index)
            app.update()
            self.assertEqual(app.tabs.select(), str(app.settings_tab))
            self.assertLessEqual(app.mode_button.winfo_rootx() + app.mode_button.winfo_width(), app.winfo_rootx() + app.winfo_width())
            self.assertTrue(app.key_entry.winfo_ismapped())

    def test_connection_status_colors(self):
        app = self.desktop()
        self.assertEqual(app.connection_dot.itemcget(1, 'fill'), gui.STATUS_COLORS['checking'])
        device = dict(version=1, usage_page=0xff60, usage=0x61, input_report_bytes=65, output_report_bytes=65, feature_report_bytes=0, path='test')
        for theme in ('light', 'dark'):
            app.set_theme(theme)
            with patch.object(core, 'select_screen_interface', return_value=device):
                app.refresh_keyboard()
            self.assertEqual(app.connection_dot.itemcget(1, 'fill'), '#3ddc84')
            self.assertEqual(app.connection_text['text'], 'ND104 connected')
            with patch.object(core, 'select_screen_interface', side_effect=RuntimeError('offline')):
                app.refresh_keyboard()
            self.assertEqual(app.connection_dot.itemcget(1, 'fill'), '#ff5a4f')
            self.assertEqual(app.connection_text['text'], 'ND104 not connected')

    def test_high_contrast_removed(self):
        gui.UI_SETTINGS_PATH.write_text('{"theme":"wcag"}')
        app = self.desktop()
        self.assertEqual(set(gui.THEMES), {'light', 'dark'})
        self.assertEqual(app.theme_name, 'light')

    def test_task_refresh_does_not_block(self):
        app = self.desktop()
        tasks = [dict(name='ND104 Weather Sync', interval='every 1 hour', enabled=True)]
        def slow():
            sleep(0.6)
            return tasks
        with patch.object(core, 'get_scheduled_tasks', side_effect=slow) as query, \
                patch.object(core, 'get_last_runs', return_value={'ND104 Weather Sync': {'when': datetime(2026, 11, 27, 12, 0, 2), 'result': 0}}):
            start = perf_counter()
            app.refresh_tasks()
            app.refresh_tasks()
            self.assertLess(perf_counter() - start, 0.3)
            deadline = perf_counter() + 5
            def poll():
                if (app.tasks_loading or query.call_count < 2) and perf_counter() < deadline:
                    app.after(20, poll)
                else:
                    app.after(300, app.quit)
            app.after(20, poll)
            app.mainloop()
        self.assertEqual(query.call_count, 2)
        values = app.task_list.item(app.task_list.get_children()[0], 'values')
        self.assertEqual((values[0], values[2]), ('ND104 Weather Sync', 'Nov 27, 2026 12:00 PM'))

    def test_weather_icons_cover_every_supported_code(self):
        assets = Path(gui.__file__).parent / 'assets' / 'weather'
        codes = json.loads((assets / 'codes.json').read_text())
        for code in core.WEATHERAPI_CODES:
            for period in ('day', 'night'):
                self.assertTrue((assets / period / f'{codes[str(code)]}.png').is_file(), (code, period))

    def test_weather_icon_follows_condition_and_day_night(self):
        app = self.desktop()
        weather = dict(location='Test', condition='Sunny', condition_code=1000, temp_c=20, feelslike_c=20,
                       max_temp_c=22, min_temp_c=10, humidity=40, wind_mph=3, wind_dir='N', gust_mph=5, precip_in=0, pressure_in=30,
                       vis_miles=10, cloud=0, uv=5, chance_of_rain=0, last_updated='2026-11-27 12:00')
        shown = {}
        for is_day in (True, False):
            app.show_weather(dict(weather, is_day=is_day))
            shown[is_day] = str(app.weather_icon_label['image'])
            self.assertTrue(shown[is_day])
        self.assertNotEqual(shown[True], shown[False])
        app.show_weather(dict(weather, condition_code=999999))
        self.assertEqual(str(app.weather_icon_label['image']), '')

    def test_last_update_line_and_persistence(self):
        app = self.desktop()
        self.assertEqual(app.last_update.get(), 'Last update: none yet')
        with patch.object(core, 'last_logged_update', return_value=None):
            app.record_update()
            line = app.last_update.get()
            self.assertRegex(line, r'^Last update: \w{3} \d{1,2}, \d{4} \d{1,2}:\d{2} [AP]M$')
            self.assertIn(f'{datetime.now():%b} {datetime.now().day}, {datetime.now().year}', line)
            self.assertIn('last_update', json.loads(gui.UI_SETTINGS_PATH.read_text()))
            restarted = self.desktop()
            restarted.refresh_last_update()
            self.assertEqual(restarted.last_update.get(), line)
        gui.UI_SETTINGS_PATH.write_text('{"last_update":"garbage"}')
        self.assertIsNone(self.desktop().last_manual_update)

    def test_last_run_formatting(self):
        when = datetime(2026, 11, 27, 0, 5, 9)
        self.assertEqual(gui.format_when(when), 'Nov 27, 2026 12:05 AM')
        self.assertEqual(gui.format_when(when.replace(hour=13)), 'Nov 27, 2026 1:05 PM')
        self.assertEqual(gui.format_last_run(None), 'Unavailable')
        self.assertEqual(gui.format_last_run({'when': None, 'result': 0x41303}), 'Never')
        self.assertEqual(gui.format_last_run({'when': when, 'result': 0}), 'Nov 27, 2026 12:05 AM')
        self.assertEqual(gui.format_last_run({'when': when, 'result': 0x80070005}), 'Nov 27, 2026 12:05 AM (failed)')
        self.assertEqual(gui.format_last_run({'when': when, 'result': 0x41301}), 'Nov 27, 2026 12:05 AM (running)')

    def test_buttons_are_plain_and_logo_ships(self):
        app = self.desktop()
        style = gui.ttk.Style(app)
        self.assertEqual(str(style.lookup('TButton', 'relief')), 'flat')
        self.assertFalse(style.layout('TButton') and any('face' in str(part) for part in style.layout('TButton')))
        assets = Path(gui.__file__).parent / 'assets'
        self.assertTrue((assets / 'app.ico').read_bytes().startswith(b'\x00\x00\x01\x00'))
        for name in ('tundra-logo.png', 'tundra-logo-header.png'):
            self.assertTrue((assets / name).is_file(), name)
        self.assertFalse((assets / 'fox-icon.png').exists())

    def test_license_link_opens_full_text(self):
        app = self.desktop()
        self.assertEqual(app.license_link['text'], 'License')
        for _ in range(2):
            app.license_link.invoke()
            app.update()
        windows = [child for child in app.winfo_children() if isinstance(child, gui.tk.Toplevel)]
        self.assertEqual(len(windows), 1)
        text = self.find_text(windows[0]).get('1.0', 'end')
        for clause in ('Commons Clause', 'Sell', 'You may not sell', 'signed written agreement', 'WITHOUT WARRANTY OF ANY KIND', 'BE LIABLE FOR ANY', 'Alexander Preskovsky'):
            self.assertIn(clause, text)
        app.set_theme('dark')
        app.license_link.invoke()
        app.update()
        self.assertTrue(app.license_window.winfo_exists())

    def find_text(self, widget):
        if isinstance(widget, gui.tk.Text):
            return widget
        for child in widget.winfo_children():
            found = self.find_text(child)
            if found is not None:
                return found

    def test_footer_and_schedule_buttons_stay_visible(self):
        app = self.desktop()
        for size in ('1080x780', '1040x660'):
            app.geometry(size)
            for tab in (app.overview_canvas, app.schedule_canvas, app.settings_tab, app.keyboard_tab, app.about_canvas):
                app.tabs.select(tab)
                app.update()
                bottom = app.winfo_rooty() + app.winfo_height()
                self.assertTrue(app.license_link.winfo_ismapped(), (size, str(tab)))
                self.assertLessEqual(app.license_link.winfo_rooty() + app.license_link.winfo_height(), bottom, (size, str(tab)))
                self.assertGreaterEqual(app.license_link.winfo_height(), 15, (size, str(tab)))
        app.geometry('1080x780')
        app.tabs.select(app.schedule_canvas)
        app.update()
        viewport_bottom = app.schedule_canvas.winfo_rooty() + app.schedule_canvas.winfo_height()
        buttons = [b for b in self.buttons(app.schedule_tab)]
        self.assertGreaterEqual(len(buttons), 6)
        for button in buttons:
            self.assertTrue(button.winfo_ismapped(), button['text'])
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), viewport_bottom, button['text'])
        self.assertEqual(app.schedule_canvas.bbox('all')[3] <= app.schedule_canvas.winfo_height(), True)

    def test_license_text_fallback(self):
        with patch.object(gui.Path, 'read_text', side_effect=OSError):
            self.assertIn('LICENSE file', gui.license_text())

    def test_header_title_is_centered_and_label_sits_under_status(self):
        app = self.desktop()
        self.assertEqual(gui.APP_NAME, 'Arctic Foxcast')
        self.assertEqual(app.title(), 'Arctic Foxcast | Chilkey ND104')
        pill = app.connection_dot.master
        for size in ('1080x780', '1040x660', '1400x780'):
            app.geometry(size)
            app.update()
            header = app.winfo_children()[0]
            title = next(i for i in header.find_all() if header.type(i) == 'image' and header.itemcget(i, 'image') == str(app.title_art))
            label = next(i for i in header.find_all() if header.type(i) == 'text')
            title_x, title_half = header.coords(title)[0], app.title_art.width() / 2
            pill_left = pill.winfo_rootx() - header.winfo_rootx()
            self.assertAlmostEqual(title_x, header.winfo_width() / 2, delta=1, msg=size)
            self.assertEqual(header.itemcget(label, 'text'), 'ND104  /  DESKTOP')
            self.assertAlmostEqual(header.coords(label)[0], pill_left + pill.winfo_width() / 2, delta=2, msg=size)
            self.assertGreater(header.coords(label)[1], pill.winfo_rooty() - header.winfo_rooty() + pill.winfo_height(), size)
            self.assertLess(title_x + title_half, pill_left - 8, size)
            self.assertGreater(title_x - title_half, 22 + app.wordmark.width(), size)

    def test_footer_shows_legal_disclaimer_and_links(self):
        app = self.desktop()
        app.update()
        labels = []
        def walk(widget):
            for child in widget.winfo_children():
                if child.winfo_class() in ('TLabel', 'Label'):
                    labels.append(child)
                walk(child)
        walk(app)
        notice = next(label for label in labels if 'not affiliated' in str(label['text']))
        for phrase in ('independent app', 'Chilkey', 'WeatherAPI.com', 'without warranty or liability'):
            self.assertIn(phrase, notice['text'])
        window_right = app.winfo_rootx() + app.winfo_width()
        for widget in (notice, app.error_log_link, app.license_link):
            self.assertTrue(widget.winfo_ismapped())
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(), window_right)
        self.assertLess(notice.winfo_rootx() + notice.winfo_width(), app.error_log_link.winfo_rootx())

    def test_all_timestamps_follow_the_clock_setting(self):
        app = self.desktop()
        when = datetime(2026, 11, 27, 13, 5, 9)
        weather = dict(location='Test', condition='Sunny', condition_code=1000, temp_c=20, feelslike_c=20, max_temp_c=22, min_temp_c=10,
                       humidity=40, wind_mph=3, wind_dir='N', gust_mph=5, precip_in=0, pressure_in=30, vis_miles=10, cloud=0, uv=5,
                       chance_of_rain=0, last_updated='2026-11-27 13:00', is_day=True)
        app.show_weather(weather)
        app.last_clock_sync = when
        app.last_manual_update = when
        item = app.task_list.insert('', 'end', values=('ND104 Weather Sync', 'every 1 hour', '', 'Enabled'))
        app.task_items = {'ND104 Weather Sync': item}
        app.show_last_runs({'ND104 Weather Sync': {'when': when, 'result': 1}})
        expectations = {
            '12': ('1:00 PM', '1:05 PM', '1:05 PM', '1:05 PM (failed)'),
            'both': ('1:00 PM', '1:05 PM', '1:05 PM', '1:05 PM (failed)'),
            '24': ('13:00', '13:05', '13:05', '13:05 (failed)'),
        }
        for setting, (observed, synced, last, run) in expectations.items():
            app.time_format.set(setting)
            with patch.object(core, 'last_logged_update', return_value=None):
                app.save_time_format()
            self.assertEqual(app.weather_updated.get(), f'Weather observed Nov 27, 2026 {observed}', setting)
            self.assertEqual(app.last_time_sync.get(), f'Keyboard clock synced Nov 27, 2026 {synced}', setting)
            self.assertEqual(app.last_update.get(), f'Last update: Nov 27, 2026 {last}', setting)
            self.assertEqual(app.task_list.set(item, 'last_run'), f'Nov 27, 2026 {run}', setting)
            for text in (app.weather_updated.get(), app.last_time_sync.get(), app.last_update.get(), app.task_list.set(item, 'last_run')):
                self.assertNotRegex(text, r'\d{4}-\d{2}-\d{2}|:\d{2}:\d{2}', setting)
        app.weather_observed = 'unparseable'
        app.render_times()
        self.assertEqual(app.weather_updated.get(), 'Weather observed unparseable')

    def test_error_log_redacts_rotates_and_is_viewable(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(core, 'CONFIG_DIR', directory))
        self.enterContext(patch.object(core, 'ERROR_LOG_PATH', directory / 'errors.log'))
        self.assertEqual(core.read_error_log(), '')
        core.log_error('scheduled-weather', RuntimeError('GET https://api.weatherapi.com/v1/forecast.json?key=SECRETKEY123&q=Katy failed'),
                       details='Operation: test')
        try:
            {}['missing']
        except KeyError as error:
            core.log_error('app', error, with_traceback=True)
        text = core.read_error_log()
        self.assertNotIn('SECRETKEY123', text)
        self.assertIn('key=***', text)
        self.assertRegex(text, r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2} ERROR \[scheduled-weather\]')
        self.assertIn('Operation: test', text)
        self.assertIn('KeyError', text)
        self.assertIn('Traceback', text)
        with patch.object(core, 'ERROR_LOG_LIMIT', 10):
            core.log_error('app', 'after rotation')
        self.assertTrue((directory / 'errors.log.1').exists())
        self.assertIn('after rotation', core.read_error_log())
        self.assertNotIn('SECRETKEY123', (directory / 'errors.log.1').read_text())
        app = self.desktop()
        app.error_log_link.invoke()
        app.update()
        self.assertIn('after rotation', app.find_text(app.error_log_window).get('1.0', 'end'))
        self.assertEqual(len([w for w in app.winfo_children() if isinstance(w, gui.tk.Toplevel)]), 1)

    def test_failures_and_connection_changes_are_logged(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(core, 'CONFIG_DIR', directory))
        self.enterContext(patch.object(core, 'ERROR_LOG_PATH', directory / 'errors.log'))
        app = self.desktop()
        device = dict(version=1, usage_page=0xff60, usage=0x61, input_report_bytes=65, output_report_bytes=65, feature_report_bytes=0, path='test')
        missing = core.DeviceNotFoundError('ND104 screen interface 0xff60:0x0061 was not found', 'No USB device 5542:0001 is visible to Windows.')
        for outcome in (missing, missing, device, device, missing):
            patched = patch.object(core, 'select_screen_interface', side_effect=outcome) if isinstance(outcome, Exception) else patch.object(core, 'select_screen_interface', return_value=outcome)
            with patched:
                app.refresh_keyboard()
        text = core.read_error_log()
        self.assertEqual(text.count('WARN [app] ND104 not connected'), 2)
        self.assertEqual(text.count('INFO [app] ND104 reconnected'), 1)
        self.assertIn('No USB device 5542:0001 is visible to Windows.', text)
        self.assertIn('No USB device 5542:0001', app.keyboard_info.get('1.0', 'end'))
        app.report_callback_exception(ValueError, ValueError('boom'), None)
        app.update()
        self.assertIn('ERROR [app-ui] boom', core.read_error_log())
        self.assertIn('error log', app.error_text.get())

    def test_device_not_found_explains_why(self):
        with patch.object(core, 'detect_nd104', return_value=[]):
            with self.assertRaises(core.DeviceNotFoundError) as caught:
                core.select_screen_interface()
        self.assertIn('asleep, unplugged', caught.exception.details)
        def blocked(problems=None):
            problems.append('could not open an ND104 interface (Windows error 5)')
            return []
        with patch.object(core, 'detect_nd104', side_effect=blocked):
            with self.assertRaises(core.DeviceNotFoundError) as caught:
                core.select_screen_interface()
        self.assertIn('Another program', caught.exception.details)
        other = dict(usage_page=0x0001, usage=0x0006)
        with patch.object(core, 'detect_nd104', return_value=[other]):
            with self.assertRaises(core.DeviceNotFoundError) as caught:
                core.select_screen_interface()
        self.assertIn('0x0001:0x0006', caught.exception.details)

    def test_scheduled_failures_reach_the_error_log(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(core, 'CONFIG_DIR', directory))
        self.enterContext(patch.object(core, 'ERROR_LOG_PATH', directory / 'errors.log'))
        self.enterContext(patch.object(core, 'LOG_PATH', directory / 'scheduled.log'))
        self.enterContext(patch.object(core, 'hide_console'))
        for exception, expected in ((core.DeviceNotFoundError('not found', 'asleep'), 'asleep'), (ValueError('unexpected'), 'Traceback')):
            with patch.object(sys, 'argv', ['x', '--scheduled-weather']), patch.object(core, 'run_command', side_effect=exception):
                self.assertEqual(core.main(), 1)
            self.assertIn(expected, core.read_error_log())
        self.assertIn('[scheduled-weather]', core.read_error_log())
        self.assertIn('Error:', (directory / 'scheduled.log').read_text())

    def test_license_files_keep_required_notices(self):
        root = Path(gui.__file__).parent.parent
        license_text = (root / 'LICENSE').read_text(encoding='utf-8')
        notices = (root / 'THIRD_PARTY_NOTICES.txt').read_text(encoding='utf-8')
        self.assertTrue(license_text.startswith('"Commons Clause" License Condition v1.0'))
        for phrase in ('Licensor: Alexander Preskovsky', 'signed\nwritten agreement', 'Copyright (c) 2026 Alexander Preskovsky', 'THIRD_PARTY_NOTICES.txt'):
            self.assertIn(phrase, license_text)
        self.assertIn('sell copies', notices)
        for component in ('WeatherAPI.com', 'Chilkey', 'Audiowide', 'Python Software Foundation', 'Tcl/Tk', 'tzdata', 'PyInstaller'):
            self.assertIn(component, notices)

    def test_license_window_has_no_external_link_button(self):
        app = self.desktop()
        app.show_license()
        app.update()
        labels = []
        def walk(widget):
            for child in widget.winfo_children():
                if child.winfo_class() == 'TButton':
                    labels.append(child['text'])
                walk(child)
        walk(app.license_window)
        self.assertEqual(labels, ['Close'])

    def test_about_tab_lists_version_and_links(self):
        app = self.desktop()
        self.assertEqual(app.tabs.tab(app.about_canvas, 'text'), 'About')
        self.assertIn(f'Version {gui.APP_VERSION}', app.version_label['text'])
        self.assertIn(gui.BUILD_DATE, app.version_label['text'])
        self.assertEqual([b['text'] for b in (app.readme_button, app.about_license_button, app.notices_button, app.about_error_button)],
                         ['Read me', 'License (MIT + Commons Clause)', 'Third-party notices', 'Error log'])
        app.readme_button.invoke()
        app.notices_button.invoke()
        app.about_license_button.invoke()
        app.update()
        readme = app.find_text(app.readme_window).get('1.0', 'end')
        self.assertIn('Arctic Foxcast', readme)
        self.assertNotIn('![', readme)
        self.assertNotIn('|---', readme)
        self.assertIn('Third-party notices', app.find_text(app.notices_window).get('1.0', 'end'))
        self.assertIn('Commons Clause', app.find_text(app.license_window).get('1.0', 'end'))
        with patch.object(app, 'clipboard_clear'), patch.object(app, 'clipboard_append') as append:
            app.copy_about_details()
        copied = append.call_args.args[0]
        self.assertIn(f'Arctic Foxcast {gui.APP_VERSION}', copied)
        self.assertIn('Settings and logs:', copied)
        self.assertNotIn('api_key', copied.lower())

    def test_markdown_renderer_handles_images_tables_and_code(self):
        app = self.desktop()
        text = gui.tk.Text(app)
        gui.render_markdown(text, '# Title\n![Dashboard screenshot](docs/x.png)\n| A | B |\n|---|---|\n| one | two |\n> note\n```\ncode line\n```\n- item with `code` and [link](http://x)')
        shown = text.get('1.0', 'end')
        for expected in ('Title', '[Image: Dashboard screenshot]', 'A    B', 'one    two', 'note', 'code line', '\u2022 item with code and link'):
            self.assertIn(expected, shown)
        for unwanted in ('|---', '![', '```', '(http'):
            self.assertNotIn(unwanted, shown)

    def test_clear_error_log_asks_first_and_keeps_a_record(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(core, 'CONFIG_DIR', directory))
        self.enterContext(patch.object(core, 'ERROR_LOG_PATH', directory / 'errors.log'))
        core.log_error('app', 'first failure')
        (directory / 'errors.log.1').write_text('old archived failure\n')
        app = self.desktop()
        app.error_log_link.invoke()
        app.update()
        clear = next(b for b in self.buttons(app.error_log_window) if b['text'] == 'Clear log')
        with patch.object(gui.messagebox, 'askyesno', return_value=False) as ask:
            clear.invoke()
        ask.assert_called_once()
        self.assertIn('first failure', core.read_error_log())
        self.assertTrue((directory / 'errors.log.1').exists())
        with patch.object(gui.messagebox, 'askyesno', return_value=True):
            clear.invoke()
        text = core.read_error_log()
        self.assertNotIn('first failure', text)
        self.assertFalse((directory / 'errors.log.1').exists())
        self.assertIn('Error log cleared by the user', text)
        self.assertEqual(text.count('\n'), 0)
        self.assertIn('Error log cleared by the user', app.find_text(app.error_log_window).get('1.0', 'end'))

    def buttons(self, widget):
        found = []
        for child in widget.winfo_children():
            if child.winfo_class() == 'TButton':
                found.append(child)
            found.extend(self.buttons(child))
        return found

    def test_activity_log_rotates_and_last_update_survives(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(core, 'CONFIG_DIR', directory))
        self.enterContext(patch.object(core, 'LOG_PATH', directory / 'scheduled.log'))
        core.append_log('Updated Test weather (50.0 F, Sunny)')
        with patch.object(core, 'ERROR_LOG_LIMIT', 10):
            core.append_log('Error: something unrelated')
        self.assertTrue((directory / 'scheduled.log.1').exists())
        self.assertIsNotNone(core.last_logged_update())
        self.assertEqual(core.last_logged_update().date(), datetime.now().date())

    def test_weather_card_credits_weatherapi_and_warns(self):
        app = self.desktop()
        labels = []
        def walk(widget):
            for child in widget.winfo_children():
                if child.winfo_class() == 'TLabel':
                    labels.append(str(child['text']))
                walk(child)
        walk(app.weather_panel)
        notice = next(text for text in labels if 'WeatherAPI.com' in text)
        self.assertIn('safety', notice)
        privacy = ' '.join(gui.PRIVACY_NOTES)
        for phrase in ('No accounts', 'stay on this PC', 'HTTPS', 'WeatherAPI.com'):
            self.assertIn(phrase, privacy)

    def test_second_instance_message(self):
        @contextmanager
        def held(*args):
            yield False
        with patch.object(sys, 'argv', ['arctic-foxcast']), patch.object(gui, 'desktop_instance', held), \
                patch.object(gui, 'notify_already_open') as notify, patch.object(gui, 'ND104Manager') as manager:
            self.assertEqual(gui.main(), 0)
        notify.assert_called_once()
        manager.assert_not_called()

    def test_masking_and_dpapi(self):
        marker = 'dummy-test-only-canary'
        core.save_settings(marker, 'Test')
        self.assertNotIn(marker, core.CONFIG_PATH.read_text())
        app = self.desktop()
        self.assertEqual(app.api_key.get(), marker)
        self.assertEqual(str(app.key_entry['show']), '*')
        app.toggle_api_key()
        self.assertEqual(str(app.key_entry['show']), '')
        app.set_theme('dark')
        self.assertEqual(str(app.key_entry['show']), '*')
        self.assertNotIn(marker, gui.UI_SETTINGS_PATH.read_text())

    def test_provider_failures(self):
        marker = 'dummy-test-only-canary'
        for failure in (core.HTTPError(marker, 401, marker, {}, io.BytesIO(marker.encode())), core.URLError(marker), TimeoutError(marker)):
            with patch.object(core, 'urlopen', side_effect=failure), self.assertRaises(RuntimeError) as caught:
                core.get_weather(marker, 'Test')
            self.assertNotIn(marker, str(caught.exception))

    def test_scheduler_boundaries(self):
        with patch.object(core.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'Access denied')) as run:
            for interval in (0, 24):
                with self.assertRaises(RuntimeError):
                    core.register_hourly_task('weather', interval)
            run.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, 'Access denied'):
                core.register_hourly_task('weather', 23)
            args = run.call_args.args[0]
            self.assertEqual(args[args.index('/TR') + 1], f'"{Path(sys.executable).resolve()}" --scheduled-weather')

    def test_process_lock(self):
        name = 'Local\\FoxcastTest.' + uuid4().hex
        code = f'from nd104_weather_gui import desktop_instance\nwith desktop_instance({name!r}) as first: print(int(first))'
        def launch():
            return subprocess.check_output([sys.executable, '-c', code], cwd=Path(__file__).parent, text=True, timeout=10).strip()
        with gui.desktop_instance(name):
            self.assertEqual(launch(), '0')
        self.assertEqual(launch(), '1')

    def test_performance(self):
        start = perf_counter()
        app = self.desktop()
        app.update_idletasks()
        startup = perf_counter() - start
        app.last_weather = dict(temp_c=10, feelslike_c=9, min_temp_c=6, max_temp_c=16)
        start = perf_counter()
        for _ in range(1000):
            app.render_temperatures()
        elapsed = perf_counter() - start
        print(f'Isolated Tk layout: {startup:.3f}s; 1000 temperature renders: {elapsed:.3f}s')
        self.assertLess(elapsed, 2)

    def test_text_contrast(self):
        def luminance(color):
            values = [int(color[start:start + 2], 16) / 255 for start in (1, 3, 5)]
            linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values]
            return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
        for colors in gui.THEMES.values():
            for fore, back in [('ink','panel'), ('ink','bg'), ('muted','panel'), ('accent_fg','accent'), ('accent_fg','accent_dark')]:
                low, high = sorted((luminance(colors[fore]), luminance(colors[back])))
                self.assertGreaterEqual((high + .05) / (low + .05), 4.5)


if __name__ == '__main__':
    unittest.main(verbosity=2)