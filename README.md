# HookLab – echipa neXtPlease!

HookLab descoperă momentele dintr-o piesă care merită promovate, explică de ce le-a ales și le transformă în clipuri verticale gata de postat pe TikTok și Instagram.

Acest fișier e **contractul tehnic**. Claude Code îl citește la începutul fiecărui prompt. Dacă ceva din cod nu se potrivește cu README-ul, README-ul are dreptate.

> Codul din `app/` și `web/` se scrie **doar la hackathon** (12 decembrie, 10:00–22:00). Până atunci **fișierele de cod nu există**: le creează prompturile din HQ, pe 12 decembrie.
>
> **Regula fișierelor:** fiecare prompt creează sau modifică **doar** fișierele proprietarului lui (secțiunea 2). Nimeni nu creează fișiere în plus (`utils.py`, teste, `requirements.txt`, alt `README`). Singura excepție: promptul lui Eduard creează `app/__init__.py`, gol.

---

## 1. Input și output

**Input (formularul din pagină, `POST /jobs`):**

| Câmp | Obligatoriu | Valori |
| --- | --- | --- |
| `mp3` | da | fișier `.mp3` (maximum 50 MB) sau `.mp4` (maximum 500 MB), minimum 30 de secunde. MP4-ul trebuie să aibă imagine și sunet |
| `source_mode` | nu | `library` (implicit), `stock` sau `mixed` pentru MP3 și MP4. MP4 permite și `original`, `both` (original + local), `original_stock` sau `all` |
| `lyrics_txt` | nu | fișier `.txt` cu versurile corecte |
| `artist` | nu | text, de exemplu „Nume Artist” |
| `title` | nu | text, de exemplu „Titlul piesei” |
| `language` | nu | `ro`, `en`, `es` sau `auto` (implicit `auto`) |
| `vibe` | nu | `auto`, `party`, `summer`, `sad`, `night`, `love` (implicit `auto`) |
| `font` | nu | `montserrat` sau `anton` pentru karaoke (implicit `montserrat`) |

**Output (în `outputs/<job_id>/`):**
- Planul include 3 hook-uri și șabloanele `karaoke`, `pov`, `beatcut`. Karaoke folosește versuri temporizate. Când nu sunt disponibile suficiente cuvinte, pipeline-ul folosește POV. Fiecare clip are 1080×1920, 30 fps și 8–20 secunde. Numărul de variante depinde de sursele și șabloanele disponibile;
- lângă fiecare clip, `clip_XX_credits.txt` cu sursa fundalului;
- `texte.txt` cu toate caption-urile și hashtag-urile;
- `job.json` cu tot ce s-a calculat (formatul din `fake_job.json`);
- la cerere, un ZIP cu clipurile, creditele și `texte.txt`.

---

## 2. Modulele și proprietarii

Fiecare om modifică **doar fișierele lui**. Așa nu apar conflicte în Git.

| Fișier | Funcția principală | Proprietar | Laptop |
| --- | --- | --- | --- |
| `app/hooks.py` | `find_hooks(mp3_path)` și `refine_hooks(hooks, words_by_hook, downbeats)` | Nicola | Varu-dezosatu |
| `app/render.py` | `render_clip(job, hook_index, template, out_path, backgrounds, text=None)` | Nicola | Varu-dezosatu |
| `app/beatcut.py` | `render_beatcut(job, hook_index, out_path, backgrounds, text)` | Claudiu | Gaming |
| `app/lyrics.py` | `get_words(mp3_path, out_dir, hooks, language="auto", lyrics_txt=None)` | Claudiu | Gaming |
| `app/captions.py` | `make_captions(lyrics_text, language, vibe=None, artist="", title="")` | Sorin | Corporate |
| `app/server.py` | aplicația FastAPI | Eduard | Mac Intel |
| `app/pipeline.py` | `run_job(job_id)` | Eduard | Mac Intel |
| `web-app/src/` | interfața React | Sorin | Corporate |
| `docs/documentatie_tehnica.html` + `.pdf`, `docs/ghid_utilizator.html` + `.pdf` | documentația (secțiunea 14) | Sorin | Corporate |
| `assets/*.md`, `assets/*.json`, `assets/*.txt`, `assets/*.csv`, `docs/descriere_juriu.md` | stilul, textele de rezervă, refrenele, creditele, descrierea pentru juriu | Andrei | M1 |
| `assets/brand/`, `docs/design_pagina_*.png` | logo-ul și machetele paginii (vin gata în kit, nu se modifică) | – | – |

---

## 3. Ordinea pașilor și progresul

| Pas | `status.step` | Modul | `status.percent` | Ce vede utilizatorul |
| --- | --- | --- | --- | --- |
| În așteptare | `queued` | – | 0 | „Piesa a fost primită” |
| Hook-uri | `hooks` | `hooks.find_hooks` | 0–15 | **cardurile celor 3 hook-uri, cu ▶, imediat după pas** |
| Versuri | `lyrics` | `lyrics.get_words`, apoi `hooks.refine_hooks` | 15–40 | „Se transcriu versurile hook-urilor” |
| Texte | `captions` | `captions.make_captions` | în paralel cu randarea locală | textele apar când răspunde Claude |
| Clipuri | `render` | `render.render_clip` | 50–100 | clipurile apar pe rând, sub hook-ul lor |
| Gata | `done` | – | 100 | totul, plus „Descarcă tot (ZIP)” |
| Eroare | `error` | – | – | `status.text`, un mesaj scurt în română |

- `status.text` descrie pasul în română, de exemplu „Se generează clipul 4 din 9”.
- Karaoke și Beatcut pot începe în paralel cu textele pentru videoclipul original sau pentru biblioteca locală când vibe-ul a fost ales manual. Cu vibe automat, variantele din bibliotecă așteaptă vibe-ul ales pentru job. Clipurile locale și cele Pexels continuă în paralel după stabilirea vibe-ului.
- Dacă și textele vin din rezervă și vibe-ul e `auto`, vibe-ul e `party`.
- `status.simulated` listează pașii simulați în modul mixt (vezi secțiunea 9).

---

## 4. Hook-urile

