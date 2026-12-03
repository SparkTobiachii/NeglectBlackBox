"""vrcn_host.main - the program. `python -m vrcn_host.main <mode>` / `Nebula.exe <mode>` (Nebula = VRCN up to host 1.3.4):

  run                 what autostart runs (window hidden in the tray when a tray exists)
  show                run, and show the window (when Nebula already runs: ask that copy to show its window)
  selftest            headless (offscreen): identity, theme (QSS of every built-in theme), shell, database, package store, worker; writes selftest.txt;
                      exit 0 = ok. No network.
  pkg-selftest <zip> [--unsigned]  import every module of a package zip inside this runtime (offscreen); lists what fails. The safety belt of the
                      package workflow (signature checked against PKG_PUBKEY; --unsigned skips it for local test zips).
  wipe                remove stage 2 (package folder, Neglect database, caches) and exit
  --no-pkg            with run / show: stage 1 only, the package is neither fetched nor loaded

Lifecycle (run / show): single instance -> paths.migrate_from_vrcn (host 2.0.0: copy %APPDATA%\\VRCN once) -> paths.migrate_from_blackbox
-> paths.cleanup_old_program -> identity (create + register + Discord link on the first start) -> worker thread
-> window + tray + hotkey -> hello loop every 300 s (HELLO_EVERY): `pending` -> status page only; `approved` + `package` -> package.ensure + load (a
package that arrives while another is loaded relaunches the program); `403 revoked / not staff` or `package: null` -> package.wipe + relaunch in stage 1.
Updates of the host come from hello's `latest_host` (updater.apply_update ends the process when the installer starts)."""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import subprocess
import sys
import time
import traceback
import webbrowser
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

HELLO_EVERY = 300.0


def _parser_path() -> None:
    """`blackbox_parse` (neglect/blackbox_parse.py, public) is bundled by the host for the recorder package; from the repository it sits in neglect/."""
    if getattr(sys, "frozen", False):
        return
    for cand in (Path(__file__).resolve().parents[3] / "neglect", Path(__file__).resolve().parents[2] / "neglect"):
        if (cand / "blackbox_parse.py").is_file() and str(cand) not in sys.path:
            sys.path.append(str(cand))
            return


_parser_path()
HELLO_RETRY = 60.0


def _exists(path) -> bool:
    return Path(path).exists()
log = logging.getLogger("vrcn")


def _setup_logging(paths) -> None:
    paths.logs.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(paths.log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers = [handler]
    if not getattr(sys, "frozen", False):
        root.addHandler(logging.StreamHandler())


def assets_dir() -> Path:
    """The bundled assets. In the frozen exe this file is the ENTRY script (next to Nebula.exe), while the datas live under `_internal`
    (`sys._MEIPASS`), so the folder is taken from there."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "vrcn_host" / "assets"
    return Path(__file__).resolve().parent / "assets"


def program_argv(mode: str = "run", extra: tuple[str, ...] = ()) -> list[str]:
    """How to start this program again (the exe, or the interpreter + module)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, mode, *extra]
    return [sys.executable, "-m", "vrcn_host.main", mode, *extra]


