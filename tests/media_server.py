# Outils de test : petits fichiers média générés avec ffmpeg et serveur HTTP
# local (avec Range et débit limité) pour tester téléchargement, pause et reprise
# sans dépendre d'Internet.
import http.server
import os
import re
import subprocess
import threading
import time

MPD = """<?xml version="1.0" encoding="UTF-8"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT{duration}S"
     profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" minBufferTime="PT2S">
  <Period>
    <AdaptationSet mimeType="video/mp4" contentType="video">
      <Representation id="h264-360" codecs="avc1.64001e" width="640" height="360" frameRate="25" bandwidth="{b_h264_360}">
        <BaseURL>v_h264_360.mp4</BaseURL>
      </Representation>
      <Representation id="h264-720" codecs="avc1.64001f" width="1280" height="720" frameRate="25" bandwidth="{b_h264_720}">
        <BaseURL>v_h264_720.mp4</BaseURL>
      </Representation>
    </AdaptationSet>
    <AdaptationSet mimeType="video/webm" contentType="video">
      <Representation id="vp9-720" codecs="vp09.00.31.08" width="1280" height="720" frameRate="25" bandwidth="{b_vp9_720}">
        <BaseURL>v_vp9_720.webm</BaseURL>
      </Representation>
      <Representation id="vp9-1080" codecs="vp09.00.40.08" width="1920" height="1080" frameRate="25" bandwidth="{b_vp9_1080}">
        <BaseURL>v_vp9_1080.webm</BaseURL>
      </Representation>
    </AdaptationSet>
    <AdaptationSet mimeType="audio/mp4" contentType="audio">
      <Representation id="aac" codecs="mp4a.40.2" audioSamplingRate="44100" bandwidth="{b_aac}">
        <BaseURL>a_aac.m4a</BaseURL>
      </Representation>
    </AdaptationSet>
    <AdaptationSet mimeType="audio/webm" contentType="audio">
      <Representation id="opus" codecs="opus" audioSamplingRate="48000" bandwidth="{b_opus}">
        <BaseURL>a_opus.webm</BaseURL>
      </Representation>
    </AdaptationSet>
  </Period>
</MPD>
"""


PAGE = """<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<title>Clip d'été – démo n°1</title>
<meta property="og:title" content="Clip d'été – démo n°1">
<meta property="og:image" content="{base}/thumb.jpg">
</head><body>
<video controls src="{base}/clip.mp4"></video>
</body></html>
"""

# un article avec deux vidéos : elles n'ont pas de lien à elles, seulement celui de la page
ARTICLE = """<!DOCTYPE html>
<html><head><title>Article</title></head><body>
<video src="{base}/clip.mp4"></video><p>texte</p><video src="{base}/v_h264_360.mp4"></video>
</body></html>
"""