### 4.1 Ritmul și măsurile
- Piesa se încarcă mono, `sr=22050`. Beat-urile vin din `librosa.beat.beat_track` (în secunde).
- **Începutul măsurii:** din cele 4 poziții posibile (beat-urile 0, 1, 2, 3, apoi din 4 în 4), se alege poziția cu cea mai mare sumă a `onset_strength` pe beat-urile ei. Acelea sunt `downbeats`.
- `job.json` păstrează `beats` și `downbeats` pentru toată piesa.

### 4.2 Durata clipului
- Fiecare hook începe pe un `downbeat` și durează un număr întreg de măsuri.
- Dintre variantele de 8 și 4 măsuri care produc trei fragmente fără suprapunere, se preferă durata cea mai apropiată de 15 s, în intervalul 8–20 s. Dacă niciuna nu permite trei fragmente, se încearcă alte durate întregi în măsuri, în același interval.
- Candidații sunt fragmente care încep pe fiecare `downbeat` și **se termină înainte de sfârșitul piesei**.
- **Piese fără ritm clar** (sub 16 beat-uri), sau fără trei fragmente aliniate posibile: se folosesc fragmente de 15 s la fiecare 2 s, cu `bars = 0`. Dacă nici acestea nu încap de trei ori, se folosește durata `min(15 s, durata piesei / 3)` și se includ trei intervale consecutive. Piesele sub 30 s sunt respinse.

### 4.3 Hook Score (0–10)
Pentru fiecare fragment candidat:
- `repetition`: cât de mult seamănă fragmentul cu alt fragment din piesă care nu se suprapune cu el. Chroma se face medie pe fiecare beat (`librosa.util.sync`). **Fiecare vector chroma se centrează** (se scade media celor 12 valori) și se împarte la norma lui: chroma e mereu pozitivă, deci fără centrare similaritatea iese mare între aproape orice două fragmente și nu mai deosebește refrenul de rest. Două fragmente se compară beat cu beat (similaritate cosinus medie, între −1 și 1). Valoarea brută a fragmentului = cea mai mare similaritate cu un alt fragment care nu se suprapune;
- `energy`: energia RMS medie a fragmentului;
- `contrast`: raportul dintre RMS-ul primelor 2 secunde și RMS-ul celor 2 secunde de dinainte.

**Toate trei devin note de la 0 la 10** ca percentilă față de ceilalți candidați (cel mai mic = 0, cel mai mare = 10), așa că se pot aduna.

`score = 0,5 × repetition + 0,3 × energy + 0,2 × contrast`, apoi **−3** dacă fragmentul începe în primele 10 secunde sau se termină în ultimele 10 secunde, rotunjit la o zecimală și limitat la 0–10.

### 4.4 Cele 3 tipuri de momente (trei părți diferite din piesă)
| Index | `type` | `label` pe pagină | Cum se alege | `suggested` |
| --- | --- | --- | --- | --- |
| 0 | `refren` | Refren | scorul cel mai mare | `karaoke` |
| 1 | `crestere` | Creștere | `contrast` cel mai mare, dintre fragmentele care nu seamănă cu hook-ul 0. **Se mută cu o măsură mai devreme** (startul și sfârșitul; durata rămâne), ca momentul tare să vină după ~2 secunde | `beatcut` |
| 2 | `distinct` | Moment distinct | `energy` cea mai mare, dintre fragmentele care nu seamănă cu hook-urile 0 și 1 | `pov` |

- „Nu seamănă” înseamnă similaritate chroma (centrată, brută) sub 0,8 și nicio suprapunere în timp. Pragul 0,8 se verifică la testul pe 5 piese și se poate ajusta în `hooks.py` (constanta `SIM_PRAG`).
- Dacă nu există un fragment care să respecte regula, se ia cel mai diferit dintre cele rămase. Scorul lui mic spune sincer că e un moment mai slab.
- `reason` e o propoziție scurtă în română, construită din cifre, de exemplu „se repetă de 4 ori, energie peste 80% din piesă”.
- Pe pagină scrie **„Hook Score”** și **„secțiune repetată”**, niciodată „viral” sau „scor viral”.

### 4.5 Ajustarea după versuri (`refine_hooks`)
După ce `lyrics.py` dă cuvintele fiecărui hook:
- dacă startul taie un cuvânt (startul cade între `start` și `end` al unui cuvânt), hook-ul se mută la `downbeat`-ul anterior, cu aceeași durată;
- `has_vocals = true` dacă în hook sunt cel puțin 4 cuvinte;
- dacă nu există un downbeat anterior, începutul rămâne la poziția inițială, iar cuvântul incomplet este exclus din subtitrare;
- `hooks[i].words` primește doar cuvintele din intervalul final, cu timpi **absoluți** (secunde de la începutul piesei).

`assets/chorus.txt` are secunda refrenului notată de om pentru piesele de test. `hooks.py` o folosește doar în testul din linia de comandă.

---

## 5. Versurile (`lyrics.py`)

- Whisper transcrie **întreaga piesă** din audio-ul încărcat o singură dată cu `faster_whisper.decode_audio(mp3_path, sampling_rate=16000)`. Pipeline-ul extrage cuvintele din intervalele hook-urilor, cu 4 secunde înainte și 2 după pentru ajustarea începutului. Dacă unui hook îi lipsesc cuvintele necesare pentru karaoke, încearcă o transcriere locală și o folosește când aceasta recuperează suficiente cuvinte.
- `language`: `ro`, `en` sau `es` se dau direct lui Whisper. La `auto`, limba se detectează pentru piesă.
- Modelul implicit este `large-v3` pe CUDA când `torch` detectează GPU, altfel `medium` pe CPU cu `int8`. CPU nu necesită `torch`. Pentru o probă locală poți seta `HOOKLAB_WHISPER_DEVICE=cpu` și `HOOKLAB_WHISPER_MODEL=base`. Prima utilizare descarcă modelul în cache.
- `word_timestamps=True`, `vad_filter=True`. Se păstrează doar cuvintele cu `probability ≥ 0,3`. Pentru cuvintele sub prag se păstrează intervalul pentru verificare manuală, iar textul estimat se elimină. Intervalele apropiate la cel mult 0,3 s se reunesc.
- **Demucs e oprit implicit și nu e în `requirements.txt`** (instalarea lui poate schimba versiunea de torch). Pornește doar cu `HOOKLAB_DEMUCS=1`, după `pip install demucs` (prin `sys.executable -m demucs --two-stems=vocals`).
- **Versurile corecte:** dacă există `lyrics_txt`, pentru fiecare hook se caută în fișier bucata care se potrivește cel mai bine cu ce a auzit Whisper (`difflib.SequenceMatcher` pe cuvinte normalizate: litere mici, fără diacritice, fără punctuație). Unde potrivirea e cuvânt-la-cuvânt, se afișează cuvântul din fișier, cu timpii de la Whisper.
- Modelul se încarcă o singură dată (variabilă globală). Funcția `load_model()` e separată, ca serverul să o poată apela la pornire.
- Fiecare `word` e curățat de spații la capete (Whisper le dă cu spațiu în față).
- Rezultatul conține `language`, `words_by_hook` (liste de `{word, start, end}`), `review_by_hook` (liste de `{start, end}`) și `sections`, cu secunde absolute față de începutul piesei. Se salvează în `out_dir/words.json`. Pipeline-ul expune secțiunile în `lyrics_sections`. Dacă transcrierea eșuează, pipeline-ul continuă cu un mesaj de eroare pe card, iar utilizatorul poate introduce versurile manual.

