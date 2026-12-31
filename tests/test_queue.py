# Tests de la file d'attente avec un faux Downloader (pas de réseau, pas de ffmpeg)
import json
import threading
import time

from app import queue_manager
from app.downloader import Cancelled, DownloadFailed
from app.queue_manager import ACTIVE, DONE, ERROR, PAUSED, DownloadItem, DownloadQueue

SPEC = {"kind": "video", "preset": "mp4", "height": 720, "abr": None, "label": "MP4 · 720p"}


class FakeDownloader:
    """Simule un téléchargement en 20 étapes, interruptible et reprenable."""

    def __init__(self, step=0.01):
        self.step = step
        self.started = []       # ordre de démarrage
        self.positions = {}     # id -> étape atteinte (pour la reprise)
        self.fail = set()       # ids qui doivent échouer
        self.running = 0
        self.max_running = 0
        self.lock = threading.Lock()

    def download(self, item, proxy, cancel_event, on_update):
        with self.lock:
            self.started.append(item.title)
            self.running += 1
            self.max_running = max(self.max_running, self.running)
        try:
            for position in range(self.positions.get(item.id, 0), 20):
                if cancel_event.is_set():
                    raise Cancelled()
                if item.id in self.fail and position >= 5:
                    raise DownloadFailed("coupure réseau")
                self.positions[item.id] = position + 1
                on_update(phase="download", progress=(position + 1) / 20)
                time.sleep(self.step)
            return f"/tmp/{item.title}.mp4"
        finally:
            with self.lock:
                self.running -= 1


def make_queue(tmp_path, downloader=None, concurrent=1):
    return DownloadQueue(downloader or FakeDownloader(), proxy_for=lambda item: None,
                         max_concurrent=lambda: concurrent, store_path=str(tmp_path / "queue.json"))


def make_items(count, tmp_path):
    return [DownloadItem(f"http://x/{n}", f"video{n}", dict(SPEC), str(tmp_path)) for n in range(count)]


