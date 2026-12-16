"""Instruments multi-échantillons : SoundFont (SF2), SFZ, ou simple son.

Un instrument est une liste de zones. Chaque zone est un échantillon joué
sur une plage de notes et de vélocités, avec sa note d'origine, son accord
fin, sa boucle éventuelle et son volume. C'est ce que lit le moteur de jeu
(`audio.engine`) : une note déclenche toutes les zones qui la couvrent.

Lecture faite ici, sans bibliothèque externe, d'après les spécifications
publiques : SoundFont 2.04 (E-mu / Creative) et SFZ 1 (sfzformat.com).
"""

from __future__ import annotations

import logging
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

INSTRUMENT_EXT = {".sf2", ".sfz"}
DEFAULT_RELEASE = 0.12


class InstrumentError(RuntimeError):
    pass


class _LazySample:
    """Échantillon lu seulement à la première note qui en a besoin (un piano SFZ peut peser des centaines de Mo)."""

    def __init__(self, path: Path, start: int, stop: int | None) -> None:
        self.path, self.start, self.stop = path, start, stop
        self._data: np.ndarray | None = None

    def get(self) -> np.ndarray:
        if self._data is None:
            import soundfile as sf

            data, _sr = sf.read(str(self.path), start=self.start, stop=self.stop, dtype="float32", always_2d=True)
            self._data = data[:, :2]
        return self._data


@dataclass
class Zone:
    _data: np.ndarray | _LazySample  # (n, canaux) float32, ou lu à la demande
    sr: int
    root: float  # note MIDI d'origine (accord fin inclus)
    lokey: int = 0
    hikey: int = 127
    lovel: int = 1
    hivel: int = 127
    loop: tuple[int, int] | None = None  # début, fin (en échantillons) ; boucle tant que la note est tenue
    gain: float = 1.0
    pan: float = 0.0  # -1 gauche … +1 droite
    release: float = DEFAULT_RELEASE

    @property
    def data(self) -> np.ndarray:
        if isinstance(self._data, _LazySample):
            self._data = self._data.get()
        return self._data

    def covers(self, note: int, velocity: int) -> bool:
        return self.lokey <= note <= self.hikey and self.lovel <= velocity <= self.hivel


@dataclass
class Instrument:
    name: str
    zones: list[Zone]
    kind: str = "sample"  # sample | sf2 | sfz
    presets: list[str] = field(default_factory=list)  # SF2 : sons disponibles dans le fichier
    preset_index: int = 0
    files: list[Path] = field(default_factory=list)  # fichiers nécessaires (export)

    def zones_for(self, note: int, velocity: int) -> list[Zone]:
        return [z for z in self.zones if z.covers(note, velocity)]

    @property
    def key_range(self) -> tuple[int, int]:
        if not self.zones:
            return 0, 127
        return min(z.lokey for z in self.zones), max(z.hikey for z in self.zones)


def is_instrument(path: str | Path) -> bool:
    return Path(path).suffix.lower() in INSTRUMENT_EXT


def from_sample(data: np.ndarray, sr: int, root: float, name: str = "") -> Instrument:
    x = data.astype(np.float32)
    if x.ndim == 1:
        x = x[:, None]
    return Instrument(name, [Zone(x[:, :2], sr, root)], "sample")


def load(path: str | Path, preset: int = 0) -> Instrument:
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".sf2":
        return load_sf2(p, preset)
    if ext == ".sfz":
        return load_sfz(p)
    raise InstrumentError(f"Format d'instrument non reconnu : {ext}")


# ----------------------------------------------------------------------------- SF2
_GEN_INSTRUMENT, _GEN_KEYRANGE, _GEN_VELRANGE, _GEN_SAMPLE = 41, 43, 44, 53
_RANGE_GENS = {_GEN_KEYRANGE, _GEN_VELRANGE}


def _chunks(buf: bytes, start: int, end: int) -> dict[str, tuple[int, int]]:
    """Sous-blocs RIFF entre start et end : identifiant -> (début des données, taille)."""
    out, pos = {}, start
    while pos + 8 <= end:
        cid, size = struct.unpack_from("<4sI", buf, pos)
        cid = cid.decode("latin-1")
        if cid == "LIST":
            out["LIST:" + buf[pos + 8 : pos + 12].decode("latin-1")] = (pos + 12, size - 4)
        else:
            out[cid] = (pos + 8, size)
        pos += 8 + size + (size & 1)
    return out