---

## 6. Textele (`captions.py`)

- Modelul `claude-sonnet-5-5`, cheia din `.env` (`ANTHROPIC_API_KEY`), buget de 45 de secunde pentru caption-uri, inclusiv reîncercarea după un JSON invalid.
- **Totul în limba piesei** (`detected_language`). Dacă nu există versuri (piesă fără voce), textele se fac pe baza artistului, titlului și vibe-ului.
- Răspunsul cerut e doar JSON: `vibe` (doar dacă nu a fost dat), 5 caption-uri (maximum 100 de caractere, cu artistul și titlul dacă există), 5–8 hashtag-uri, 5 texte POV (maximum 60 de caractere).
- Hashtag-uri: `#NumeArtist` și `#TitluPiesa` (fără spații și fără diacritice), plus vibe-ul, plus 2–4 generale potrivite limbii (de exemplu `#muzicaromaneasca` la română).
- Înainte de `json.loads` se scot marcajele de cod markdown. Dacă JSON-ul e invalid, se mai încearcă o dată.
- **Rezerva** (fără internet, fără credit, eroare): `assets/fallback_captions.json` și `assets/pov_texts.json`, în română, engleză sau spaniolă când limba este acceptată de rezerva locală, cu engleza ca rezervă pentru celelalte limbi. Artistul și titlul se adaugă și la rezervă.
- **A doua rezervă:** dacă fișierele de rezervă lipsesc sau nu sunt JSON valid, `captions.py` folosește câteva texte scrise direct în cod. Pasul de texte nu are voie să oprească aplicația.
- Rezultatul: `{"vibe", "captions", "hashtags", "pov_texts", "source": "api" | "fallback"}`. `vibe` e mereu completat: cel primit, altfel cel ales de Claude, la rezervă `party`.

---

## 7. Clipurile

### 7.1 Planul de clipuri (îl face `pipeline.py`)
- Pentru fiecare hook: `karaoke`, `pov`, `beatcut`, în ordinea asta. Total 9.
- Dacă hook-ul are `has_vocals = false`, în locul lui `karaoke` se face un al doilea `pov`, cu alt text POV.
- Șabloanele încă nescrise (care lipsesc din `render.TEMPLATES`) se sar.
- **Fundalurile:** pentru fiecare piesă se amestecă fundalurile din `assets/backgrounds/<vibe>/` și din vibe-ul înrudit (`party`↔`summer`, `sad`↔`night`, `love`↔`night`). Fiecare clip primește alt fundal. Beatcut primește o listă de 4–6 fundaluri. Lista folosită se salvează în câmpul `backgrounds` al clipului (pentru credite).
- Fiecare clip primește un caption din cele 5, prin rotație, și un text POV diferit.
- Clipurile se adaugă în `job.json` de la început, cu `status: "pending"`, și devin `ok` sau `error` pe rând.
- Paralelism: `HOOKLAB_WORKERS` (implicit 2).

### 7.2 Stilurile (detaliile vizuale în `assets/style.md`)
| Șablon | Cum arată |
| --- | --- |
| `karaoke` | rândul de vers în zona de jos-centru, cuvântul cântat se colorează (efectul `\kf` din ASS). Rânduri de maximum 5 cuvinte sau rupte la o pauză mai mare de 0,6 s. **Pe ecran e un singur rând odată:** un rând dispare cel târziu când apare următorul |
| `pov` | un text POV mare în partea de sus, peste fundal |
| `beatcut` | fundalul se schimbă la fiecare al doilea beat, cu primul rând de vers sus (fără text dacă hook-ul nu are voce) |

**Pe clip nu apar emoji, nu apare „Artist – Titlu” și nu apare nicio etichetă AI.**

