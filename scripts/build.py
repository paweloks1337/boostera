#!/usr/bin/env python3
"""BOOSTERA AI - generator klipów (GitHub Actions)."""
import csv, hashlib, json, math, os, random, re, subprocess, sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
OUT = ROOT / "out"
HISTORY = ROOT / "history.json"
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm")
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]

TITLES = [
    "{h} - nikt tego nie przewidział 😳",
    "{h}, który wszedł z buta 🔥",
    "Poczekaj do końca... {h} robi robotę",
    "{h} i cała ekipa w szoku",
    "Czemu nikt mi tego wcześniej nie pokazał? 🔥",
    "Ten klip wygrywa internet dzisiaj 😂",
    "Przewiń i zobacz do końca 👀",
    "Takie rzeczy tylko w CS2 🎯",
    "{h} z kategorii: nie do uwierzenia",
    "Ten moment musisz zobaczyć 🎮",
]
OPENERS = [
    "Takie momenty sprawiają, że warto oglądać do końca.",
    "Zobacz, jak szybko robi się gorąco w CS2.",
    "Gaming potrafi zaskoczyć w sekundę.",
    "Ten fragment został w głowie na dłużej.",
    "Sam nie wiem, co tu się właśnie wydarzyło.",
]
BRIDGES = [
    "Chcesz sprawdzić, co dzieje się na boostera.game?",
    "Zajrzyj na boostera.game i zobacz sam.",
    "Na boostera.game znajdziesz więcej gamingowych emocji.",
    "Jeśli lubisz CS2, rzuć okiem na boostera.game.",
]
CTAS = [
    "Wejdź na boostera.game 👉",
    "Odwiedź boostera.game już dziś 👉",
    "Sprawdź boostera.game - link w bio 👉",
]
BASE_TAGS = ["#cs2", "#counterstrike2", "#gaming", "#gamingpl", "#boostera", "#reklama"]
EXTRA_TAGS = ["#fyp", "#dlaciebie", "#skiny", "#highlight", "#clutch", "#polska",
              "#gracz", "#memy", "#viral", "#dc"]
KEYWORDS = {"ace": "Ace", "clutch": "Clutch", "awp": "AWP", "skin": "Skin",
            "noż": "Nóż", "skrzyn": "Skrzynka", "headshot": "Headshot", "rush": "Rush"}


def run(cmd):
    cmd = [str(c) for c in cmd]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("BŁĄD KOMENDY:", " ".join(cmd))
        print(r.stderr[-1500:])
        raise RuntimeError("komenda nie powiodła się: " + cmd[0])
    return r.stdout


def probe(path):
    out = run(["ffprobe", "-v", "error", "-print_format", "json",
               "-show_streams", "-show_format", path])
    j = json.loads(out)
    dur = float(j["format"].get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in j["streams"])
    return dur, has_audio


def load_cfg():
    cfg = {"mode": "split", "count": 3, "captions": True,
           "max_len": 45, "whisper_model": "small"}
    p = ROOT / "config.json"
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8")))
    if os.environ.get("MODE"):
        cfg["mode"] = os.environ["MODE"]
    if os.environ.get("COUNT"):
        cfg["count"] = int(os.environ["COUNT"])
    if os.environ.get("CAPTIONS"):
        cfg["captions"] = os.environ["CAPTIONS"].lower() == "true"
    if os.environ.get("MAX_LEN"):
        cfg["max_len"] = int(os.environ["MAX_LEN"])
    cfg["max_len"] = max(10, min(55, int(cfg["max_len"])))
    cfg["count"] = max(1, min(10, int(cfg["count"])))
    return cfg


def load_history():
    if HISTORY.exists():
        try:
            return json.loads(HISTORY.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"used_top": [], "titles": []}