# ================================================================ the host
class Host:
    """Owns everything of one program run; `Host.start()` after the QApplication exists."""

    def __init__(self, app, paths, identity, no_pkg: bool = False, show: bool = False, open_browser: Callable[[str], Any] = webbrowser.open):
        from vrcn_host.botclient import BotClient
        from vrcn_host.contracts import AppContext, Bus
        from vrcn_host.db import LocalDb
        from vrcn_host.settings import JsonSettings
        from vrcn_host.theme import Theme
        from vrcn_host.ui.status_page import HostState
        from vrcn_host.version import HOST_VERSION
        from vrcn_host.worker import AsyncWorker, UiInvoker

        self.app, self.paths, self.identity, self.no_pkg, self.show_first = app, paths, identity, no_pkg, show
        self.open_browser = open_browser
        self.settings = JsonSettings(paths.settings_file, {"host.hotkey": "ctrl+shift+n"})
        from vrcn_host.ui.nav_layout import reset_mode_once

        if reset_mode_once(self.settings):  # host 2.0.2: the icon rail is the default sidebar again (once; a later choice stays)
            log.info("sidebar mode reset to the icon rail (host 2.0.2)")
        self.theme = Theme().load(self.settings)  # theme.mode / base / overrides / custom_qss BEFORE the first apply
        self.bus = Bus()
        self.worker = AsyncWorker()
        self.invoker = UiInvoker()
        self.db = LocalDb(paths.personal_db, paths.neglect_db, open_neglect=False)
        self.bot = BotClient(identity)
        self.state = HostState(device_id=identity.device_id, server=self.bot.base_url, link_url=self.bot.link_url(), no_pkg=no_pkg)
        self.ctx = AppContext(host_version=HOST_VERSION, pkg_version="", paths=paths, settings=self.settings,
                              theme=self.theme, bus=self.bus, bot=self.bot, rights={}, me={}, db=self.db, run=self.worker.submit, call_ui=self.invoker.call_ui)
        self.window = None
        self.tray = None
        self.hotkey = None
        self.watch = None
        self.single: Any = None
        self.loaded_version = ""
        self.opened_link = False
        self.pkg_error = ""
        self._hello_task = None
        self._quitting = False

    # -- start / stop
    def start(self) -> None:
        from vrcn_host.hotkey import GlobalHotkey
        from vrcn_host.tray import Tray
        from vrcn_host.ui.shell import MainWindow
        from vrcn_host.ui.status_page import StatusPage
        from vrcn_host.vrchat import VrChatWatch

        self.theme.apply(self.app, self.bus)  # palette + stylesheet + repolish; theme changes go through Theme.apply (which emits theme_changed)
        self.worker.start_and_wait()
        logo = str(assets_dir() / "logo.png")
        self.status_page = StatusPage(self.state, self.bus, self.paths.log_file, on_check=self.check_now, open_url=self.open_browser)
        self.window = MainWindow(self.ctx, self.status_page, logo)
        self.window.open_page("status")
        self.tray = Tray(self.ctx, str(assets_dir() / "logo.ico"), self.toggle_window, self.quit, self.window)
        self.window.hide_on_close = self.tray.available
        self.hotkey = GlobalHotkey(str(self.settings.get("host.hotkey", "ctrl+shift+n")), self.toggle_window)
        self.hotkey.start()
        self.settings.on_change("host.hotkey", self._hotkey_changed)
        self.watch = VrChatWatch(self.bus)
        self.worker.submit(self.watch.run())
        if self.show_first or not self.tray.available:
            self.window.show_and_raise()
        self.app.aboutToQuit.connect(self.shutdown)
        self._hello_task = self.worker.submit(self.hello_loop())

    def shutdown(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        try:
            if self.watch:
                self.worker.call_soon(self.watch.stop)
            if self.hotkey:
                self.hotkey.stop()
            if self.tray:
                self.tray.hide()
            self.worker.submit(self.bot.close())
            self.worker.stop()
            self.settings.save()
            self.db.close()
            if self.single:
                self.single.release()
        except Exception:
            log.warning("shutdown problem", exc_info=True)

    def quit(self) -> None:
        if self.window:
            self.window.hide_on_close = False
        self.app.quit()

    def _hotkey_changed(self, _key: str, value: Any) -> None:
        if self.hotkey is not None:
            self.hotkey.restart(str(value))

    def toggle_window(self) -> None:
        if self.window:
            self.window.toggle_visible()

    def relaunch(self, *extra: str) -> None:
        """Start a fresh copy (after a wipe or a package change) and end this one."""
        from vrcn_host.updater import fresh_env

        log.info("relaunching %s", " ".join(extra) or "")
        try:
            if self.single:
                self.single.release()
            subprocess.Popen(program_argv("show" if self.window and self.window.isVisible() else "run", extra), env=fresh_env(), close_fds=True)
        except OSError:
            log.warning("relaunch failed", exc_info=True)
        self.quit()

    # -- hello
    def check_now(self) -> None:
        self.state.update = "checking"
        self.status_page.refresh()
        self.worker.submit(self.hello_once(manual=True))

    async def hello_loop(self) -> None:
        if not self.identity.ready:
            return
        while True:
            try:
                ok = await self.hello_once()
            except Exception:
                log.warning("hello loop error", exc_info=True)
                ok = False
            await asyncio.sleep(HELLO_EVERY if ok else HELLO_RETRY)

    async def hello_once(self, manual: bool = False) -> bool:
        from vrcn_host import package, updater
        from vrcn_host.contracts import BotError

        s = self.state
        stage = 2 if self.loaded_version else 1
        try:
            answer = await self.bot.hello(pkg_version=self.loaded_version, stage=stage, vrchat=self.watch.running if self.watch else None, pkg_error=self.pkg_error)
        except BotError as e:
            if e.status == 401 and "unknown device" in e.text:
                await self.register_device()
                self._set(bot="pending", status="pending", linked=False, error="", update="")
                return False
            if e.status == 403:
                revoked = "revoked" in e.text or "not on the staff" in e.text
                self._set(bot="revoked" if revoked else "error", status="revoked" if revoked else s.status, error=e.text, update="")
                if revoked and (self.loaded_version or package.installed_version(self.paths.pkg_dir)):
                    await self.wipe_and_relaunch()
                return False
            self._set(bot="offline" if e.status == 0 else "error", error=e.text, update="")
            return False
        except Exception as e:
            self._set(bot="offline", error=f"{type(e).__name__}", update="")
            return False
        status = str(answer.get("status") or "")
        me, rights = dict(answer.get("me") or {}), {str(k): int(v) for k, v in dict(answer.get("rights") or {}).items() if isinstance(v, int | float)}
        linked = bool(answer.get("linked"))
        self._set(bot="ok" if status == "approved" else "pending", status=status, linked=linked, me=me, rights=rights, last_hello=time.time(), error="",
                  latest_host=answer.get("latest_host"))
        if rights != self.ctx.rights or me != self.ctx.me:
            self.ctx.rights, self.ctx.me = rights, me
            self.bus.rights_changed.emit(dict(rights))
        if not linked and not self.opened_link:
            self.opened_link = True
            self.open_browser(self.bot.link_url())
        latest = answer.get("latest_host") or {}
        if updater.update_wanted(latest):
            self._set(update=f"installing {latest.get('version')}")
            if await updater.apply_update(latest, self.paths.updates, self.bot):
                return True
            self._set(update="the update could not be downloaded or did not pass the check")
        elif latest.get("version") and updater.version_tuple(str(latest["version"])) > updater.version_tuple(self.ctx.host_version):
            self._set(update=f"{latest['version']} exists but cannot be installed (not verified)")
        else:
            self._set(update="up to date")
        if not self.no_pkg:
            await self.handle_package(status, answer.get("package"))
        return True

    async def register_device(self) -> None:
        try:
            await self.bot.register(platform.node() or "PC")
            log.info("this PC was not known to the bot: registered it now")
            if not self.opened_link:
                self.opened_link = True
                self.open_browser(self.bot.link_url())
        except Exception as e:
            log.info("registering failed: %s", e)

    async def handle_package(self, status: str, pkg: Any) -> None:
        from vrcn_host import package

        pkg = pkg if isinstance(pkg, dict) and pkg else None
        if status != "approved" or pkg is None:
            if self.loaded_version or package.installed_version(self.paths.pkg_dir):
                await self.wipe_and_relaunch()
            elif _exists(self.paths.neglect_db):
                package.wipe(self.paths)
            return
        try:
            version = await package.ensure(self.bot, self.paths, pkg, self.bus)
        except package.PackageError as e:
            self.pkg_error = str(e)
            self._set(package="error", package_text=str(e))
            return
        self.pkg_error = ""
        if self.loaded_version and version != self.loaded_version:
            log.info("package %s arrived while %s is loaded: relaunch", version, self.loaded_version)
            self.invoker.call_ui(self.relaunch)
            return
        if not self.loaded_version and version:
            self.invoker.call_ui(lambda: self.load_package(version))

    def load_package(self, version: str) -> bool:
        """UI thread: import the package and register its modules; roll back on failure (the next hello reports `pkg_error`)."""
        from vrcn_host import package

        if self.loaded_version:
            return True
        try:
            _ = self.db.neglect  # opens the Neglect database for stage 2
            self._set(package="installing", package_version=version)
            package.load(self.ctx, self.paths.pkg_dir, version)
        except package.PackageError as e:
            self.pkg_error = str(e)
            self._set(package="error", package_text=str(e), stage=1)
            self.bus.package_state.emit("error", str(e))
            self.bus.alert.emit({"kind": "package", "level": "danger", "title": "Neglect package refused", "text": str(e)})
            return False
        self.loaded_version = version
        self.ctx.pkg_version = version
        self._start_package_services()
        self._set(package="loaded", package_version=version, package_text=f"{len(self.ctx.nav)} pages registered", stage=2)
        self.bus.package_state.emit("loaded", version)
        if self.window:
            self.window.rebuild()
            self.window.apply_theme()
            self.window.restore_page()
        if self.tray:
            self.tray.rebuild()
        return True

    def _start_package_services(self) -> None:
        """Modules with a module-level `start(app)` (the recorder's log tail + lookup layer) start right after the load."""
        import importlib

        for name in ("recorder",):
            try:
                mod = importlib.import_module(f"vrcn_pkg.{name}")
                start = getattr(mod, "start", None)
                if callable(start):
                    start(self.ctx)
            except Exception:
                log.warning("vrcn_pkg.%s start failed", name, exc_info=True)

    async def wipe_and_relaunch(self) -> None:
        from vrcn_host import package

        package.wipe(self.paths)
        self._set(package="wiped", package_version="", package_text="The Neglect package was removed from this PC.", stage=1)
        self.bus.package_state.emit("wiped", "")
        if self.loaded_version:
            self.invoker.call_ui(lambda: self.relaunch("--no-pkg"))

    def _set(self, **fields) -> None:
        for k, v in fields.items():
            setattr(self.state, k, v)
        self.invoker.call_ui(self._refresh_status)
        if "bot" in fields:
            self.bus.bot_status.emit(str(fields["bot"]))

    def _refresh_status(self) -> None:
        page = getattr(self, "status_page", None)
        if page is not None:
            page.refresh()
        if self.window:
            self.window.statusbar.say(self.state.bot_pill()[0] if self.state.bot != "ok" else "")


# ================================================================ modes
def selftest(paths, out=print) -> int:
    """Headless check of everything the build can check without a network or a Windows desktop. Writes selftest.txt into the data folder."""
    import tempfile

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="nebula-selftest-") as tmp:
        from vrcn_host import package
        from vrcn_host.paths import temp_paths

        tp = temp_paths(Path(tmp))
        try:
            from nacl.signing import SigningKey

            from vrcn_host.identity import Identity, device_id_of, protect, unprotect

            ident = Identity(tp.appdata)
            ident.create("https://example.invalid")
            key = ident.signing_key()
            key.verify_key.verify(key.sign(b"x").message, key.sign(b"x").signature)
            if ident.device_id != device_id_of(ident.pub) or unprotect(protect(b"abc")) != b"abc":
                problems.append("identity")
            del SigningKey
        except Exception as e:
            problems.append(f"identity ({type(e).__name__}: {e})")
        try:
            from vrcn_host.db import LocalDb

            db = LocalDb(tp.personal_db, tp.neglect_db)
            if db.personal.migrate("selftest", ["CREATE TABLE t (a INTEGER)"]) != 1 or db.neglect.write("INSERT INTO _meta VALUES ('k','v')") < 0:
                problems.append("database")
            db.close()
        except Exception as e:
            problems.append(f"database ({type(e).__name__}: {e})")
        try:
            zip_path, sha, pub = package.make_test_package(Path(tmp) / "pkg")
            manifest = package.verify(zip_path, sha, pub)
            package.install(zip_path, tp.pkg_dir, manifest)
            if package.installed_version(tp.pkg_dir) != manifest.version:
                problems.append("package install")
            package.rollback(tp.pkg_dir)
            package.wipe(tp)
            try:
                package.verify(zip_path, "0" * 64, pub)
                problems.append("package sha check")
            except package.PackageError:
                pass
        except Exception as e:
            problems.append(f"package ({type(e).__name__}: {e})")
        try:  # host 1.2.0 bundles pyopenvr + openvr_api.dll (SteamVR alert notifications of the package); the call works without SteamVR
            import openvr  # type: ignore[import-untyped]

            openvr.isRuntimeInstalled()
        except Exception as e:
            problems.append(f"openvr ({type(e).__name__}: {e})")
        try:
            from PySide6.QtCore import qInstallMessageHandler
            from PySide6.QtWidgets import QApplication

            from vrcn_host.contracts import AppContext, Bus
            from vrcn_host.settings import JsonSettings
            from vrcn_host.theme import Theme
            from vrcn_host.ui.shell import MainWindow
            from vrcn_host.ui.status_page import HostState, StatusPage
            from vrcn_host.version import HOST_VERSION
            from vrcn_host.worker import AsyncWorker, UiInvoker

            app = QApplication.instance() or QApplication([sys.argv[0]])
            warnings: list[str] = []
            qInstallMessageHandler(lambda _mode, _ctx, msg: warnings.append(msg))
            from vrcn_host.theme import THEMES

            for name in THEMES:  # every built-in theme renders a QSS Qt parses without a warning
                warnings.clear()
                app.setStyleSheet(Theme(base=name).qss())  # type: ignore[attr-defined]
                app.processEvents()
                bad = [w for w in warnings if "stylesheet" in w.lower() or "unknown property" in w.lower()]
                if bad:
                    problems.append(f"qss {name}: " + bad[0][:120])
            theme = Theme()
            theme.apply(app)
            for name in ("logo.png", "logo.ico", "wizard.bmp"):
                if not (assets_dir() / name).exists():
                    problems.append(f"asset {name}")
            worker = AsyncWorker()
            worker.start_and_wait()
            invoker = UiInvoker()
            bus = Bus()
            settings = JsonSettings(tp.settings_file)

            async def two():
                return 2

            if worker.submit(two()).result(5) != 2:
                problems.append("worker")

            class _Db:
                personal = neglect = None

            ctx = AppContext(HOST_VERSION, "", tp, settings, theme, bus, _Bot(), {}, {}, _Db(), worker.submit, invoker.call_ui)  # type: ignore[arg-type]
            state = HostState(device_id="selftest", server="https://example.invalid")
            win = MainWindow(ctx, StatusPage(state, bus, tp.log_file), str(assets_dir() / "logo.png"))
            win.show()
            bus.alert.emit({"kind": "test", "level": "info", "title": "selftest", "text": "ok"})
            bus.bot_status.emit("pending")
            app.processEvents()
            if win.page_keys() != ["status"] or not win.toasts.toasts:
                problems.append("shell")
            win.hide()
            worker.stop()
            qInstallMessageHandler(None)
            settings.set("x", 1)
            settings.save()
            if JsonSettings(tp.settings_file).get("x") != 1:
                problems.append("settings")
        except Exception as e:
            problems.append(f"shell ({type(e).__name__}: {e})")
            log.warning("selftest shell", exc_info=True)
    text = "selftest ok" if not problems else "selftest FAILED: " + ", ".join(problems)
    try:
        paths.appdata.mkdir(parents=True, exist_ok=True)
        (paths.appdata / "selftest.txt").write_text(text, "utf-8")
    except OSError:
        pass
    out(text)
    return 1 if problems else 0