### 7.3 Reguli de randare (pentru toate stilurile)
- Encoder: `h264_nvenc` dacă există, altfel `h264_videotoolbox`, altfel `libx264`. Dacă encoderul ales dă eroare, clipul se reîncearcă o dată cu `libx264`.
- **Exportul (identic pentru toate):** `-profile:v high -pix_fmt yuv420p -r 30 -b:v 8M -maxrate 10M -bufsize 16M -c:a aac -b:a 192k -ar 44100 -movflags +faststart`.
- **Audio:** segmentul hook-ului, `afade` la intrare (0,3 s) și la ieșire (0,5 s), apoi `loudnorm=I=-14:TP=-1.5:LRA=11`.
- **Fundal:** intrare cu `-stream_loop -1`, pornit de la o secundă aleatorie, adus la 1080×1920 (`scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1`), întunecat ușor (`eq=brightness=-0.08`). Ieșirea are `-t <durata hook-ului>`.
- **Beatcut:** câte o intrare ffmpeg pentru **fiecare** segment (`-ss <start aleator> -t <lungimea segmentului> -i <fundal>`; același fișier poate apărea de mai multe ori), apoi `concat`. Așa nu e nevoie de `split`, iar ffmpeg nu ține în memorie cadre de care nu are încă nevoie (testat: 16 segmente, 16 s, merge).
- **Textul:** fișiere `.ass` cu `PlayResX: 1080`, `PlayResY: 1920`, filtrul `subtitles=<fișier>:fontsdir=assets/fonts`, căi relative cu „/”.
- **Fontul:** implicit **Montserrat** (are ș, ț, ă, î, â). În `.ass`: karaoke și beatcut au `Fontname` = `Montserrat`, `Bold` = -1 (fișierul `Montserrat-Bold.ttf`); POV are `Fontname` = `Montserrat Black`, `Bold` = 0 (fișierul `Montserrat-Black.ttf`; numele de familie din fișier e exact „Montserrat Black”, verificat). Opțional **Anton** (testat, are și el diacriticele), ales din formular prin câmpul `font` și salvat în `job["font"]`; mărimile pentru Anton sunt în `assets/style.md`. Dacă `font` lipsește sau nu e implementat încă, se folosește Montserrat. Fișierele `Montserrat-Bold.ttf`, `Montserrat-Black.ttf` și `Anton-Regular.ttf` stau în `assets/fonts/`.
- **Zona sigură (comună TikTok + Instagram):** textul stă doar în dreptunghiul x 60–918, y 220–1500 (sus 220 px, jos 420 px, stânga 60 px, dreapta 162 px liberi).
- `HOOKLAB_SAFEZONE=1` desenează pe clip chenarul zonei sigure (`drawbox`), doar pentru verificare.
- ffmpeg rulează cu `cwd` în folderul proiectului. Fișierele temporare au nume unice pe clip (`tmp_<hook>_<template>.ass`) și se șterg la final.
- **Verificare cu ffprobe după fiecare clip:** 1080×1920, `yuv420p`, durată între 8 și 20 s, are audio. Dacă nu trece, clipul primește `"status": "error"` și mesajul în `error`.
- `render.py` are lista `TEMPLATES` cu șabloanele care merg deja. Pentru `beatcut`, `render_clip` apelează `beatcut.render_beatcut` și îi pune la dispoziție funcțiile comune (`pick_encoder`, `EXPORT_ARGS`, `audio_filter`, `check_clip`, `ass_header`).

### 7.4 Creditele
Pentru fiecare clip, `clip_XX_credits.txt` conține: piesa (artist, titlu), fundalurile folosite cu autorul și linkul din `assets/credits.csv`, și rândul „Text propus de AI (Claude)” dacă `captions_source` e `api`.

---

## 8. Serverul și pagina

### 8.1 Adresele
| Cerere | Ce trimite | Ce primește |
| --- | --- | --- |
| `POST /jobs` | formular multipart (secțiunea 1) | `{"job_id": "..."}` |
| `GET /jobs/{job_id}` | – | `job.json` |
| `GET /jobs/{job_id}/zip` | – | ZIP cu clipurile reușite, creditele și `texte.txt` |
| `GET /demo` | – | jobul din `backup/demo1/job.json`, cu căile rescrise spre `backup/demo1/` |
| `GET /demo/zip` | – | ZIP din `backup/demo1/` |
| `GET /fake_job.json` | – | biletul de exemplu |
| `GET /` | – | frontendul React din `web-app/dist/index.html` |
| `/fonts/...` | – | fișierele din `assets/fonts/` (pagina își ia de aici Montserrat, fără internet) |
| `/brand/...` | – | fișierele din `assets/brand/` (logo-ul) |
| `/outputs/...`, `/backup/...` | – | fișierele, `.mp4` ca `video/mp4` și `.mp3` ca `audio/mpeg`, **cu suport pentru cereri Range (206)** |

- Erorile: cod HTTP potrivit și `{"detail": "mesaj scurt în română"}`. 400 = fișier greșit sau prea mare, 404 = job inexistent, 409 = „Se lucrează deja la o piesă. Așteaptă să se termine.”
- Fișierele urcate se salvează cu nume fixe: `song.mp3` pentru audio, `source.mp4` pentru video și `lyrics.txt` pentru versurile opționale. Pentru video, `song.mp3` este extras automat.
- O piesă mai scurtă de 30 de secunde: `status.step = "error"`, `status.text = "Piesa e prea scurtă (minimum 30 de secunde)."`
- În ZIP, clipurile primesc nume citibile: `<Artist>_<Label>_<sablon>.mp4` (fără spații și diacritice; dacă nu e artist, `HookLab`). Dacă un nume se repetă (de exemplu două clipuri POV pe un hook fără voce), al doilea primește `_2`.

### 8.2 Reguli pentru server
- Un singur job odată. Pipeline-ul rulează într-un thread în fundal. Blocarea se eliberează oricum se termină pipeline-ul, inclusiv la eroare (`try/finally`); o excepție neprinsă pune `status.step = "error"`.
- `job.json` se scrie atomic: întâi `job.json.tmp`, apoi `os.replace`, mereu sub un singur `threading.Lock` (clipurile se randează în paralel).
- Pe Windows, `os.replace` poate da `PermissionError` dacă fișierul e citit exact atunci: se reîncearcă de 10 ori la 50 ms. La fel la citirea din `GET /jobs/{job_id}`.
- Importurile `hooks`, `lyrics`, `captions`, `render` se fac în interiorul funcțiilor, mereu ca `from app import hooks` (serverul și testele rulează din folderul proiectului; așa se leagă toate fișierele într-o singură aplicație). Între ele, modulele se importă la fel (`from app import render`, `from app import beatcut`).
- La pornire se creează `outputs/` și `backup/` dacă lipsesc.
- `HOOKLAB_PRELOAD=1`: la pornire se apelează `lyrics.load_model()`, ca primul job să nu aștepte încărcarea Whisper. Implicit e oprit. Pentru demo, pornește serverul fără `--reload`, așteaptă pornirea Uvicorn și rulează o generare de încălzire înainte de prezentare. Preîncărcarea evită costul încărcării modelului în primul job. Rularea de încălzire verifică și transcrierea, sursele video și randarea pe acel laptop.
- Dacă un clip eșuează, celelalte merg mai departe. Eroarea completă ajunge în `outputs/<job_id>/error.log`.

### 8.3 Interfața HookLab