FEED_ITEM = """    <item>
      <title>Épisode {n} : {name}</title>
      <enclosure url="{{base}}/clip.mp4?episode={n}" type="video/mp4"/>
      <itunes:image href="{{base}}/thumb.jpg"/>
      <itunes:duration>{duration}</itunes:duration>
    </item>
"""

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>Playlist de test</title>
{items}  </channel>
</rss>
"""


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def build_media(folder, duration=8):
    """Crée dans `folder` une vidéo de test en plusieurs formats + un manifeste DASH."""
    os.makedirs(folder, exist_ok=True)
    video = ["-f", "lavfi", "-i", f"testsrc2=duration={duration}:size=1920x1080:rate=25"]
    audio = ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    vp9 = ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8"]
    out = lambda name: os.path.join(folder, name)
    _ffmpeg(*video, *x264, "-vf", "scale=640:360", "-b:v", "600k", out("v_h264_360.mp4"))
    _ffmpeg(*video, *x264, "-vf", "scale=1280:720", "-b:v", "1500k", out("v_h264_720.mp4"))
    _ffmpeg(*video, *vp9, "-vf", "scale=1280:720", "-b:v", "1200k", out("v_vp9_720.webm"))
    _ffmpeg(*video, *vp9, "-b:v", "2500k", out("v_vp9_1080.webm"))
    _ffmpeg(*audio, "-c:a", "aac", "-b:a", "128k", out("a_aac.m4a"))
    _ffmpeg(*audio, "-c:a", "libopus", "-b:a", "128k", out("a_opus.webm"))
    # un fichier unique vidéo + audio (lien direct)
    _ffmpeg("-i", out("v_h264_360.mp4"), "-i", out("a_aac.m4a"), "-c", "copy", out("clip.mp4"))

    # la même vidéo en morceaux d'une demi-seconde (HLS)
    _ffmpeg("-i", out("clip.mp4"), *x264, "-g", "12", "-keyint_min", "12", "-sc_threshold", "0", "-c:a", "copy",
            "-hls_time", "0.48", "-hls_list_size", "0", "-hls_segment_filename", out("piece%02d.ts"), out("pieces.m3u8"))

    variant = '#EXT-X-STREAM-INF:BANDWIDTH={0}000,RESOLUTION={1},CODECS="avc1.64001f,mp4a.40.2"\npieces.m3u8?{0}\n'
    low, high = variant.format(600, "640x360"), variant.format(1500, "1280x720")
    for name, variants in (("master.m3u8", low + high), ("master_360.m3u8", low)):
        with open(out(name), "w", encoding="utf-8") as f:
            f.write("#EXTM3U\n" + variants)

    # une page web avec une vidéo, un titre et une miniature ; un flux RSS = une playlist
    _ffmpeg("-i", out("v_h264_720.mp4"), "-frames:v", "1", "-q:v", "3", out("thumb.jpg"))
    with open(out("page.html"), "w", encoding="utf-8") as f:
        f.write(PAGE)
    with open(out("article.html"), "w", encoding="utf-8") as f:
        f.write(ARTICLE)
    names = ("Introduction", "Les formats", "La file d'attente", "Pause et reprise", "Conclusion")
    with open(out("feed.xml"), "w", encoding="utf-8") as f:
        f.write(FEED.format(items="".join(
            FEED_ITEM.format(n=n, name=name, duration=duration) for n, name in enumerate(names, 1))))

    bitrate = lambda name: int(os.path.getsize(out(name)) * 8 / duration)
    with open(out("manifest.mpd"), "w", encoding="utf-8") as f:
        f.write(MPD.format(
            duration=duration,
            b_h264_360=bitrate("v_h264_360.mp4"), b_h264_720=bitrate("v_h264_720.mp4"),
            b_vp9_720=bitrate("v_vp9_720.webm"), b_vp9_1080=bitrate("v_vp9_1080.webm"),
            b_aac=bitrate("a_aac.m4a"), b_opus=bitrate("a_opus.webm")))
    # le même quand le site ne propose plus que la plus petite qualité
    with open(out("manifest.mpd"), encoding="utf-8") as f:
        poor = re.sub(r'<Representation id="(h264-720|vp9-\d+)".*?</Representation>', "", f.read(), flags=re.S)
    with open(out("manifest_360.mpd"), "w", encoding="utf-8") as f:
        f.write(poor)
    return folder


class _Handler(http.server.SimpleHTTPRequestHandler):
    """SimpleHTTPRequestHandler + en-tête Range + débit limité (octets / seconde)."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.translate_path(self.path.split("?")[0])
        if self.server.swaps.get(os.path.basename(path)):
            path = os.path.join(self.directory, self.server.swaps[os.path.basename(path)].pop(0))
        error = self.server.errors.get(os.path.basename(path))
        if error is not None:
            self.close_connection = True
            if error:
                self.send_error(error)
            return
        if not os.path.isfile(path):
            self.send_error(404)
            return
        if path.endswith((".html", ".xml")):
            # {base} est remplacé par l'adresse du serveur (les liens doivent être absolus)
            with open(path, encoding="utf-8") as f:
                body = f.read().replace("{base}", f"http://{self.headers.get('Host')}").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(path) + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        size = os.path.getsize(path)
        start, end = 0, size - 1
        header = self.headers.get("Range")
        if header and header.startswith("bytes="):
            first, _, last = header[6:].partition("-")
            start = int(first) if first else 0
            end = min(int(last), size - 1) if last else size - 1
            if start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.server.requests.append((os.path.basename(path), start))
        rate = self.server.rate
        try:
            with open(path, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = f.read(min(remaining, 16 * 1024 if rate else 256 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
                    if rate:
                        time.sleep(len(chunk) / rate)
        except (BrokenPipeError, ConnectionResetError):
            pass


def build_live_segment(folder, duration=0.5):
    """Un morceau de direct (MPEG-TS), que LiveServer répète sans fin."""
    path = os.path.join(folder, "segment.ts")
    _ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=320x240:r=24:d={duration}", "-f", "lavfi", "-i", f"sine=d={duration}",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-f", "mpegts", path)
    return path


class LiveServer:
    """
    Faux direct : live.m3u8 (HLS, une playlist sans fin de morceaux) et stream.ts (un seul flux sans fin).
    `frozen` : le serveur ne répond plus, comme quand le réseau se bloque.
    """

    def __init__(self, segment, duration=0.5):
        with open(segment, "rb") as f:
            data = f.read()
        self.frozen = False
        started = time.monotonic()
        live = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                while live.frozen:
                    time.sleep(0.05)
                try:
                    if self.path.startswith("/live.m3u8"):
                        n = int((time.monotonic() - started) / duration)
                        lines = [f"#EXT-X-DISCONTINUITY\n#EXTINF:{duration},\n{i}.ts\n" for i in range(n, n + 4)]
                        self.reply("application/vnd.apple.mpegurl",
                                   f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXT-X-MEDIA-SEQUENCE:{n}\n"
                                   f"{''.join(lines)}".encode())
                    elif self.path.startswith("/stream.ts"):
                        self.reply("video/mp2t", b"", length=False)
                        while True:
                            self.wfile.write(data)
                            time.sleep(duration / 4)
                    else:
                        self.reply("video/mp2t", data)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def reply(self, kind, body, length=True):
                self.send_response(200)
                self.send_header("Content-Type", kind)
                if length:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True

    def url(self, name="live.m3u8"):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/{name}"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.frozen = False
        self.httpd.shutdown()
        self.httpd.server_close()


class MediaServer:
    """
    with MediaServer(folder, rate=200_000) as server: server.url('clip.mp4')
    `errors` : {fichier: code HTTP à répondre}, 0 pour couper la connexion sans répondre.
    `swaps` : {fichier: [ceux à donner à sa place, l'un après l'autre]}.
    """

    def __init__(self, folder, rate=0, port=0):
        self.folder = folder
        handler = lambda *args, **kwargs: _Handler(*args, directory=folder, **kwargs)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.httpd.daemon_threads = True
        self.httpd.rate = rate
        self.httpd.requests = []
        self.httpd.errors = self.errors = {}
        self.httpd.swaps = self.swaps = {}
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def rate(self):
        return self.httpd.rate

    @rate.setter
    def rate(self, value):
        self.httpd.rate = value

    @property
    def requests(self):
        return self.httpd.requests

    def url(self, name):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/{name}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