def wait_for(condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_downloads_run_one_after_another(tmp_path):
    queue = make_queue(tmp_path)
    queue.add(make_items(3, tmp_path))
    assert wait_for(lambda: all(item.state == DONE for item in queue.snapshot()))
    assert queue.downloader.started == ["video0", "video1", "video2"]
    assert queue.downloader.max_running == 1
    assert all(item.progress == 1.0 and item.filepath for item in queue.snapshot())


def test_simultaneous_downloads(tmp_path):
    queue = make_queue(tmp_path, concurrent=2)
    queue.add(make_items(4, tmp_path))
    assert wait_for(lambda: all(item.state == DONE for item in queue.snapshot()))
    assert queue.downloader.max_running == 2


def test_pause_then_resume_continues_where_it_stopped(tmp_path):
    queue = make_queue(tmp_path, FakeDownloader(step=0.03))
    first, second = make_items(2, tmp_path)
    queue.add([first, second])
    assert wait_for(lambda: (first.progress or 0) >= 0.3)
    queue.pause(first.id)
    assert wait_for(lambda: first.state == PAUSED)
    position = queue.downloader.positions[first.id]
    assert 0 < position < 20
    # la place libérée profite au suivant
    assert wait_for(lambda: second.state in (ACTIVE, DONE))

    queue.resume(first.id)
    assert wait_for(lambda: first.state == DONE and second.state == DONE)
    assert queue.downloader.started == ["video0", "video1", "video0"]


def test_pause_queued_item_and_pause_all(tmp_path):
    queue = make_queue(tmp_path, FakeDownloader(step=0.05))
    items = make_items(3, tmp_path)
    queue.add(items)
    assert wait_for(lambda: items[0].state == ACTIVE)
    queue.pause_all()
    assert wait_for(lambda: all(item.state == PAUSED for item in items))
    assert queue.downloader.started == ["video0"]  # les deux autres n'ont jamais démarré
    queue.resume_all()
    assert wait_for(lambda: all(item.state == DONE for item in items))


def test_remove_active_and_queued_items(tmp_path):
    queue = make_queue(tmp_path, FakeDownloader(step=0.05))
    items = make_items(3, tmp_path)
    queue.add(items)
    assert wait_for(lambda: items[0].state == ACTIVE)
    queue.remove(items[1].id)   # en attente : retiré tout de suite
    queue.remove(items[0].id)   # en cours : retiré dès que le téléchargement s'arrête
    assert wait_for(lambda: [item.title for item in queue.snapshot()] == ["video2"])
    assert wait_for(lambda: items[2].state == DONE)


def test_error_then_retry(tmp_path):
    downloader = FakeDownloader()
    queue = make_queue(tmp_path, downloader)
    first, second = make_items(2, tmp_path)
    downloader.fail.add(first.id)
    queue.add([first, second])
    assert wait_for(lambda: first.state == ERROR and second.state == DONE)  # l'erreur ne bloque pas la file
    assert first.error == "coupure réseau"

    downloader.fail.clear()
    queue.resume(first.id)
    assert wait_for(lambda: first.state == DONE)
    assert first.error == ""


class Unplugged(FakeDownloader):
    """Internet est coupé tant que `online` est faux."""
    online = False

    def download(self, item, proxy, cancel_event, on_update):
        if not self.online:
            self.started.append(item.title)
            raise DownloadFailed("Failed to resolve 'x'", "unreachable")
        return super().download(item, proxy, cancel_event, on_update)


def test_short_network_cut_does_not_fail_the_whole_queue(tmp_path, monkeypatch):
    """Une coupure de quelques secondes (ou la sortie de veille) mettait toutes les vidéos en erreur."""
    monkeypatch.setattr(queue_manager, "NETWORK_WAITS", (1, 1, 1))
    queue = make_queue(tmp_path, Unplugged())
    items = make_items(5, tmp_path)
    queue.add(items)
    assert wait_for(lambda: items[0].phase == "wait" and items[0].eta == 1)
    queue.downloader.online = True
    assert wait_for(lambda: all(item.state == DONE for item in items))
    assert queue.downloader.started.count("video0") == 2


def test_network_that_does_not_come_back(tmp_path, monkeypatch):
    monkeypatch.setattr(queue_manager, "NETWORK_WAITS", (0, 0, 60))
    queue = make_queue(tmp_path, Unplugged())
    first, second = make_items(2, tmp_path)
    queue.add([first, second])
    assert wait_for(lambda: first.phase == "wait")
    queue.pause(first.id)                                # la pause n'attend pas la fin du compte à rebours
    assert wait_for(lambda: first.state == PAUSED and second.phase == "wait", timeout=3)
    queue.remove(second.id)
    assert wait_for(lambda: queue.snapshot() == [first], timeout=3)

    monkeypatch.setattr(queue_manager, "NETWORK_WAITS", (0, 0))
    queue.downloader.started.clear()
    queue.resume(first.id)
    assert wait_for(lambda: first.state == ERROR)
    assert len(queue.downloader.started) == 3 and first.error.startswith("Site introuvable")


def test_attempts_start_over_when_the_download_moves_forward(tmp_path, monkeypatch):
    """Gros fichier, connexion fragile : un nombre de coupures limité en tout, même des heures plus tard."""
    monkeypatch.setattr(queue_manager, "NETWORK_WAITS", (0, 0))

    class Fragile(FakeDownloader):
        def download(self, item, proxy, cancel_event, on_update):
            self.started.append(proxy)
            if item.downloaded >= 20_000_000:
                return "/tmp/video.mp4"
            on_update(downloaded=item.downloaded + 2_000_000)
            raise DownloadFailed("HTTP Error 403: Forbidden")   # lien expiré : il faut en redemander un

    for via, proxy in ((None, None), ("tor", "socks5h://a:x@127.0.0.1:9050")):
        queue = DownloadQueue(Fragile(), proxy_for=lambda item: proxy, tor_attempts=3)
        item = DownloadItem("http://x/1", "video", dict(SPEC), str(tmp_path), via=via)
        queue.add(item)
        assert wait_for(lambda: item.state == DONE)
        assert len(queue.downloader.started) == 11


def test_proxy_error_is_reported(tmp_path):
    def proxy_for(item):
        raise DownloadFailed("Tor n'est pas connecté")

    queue = DownloadQueue(FakeDownloader(), proxy_for=proxy_for, store_path=str(tmp_path / "queue.json"))
    item = make_items(1, tmp_path)[0]
    queue.add(item)
    assert wait_for(lambda: item.state == ERROR)
    assert "Tor" in item.error and queue.downloader.started == []


def test_queue_survives_restart(tmp_path):
    queue = make_queue(tmp_path, FakeDownloader(step=0.05))
    items = make_items(3, tmp_path)
    queue.add(items)
    assert wait_for(lambda: (items[0].progress or 0) >= 0.2)
    queue.shutdown()  # fermeture de l'appli en plein téléchargement

    restored = make_queue(tmp_path)
    states = [(item.title, item.state, item.interrupted) for item in restored.snapshot()]
    assert states == [("video0", PAUSED, False), ("video1", PAUSED, False), ("video2", PAUSED, False)]
    assert restored.snapshot()[0].progress >= 0.2
    assert restored.snapshot()[0].id == items[0].id  # même id = mêmes fichiers partiels
    assert restored.downloader.started == []          # rien ne redémarre tout seul

    restored.resume_all()
    assert wait_for(lambda: all(item.state == DONE for item in restored.snapshot()))


def test_clear_done(tmp_path):
    queue = make_queue(tmp_path)
    queue.add(make_items(2, tmp_path))
    assert wait_for(lambda: all(item.state == DONE for item in queue.snapshot()))
    queue.clear_done()
    assert queue.snapshot() == []


def test_tor_download_is_retried_on_other_circuits(tmp_path):
    proxies = []

    class BlockedTwice(FakeDownloader):
        def download(self, item, proxy, cancel_event, on_update):
            proxies.append(proxy)
            if len(proxies) < 3:
                raise DownloadFailed("Video unavailable")
            return super().download(item, proxy, cancel_event, on_update)

    counter = iter(range(100))
    queue = DownloadQueue(BlockedTwice(), proxy_for=lambda item: f"socks5h://c{next(counter)}:x@127.0.0.1:9050",
                          store_path=str(tmp_path / "queue.json"))
    item = DownloadItem("http://x/1", "video", dict(SPEC), str(tmp_path), via="tor")
    queue.add(item)
    assert wait_for(lambda: item.state == DONE)
    assert len(set(proxies)) == 3  # un circuit différent à chaque tentative


def test_tor_download_gives_up_after_all_circuits(tmp_path):
    class Blocked(FakeDownloader):
        def download(self, item, proxy, cancel_event, on_update):
            self.started.append(proxy)
            raise DownloadFailed("Video unavailable")

    queue = DownloadQueue(Blocked(), proxy_for=lambda item: "socks5h://a:x@127.0.0.1:9050",
                          store_path=str(tmp_path / "queue.json"), tor_attempts=3)
    tor_item = DownloadItem("http://x/1", "video", dict(SPEC), str(tmp_path), via="tor")
    direct_item = DownloadItem("http://x/2", "video", dict(SPEC), str(tmp_path))
    queue.add([tor_item, direct_item])
    assert wait_for(lambda: tor_item.state == ERROR and direct_item.state == ERROR)
    assert len(queue.downloader.started) == 3 + 1  # 3 essais via Tor, 1 seul en direct
    assert "Video unavailable" in tor_item.error and "3 circuits" in tor_item.error
    assert direct_item.error == "Video unavailable"


def test_removed_video_is_not_retried_on_other_circuits(tmp_path):
    from app.downloader import failure

    class Removed(FakeDownloader):
        def download(self, item, proxy, cancel_event, on_update):
            self.started.append(proxy)
            raise failure(Exception("ERROR: [youtube] aaaaaaaaaaa: Video unavailable. "
                                    "This video has been removed by the uploader"))

    queue = DownloadQueue(Removed(), proxy_for=lambda item: "socks5h://a:x@127.0.0.1:9050",
                          store_path=str(tmp_path / "queue.json"), tor_attempts=3)
    item = DownloadItem("http://x/1", "video", dict(SPEC), str(tmp_path), via="tor")
    queue.add(item)
    assert wait_for(lambda: item.state == ERROR)
    assert len(queue.downloader.started) == 1  # supprimée : aucun circuit n'y changera rien
    assert item.error.startswith("Vidéo inaccessible") and "circuits" not in item.error


def test_old_queue_file_with_use_tor_is_still_read(tmp_path):
    (tmp_path / "queue.json").write_text(json.dumps([
        {"id": "a1", "url": "http://x/1", "title": "ancien", "spec": SPEC, "dest_dir": str(tmp_path),
         "use_tor": True, "state": "paused"},
        {"id": "a2", "url": "http://x/2", "title": "direct", "spec": SPEC, "dest_dir": str(tmp_path),
         "use_tor": False, "state": "paused"},
    ]))
    queue = make_queue(tmp_path)
    assert [item.via for item in queue.snapshot()] == ["tor", None]


def test_damaged_entries_do_not_lose_the_rest_of_the_queue(tmp_path):
    good = {"id": "a1", "url": "http://x/1", "title": "bon", "spec": SPEC, "dest_dir": str(tmp_path), "state": "paused"}
    (tmp_path / "queue.json").write_text(json.dumps([
        good,
        None, "texte", {"id": "a2"}, {**good, "url": 5}, {**good, "dest_dir": ""}, {**good, "spec": {"kind": "video"}},
        {**good, "via": "autre"},                        # jamais « en direct » par défaut
        {**good, "id": "../../a3", "title": 5, "state": "inconnu", "progress": "x", "downloaded": -4, "total": [],
         "thumbnail": 3, "duration": "long", "error": None, "part": "x", "added": None},
    ]))
    queue = make_queue(tmp_path)
    first, second = queue.snapshot()
    assert (first.id, first.title) == ("a1", "bon")
    assert "/" not in second.id and second.title == "http://x/1" and second.state == PAUSED
    assert (second.progress, second.downloaded, second.total, second.duration, second.part) == (0.0, 0, None, None, None)
    assert queue.counts()[PAUSED] == 2                   # l'interface compte les états : un état inconnu la bloquait
    queue.resume_all()
    assert wait_for(lambda: all(item.state == DONE for item in queue.snapshot()))


def test_queue_is_saved_whatever_it_contains(tmp_path):
    """Un texte abîmé (une moitié d'emoji) empêchait d'enregistrer la file, et de lancer les téléchargements."""
    queue = make_queue(tmp_path)
    item, = make_items(1, tmp_path)
    item.title, item.thumbnail = "Été 😀", "http://x/\ud83d.jpg"
    queue.add(item)
    assert wait_for(lambda: item.state == DONE)
    queue.shutdown()  # attend la fin de l'enregistrement
    saved, = make_queue(tmp_path).snapshot()
    assert (saved.title, saved.thumbnail, saved.state) == (item.title, item.thumbnail, DONE)


def test_unreadable_queue_file(tmp_path):
    for content in ("", "{", '{"a": 1}', "null"):
        (tmp_path / "queue.json").write_text(content)
        assert make_queue(tmp_path).snapshot() == []


def test_pausing_everything_saves_the_queue_once(tmp_path, monkeypatch):
    """Un enregistrement par élément : 30 s d'attente pour 1000 vidéos."""
    queue = make_queue(tmp_path, FakeDownloader(step=0.05))
    items = make_items(50, tmp_path)
    queue.add(items)
    assert wait_for(lambda: items[0].state == ACTIVE)
    saves, save = [], queue.save
    monkeypatch.setattr(queue, "save", lambda: (saves.append(1), save()))
    queue.pause_all()
    assert len(saves) == 1
    assert wait_for(lambda: all(item.state == PAUSED for item in items))
    saves.clear()
    queue.resume_all()
    assert len(saves) == 1 and items[0].state == ACTIVE
    queue.pause_all()


def test_attempts_follow_the_connection_actually_used(tmp_path):
    """Mode strict : un élément prévu en direct passe finalement par Tor, et a droit aux 12 essais."""
    class Blocked(FakeDownloader):
        def download(self, item, proxy, cancel_event, on_update):
            self.started.append(proxy)
            raise DownloadFailed("HTTP Error 403: Forbidden")

    def proxy_for(item):
        item.via = "tor"
        return "socks5h://a:x@127.0.0.1:9050"

    queue = DownloadQueue(Blocked(), proxy_for=proxy_for, tor_attempts=4)
    item = make_items(1, tmp_path)[0]
    queue.add(item)
    assert wait_for(lambda: item.state == ERROR)
    assert len(queue.downloader.started) == 4 and "4 circuits" in item.error