**Machetele** sunt în `docs/design_pagina_laptop.png` și `docs/design_pagina_telefon.png`. Pagina se face **după ele** (Claude Code poate citi imagini). Stilul e cel al HACKSTAGE și Global Records: negru, auriu, Montserrat Black, etichete monospace.

**Culorile (exact):**
| Rol | Culoare |
| --- | --- |
| fundal | `#0B0B0C` |
| card | `#141416`, card în card `#1A1A1D` |
| linii | `#26262A` |
| text | `#F5F5F2` |
| text secundar | `#8C8C91` |
| **accent auriu** (Global Records) | `#A69467`, varianta deschisă `#C9B78A` |
| text pe auriu | `#191919` |

Un singur accent: auriul apare **doar** pe butonul principal, pe Hook Score, pe etichetele active și pe ZIP. Nimic altceva colorat.

**Fonturile:**
- titluri, tipul momentului, scorurile: **Montserrat 900**, MAJUSCULE, `letter-spacing: -0.04em` (din `/fonts/Montserrat-Black.ttf`, cu `@font-face`; dacă lipsește, `"Helvetica Neue", Arial, sans-serif`);
- etichete și butoane: monospace (`ui-monospace, "SF Mono", Menlo, Consolas, monospace`), 11–12 px, MAJUSCULE, `letter-spacing: 0.12em`;
- text normal: `"Helvetica Neue", Helvetica, Arial, system-ui, sans-serif`.

**Forme:** carduri cu colțuri de 22 px (18 px pe telefon); butoane-pastilă (`border-radius: 999px`), cel principal plin auriu, celelalte doar cu contur `#3A3A3E`; câmpuri cu colțuri de 12 px.

**Structura, de sus în jos:**
1. Bara de sus: logo-ul (stânga, 46 px înălțime) și eticheta „HACKSTAGE 2026 · CONTENT & PRODUCTION” (dreapta, ascunsă pe telefon).
2. Titlul mare: „GĂSEȘTE MOMENTUL.” (alb) / „FĂ CAMPANIA.” (gri `#3A3A3E`), sub el „Alte aplicații editează video. Noi analizăm piesa…”.
3. `01 · PIESA`: card cu zona de upload (dreptunghi cu margine punctată) și câmpurile Artist, Titlu, Limba, Vibe, Versuri (opțional), Font (opțional, dacă există), plus butonul auriu „GENEREAZĂ” (devine „SE GENEREAZĂ…”, estompat, cât rulează).
4. `02 · ANALIZA`: 4 segmente (MOMENTE · VERSURI · TEXTE · CLIPURI) care se umplu cu auriu, plus `status.text` în dreapta.
5. `03 · MOMENTELE`: câte un card pe hook: tipul (Montserrat 900), intervalul și „recomandat: …” (monospace), motivul, **Hook Score mare, auriu**, 3 bare subțiri albe (Repetiție, Energie, Intrare), butonul „▶ ASCULTĂ MOMENTUL”, apoi clipurile lui.
6. Clipurile: carduri 9:16 cu colțuri rotunjite, maximum 250 px lățime pe laptop (3 pe rând), 2 pe rând pe telefon; dedesubt stilul, caption-ul, „COPIAZĂ” și „DESCARCĂ”.
7. Jos: „⬇ DESCARCĂ TOT · ZIP” (auriu) și „<N> clipuri · 1080×1920 · credite incluse” (N = clipurile reușite).

**Logo-ul:** `assets/brand/logo_hooklab.svg` se pune **inline** în pagină (copiat ca SVG, nu ca imagine), ca să poată fi animat. „HOOK” peste „LAB”, iar A-ul din LAB e o eprubetă cu lichid auriu (`.hl-liquid`) și bule (`.hl-bubbles`).

**Animațiile (ieftine, doar CSS și puțin JavaScript):**
- **eprubeta se umple cu progresul:** lichidul e dreptunghiul `.hl-liquid` din SVG. Nivelul se face schimbând atributul `y`: `y = 160` înseamnă gol, `y = 111` înseamnă plin (unde începe gâtul eprubetei), iar `height` (64 în fișier) nu se schimbă (partea care iese din eprubetă e ascunsă de `clip-path`). La `status.percent = p`: `y = 160 − p/100 × 49`, cu tranziție de 0,6 s. Fără job, rămâne la nivelul din fișier (jumătate);
- **bulele urcă** prin eprubetă cât rulează un job (animație CSS în buclă, oprită când jobul e gata);
- **cardurile de hook apar pe rând** (opacitate + ridicare de 12 px, 120 ms între ele) când apar în `job.hooks`;
- **scorul numără** de la 0 la valoarea lui în 0,6 s, o singură dată pe card;
- segmentele de progres se umplu lin;
- totul se oprește dacă sistemul cere mișcare redusă (`prefers-reduced-motion`).

**Comportament:**
- `?demo=1`: cere `GET /demo`, afișează eticheta vizibilă **„REZULTAT GENERAT ANTERIOR”**, ZIP din `/demo/zip`.
- `?fake=1`: nu apelează serverul, citește `/fake_job.json` și simulează progresul în 10 secunde.
- `?job=<id>`: după „Generează”, adresa primește `job_id`; la reîncărcare pagina continuă cu același job.
- Cardurile de hook apar **imediat ce există `job.hooks`** și se actualizează dacă `start`/`end` se schimbă după pasul de versuri.
- Fiecare tile rămâne 9:16 și afișează starea clipului. „Se generează…” are animația de așteptare. „Se încarcă preview-ul…” apare când playerul citește fișierul sau așteaptă date. Când clipul este gata, butonul ▶ pornește preview-ul în tile, cu `controls playsinline preload="metadata"`. O eroare de randare sau de redare apare pe tile-ul afectat. Cu mișcare redusă, stările rămân vizibile și animațiile sunt oprite.
- Toate cardurile de hook sunt deschise inițial, cu tile-urile înainte de editorul de versuri. Le poți restrânge din antet, care afișează numărul de clipuri gata. Tile-ul afișează șablonul, sursa când există variante, intervalul și fontul. Actualizarea progresului sau a selecției ZIP păstrează playerul. O regenerare reușită înlocuiește previzualizarea cu exportul nou.
- „COPIAZĂ” merge și pe `http://` (dacă `navigator.clipboard` nu există: `textarea` ascuns + `document.execCommand('copy')`), apoi scrie „COPIAT ✓”.
- Sub clipuri, mic: „Text propus de AI” (dacă `captions_source` e `api`) și „Pe TikTok: alege sunetul oficial al piesei, dacă există”.
- Pe pagină scrie „Hook Score”, niciodată „scor viral”. Totul în română. Fără fișiere de pe internet.