class _Bot:
    """BotClient stand-in for the selftest (never called)."""

    device_id, base_url = "selftest", "https://example.invalid"

    async def call(self, method, path, json=None, params=None):
        return {}

    async def download(self, path, dest):
        return dest


def pkg_selftest(zip_path: Path, out=print, unsigned: bool = False) -> int:
    """`--unsigned` skips the signature check (local test zips signed with a throwaway key); the workflow never passes it."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from vrcn_host import package

    QApplication.instance() or QApplication([sys.argv[0]])
    return package.selftest_package(Path(zip_path), pubkey="" if unsigned else None, out=out)


def run(paths, mode: str, no_pkg: bool) -> int:
    from PySide6.QtWidgets import QApplication

    from vrcn_host.botclient import DEFAULT_SERVER
    from vrcn_host.identity import Identity
    from vrcn_host.paths import cleanup_old_program, migrate_from_blackbox, migrate_from_vrcn
    from vrcn_host.single import SingleInstance

    single = SingleInstance(paths.appdata)
    if not single.acquire():
        if mode == "show":
            single.ask_running_copy_to_show()
        return 0
    migrate_from_vrcn(paths)  # host 2.0.0 (VRCN -> Nebula): before the reader's take-over, VRCN's data is the newer one
    migrate_from_blackbox(paths)
    cleanup_old_program(paths)
    identity = Identity(paths.appdata)
    first = not identity.ready
    if first:
        identity.create(DEFAULT_SERVER)
    if sys.platform == "win32":
        os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("Nebula")
    app.setQuitOnLastWindowClosed(False)  # type: ignore[attr-defined]
    from vrcn_host.ui import list_style, wheel_guard

    wheel_guard.install(app)  # host 1.3.1: dropdowns / sliders / number fields take the wheel only with focus, otherwise the page scrolls
    list_style.install(app)  # host 1.3.1: one row look (hover / selection bands, separators, taller rows) for every list and table
    host = Host(app, paths, identity, no_pkg=no_pkg, show=mode == "show" or first)
    host.single = single
    host.start()
    if first:
        host.worker.submit(host.register_device())
    code = app.exec()
    single.release()
    return int(code)


def main(argv: list[str] | None = None) -> int:
    """A windowless program must never end in an error dialog nobody clicks: every failure goes to crash.txt / the log and an exit code."""
    from vrcn_host.paths import default_paths

    argv = list(sys.argv if argv is None else argv)
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = {a for a in argv[1:] if a.startswith("--")}
    mode = args[0] if args else "run"
    paths = default_paths()
    try:
        paths.ensure()
        _setup_logging(paths)
        if mode == "selftest":
            return selftest(paths)
        if mode == "pkg-selftest":
            rest = [a for a in args[1:] if a != "--unsigned"]
            if not rest:
                print("usage: pkg-selftest <package.vrcnpkg> [--unsigned]")
                return 2
            return pkg_selftest(Path(rest[0]), unsigned="--unsigned" in argv)
        if mode == "wipe":
            from vrcn_host import package

            package.wipe(paths)
            print("stage 2 wiped")
            return 0
        if mode not in ("run", "show"):
            print(__doc__)
            return 2
        return run(paths, mode, "--no-pkg" in flags)
    except SystemExit:
        raise
    except BaseException:
        try:
            (paths.appdata / "crash.txt").write_text(traceback.format_exc(), "utf-8")
        except OSError:
            pass
        log.error("crash", exc_info=True)
        return 3


if __name__ == "__main__":
    sys.exit(main())
