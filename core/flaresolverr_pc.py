# -*- coding: utf-8 -*-
# --------------------------------------------------------------------------------
# FlareSolverr su PC Windows: download (solo la prima volta) e avvio automatico
# --------------------------------------------------------------------------------
# Vale solo quando Kodi e FlareSolverr stanno sullo stesso PC. Con un indirizzo di
# un altro computer (macchina virtuale, NAS) qui non si fa nulla.

import json
import os
import platform
import shutil
import threading
import time
import zipfile

import xbmc
import xbmcgui

from platformcode import config, logger

try:
    from urllib.request import urlopen, Request
    from urllib.parse import urlparse
except ImportError:
    from urllib2 import urlopen, Request
    from urlparse import urlparse

TITLE = "FlareSolverr"
ASSET = "flaresolverr_windows_x64.zip"
API_LATEST = "https://api.github.com/repos/FlareSolverr/FlareSolverr/releases/latest"
DIRECT_URL = "https://github.com/FlareSolverr/FlareSolverr/releases/latest/download/" + ASSET
SIZE_TEXT = "circa 400 MB da scaricare, 850 MB sul disco"
START_TIMEOUT = 90
# proprieta della finestra Home: durano fino alla chiusura di Kodi, anche tra una ricerca e l'altra
PROP_DECLINED = "s4me_flaresolverr_declined"
PROP_CHOSEN = "s4me_flaresolverr_chosen"

_lock = threading.Lock()


def _use_app_instead():
    """Chi non vuole FlareSolverr usa S4Me Assistant su un telefono, una Fire Stick o un emulatore Android."""
    from core import s4me_assistant
    current = config.get_setting("s4me_remote_ip", default="127.0.0.1:8787") or "127.0.0.1:8787"
    address = xbmcgui.Dialog().input("Indirizzo mostrato da S4Me Assistant (IP:porta)", str(current))
    if not address:
        return False
    config.set_setting("s4me_remote_ip", address.strip())
    config.set_setting("s4me_cf_method", 0)
    ok, message = s4me_assistant._raw_test_connection()
    logger.info("S4Me: su questo PC si usa l'app, indirizzo %s, risponde: %s" % (address.strip(), ok))
    if ok:
        _notify("Uso S4Me Assistant su %s" % address.strip())
    else:
        xbmcgui.Dialog().ok("S4Me Assistant", "L'app non risponde su %s.\nAprila sul dispositivo e controlla "
                                              "l'indirizzo nelle impostazioni di S4Me." % address.strip())
    return True


def is_windows():
    return bool(xbmc.getCondVisibility("system.platform.windows"))


def _supported():
    return is_windows() and platform.machine().lower() in ("amd64", "x86_64")


def _default_dir():
    return os.path.join(config.get_data_path(), "flaresolverr")


def _base_dir():
    """Cartella scelta dall'utente nelle impostazioni, altrimenti quella dell'addon."""
    chosen = (config.get_setting("s4me_flaresolverr_dir", default="") or "").strip()
    if chosen:
        try:
            import xbmcvfs
            chosen = xbmcvfs.translatePath(chosen)
        except Exception:
            pass
        return os.path.join(chosen, "FlareSolverr")
    return _default_dir()


def choose_folder():
    """Fa scegliere dove salvare ed eseguire FlareSolverr. Ritorna False se l'utente annulla."""
    current = os.path.dirname(_base_dir()) if config.get_setting("s4me_flaresolverr_dir", default="") \
        else os.path.dirname(_default_dir())
    path = xbmcgui.Dialog().browse(3, "Dove salvare FlareSolverr (verra creata la cartella FlareSolverr)",
                                   "files", "", False, True, current)
    if not path:
        return False
    # la modifica arriva anche al servizio: qui il download lo gestisce il chiamante, il servizio non deve chiedere di nuovo
    if os.path.normpath(path) != os.path.normpath(config.get_setting("s4me_flaresolverr_dir", default="") or "."):
        xbmcgui.Window(10000).setProperty(PROP_CHOSEN, "1")
    config.set_setting("s4me_flaresolverr_dir", path.rstrip("\\/") if len(path) > 3 else path)
    logger.info("S4Me: FlareSolverr, cartella scelta: %s" % _base_dir())
    return True