---

### 8.4 Verificarea manuală a versurilor și editarea unui moment

- Cardul fiecărui moment afișează versurile în rânduri, cu timestamp-ul de început al fiecărui rând. Apasă pe un rând sau pe un marcaj ca să asculți intervalul. Pasajele incerte sunt evidențiate cu „Neclar”. O transcriere eșuată și lipsa cuvintelor suficiente pentru karaoke au mesaje distincte.
- **Versurile complete** grupează transcrierea în secțiuni estimate. Intro-ul și finalul sunt deduse din intervalele fără versuri detectate, iar Refrenul este sugerat când se repetă rânduri similare. Poți schimba numele sau corecta textul și timpii. Dacă versurile corectate intră într-un clip existent, se regenerează exporturile afectate. API-ul este `PATCH /jobs/{job_id}/sections/{section_id}` cu `{label, words?}`.
- Versurile apar în ordine, cu un timestamp pe rând. Fragmentele neclare apar la locul lor în text și se ascultă cu aproximativ două secunde de context înainte și după. Poți scrie corecția în text simplu, apoi o salvezi. Când schimbi numărul de cuvinte, editorul estimează timpii în fragment. Timpii exacți se pot ajusta separat.
- Dacă încarci `lyrics.txt` în UTF-8, **Versuri din fișier** afișează toate rândurile în ordinea originală. Rândurile fără o potrivire suficientă cu audio rămân marcate **Timp de verificat**. Dacă există repere apropiate, poți reda contextul. Karaoke folosește transcriptul temporizat și corecțiile salvate în editor.
- Fără fișier de versuri, golurile scurte și audibile dintre cuvintele recunoscute sunt candidate pentru reverificare. Un gol rămas incert apare ca **Neclar**. Pauzele lungi și liniștea sunt tratate separat de golurile scurte cu semnal audio.
- Pentru cântat, filtrul de voce folosește un prag mai permisiv și păstrează mai mult context. Detectarea automată a limbii poate compara până la patru ferestre. Fără fișier de versuri, HookLab caută și pasaje lungi omise. Textul propus din aceste pasaje rămâne marcat **Neclar** până îl verifici și îl salvezi.
- În editorul de moment, trage cele două mânere pe bara întregii piese sau introdu valorile exacte în secunde. Butonul din mijloc redă selecția și cursorul arată poziția curentă. Pentru MP4, editorul redă și imaginea din videoclipul original. Poți alege un interval de 8–20 s și regenera clipurile.
- Transcrierea reîncearcă până la șase pasaje neclare cu un prag de încredere mai ridicat. Păstrează cuvintele deja acceptate, iar pasajele rămase incerte rămân marcate.
- Salvarea verifică intervalul de 8–20 s și timpii cuvintelor. Regenerează clipurile momentului cu șabloanele, fundalurile și setările jobului. Dacă regenerarea eșuează, versiunea anterioară rămâne disponibilă. Un clip eșuat poate fi reîncercat individual. Dacă pagina pierde legătura cu serverul, afișează un mesaj și încearcă automat să reia actualizarea.
- API: `PATCH /jobs/{job_id}/hooks/{hook_index}` primește `{start, end, words: [{word, start, end}]}`. `POST /jobs/{job_id}/clips/{clip_id}/retry` reîncearcă un clip. Pentru o regenerare, `GET /jobs/{job_id}` include `revision.status` (`pending`, `ok` sau `error`) și `revision.message`. Starea versurilor pe moment este `lyrics_status` (`ready`, `no_vocals`, `needs_review`, `error`, `simulated` sau `manual`). `lyrics_review` conține intervalele de verificat.
- `assets/chorus.txt` conține repere manuale pentru testul detecției refrenelor. La upload poți furniza separat un fișier de versuri pentru a îmbunătăți transcrierea automată.

### 8.5 Upload video, previzualizare și selecție

- Pentru MP3 și MP4, poți alege **Bibliotecă locală**, **Pexels** sau **Bibliotecă locală + Pexels**. MP4 permite și **Video original**, combinabil cu celelalte surse. Serverul păstrează video-ul și extrage audio pentru detecție și transcriere. Playback-ul și editorul folosesc aceeași axă de timp în secunde.
- **Video original** decupează segmentul video la aceiași timpi ca sunetul și îl încadrează vertical, cu crop centrat. **Bibliotecă** caută în MP4-urile din `assets/backgrounds/`. Compară cuvintele transcrise cu numele fișierelor și cu coloana opțională `tags` din `assets/credits.csv`. Dacă nu găsește o potrivire sau versurile sunt simulate, folosește fundaluri după vibe. Biblioteca locală poate fi folosită și cu un MP3.
- **Stock online** folosește `PEXELS_API_KEY` din mediul serverului sau din fișierul local `.env`. HookLab caută separat pentru fiecare hook. Recunoaște teme simple și scene combinate din versuri în română, engleză și spaniolă. Când nu găsește indicii vizuale, folosește vibe-ul. Cardul de previzualizare și creditele indică tema căutată și cum a fost aleasă. Clipurile stock au credit și link Pexels. Dacă Pexels e indisponibil, eroarea apare doar pe variantele stock. Căutarea preferă clipurile verticale și extinde rezultatele dacă nu găsește un MP4 disponibil. Descărcarea continuă în fundal în timp ce variantele locale se randează. Fiecare card își afișează starea, iar pagina de Istoric rămâne accesibilă în timpul generării.
- Fiecare sursă selectată are carduri cu preview. Editează intervalul și versurile pentru a regenera variantele momentului. Bifează **Păstrează în ZIP** la clipurile dorite. Selecția se salvează prin `PATCH /jobs/{job_id}/clips/{clip_id}/selection` cu `{"keep": true}` sau `false`.
- În etapa de randare sunt afișate numărul de clipuri procesate și totalul. Estimarea timpului rămas apare după primul export reușit și se actualizează pe măsură ce se termină clipurile. Când biblioteca nu are un MP4 disponibil, cardul variantei respective afișează eroarea. Varianta originală poate fi exportată în continuare.

