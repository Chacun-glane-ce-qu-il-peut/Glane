# Tests de l'instance unique : relancer Glane ramène la fenêtre déjà ouverte
import json
import socket
import threading
import time
import uuid

import pytest

import app.single_instance


_MUTEXES = {}


def SingleInstance(data_dir):
    """
    Instance de test. Sous Windows, le mutex est propre au dossier du test (et partagé
    par les instances d'un même test) : un vrai Glane ouvert ne gêne pas les tests.
    """
    name = _MUTEXES.setdefault(str(data_dir), f"Glane-test-{uuid.uuid4().hex}")
    return app.single_instance.SingleInstance(data_dir, mutex_name=name)


def test_second_launch_shows_the_first_window(tmp_path):
    first = SingleInstance(tmp_path)
    assert first.start()
    shown = threading.Event()
    first.listen(shown.set)
    try:
        assert not SingleInstance(tmp_path).start(timeout=3)   # déjà ouvert : pas de deuxième fenêtre
        assert shown.is_set()                                  # ...mais la première se montre
    finally:
        first.close()
    assert not (tmp_path / "instance.json").exists()
    third = SingleInstance(tmp_path)          # première fermée : on peut rouvrir normalement
    assert third.start()
    third.close()


def test_launch_waits_for_an_instance_still_starting(tmp_path):
    first = SingleInstance(tmp_path)
    assert first.acquire()
    shown = threading.Event()
    timer = threading.Timer(0.5, first.listen, args=(shown.set,))  # écoute un peu plus tard
    timer.start()
    try:
        assert not SingleInstance(tmp_path).start(timeout=5)
        assert shown.is_set()
    finally:
        timer.join()
        first.close()


@pytest.mark.parametrize("listening", [True, False])
def test_relaunch_while_closing_opens_again(tmp_path, listening):
    """Glane fermé puis relancé aussitôt : le nouveau attend que l'ancien ait fini, puis s'ouvre."""
    first = SingleInstance(tmp_path)
    assert first.start()
    asked = threading.Event()
    if listening:                             # sinon : l'ancien a déjà arrêté d'écouter
        first.listen(lambda: asked.set() or False)
    timer = threading.Timer(0.5, first.close)
    timer.start()
    second = SingleInstance(tmp_path)
    started = time.monotonic()
    assert second.start(timeout=5) and time.monotonic() - started >= 0.4
    assert asked.is_set() == listening
    timer.join()
    second.close()


def test_launch_gives_up_if_the_first_instance_never_answers(tmp_path):
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    (tmp_path / "instance.json").write_text(json.dumps({"port": port, "token": "x"}))  # reste d'un plantage
    first = SingleInstance(tmp_path)
    assert first.acquire()
    assert not SingleInstance(tmp_path).start(timeout=0.5)
    first.close()


def test_wrong_token_is_ignored(tmp_path):
    first = SingleInstance(tmp_path)
    assert first.acquire()
    shown = threading.Event()
    first.listen(shown.set)
    try:
        port = json.loads((tmp_path / "instance.json").read_text())["port"]
        with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
            conn.sendall(b"mauvais-jeton show\n")
            assert conn.recv(16) == b""        # pas de réponse, rien d'affiché
        assert not shown.wait(0.3)
    finally:
        first.close()


def test_glane_opens_even_if_it_cannot_listen(tmp_path, monkeypatch):
    """Antivirus, dossier protégé... : ne pas pouvoir écouter ne doit pas empêcher Glane de s'ouvrir."""
    first = SingleInstance(tmp_path)
    assert first.start()

    def refused(source, target):
        raise PermissionError(13, "Accès refusé")

    monkeypatch.setattr(app.single_instance.paths, "replace", refused)
    first.listen(lambda: True)
    first.close()