def exe_path():
    # lo zip ufficiale contiene la cartella "flaresolverr"
    return os.path.join(_base_dir(), "flaresolverr", "flaresolverr.exe")


def is_installed():
    return os.path.isfile(exe_path())


def _root_url(url):
    return url[:-3] if url.endswith("/v1") else url


def _is_running(url, timeout=3):
    try:
        data = urlopen(Request(_root_url(url), headers={"Connection": "close"}), timeout=timeout).read()
        return "FlareSolverr" in data.decode("utf-8", "replace")
    except Exception:
        return False


def _is_this_pc(host):
    if host in ("127.0.0.1", "localhost"):
        return True
    try:
        from core import ipv4proxy
        return host == ipv4proxy.lan_ip()
    except Exception:
        return False


def _notify(message, ms=5000):
    xbmcgui.Dialog().notification(TITLE, message, xbmcgui.NOTIFICATION_INFO, ms, False)


def _release():
    """Indirizzo e sha256 dell'ultima versione. Se l'API non risponde si usa il link diretto."""
    try:
        data = json.loads(urlopen(Request(API_LATEST, headers={"User-Agent": "S4Me"}), timeout=15).read().decode("utf-8"))
        for asset in data.get("assets", []):
            if asset.get("name") == ASSET:
                digest = asset.get("digest") or ""
                sha = digest[7:] if digest.startswith("sha256:") else ""
                return asset["browser_download_url"], sha
    except Exception as e:
        logger.info("S4Me: FlareSolverr, API di GitHub non disponibile: %s" % e)
    return DIRECT_URL, ""