### 8.6 Istoric, chat și remedieri

- În **Istoric**, selectarea unui job actualizează detaliile în aceeași pagină. Adresa poate fi copiată, iar butoanele Înapoi și Înainte refac selecția. Pe mobil, detaliile intră în cadru după selectare. Textul nestrimis din chat se păstrează pentru fiecare job cât timp Istoricul rămâne deschis.
- La finalul unei generări, rezultatul rămâne pe ecran și se salvează în **Istoric**. Adresa cu `?job=<id>` redeschide același rezultat după refresh. Apasă **Generare nouă** ca să revii la formularul gol sau **Vezi istoricul** ca să deschizi jurnalul jobului.
- **Istoric** arată joburile și încărcările respinse. În fiecare job vezi setările cerute, etapa, durata, exporturile, erorile pe clip și acțiunile de corectare, descărcare și selecție. Joburile vechi se pot deschide pe baza datelor deja salvate. Jurnalul nou se păstrează local în `.hooklab-state/history.sqlite3`, în afara fișierelor servite public.
- În **Chat Claude**, scrie ce vrei să verifici sau să schimbi. Hooklab trimite instrucțiunea, setările tehnice și erorile relevante, fără fișierul audio, cheile API sau logurile brute. Chatul folosește `ANTHROPIC_API_KEY` de pe server și își păstrează răspunsurile în istoricul jobului.
- Joburile cu exporturi eșuate pot primi sugestii automate, cum ar fi reîncercarea unui clip sau trecerea de la stock la bibliotecă. **Aprobă** pornește acțiunea disponibilă pe acel clip. **Respinge** păstrează decizia în jurnal. O instrucțiune scrisă manual poate produce o nouă sugestie. Ideile de cod și celelalte îmbunătățiri rămân planuri în chat.
- API: `GET /history` listează joburi și încercări, `GET /history/{job_id}` afișează detalii, `POST /history/{job_id}/chat` primește o întrebare, iar `PATCH /history/{job_id}/suggestions/{id}` primește `{"approve": true}` sau `false`.

## 9. Modurile de lucru

| Variabilă | Ce face |
| --- | --- |
| `HOOKLAB_FAKE=1` | **mod de probă:** pipeline-ul nu importă nimic greu, așteaptă o secundă pe pas și întoarce datele din `fake_job.json` (pe laptopurile fără placă video) |
| (fără variabilă) | **mod mixt:** dacă un modul nu are încă funcția cerută (fișierul nu există încă, e gol, `ImportError`, `AttributeError`), pasul folosește datele din `fake_job.json` și numele pasului intră în `status.simulated`. Două excepții, ca să nu se strice datele reale: dacă lipsește doar `refine_hooks`, hook-urile reale **rămân**, primesc cuvintele din intervalul lor și `has_vocals` (≥ 4 cuvinte); dacă versurile sunt simulate, dar hook-urile sunt reale, cuvintele din `fake_job.json` se mută în timp ca să înceapă la startul fiecărui hook real (karaoke se poate testa înainte să fie gata `lyrics.py`) |
| `HOOKLAB_PRELOAD=1` | Whisper se încarcă la pornirea serverului (pentru demo) |
| `HOOKLAB_DEMUCS=1` | pornește separarea vocii cu Demucs |
| `HOOKLAB_WORKERS=2` | câte clipuri se randează în paralel |
| `HOOKLAB_SAFEZONE=1` | desenează chenarul zonei sigure pe clipuri |

---

## 10. Pornirea serverului

| Laptop | Comanda |
| --- | --- |
| Gaming (aplicația reală) | `uvicorn app.server:app --port 8000` (**fără `--reload`**; după fiecare Pull: Ctrl+C și pornești din nou) |
| Gaming, pentru demo | PowerShell: `$env:HOOKLAB_PRELOAD="1"`, apoi `uvicorn app.server:app --port 8000` |
| Varu-dezosatu (teste reale) | `uvicorn app.server:app --port 8000 --reload` |
| Mac Intel (mod de probă) | `HOOKLAB_FAKE=1 uvicorn app.server:app --port 8000 --reload` |
| Corporate (mod de probă, PowerShell) | `$env:HOOKLAB_FAKE="1"`, apoi `uvicorn app.server:app --port 8000 --reload` |
| Bonus: telefon pe hotspot-ul Gaming | `uvicorn app.server:app --host 0.0.0.0 --port 8000`, telefonul deschide `http://192.168.137.1:8000` |

Aplicația se deschide în browser la `http://localhost:8000`.

**Fișiere locale.** Piesele, fundalurile, fonturile, exporturile și datele de istoric se păstrează local. Înainte de publicarea repository-ului verifică și istoricul tuturor ramurilor. Regulile din `.gitignore` se aplică fișierelor noi.

### Frontend React

Serverul FastAPI servește buildul Vite din `web-app/dist/` la `/` și `/web-app/`. Formularul și previzualizările sunt în `web-app/src/components/generation.jsx`, editorul de versuri și decuparea în `lyrics.jsx`, iar Istoricul și chatul Claude în `history.jsx`. React lucrează direct cu API-ul FastAPI. Buildul folosește Vite, Tailwind CSS v4, Motion și componente shadcn/ui.

### Instalare și actualizare pe Gaming

Din rădăcina HookLab, după ce oprești serverul anterior:

```powershell
git fetch origin
git pull --ff-only origin main
.\scripts\setup-gaming.ps1
.\.gaming-venv\Scripts\python.exe -m uvicorn app.server:app --port 8000
```

Scriptul folosește Python 3.11 și creează `.gaming-venv` dacă lipsește. Instalează pachetele din `requirements.txt`, rulează `pip check` și verifică FFmpeg, FFprobe, importurile Python și fișierele JavaScript/CSS din build. Dacă ai deja un mediu virtual funcțional, poți indica interpreterul lui cu `-PythonExe`. Folosește același interpreter și pentru Uvicorn. Pentru o verificare fără reinstalare folosește `-CheckOnly`, iar pentru o inferență Whisper reală adaugă `-WhisperProbe`.

