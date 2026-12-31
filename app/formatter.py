# Module qui encapsule la gestion des formats, des infos sur les vidéos etc
import collections
from io import BytesIO

from anytree import Node
from PIL import Image

from app import presets
from app.i18n import get_language, t


class Formatter:
    # ------------------------------------------------------------------ infos
    def filter_infos(self, infos, playlist=False):
        """
        yt-dlp renvoie énormément d'infos : on ne garde que celles utiles au GUI.
        Renvoie un dictionnaire {'type': 'video' | 'playlist', 'title', 'uploader', ...}
        `playlist` : la recherche demandait la playlist entière.
        """
        if infos.get("_type") in ("playlist", "multi_video"):  # multi_video : une vidéo en plusieurs parties
            entries = [e for e in self.filter_entries(infos, playlist) if e["url"]]
            durations = [e["duration"] for e in entries]
            return {
                "type": "playlist",
                "title": infos.get("title") or infos.get("id") or "Playlist",
                "uploader": infos.get("uploader") or infos.get("channel"),
                "upload_date": None,
                "duration": sum(durations) if durations and all(durations) else None,  # durée totale
                "thumbnail": self.pick_thumbnail(infos) or (entries[0]["thumbnail"] if entries else None),
                "url": infos.get("webpage_url") or infos.get("original_url"),
                "id": infos.get("id"),
                "formats": [],
                "entries": entries,
            }
        return {
            "type": "video",
            "title": infos.get("title") or infos.get("id") or "?",
            "uploader": infos.get("uploader") or infos.get("channel"),
            "upload_date": infos.get("upload_date"),
            "duration": infos.get("duration"),
            "thumbnail": self.pick_thumbnail(infos),
            "url": infos.get("webpage_url") or infos.get("original_url"),
            "id": infos.get("id"),
            "formats": [f for f in (infos.get("formats") or []) if self.is_media_format(f)],
            "entries": [],
        }

    def filter_entries(self, infos, playlist):
        """
        Les vidéos d'une playlist. Celles d'une même page (article, message avec plusieurs vidéos...)
        n'ont pas de lien à elles : on garde celui de la page, et leur place dans la page (`part`).
        Sinon chaque téléchargement prenait toutes les vidéos de la page.
        """
        entries = infos.get("entries") or []
        result = [self.filter_entry(entry) if entry else None for entry in entries]
        links = collections.Counter(entry["url"] for entry in result if entry)
        for index, (entry, filtered) in enumerate(zip(entries, result), 1):
            if (filtered and entry.get("_type", "video") == "video"
                    and (filtered["url"] == infos.get("webpage_url") or links[filtered["url"]] > 1)):
                filtered["url"] = infos.get("original_url") or infos.get("webpage_url")
                filtered["part"] = {"index": index, "id": entry.get("id"), "playlist": bool(playlist)}
        return [entry for entry in result if entry]

    def filter_entry(self, entry):
        """Une vidéo d'une playlist (extraction "à plat" : peu d'infos)."""
        return {
            "url": entry.get("webpage_url") or entry.get("url"),
            "title": entry.get("title") or entry.get("id") or "",
            "duration": entry.get("duration"),
            "thumbnail": self.pick_thumbnail(entry),
            "id": entry.get("id"),
            "part": None,
        }

    def pick_thumbnail(self, infos, max_width=640):
        """URL d'une miniature de taille raisonnable (pas la 4K, pas la vignette)."""
        thumbnails = [th for th in (infos.get("thumbnails") or []) if th.get("url")]
        sized = [th for th in thumbnails if th.get("width")]
        if sized:
            fitting = [th for th in sized if th["width"] <= max_width]
            best = max(fitting, key=lambda th: th["width"]) if fitting else min(sized, key=lambda th: th["width"])
            return best["url"]
        if infos.get("thumbnail"):
            return infos["thumbnail"]
        return thumbnails[-1]["url"] if thumbnails else None

    def is_media_format(self, fmt):
        """Écarte les storyboards (mhtml) et autres formats sans audio ni vidéo."""
        if fmt.get("vcodec") == "none" and fmt.get("acodec") == "none":
            return False
        return fmt.get("ext") != "mhtml"

    # ----------------------------------------------------------- mise en forme
    def formate_date(self, date_str):
        """ date_str is in the format 'YYYYMMDD', return 'DD/MM/YYYY' (fr) or 'MM/DD/YYYY' (en) """
        if not date_str:
            return t("info.unknown")
        if len(date_str) != 8:
            return date_str
        year, month, day = date_str[:4], date_str[4:6], date_str[6:8]
        if get_language() == "fr":
            return f"{day}/{month}/{year}"
        return f"{month}/{day}/{year}"  # US format

    def formate_duration(self, duration):
        """from seconds to hh:mm:ss (like youtube)"""
        if duration is None:
            return t("info.unknown")
        duration = int(round(duration))
        h = duration // 3600
        m = (duration % 3600) // 60
        s = duration % 60
        if h > 0:
            return f"{h}:{m:02}:{s:02}"
        return f"{m}:{s:02}"

    def formate_size(self, size):
        """Octets -> texte lisible (Ko / Mo / Go en français, KB / MB / GB en anglais)."""
        if size is None:
            return t("info.unknown")
        units = ("o", "Ko", "Mo", "Go", "To") if get_language() == "fr" else ("B", "KB", "MB", "GB", "TB")
        value = float(size)
        for unit in units:
            if value < 1024 or unit == units[-1]:
                break
            value /= 1024
        if unit == units[0]:
            return f"{int(value)} {unit}"
        text = f"{value:.1f}" if value < 100 else f"{value:.0f}"
        if get_language() == "fr":
            text = text.replace(".", ",")
        return f"{text} {unit}"

    def formate_speed(self, speed):
        if not speed:
            return ""
        return f"{self.formate_size(speed)}/s"

    def formate_image(self, image_bytes, size=None):
        """Convert image bytes to a PIL image, cropped to fill `size` (w, h) if given."""
        image = Image.open(BytesIO(image_bytes))
        image.load()
        image = image.convert("RGB")
        if size:
            image = self.cover(image, size)
        return image

    def cover(self, image, size):
        """Redimensionne et rogne l'image pour remplir exactement size (comme CSS cover)."""
        target_w, target_h = size
        scale = max(target_w / image.width, target_h / image.height)
        resized = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                               Image.LANCZOS)
        left = (resized.width - target_w) // 2
        top = (resized.height - target_h) // 2
        return resized.crop((left, top, left + target_w, top + target_h))

    # --------------------------------------------------------- arbre d'options
    def formate_formats(self, infos, simulate=None, has_ffmpeg=True):
        """
        Construit l'arbre type -> format -> qualité affiché par les 3 listes du GUI.

        Chaque nœud a un `label` (texte affiché) ; chaque feuille porte en plus :
          - spec   : le dictionnaire décrivant le téléchargement (voir presets.py)
          - filesize : taille estimée en octets (ou None)
          - approx : True si la taille est une estimation
          - reencode : True si la vidéo devra être réencodée (lent)
          - value  : hauteur ou débit, pour retrouver le dernier choix de l'utilisateur

        `simulate(spec)` renvoie la liste des formats que yt-dlp choisirait pour
        cette spec (None si inconnu, par exemple pour une playlist).
        """
        root = Node("root", label="")
        formats = infos.get("formats") or []
        duration = infos.get("duration")
        known = bool(formats)  # False pour une playlist : on ne connaît pas les formats
        simulate = simulate if (simulate and known) else (lambda spec: None)

        video_formats = [f for f in formats if presets.has_video(f)]
        audio_formats = [f for f in formats if presets.has_audio(f)]
        show_video = bool(video_formats) or not known
        show_audio = bool(audio_formats) or not known
        if known and not show_video and not show_audio:
            show_video = True  # codecs inconnus : on laisse yt-dlp se débrouiller

        if show_video:
            self.build_video_branch(root, video_formats, duration, simulate, known, has_ffmpeg)
        if show_audio and has_ffmpeg:
            self.build_audio_branch(root, audio_formats, duration, simulate, known)
        elif show_audio:
            node = Node("audio", parent=root, label=t("kind.audio"))
            preset_node = self.preset_node(node, "original")
            spec = presets.make_spec("audio", "original", quality_label=t("q.source_plain"))
            self.leaf(preset_node, spec, t("q.source_plain"), None, simulate(spec), duration)
        return root

    def build_video_branch(self, root, video_formats, duration, simulate, known, has_ffmpeg):
        node = Node("video", parent=root, label=t("kind.video"))
        qualities = self.video_qualities(video_formats) if known else [(h, f"{h}p") for h in presets.GENERIC_HEIGHTS]
        if not known or not qualities:
            qualities = [(None, t("q.best"))] + qualities

        if has_ffmpeg:
            names = ["mp4", "mkv"]
            if any(f.get("ext") == "webm" for f in video_formats):
                names.append("webm")
        else:
            names = ["direct"]

        for name in names:
            preset_node = self.preset_node(node, name)
            for height, label in qualities:
                selected = simulate(presets.make_spec("video", name, height=height))
                label = self.quality_label(height, selected, label)
                spec = presets.make_spec("video", name, height=height, quality_label=label)
                self.leaf(preset_node, spec, label, height, selected, duration)
            self.drop_duplicates(preset_node)
            if not preset_node.children:
                preset_node.parent = None

    def build_audio_branch(self, root, audio_formats, duration, simulate, known):
        node = Node("audio", parent=root, label=t("kind.audio"))

        # MP3 : toujours une conversion, on choisit le débit
        preset_node = self.preset_node(node, "mp3")
        for abr in presets.MP3_BITRATES:
            label = t("q.kbps", v=abr)
            spec = presets.make_spec("audio", "mp3", abr=abr, quality_label=label)
            leaf = self.leaf(preset_node, spec, label, abr, simulate(spec), duration)
            leaf.filesize, leaf.approx = self.bitrate_size(abr, duration), True

        # M4A / Opus : copie sans perte si la source a déjà ce codec, sinon conversion
        for name, is_native, bitrates in (("m4a", presets.is_aac, presets.AAC_BITRATES),
                                          ("opus", presets.is_opus, presets.OPUS_BITRATES)):
            preset_node = self.preset_node(node, name)
            source = (simulate(presets.make_spec("audio", name)) or [None])[0]
            if not known or (source and source.get("acodec") is None):
                # codec inconnu : copie si c'est déjà le bon, conversion sinon
                spec = presets.make_spec("audio", name, quality_label=t("q.auto"))
                self.leaf(preset_node, spec, t("q.auto"), None, simulate(spec), duration)
            elif source and is_native(source.get("acodec")):
                label = self.source_label(source)
                spec = presets.make_spec("audio", name, quality_label=label)
                self.leaf(preset_node, spec, label, None, simulate(spec), duration)
            else:
                for abr in bitrates:
                    label = t("q.kbps", v=abr)
                    spec = presets.make_spec("audio", name, abr=abr, quality_label=label)
                    leaf = self.leaf(preset_node, spec, label, abr, simulate(spec), duration)
                    leaf.filesize, leaf.approx = self.bitrate_size(abr, duration), True

        # FLAC / WAV : sans perte (la taille dépend de la durée, pas de la source)
        for name, ratio in (("flac", 0.6), ("wav", 1.0)):
            preset_node = self.preset_node(node, name)
            spec = presets.make_spec("audio", name, quality_label=t("q.lossless"))
            selected = simulate(spec)
            leaf = self.leaf(preset_node, spec, t("q.lossless"), None, selected, duration)
            source = (selected or [None])[0]
            if duration:
                rate = (source or {}).get("asr") or 48000
                leaf.filesize, leaf.approx = duration * rate * 2 * 2 * ratio, True

        # Original : la piste audio sans aucune conversion
        preset_node = self.preset_node(node, "original")
        source = (simulate(presets.make_spec("audio", "original")) or [None])[0]
        label = self.source_label(source) if source else t("q.source_plain")
        spec = presets.make_spec("audio", "original", quality_label=label)
        self.leaf(preset_node, spec, label, None, simulate(spec), duration)

    def preset_node(self, parent, name):
        return Node(name, parent=parent, label=t(f"preset.{name}"), description=t(f"desc.{name}"))

    def leaf(self, parent, spec, label, value, selected, duration):
        """Crée une feuille ; `selected` = formats que yt-dlp choisirait pour cette spec."""
        size, approx = self.selection_size(selected, duration)
        reencode = bool(selected) and presets.needs_video_reencode(spec, selected)
        return Node(label, parent=parent, label=label, spec=spec, value=value, filesize=size,
                    approx=approx or reencode, reencode=reencode,
                    selection="+".join(str(f.get("format_id")) for f in selected) if selected else None)

    def drop_duplicates(self, preset_node):
        """
        Deux qualités peuvent aboutir aux mêmes flux (ex : pas de WebM en 144p) :
        on ne garde que la première.
        """
        seen = set()
        for leaf in list(preset_node.children):
            if leaf.selection is None:
                continue
            if leaf.selection in seen:
                leaf.parent = None
            seen.add(leaf.selection)

    def video_qualities(self, video_formats):
        """[(1080, '1080p60'), (720, '720p'), ...] de la meilleure à la moins bonne."""
        best_fps = {}
        for fmt in video_formats:
            sides = [side for side in (fmt.get("width"), fmt.get("height")) if side]
            if not sides:
                continue
            res = min(sides)  # le plus petit côté : 1080 aussi pour une vidéo verticale 1080x1920
            best_fps[res] = max(best_fps.get(res, 0), fmt.get("fps") or 0)
        if any(res >= 240 for res in best_fps):
            best_fps = {res: fps for res, fps in best_fps.items() if res >= 144}
        return [(res, self.resolution_label(res, best_fps[res])) for res in sorted(best_fps, reverse=True)]

    def resolution_label(self, res, fps):
        label = f"{res}p"
        if fps and fps >= 50:
            label += str(round(fps))
        if res == 2160:
            label += " (4K)"
        return label

    def quality_label(self, height, selected, fallback):
        """Label d'une qualité d'après les flux réellement choisis (ex : 60 images/s ou non)."""
        if height is None or not selected:
            return fallback
        videos = [fmt for fmt in selected if presets.has_video(fmt)]
        fps = max((fmt.get("fps") or 0 for fmt in videos), default=0)
        # résolution réellement obtenue (un format peut ne pas exister dans toutes les résolutions)
        sides = [side for fmt in videos for side in (fmt.get("width"), fmt.get("height")) if side]
        return self.resolution_label(min(sides) if sides else height, fps)

    def source_label(self, fmt):
        abr = fmt.get("abr") or (fmt.get("tbr") if fmt.get("vcodec") == "none" else None)
        return t("q.source", v=round(abr)) if abr else t("q.source_plain")

    def selection_size(self, selected, duration):
        """Taille totale des flux choisis : (octets ou None, True si approximatif)."""
        if not selected:
            return None, True
        total, approx = 0, False
        for fmt in selected:
            size = fmt.get("filesize")
            if not size:
                approx = True
                size = fmt.get("filesize_approx")
            if not size and fmt.get("tbr") and duration:
                size = fmt["tbr"] * 125 * duration
            if not size:
                return None, True
            total += size
        return total, approx

    def bitrate_size(self, kbps, duration):
        return kbps * 125 * duration if duration else None

    def formate_estimate(self, leaf):
        """Texte de la taille estimée d'une feuille de l'arbre."""
        if leaf is None or leaf.filesize is None:
            return t("info.unknown")
        text = self.formate_size(leaf.filesize)
        return f"≈ {text}" if leaf.approx else text

    def default_leaf(self, preset_node, remembered=None):
        """Qualité présélectionnée : le dernier choix, sinon un défaut raisonnable."""
        leaves = list(preset_node.children)
        if not leaves:
            return None
        if remembered is not None:
            for leaf in leaves:
                if leaf.value == remembered:
                    return leaf
        if preset_node.parent.name == "video":
            # la meilleure qualité jusqu'à 1080p qui ne demande pas de réencodage
            for leaf in leaves:
                if leaf.value and leaf.value <= 1080 and not leaf.reencode:
                    return leaf
            for leaf in leaves:
                if not leaf.reencode:
                    return leaf
        elif preset_node.name == "mp3":
            for leaf in leaves:
                if leaf.value == 192:
                    return leaf
        return leaves[0]
