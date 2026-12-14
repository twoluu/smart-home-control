"""Мій дім: a Smart Life control panel for Windows.

Runs the panel in its own window with an icon in the system tray. Closing the
window hides it; "Вийти" in the tray menu quits.

  python -m app.main            window + tray
  python -m app.main --browser  open the panel in the default browser instead
"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import webbrowser

from .server import Controller, start_server
from .tuya_client import data_dir

APP_NAME = "Мій дім"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "SmartHomeControl"


# ---- start with Windows (HKCU Run key) ----
def autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_VALUE)
            return True
    except OSError:
        return False


def set_autostart(on: bool):
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}" --hidden'
            else:
                cmd = f'"{sys.executable}" -m app.main --hidden'
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except OSError:
                pass


def tray_image():
    from PIL import Image, ImageDraw
    s = 64
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, s - 2, s - 2), 14, fill=(255, 176, 32, 255))
    d.polygon([(32, 12), (54, 32), (10, 32)], fill=(30, 30, 36, 255))
    d.rectangle((16, 31, 48, 52), fill=(30, 30, 36, 255))
    d.rectangle((28, 38, 36, 52), fill=(255, 176, 32, 255))
    return img


def run_gui(ctl: Controller, url: str, hidden: bool):
    import pystray
    import webview

    state = {"quitting": False}
    window = webview.create_window(APP_NAME, url, width=1120, height=780, min_size=(420, 560),
                                   background_color="#111215", hidden=hidden)

    def on_closing():
        if state["quitting"]:
            return True
        window.hide()
        return False

    window.events.closing += on_closing

    def show(_icon=None, _item=None):
        window.show()
        window.restore()

    def quit_app(icon, _item):
        state["quitting"] = True
        icon.stop()
        window.destroy()

    def scene_items():
        try:
            scenes = ctl.scenes()
        except Exception:
            scenes = []
        if not scenes:
            return [pystray.MenuItem("Немає сцен", None, enabled=False)]
        return [pystray.MenuItem(s["name"], (lambda s: lambda *_: ctl.run_scene(s["home_id"], s["id"]))(s))
                for s in scenes]

    menu = pystray.Menu(
        pystray.MenuItem("Відкрити", show, default=True),
        pystray.MenuItem("Сцени", pystray.Menu(scene_items)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Запускати разом з Windows", lambda *_: set_autostart(not autostart_enabled()),
                         checked=lambda _i: autostart_enabled(), visible=sys.platform == "win32"),
        pystray.MenuItem("Вийти", quit_app),
    )
    icon = pystray.Icon("SmartHomeControl", tray_image(), APP_NAME, menu)
    threading.Thread(target=icon.run, daemon=True).start()
    webview.start(private_mode=False, storage_path=str(data_dir() / "webview"))


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME)
    p.add_argument("--browser", action="store_true", help="відкрити панель у браузері замість вікна")
    p.add_argument("--hidden", action="store_true", help="стартувати згорнутим у трей")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--no-open", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--selftest", metavar="FILE", help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    if args.selftest:  # used by the build: checks that the packaged app has everything it needs
        import traceback
        try:
            import pystray, webview, segno, tuya_sharing  # noqa: F401
            from .server import web_dir
            tray_image()
            result = "ok" if (web_dir() / "index.html").is_file() else "web files missing"
        except BaseException:
            result = traceback.format_exc()
        with open(args.selftest, "w", encoding="utf-8") as f:
            f.write(result)
        return

    logging.basicConfig(filename=str(data_dir() / "events.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    ctl = Controller()
    srv, url = start_server(ctl, args.port)

    if args.browser or args.no_open:
        print(url, flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
    else:
        run_gui(ctl, url, args.hidden)
    srv.shutdown()


if __name__ == "__main__":
    main()