Pentru GPU verifică driverul NVIDIA și bibliotecile CUDA/cuDNN compatibile cu CTranslate2. Dacă folosești PyTorch CUDA pentru detectarea plăcii, scriptul acceptă un index verificat prin `-TorchIndex`. Alege-l în funcție de driver și de instrucțiunile PyTorch. Instalarea standard păstrează Demucs opțional.

Deschide `http://localhost:8000/`. Buildul este deja în Git și vine la pull. În interfață, verifică butonul **Notificări**, titlul animat și, după generare, comutarea **Carusel / Grilă** din cardul unui hook. Caruselul răspunde la săgeți, la apăsarea cardului lateral și la glisare pe mobil. Previzualizarea se încarcă la cerere. Animațiile sunt reduse când sistemul sau browserul cere mișcare redusă.

Pentru dezvoltare frontend, folosește versiunea Node declarată în `web-app/package.json` și pnpm. Instalează versiunile din lockfile:

```powershell
pnpm --dir web-app install --frozen-lockfile
pnpm --dir web-app build
```

Buildul folosește Vite 8, React, Tailwind CSS v4, shadcn/ui, Motion, Lucide și simplex-noise. Pentru dezvoltare cu actualizare automată, pornește FastAPI pe portul 8000 și rulează `pnpm --dir web-app dev`. Deschide adresa `/web-app/` afișată de Vite. Include `web-app/dist/` în commit după actualizări frontend.

**Stabilitate și verificare după restart.** Înainte de demo, descarcă modelul Whisper și testează cu `HF_HUB_OFFLINE=1` și `HOOKLAB_PRELOAD=1`. Whisper încearcă întâi modelul local. Serverul rulează cu un singur worker Uvicorn și acceptă un job de generare la un moment dat. La pornire, marchează drept întrerupte joburile rămase în lucru și păstrează exporturile deja finalizate. Limita unei piese este de 10 minute. FFprobe are limită de 30 s, randarea FFmpeg de 180 s, iar Demucs de 300 s per încercare.

**Teste de regresie.** Din rădăcina repository-ului, rulează `python -m unittest discover -s tests` în mediul virtual HookLab. Pentru testul real pe Gaming verifică vibe-ul automat, encoderul disponibil, redarea Beatcut și starea unui job după o repornire controlată.

**Verificare pe Gaming după actualizare:** rulează `git fetch origin` și `git pull --ff-only origin main` în folderul Hooklab. Repornește serverul din acel folder. Verifică `ffmpeg -version`, `ffprobe -version` și `python -c "import faster_whisper"` în mediul virtual folosit pentru Uvicorn. Păstrează fundalurile MP4 în `assets/backgrounds/` și fonturile din kit în `assets/fonts/`. Pentru Stock online, configurează `PEXELS_API_KEY` în mediul serverului sau în fișierul local `.env`.

Încarcă întâi un MP3 cu voce și alege biblioteca locală. Verifică transcrierea temporizată, redarea unui tile din Creștere, corecția manuală și exportul ZIP. Încarcă apoi un MP4 cu sunet și verifică preview-ul sursei originale și al bibliotecii. Cu Pexels configurat, testează și o variantă stock. Prima rulare Whisper poate descărca modelul.

---

## 11. Pachete

- **Gaming și Varu-dezosatu:** `requirements.txt` (cu `torch` + `torchaudio` de pe indexul CUDA pytorch.org).
- **Mac Intel și Corporate (mod de probă):** `requirements-usor.txt`.
- Python **3.11** pe toate laptopurile care rulează cod.

---

## 12. Structura folderului

```
hooklab/
  README.md, START_AICI.md, fake_job.json, requirements*.txt, .gitignore, .env.example
  app/       codul Python (nu există până pe 12 decembrie)
  web-app/   sursele React, lockfile-ul și buildul dist/
  assets/    style.md, pov_texts.json, fallback_captions.json, chorus.txt, credits.csv   (în Git)
             brand/ (logo-ul, în Git)
             backgrounds/<vibe>/, songs/, fonts/                                        (doar pe stick, nu în Git)
  docs/      descriere_juriu.md, design_pagina_*.png, documentatie_tehnica.*, ghid_utilizator.*
  outputs/   rezultatele (nu se urcă)
  backup/    setul pentru Demo Instant (nu se urcă)
```

---

## 13. Pentru juriu (se completează pe 12 decembrie)

Secțiunea finală o completează Eduard la 21:00, din `docs/descriere_juriu.md`: ce face aplicația, cum se pornește, bibliotecile și componentele open-source folosite, uneltele AI folosite (Claude Code pentru scrierea codului, Claude API pentru texte, Whisper pentru transcriere) și ce parte a fost scrisă cu ajutorul AI.

---

## 14. Documentația (se generează pe 12 decembrie, după freeze)

Două documente, făcute de Claude Code din codul final, cu logo-ul și stilul paginii, apoi salvate ca PDF din Chrome (Ctrl+P → „Save as PDF”, A4):

| Document | Pentru cine | Ce conține |
| --- | --- | --- |
| `docs/documentatie_tehnica.html` → `docs/HookLab_Documentatie_Tehnica.pdf` | admin / tehnic (cine instalează și întreține aplicația) | arhitectura, modulele și fișierele, contractul `job.json`, adresele serverului, instalarea pe Windows și Mac, variabilele de mediu, pornirea, depanarea, limitele cunoscute, bibliotecile și licențele |
| `docs/ghid_utilizator.html` → `docs/HookLab_Ghid_Utilizator.pdf` | utilizatorul final (omul de social media de la label) | ce face HookLab, pașii (urci piesa → asculți momentele → descarci clipurile), cum citești Hook Score, cum postezi pe TikTok și Instagram (sunetul oficial, eticheta AI), întrebări frecvente |

Ambele folosesc logo-ul din `assets/brand/` (pe fond închis pe copertă), culorile și fonturile din secțiunea 8.3, și sunt făcute pentru tipar (A4, margini, cuprins, numere de pagină).