def candidates(role):
    items = []
    d = ROOT / "media" / role
    d.mkdir(parents=True, exist_ok=True)
    for p in sorted(d.iterdir()):
        if p.suffix.lower() in VIDEO_EXT:
            items.append({"key": f"{role}/{p.name}", "path": p,
                          "author": "własny plik", "license": "własny plik / zgoda"})
    csvp = ROOT / "sources.csv"
    if csvp.exists():
        with open(csvp, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if (row.get("role") or "").strip().lower() != role:
                    continue
                url = (row.get("url") or "").strip()
                if not url:
                    continue
                ok = (row.get("rights_ok") or "").strip().lower()
                if ok not in ("tak", "yes", "true", "1"):
                    print("POMINIĘTO (prawa niepotwierdzone):", url)
                    continue
                items.append({"key": url, "url": url,
                              "author": (row.get("author") or "").strip(),
                              "license": (row.get("license") or "").strip()})
    return items


def fetch(item, role):
    if "path" in item:
        return item["path"]
    name = hashlib.md5(item["url"].encode()).hexdigest()[:10]
    dest = WORK / "dl" / f"{role}_{name}.mp4"
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        run(["yt-dlp", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
             "--merge-output-format", "mp4", "--no-playlist", "-o", dest, item["url"]])
    return dest


def prep(src, T, dest):
    _, has_audio = probe(src)
    cmd = ["ffmpeg", "-y", "-i", src]
    if not has_audio:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    cmd += ["-t", f"{T:.2f}", "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
            "-vf", "fps=30,setsar=1"] + ENC + ["-shortest", dest]
    run(cmd)


def transcribe(path, model_size):
    from faster_whisper import WhisperModel
    wav = WORK / "audio.wav"
    run(["ffmpeg", "-y", "-i", path, "-vn", "-ac", "1", "-ar", "16000", wav])
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(wav), language="pl",
                                   word_timestamps=True, vad_filter=True)
    words = []
    for s in segments:
        for w in (s.words or []):
            t = w.word.strip()
            if t:
                words.append((w.start, w.end, t))
    return words


def ass_time(t):
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def make_ass(words, path, margin_v):
    head = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding\n"
        f"Style: Default,DejaVu Sans,80,&H0000FFFF,&H0000FFFF,&H00000000,&H64000000,"
        f"-1,0,0,0,100,100,0,0,1,7,2,2,60,60,{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n")
    lines = []
    for i in range(0, len(words), 3):
        g = words[i:i + 3]
        start = g[0][0]
        end = max(g[-1][1], start + 0.3)
        text = " ".join(w[2] for w in g).upper().replace("{", "").replace("}", "")
        lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{text}")
    Path(path).write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


def hint_from(words):
    text = " ".join(w[2].lower() for w in words)
    for k, v in KEYWORDS.items():
        if re.search(r"\b" + k, text):
            return v
    return None


def write_copy(hint, hist):
    h = hint or "Ten moment"
    title = random.choice(TITLES).format(h=h)
    for _ in range(80):
        if title not in hist["titles"][-300:]:
            break
        title = random.choice(TITLES).format(h=h)
    desc = " ".join([random.choice(OPENERS), random.choice(BRIDGES), random.choice(CTAS)])
    desc += "\nTreść reklamowa. Tylko 18+."
    tags = " ".join(BASE_TAGS + random.sample(EXTRA_TAGS, 3))
    return title, desc, tags


def compose_split(prep_path, bottom, T, ass, final):
    filt = ("[0:v]scale=1080:1152:force_original_aspect_ratio=increase,crop=1080:1152,setsar=1[t];"
            "[1:v]scale=1080:768:force_original_aspect_ratio=increase,crop=1080:768,setsar=1,fps=30[b];"
            "[t][b]vstack=inputs=2[s];")
    filt += f"[s]ass={ass}[v]" if ass else "[s]null[v]"
    run(["ffmpeg", "-y", "-i", prep_path, "-stream_loop", "-1", "-i", bottom,
         "-filter_complex", filt, "-map", "[v]", "-map", "0:a",
         "-t", f"{T:.2f}"] + ENC + ["-movflags", "+faststart", final])


def compose_vertical(prep_path, ass, dest):
    filt = ("[0:v]split[a][b];"
            "[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30:5[bg];"
            "[b]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[s];")
    filt += f"[s]ass={ass}[v]" if ass else "[s]null[v]"
    run(["ffmpeg", "-y", "-i", prep_path, "-filter_complex", filt,
         "-map", "[v]", "-map", "0:a"] + ENC + [dest])


def insert_banner(base, banner, bdur, n, final):
    """Klip stoi w 0:02, baner leci na środku z dźwiękiem, potem klip rusza dalej."""
    a = WORK / f"seg_a_{n}.mp4"
    b = WORK / f"seg_b_{n}.mp4"
    c = WORK / f"seg_c_{n}.mp4"
    frame = WORK / f"frame_{n}.png"
    run(["ffmpeg", "-y", "-t", "2.0", "-i", base] + ENC + [a])
    run(["ffmpeg", "-y", "-ss", "2.0", "-i", base, "-frames:v", "1", frame])
    filt = ("[1:v]scale=1080:-2,setsar=1,fps=30[bn];[0:v]setsar=1[bg];"
            "[bg][bn]overlay=(W-w)/2:(H-h)/2:shortest=1[v];"
            "[1:a]aresample=44100,aformat=channel_layouts=stereo[a]")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-t", f"{bdur:.2f}", "-i", frame,
         "-i", banner, "-filter_complex", filt, "-map", "[v]", "-map", "[a]",
         "-t", f"{bdur:.2f}"] + ENC + [b])
    run(["ffmpeg", "-y", "-ss", "2.0", "-i", base] + ENC + [c])
    lst = WORK / f"list_{n}.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in (a, b, c)), encoding="utf-8")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst] + ENC +
        ["-movflags", "+faststart", final])


