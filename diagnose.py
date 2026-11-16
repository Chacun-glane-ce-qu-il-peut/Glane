# Diagnostic : pourquoi une recherche échoue dans l'appli alors que yt-dlp y arrive
# en ligne de commande ? Lance la même recherche que l'appli, avec ses options puis
# sans runtime JavaScript, par le même proxy, et écrit tout dans diagnose.log.
#
#   python diagnose.py "URL" [proxy]
#
# proxy par défaut : socks5h://127.0.0.1:9050 (le Tor de l'appli, interrupteur activé).
# Mets "direct" pour tester sans proxy.
import contextlib
import io
import sys


def attempt(title, opts, url, out):
    from yt_dlp import YoutubeDL

    out.write(f"\n===== {title} =====\n")
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        formats = info.get("formats") or []
        result = f"OK : {info.get('title')!r}, {len(formats)} formats"
    except Exception as e:
        result = f"ECHEC : {e}"
    out.write(buffer.getvalue())
    out.write(f"\n>>> {title} -> {result}\n")
    print(f"{title} -> {result}")


def main():
    if len(sys.argv) < 2:
        print(__doc__ or 'Usage : python diagnose.py "URL" [proxy]')
        return 1
    url = sys.argv[1]
    proxy = sys.argv[2] if len(sys.argv) > 2 else "socks5h://127.0.0.1:9050"
    proxy = None if proxy == "direct" else proxy

    from app import net, paths, updater
    runtime = updater.load_ytdlp()  # même yt-dlp que l'appli (version téléchargée si elle existe)
    from app.downloader import Downloader
    from app.settings import Settings

    with open("diagnose.log", "w", encoding="utf-8") as out:
        out.write(f"yt-dlp {updater.loaded_ytdlp_version()} (mise à jour locale : {runtime})\n")
        out.write(f"embarqué : {updater.bundled_ytdlp_version()}\n")
        out.write(f"ffmpeg : {paths.find_ffmpeg()}\nJS : {paths.find_js_runtimes()}\nproxy : {proxy}\n")
        try:
            out.write(f"IP de sortie : {net.http_get('https://api.ipify.org', proxy=proxy, timeout=20).decode()}\n")
        except net.NetError as e:
            out.write(f"IP de sortie : inconnue ({e})\n")

        base = Downloader(Settings()).base_opts(proxy)
        base.pop("logger")           # on veut voir tout ce que dit yt-dlp
        base.update({"quiet": False, "no_warnings": False, "verbose": True,
                     "noplaylist": True, "extract_flat": "in_playlist", "skip_download": True})
        attempt("1. options de l'appli", dict(base), url, out)
        attempt("2. sans runtime JavaScript", {**base, "js_runtimes": {}}, url, out)
        plain = {"verbose": True, "skip_download": True, "noplaylist": True}
        if proxy:
            plain["proxy"] = proxy
        attempt("3. yt-dlp sans aucune option de l'appli", plain, url, out)
        attempt("4. options de l'appli (2e essai)", dict(base), url, out)
    print("Détail écrit dans diagnose.log")
    return 0


if __name__ == "__main__":
    sys.exit(main())
