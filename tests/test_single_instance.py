# Tests de l'instance unique : relancer Glane ramène la fenêtre déjà ouverte
import json
import socket
import threading
import uuid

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
    assert first.acquire()
    shown = threading.Event()
    first.listen(shown.set)
    try:
        second = SingleInstance(tmp_path)
        assert not second.acquire()           # déjà ouvert : pas de deuxième fenêtre
        assert second.notify(timeout=3)       # ...mais la première se montre
        assert shown.wait(2)
    finally:
        first.close()
    assert not (tmp_path / "instance.json").exists()
    third = SingleInstance(tmp_path)          # première fermée : on peut rouvrir normalement
    assert third.acquire()
    third.close()


def test_notify_waits_for_an_instance_still_starting(tmp_path):
    first = SingleInstance(tmp_path)
    assert first.acquire()
    shown = threading.Event()
    timer = threading.Timer(0.5, first.listen, args=(shown.set,))  # écoute un peu plus tard
    timer.start()
    try:
        assert SingleInstance(tmp_path).notify(timeout=5)
        assert shown.wait(2)
    finally:
        timer.join()
        first.close()


def test_notify_gives_up_without_a_listening_instance(tmp_path):
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    (tmp_path / "instance.json").write_text(json.dumps({"port": port, "token": "x"}))  # reste d'un plantage
    assert not SingleInstance(tmp_path).notify(timeout=0.5)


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