def download():
    """Scarica e scompatta l'ultima versione. Ritorna True se l'eseguibile e pronto."""
    import hashlib
    base = _base_dir()
    part = os.path.join(base, ASSET + ".part")
    new_dir = os.path.join(base, "nuovo")
    progress = xbmcgui.DialogProgress()
    progress.create(TITLE, "Collegamento a GitHub...")
    try:
        if not os.path.isdir(base):
            os.makedirs(base)
        url, sha = _release()
        response = urlopen(Request(url, headers={"User-Agent": "S4Me"}), timeout=30)
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        digest = hashlib.sha256()
        with open(part, "wb") as f:
            while True:
                chunk = response.read(262144)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress.iscanceled():
                    return False
                if total:
                    progress.update(int(done * 90 / total),
                                    "Download %d di %d MB" % (done // 1048576, total // 1048576))
        if total and done != total:
            raise IOError("download incompleto")
        if sha and digest.hexdigest() != sha:
            raise IOError("il file scaricato non corrisponde a quello ufficiale")

        progress.update(90, "Estrazione in corso, attendere...")
        shutil.rmtree(new_dir, ignore_errors=True)
        with zipfile.ZipFile(part) as z:
            z.extractall(new_dir)
        source = os.path.join(new_dir, "flaresolverr")
        if not os.path.isfile(os.path.join(source, "flaresolverr.exe")):
            raise IOError("flaresolverr.exe non trovato nello zip")
        target = os.path.join(base, "flaresolverr")
        if os.path.isdir(target):
            shutil.rmtree(target)
        os.rename(source, target)
        logger.info("S4Me: FlareSolverr installato in %s" % target)
        return True
    except Exception as e:
        logger.error("S4Me: FlareSolverr, download fallito: %s" % e)
        xbmcgui.Dialog().ok(TITLE, "Download non riuscito: %s" % e)
        return False
    finally:
        progress.close()
        shutil.rmtree(new_dir, ignore_errors=True)
        try:
            os.remove(part)
        except Exception:
            pass


def _start(url):
    """Avvia FlareSolverr ridotto a icona e aspetta che risponda."""
    import subprocess
    parsed = urlparse(url)
    exe = exe_path()
    env = dict(os.environ)
    # Con il PC in italiano FlareSolverr non riconosce la challenge: serve LANG con il trattino
    env["LANG"] = "en-US"
    env["PORT"] = str(parsed.port or 8191)
    # in locale non apre porte verso la rete (e Windows non chiede il permesso del firewall)
    env["HOST"] = "127.0.0.1" if parsed.hostname in ("127.0.0.1", "localhost") else "0.0.0.0"
    env["LOG_FILE"] = os.path.join(_base_dir(), "flaresolverr.log")
    env = dict((str(k), str(v)) for k, v in env.items())

    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = 7  # ridotto a icona senza togliere il primo piano a Kodi
    try:
        process = subprocess.Popen([exe], cwd=os.path.dirname(exe), env=env, startupinfo=startupinfo,
                                   creationflags=0x00000010)  # CREATE_NEW_CONSOLE
    except Exception as e:
        logger.error("S4Me: FlareSolverr, avvio fallito: %s" % e)
        _notify("Avvio non riuscito: %s" % e, 8000)
        return False

    _notify("Avvio in corso...")
    monitor = xbmc.Monitor()
    limit = time.time() + START_TIMEOUT
    while time.time() < limit:
        if _is_running(url, 2):
            logger.info("S4Me: FlareSolverr avviato")
            return True
        if process.poll() is not None or monitor.waitForAbort(1):
            break
    logger.error("S4Me: FlareSolverr non risponde dopo l'avvio (log: %s)" % env["LOG_FILE"])
    _notify("Non si è avviato, guarda flaresolverr.log", 8000)
    return False


def ensure_running(url):
    """
    Da chiamare prima di usare FlareSolverr. Se e sullo stesso PC e spento lo avvia;
    se non e mai stato scaricato chiede il permesso di scaricarlo.
    Non blocca nulla negli altri casi (altro computer, altro sistema).
    """
    if not _supported() or not _is_this_pc(urlparse(url).hostname):
        return
    with _lock:
        if _is_running(url):
            return
        if not is_installed():
            window = xbmcgui.Window(10000)
            if window.getProperty(PROP_DECLINED):
                logger.info("S4Me: FlareSolverr non scaricato, rifiutato in questa sessione di Kodi")
                return
            logger.info("S4Me: FlareSolverr non scaricato, chiedo il permesso")
            # senza risposta entro 30 secondi vale "No": la ricerca non resta in attesa
            choice = xbmcgui.Dialog().yesnocustom(
                "Verifica Cloudflare",
                "Alcuni siti chiedono una verifica. Puoi scaricare FlareSolverr su questo PC (%s) "
                "oppure usare l'app S4Me Assistant su un telefono o una Fire Stick." % SIZE_TEXT,
                customlabel="Usa l'app", nolabel="Non ora", yeslabel="Scarica", autoclose=30000)
            if choice == 2 and _use_app_instead():
                return
            if choice != 1 or not choose_folder() or not download():
                logger.info("S4Me: FlareSolverr, scaricamento rifiutato o non riuscito")
                window.setProperty(PROP_DECLINED, "1")
                return
        _start(url)


def download_from_settings():
    """Pulsante nelle impostazioni."""
    if not _supported():
        xbmcgui.Dialog().ok(TITLE, "Il download è solo per PC Windows a 64 bit.\n"
                                   "Su Fire Stick e Android usa S4Me Assistant oppure l'indirizzo "
                                   "di un FlareSolverr su un altro computer.")
        return
    if is_installed() and not xbmcgui.Dialog().yesno(TITLE, "FlareSolverr è già scaricato. Lo scarico di nuovo?\n"
                                                    "Se e aperto, chiudilo prima."):
        return
    if choose_folder() and download():
        xbmcgui.Window(10000).clearProperty(PROP_DECLINED)
        xbmcgui.Dialog().ok(TITLE, "FlareSolverr è pronto.\nSi avvia da solo quando serve.")


def folder_changed():
    """Scelta una nuova cartella nelle impostazioni: se FlareSolverr non c'e, offre di scaricarlo li."""
    chosen = (config.get_setting("s4me_flaresolverr_dir", default="") or "").strip()
    if not chosen or os.path.normpath(chosen) == os.path.normpath(config.get_data_path()):
        return  # cartella predefinita: il download si propone da solo alla prima ricerca che lo richiede
    window = xbmcgui.Window(10000)
    if window.getProperty(PROP_CHOSEN):
        window.clearProperty(PROP_CHOSEN)
        return
    if not _supported() or is_installed():
        return
    if xbmcgui.Dialog().yesno(TITLE, "FlareSolverr non è in questa cartella (%s).\nLo scarico adesso?" % SIZE_TEXT):
        if download():
            xbmcgui.Window(10000).clearProperty(PROP_DECLINED)
            xbmcgui.Dialog().ok(TITLE, "FlareSolverr è pronto.\nSi avvia da solo quando serve.")
