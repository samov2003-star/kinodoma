"""Starts the video server inside the APK (called from MainActivity)."""
import os
import shutil
import threading

_started = False
error = ""          # why the server did not start (MainActivity shows it instead of spinning forever)


def start(data_dir, out_dir, port, downloads=False):
    global _started
    if _started:
        return
    _started = True
    import web
    webdir = os.path.dirname(web.__file__)
    os.environ.update(VD_MOBILE="1", VD_DATA=data_dir, VD_OUT=out_dir, VD_PORT=str(port), VD_WEB=webdir,
                      VD_DL="1" if downloads else "0")
    seed = os.path.join(webdir, "ru_titles.json")
    if os.path.exists(seed) and not os.path.exists(os.path.join(data_dir, "ru_titles.json")):
        shutil.copy(seed, data_dir)

    def run():
        global error
        try:
            import server
            server.main()
            error = "сервер остановился"
        except BaseException as e:
            import traceback
            traceback.print_exc()
            error = f"{type(e).__name__}: {e}"[:300]
    threading.Thread(target=run, name="server", daemon=True).start()