def _records(buf: bytes, chunk: tuple[int, int], fmt: str) -> list[tuple]:
    start, size = chunk
    step = struct.calcsize(fmt)
    return [struct.unpack_from(fmt, buf, start + i * step) for i in range(size // step)]


def _name(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("latin-1").strip()


class _SF2:
    def __init__(self, path: Path) -> None:
        buf = path.read_bytes()
        if buf[:4] != b"RIFF" or buf[8:12] != b"sfbk":
            raise InstrumentError("Ce fichier n'est pas une SoundFont SF2 valide.")
        top = _chunks(buf, 12, len(buf))
        try:
            sdta = _chunks(buf, *self._span(top["LIST:sdta"]))
            pdta = _chunks(buf, *self._span(top["LIST:pdta"]))
            s0, ssize = sdta["smpl"]
        except KeyError as exc:
            raise InstrumentError(f"SoundFont incomplète (bloc {exc} absent).") from exc
        self.smpl = np.frombuffer(buf, dtype="<i2", count=ssize // 2, offset=s0)
        self.phdr = _records(buf, pdta["phdr"], "<20sHHHIII")
        self.pbag = _records(buf, pdta["pbag"], "<HH")
        self.pgen = _records(buf, pdta["pgen"], "<HH")
        self.inst = _records(buf, pdta["inst"], "<20sH")
        self.ibag = _records(buf, pdta["ibag"], "<HH")
        self.igen = _records(buf, pdta["igen"], "<HH")
        self.shdr = _records(buf, pdta["shdr"], "<20sIIIIIBbHH")

    @staticmethod
    def _span(chunk: tuple[int, int]) -> tuple[int, int]:
        return chunk[0], chunk[0] + chunk[1]

    def preset_names(self) -> list[str]:
        out = []
        for name, num, bank, *_ in self.phdr[:-1]:
            out.append(f"{bank:03d}:{num:03d} {_name(name)}")
        return out

    def _zones(self, bags, gens, first: int, last: int, terminal_gen: int) -> tuple[dict, list[dict]]:
        """Zones (dict générateur -> valeur brute) ; la première sans terminal_gen est la zone globale."""
        zones = []
        for b in range(first, last):
            g0, g1 = bags[b][0], bags[b + 1][0]
            zones.append({op: amount for op, amount in gens[g0:g1]})
        glob = {}
        if zones and terminal_gen not in zones[0]:
            glob = zones.pop(0)
        return glob, [z for z in zones if terminal_gen in z]

    def build(self, preset: int) -> list[Zone]:
        if not 0 <= preset < len(self.phdr) - 1:
            raise InstrumentError("Préréglage introuvable dans la SoundFont.")
        pglob, pzones = self._zones(self.pbag, self.pgen, self.phdr[preset][3], self.phdr[preset + 1][3], _GEN_INSTRUMENT)
        out: list[Zone] = []
        cache: dict[tuple[int, int, int], np.ndarray] = {}
        for pz in pzones:
            pgen = {**pglob, **pz}
            ii = pgen[_GEN_INSTRUMENT]
            if ii >= len(self.inst) - 1:
                continue
            iglob, izones = self._zones(self.ibag, self.igen, self.inst[ii][1], self.inst[ii + 1][1], _GEN_SAMPLE)
            for iz in izones:
                gen = {**iglob, **iz}
                zone = self._zone(gen, pgen, cache)
                if zone is not None:
                    out.append(zone)
        return out

    def _zone(self, gen: dict, pgen: dict, cache: dict) -> Zone | None:
        si = gen[_GEN_SAMPLE]
        if si >= len(self.shdr) - 1:
            return None
        _n, start, end, sloop, eloop, rate, orig_pitch, correction, _link, stype = self.shdr[si]
        if stype & 0x8000:  # échantillon en ROM : absent du fichier
            return None

        def s16(op: int, default: int = 0, table: dict = gen) -> int:
            v = table.get(op, default)
            return v - 65536 if v >= 32768 else v

        def rng(op: int) -> tuple[int, int]:
            lo, hi = 0, 127
            for table in (gen, pgen):
                if op in table:
                    v = table[op]
                    lo, hi = max(lo, v & 0xFF), min(hi, v >> 8)
            return lo, hi

        start += s16(0) + 32768 * s16(4)
        end += s16(1) + 32768 * s16(12)
        sloop += s16(2) + 32768 * s16(45)
        eloop += s16(3) + 32768 * s16(50)
        start, end = max(0, start), min(len(self.smpl), end)
        if end - start < 2:
            return None
        key = (start, end, si)
        if key not in cache:
            cache[key] = (self.smpl[start:end].astype(np.float32) / 32768.0)[:, None]
        data = cache[key]
        lokey, hikey = rng(_GEN_KEYRANGE)
        lovel, hivel = rng(_GEN_VELRANGE)
        if lokey > hikey or lovel > hivel:
            return None
        root = s16(58, -1)
        if root < 0:
            root = orig_pitch if orig_pitch <= 127 else 60
        cents = 100 * (s16(51) + s16(51, 0, pgen)) + s16(52) + s16(52, 0, pgen) + correction
        mode = s16(54) & 3
        loop = None
        if mode in (1, 3) and start <= sloop < eloop <= end and eloop - sloop > 8:
            loop = (sloop - start, eloop - start)
        attenuation = max(0, s16(48) + s16(48, 0, pgen))  # centibels
        pan = max(-500, min(500, s16(17) + s16(17, 0, pgen))) / 500
        release_tc = s16(38, -12000) + s16(38, 0, pgen)
        release = float(np.clip(2 ** (release_tc / 1200), 0.03, 4.0))
        return Zone(
            data,
            sr=int(rate) or 44100,
            root=root - cents / 100,
            lokey=lokey,
            hikey=hikey,
            lovel=max(1, lovel),
            hivel=hivel,
            loop=loop,
            gain=10 ** (-attenuation / 200),
            pan=pan,
            release=release,
        )


def sf2_presets(path: str | Path) -> list[str]:
    return _SF2(Path(path)).preset_names()


def load_sf2(path: Path, preset: int = 0) -> Instrument:
    sf2 = _SF2(path)
    names = sf2.preset_names()
    if not names:
        raise InstrumentError("Cette SoundFont ne contient aucun son.")
    preset = min(max(0, preset), len(names) - 1)
    zones = sf2.build(preset)
    if not zones:
        raise InstrumentError("Ce préréglage ne contient aucun échantillon lisible.")
    return Instrument(path.stem, zones, "sf2", presets=names, preset_index=preset, files=[path])


# ----------------------------------------------------------------------------- SFZ
_NOTE_RE = re.compile(r"^([a-gA-G])([#b]?)(-?\d+)$")
_SEMITONE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_OPCODE_RE = re.compile(r"([A-Za-z0-9_]+)=")
_HEADER_RE = re.compile(r"<(\w+)>")


def sfz_note(value: str) -> int:
    """« 60 », « c4 » (= 60, convention SFZ), « f#3 », « eb2 »."""
    value = value.strip()
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    m = _NOTE_RE.match(value)
    if not m:
        raise ValueError(value)
    letter, acc, octave = m.groups()
    return 12 * (int(octave) + 1) + _SEMITONE[letter.lower()] + (1 if acc == "#" else -1 if acc == "b" else 0)


def _parse_opcodes(text: str) -> dict[str, str]:
    out = {}
    matches = list(_OPCODE_RE.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        value = text[m.end() : end].strip()
        if m.group(1) != "sample":
            value = value.split()[0] if value.split() else ""
        out[m.group(1)] = value
    return out


_DIRECTIVE_RE = re.compile(r'#define\s+(\$\w+)\s+(\S+)|#include\s+"([^"]+)"')
_VAR_RE = re.compile(r"\$\w+")


def aria_defines(root_dir: Path) -> dict[str, str]:
    """Variables déclarées dans un fichier ARIA `*.bank.xml` (Karoryfer : `$sample_dir`…), cherché au-dessus du SFZ."""
    out: dict[str, str] = {}
    for folder in (root_dir, *list(root_dir.parents)[:2]):
        try:
            banks = sorted(folder.glob("*.bank.xml"))
        except OSError:
            continue
        for bank in banks:
            try:
                text = bank.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for name, value in re.findall(r'<Define\s+name="(\$\w+)"\s+value="([^"]*)"', text, flags=re.I):
                out.setdefault(name, value)
        if out:
            break
    return out


def preprocess_sfz(text: str, root_dir: Path, defines: dict[str, str] | None = None, depth: int = 0) -> str:
    """Applique #define et #include (chemins relatifs au dossier du fichier .sfz principal)."""
    defines = aria_defines(root_dir) if defines is None else defines
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)

    def var(m: re.Match) -> str:
        name = m.group(0)
        if name in defines:
            return defines[name]
        # « $ART_$DYN » : la variable est le plus long nom défini au début (« $ART »), le reste est du texte.
        for cut in range(len(name) - 1, 1, -1):
            if name[:cut] in defines:
                return defines[name[:cut]] + name[cut:]
        return name

    def subst(chunk: str) -> str:
        return _VAR_RE.sub(var, chunk)

    out, pos = [], 0
    for m in _DIRECTIVE_RE.finditer(text):
        out.append(subst(text[pos : m.start()]))
        pos = m.end()
        if m.group(1):
            defines[m.group(1)] = subst(m.group(2))
        elif depth < 16:
            inc = root_dir / subst(m.group(3)).replace("\\", "/")
            try:
                out.append(preprocess_sfz(inc.read_text(encoding="utf-8", errors="replace"), root_dir, defines, depth + 1))
            except OSError:
                log.info("SFZ : fichier inclus introuvable : %s", inc)
        out.append("\n")
    out.append(subst(text[pos:]))
    return "".join(out)


def _cc_defaults(control: dict[str, str]) -> dict[int, float]:
    """Valeurs de départ des contrôleurs MIDI (set_ccN, set_hdccN) ; les autres valent 0."""
    cc: dict[int, float] = {}
    for k, v in control.items():
        m = re.fullmatch(r"set_(hd)?cc(\d+)", k)
        if m:
            try:
                cc[int(m.group(2))] = float(v) * (127 if m.group(1) else 1)
            except ValueError:
                pass
    return cc


def _region_active(r: dict[str, str], cc: dict[int, float]) -> bool:
    """Région jouée à l'attaque d'une note, contrôleurs au repos, premier tirage (pas de doublons)."""
    if r.get("trigger", "attack") not in ("attack", "first"):
        return False
    if any(k.startswith(("on_locc", "on_hicc")) for k in r):
        return False
    try:
        if float(r.get("lorand", 0)) > 0 or int(r.get("seq_position", 1)) != 1:
            return False
        for k, v in r.items():
            m = re.fullmatch(r"(lo|hi)(?:hd)?cc(\d+)", k)
            if m:
                value = cc.get(int(m.group(2)), 0.0)
                limit = float(v) * (127 if "hd" in k else 1)
                if (m.group(1) == "lo" and value < limit) or (m.group(1) == "hi" and value > limit):
                    return False
    except ValueError:
        return True
    return True


def parse_sfz(text: str, root_dir: Path | None = None, all_regions: bool = False) -> list[dict[str, str]]:
    """Régions avec leurs réglages hérités (<control>, <global>, <master>, <group>).

    Par défaut, seules les régions jouées normalement sont gardées (pas les variantes
    aléatoires, les bruits de relâchement ni les micros d'ambiance coupés au départ).
    """
    text = preprocess_sfz(text, root_dir or Path("."))
    levels = {"control": {}, "global": {}, "master": {}, "group": {}}
    regions: list[dict[str, str]] = []
    parts = _HEADER_RE.split(text)
    for i in range(1, len(parts), 2):
        header, body = parts[i].lower(), parts[i + 1]
        ops = _parse_opcodes(body)
        if header == "region":
            region = {**levels["global"], **levels["master"], **levels["group"], **ops}
            region["_default_path"] = levels["control"].get("default_path", "")
            cc = _cc_defaults(levels["control"])
            region["_cc"] = ",".join(f"{k}:{v:g}" for k, v in cc.items())
            if all_regions or _region_active(region, cc):
                regions.append(region)
        elif header in levels:
            levels[header] = ops
            if header == "global":
                levels["master"], levels["group"] = {}, {}
            elif header == "master":
                levels["group"] = {}
    return regions


def sfz_samples(path: str | Path) -> list[Path]:
    """Fichiers audio utilisés par un SFZ (pour l'export et pour ne pas les importer un par un)."""
    p = Path(path)
    out = []
    try:
        regions = parse_sfz(p.read_text(encoding="utf-8", errors="replace"), p.parent, all_regions=True)
    except OSError:
        return []
    for r in regions:
        if "sample" in r and not r["sample"].startswith("*"):
            out.append((p.parent / r["_default_path"].replace("\\", "/") / r["sample"].replace("\\", "/")).resolve())
    return list(dict.fromkeys(out))


def load_sfz(path: Path) -> Instrument:
    import soundfile as sf

    regions = parse_sfz(path.read_text(encoding="utf-8", errors="replace"), path.parent)
    info: dict[Path, tuple[int, int]] = {}  # fichier -> (nombre d'échantillons, fréquence)
    zones: list[Zone] = []
    files: list[Path] = [path]
    for r in regions:
        if "sample" not in r or r["sample"].startswith("*"):
            continue
        sample = (path.parent / r["_default_path"].replace("\\", "/") / r["sample"].replace("\\", "/")).resolve()
        try:
            if sample not in info:
                i = sf.info(str(sample))
                info[sample] = (i.frames, i.samplerate)
                files.append(sample)
            frames, sr = info[sample]

            def note(name: str, default: int) -> int:
                return sfz_note(r[name]) if name in r else default

            key = note("key", -1)
            lokey = note("lokey", key if key >= 0 else 0)
            hikey = note("hikey", key if key >= 0 else 127)
            center = note("pitch_keycenter", key if key >= 0 else 60)
            cc = {int(k): float(v) for k, v in (kv.split(":") for kv in r.get("_cc", "").split(",") if kv)}
            cents = float(r.get("tune", 0)) + 100 * float(r.get("transpose", 0))
            amp = float(r.get("amplitude", 100)) / 100
            for k, v in r.items():
                # Réglages pilotés par un contrôleur MIDI, à sa valeur de départ (set_ccN).
                m = re.fullmatch(r"(tune|pitch|amplitude)_(?:on)?cc(\d+)", k)
                if m:
                    try:
                        depth = float(v) * cc.get(int(m.group(2)), 0.0) / 127
                    except ValueError:
                        continue
                    if m.group(1) == "amplitude":
                        amp *= depth / 100
                    else:
                        cents += depth
            offset = int(r.get("offset", 0))
            end = min(frames, int(r["end"]) + 1) if "end" in r else frames
            if end - offset < 2:
                continue
            mode = r.get("loop_mode", r.get("loopmode", "no_loop"))
            loop = None
            ls, le = r.get("loop_start", r.get("loopstart")), r.get("loop_end", r.get("loopend"))
            if mode in ("loop_continuous", "loop_sustain") and ls is not None and le is not None:
                a, b = int(ls) - offset, int(le) - offset
                if 0 <= a < b <= end - offset:
                    loop = (a, b)
        except (ValueError, OSError, RuntimeError) as exc:
            log.warning("Région SFZ ignorée (%s) : %s", r.get("sample"), exc)
            continue
        zones.append(
            Zone(
                _LazySample(sample, offset, end),
                sr=sr,
                root=center - cents / 100,
                lokey=lokey,
                hikey=hikey,
                lovel=max(1, int(r.get("lovel", 1))),
                hivel=int(r.get("hivel", 127)),
                loop=loop,
                gain=10 ** (float(r.get("volume", 0)) / 20) * amp,
                pan=max(-1.0, min(1.0, float(r.get("pan", 0)) / 100)),
                release=float(np.clip(float(r.get("ampeg_release", DEFAULT_RELEASE)), 0.03, 4.0)),
            )
        )
    if not zones:
        raise InstrumentError("Aucun échantillon lisible dans ce fichier SFZ.")
    return Instrument(path.stem, zones, "sfz", files=files)


# ----------------------------------------------------------------------------- écoute et analyse
def render_note(instrument: Instrument, note: int | None = None, seconds: float = 2.5, sr: int = 44100) -> np.ndarray:
    """Joue une seule note de l'instrument (tenue puis relâchée) : sert à l'écoute et à l'analyse."""
    from sonotheque.audio.engine import SamplerEngine

    lo, hi = instrument.key_range
    if note is None:
        note = 60 if lo <= 60 <= hi else (lo + hi) // 2
    eng = SamplerEngine(sr)
    eng.set_instrument(instrument)
    eng.volume = 1.0
    eng.note_on(note, 100)
    held = int(sr * seconds * 0.7)
    a = eng.render(held)
    eng.note_off(note)
    b = eng.render(int(sr * seconds) - held)
    return np.concatenate([a, b])


def read_audio(path: str | Path, max_seconds: float | None = None) -> tuple[np.ndarray, int, float]:
    """Lit un son (n, canaux) ; pour un instrument SF2/SFZ, rend une note. Renvoie (données, fréquence, durée totale)."""
    if is_instrument(path):
        sr = 44100
        data = render_note(load(path), sr=sr)
        return data, sr, len(data) / sr
    import soundfile as sf

    info = sf.info(str(path))
    frames = info.frames if max_seconds is None else int(min(info.frames, max_seconds * info.samplerate))
    data, sr = sf.read(str(path), frames=frames, dtype="float32", always_2d=True)
    return data, sr, info.duration