def make_one(item, n, cfg, hist, pools, stamp):
    tops, bottoms, banners = pools
    mode = cfg["mode"]
    src = fetch(item, "top")
    dur, _ = probe(src)
    if dur < 10:
        raise RuntimeError("materiał krótszy niż 10 s")
    T = min(dur, cfg["max_len"])
    banner, bdur = None, 0
    if mode == "banner":
        if not banners:
            raise RuntimeError("brak baneru: wgraj plik do media/banner/ albo dodaj role=banner do sources.csv")
        banner = fetch(random.choice(banners), "banner")
        bdur, b_audio = probe(banner)
        if not b_audio:
            raise RuntimeError("baner nie ma dźwięku (program wymaga słyszalnego dźwięku)")
        T = min(T, 59 - bdur)
        if bdur > 13 or T < 10 or T < 4 + bdur:
            raise RuntimeError("baner za długi względem klipu (musi skończyć się do połowy klipu i do 0:15)")
    elif not bottoms:
        raise RuntimeError("brak klipów Boostery: wgraj pliki do media/bottom/")

    WORK.mkdir(parents=True, exist_ok=True)
    p = WORK / f"prep_{n}.mp4"
    prep(src, T, p)

    words = []
    if cfg["captions"]:
        try:
            words = transcribe(p, cfg["whisper_model"])
        except Exception as e:
            print("Napisy pominięte:", e)
    ass = None
    if words:
        ass = WORK / f"sub_{n}.ass"
        make_ass(words, ass, 808 if mode == "split" else 420)

    final = OUT / f"{stamp}_{n}_{mode}.mp4"
    if mode == "split":
        compose_split(p, fetch(random.choice(bottoms), "bottom"), T, ass, final)
    else:
        base = WORK / f"vert_{n}.mp4"
        compose_vertical(p, ass, base)
        insert_banner(base, banner, bdur, n, final)

    title, desc, tags = write_copy(hint_from(words), hist)
    final.with_suffix(".txt").write_text(
        f"TYTUŁ:\n{title}\n\nOPIS:\n{desc}\n\nHASHTAGI:\n{tags}\n\n"
        f"ŹRÓDŁO: {item['key']}\nAUTOR: {item['author']}\nPRAWA: {item['license']}\n\n"
        "PRZED PUBLIKACJĄ: włącz oznaczenie treści reklamowej, publikuj z jednego konta, "
        "w ciągu 10 dni od zrobienia klipu, ustaw odbiorców 18+.\n", encoding="utf-8")
    hist["used_top"].append(item["key"])
    hist["titles"].append(title)
    print("GOTOWE:", final.name, "-", title)


def main():
    cfg = load_cfg()
    OUT.mkdir(exist_ok=True)
    WORK.mkdir(exist_ok=True)
    hist = load_history()
    tops = candidates("top")
    bottoms = candidates("bottom")
    banners = candidates("banner")
    print(f"Tryb: {cfg['mode']}, klipów: {cfg['count']}, materiałów: {len(tops)}")
    if not tops:
        print("BRAK MATERIAŁÓW: wgraj nagrania do media/top/ albo dodaj wiersze do sources.csv (rights_ok=tak).")
        sys.exit(1)
    order = [t for t in tops if t["key"] not in hist["used_top"]]
    if not order:
        print("Wszystkie materiały już użyte - zaczynam od nowa. Dodaj nowe!")
        hist["used_top"] = []
        order = list(tops)
    random.shuffle(order)
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M")
    made = 0
    for item in order:
        if made >= cfg["count"]:
            break
        try:
            make_one(item, made + 1, cfg, hist, (tops, bottoms, banners), stamp)
            made += 1
        except Exception as e:
            print("Klip pominięty:", item["key"], "-", e)
    HISTORY.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Zrobiono klipów: {made}")
    if made == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
