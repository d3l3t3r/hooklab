# HookLab 0.7

**Dintr-o piesă sau un videoclip, HookLab pregătește clipuri verticale pentru Reels, TikTok și Shorts.** Aplicația caută până la trei momente potrivite, transcrie versurile și creează variante pe care le poți previzualiza, ajusta și exporta.

Proiect realizat de **neXtPlease!** pentru **HACKSTAGE 2026**, categoria **Content & Production**.

## Pentru juriu

- **Demo de interfață în câteva minute.** Urmează [pornirea rapidă](#pornire-rapidă-pentru-juriu) și deschide rezultatul simulat.
- **Generare reală de la fișier la ZIP.** Folosește [scripturile de pornire](#generare-cu-fișiere-reale) și propriul MP3 sau MP4. Poți genera local și un set media de probă.
- [Modificări față de pachetul anterior](MODIFICARI.md)

## Turul aplicației

### 1. Încarcă piesa și alege sursa video

Încarci un MP3 sau un MP4, alegi stilul vizual și urmărești progresul în aplicație. Fundalurile pot veni din biblioteca locală, din căutarea contextuală pe Pexels sau din videoclipul original, în funcție de fișier și de combinația aleasă.

![Pagina de generare HookLab](docs/screenshots/home.png)

### 2. Compară clipurile propuse

HookLab afișează scorul total și fiecare criteriu pe scara 0–10. Formula combină 50% repetiție, 30% energie și 20% contrast. Scorul este penalizat cu 3 puncte dacă fereastra intră în primele sau ultimele zece secunde ale piesei. Galeria oferă trei stiluri: **Karaoke** pentru versuri sincronizate, **POV** pentru un text scurt și **Beatcut** pentru montaj pe ritm. Redai variantele din carusel sau din grilă, alegi ce păstrezi și descarci selecția ca ZIP. Clipurile sunt MP4 verticale, la **1080 × 1920**.

![Caruselul din HookLab cu un clip POV redat și variantele alăturate](docs/screenshots/clips.png)

### 3. Verifică versurile și ajustează intervalul

Editorul grupează versurile în secțiuni cu timpi de intrare și ieșire. Zonele incerte sunt marcate pentru revizie. Poți asculta pasajul în context, corecta textul și ajusta începutul sau finalul clipului înainte de export. Un TXT cu versuri de referință este opțional.

![Editorul de versuri cu secțiuni și timpi](docs/screenshots/versuri.png)

### 4. Revino la o generare din istoric

Istoricul păstrează setările, progresul și erorile fiecărei cereri. Unele probleme au acțiuni de remediere care cer confirmare, de exemplu reîncercarea randării. Cu o cheie Anthropic configurată, poți cere și explicații în chatul din istoric.

![Istoricul HookLab cu detaliile și evenimentele unei generări](docs/screenshots/istoric.png)

*Capturi ilustrative din familia de versiuni 0.7, cu date de prezentare și clipuri randate de HookLab.*

## Pornire rapidă pentru juriu

Ai nevoie de **Python 3.11** și **Git**. Buildul React este inclus. Poți parcurge interfața cu un rezultat simulat fără Node.js, chei API sau fișiere media.

**Windows PowerShell**

```powershell
git clone https://github.com/d3l3t3r/hooklab.git
cd hooklab
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-usor.txt
.\.venv\Scripts\python.exe -m uvicorn app.server:app --port 8000
```

**macOS și Linux**

```bash
git clone https://github.com/d3l3t3r/hooklab.git
cd hooklab
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements-usor.txt
.venv/bin/python -m uvicorn app.server:app --port 8000
```

Deschide [rezultatul simulat](http://127.0.0.1:8000/?fake=1). Vei vedea momente, scoruri și carduri de clipuri. Pentru redare, editare și export cu fișiere reale, urmează pașii de mai jos.

## Generare cu fișiere reale

| Sistem | Pornire ghidată |
| --- | --- |
| Windows | Deschide [porneste.bat](porneste.bat) din rădăcina proiectului. Pentru instalarea automată a componentelor lipsă este necesar WinGet. |
| macOS | Cu Homebrew instalat, rulează `bash ./porneste.command` din rădăcina proiectului. |
| Linux | Urmează pornirea manuală de mai jos. |

Scripturile verifică sau instalează Python 3.11 și FFmpeg, pregătesc mediul virtual, instalează dependențele complete și pornesc serverul local pe portul 8000. Prima rulare poate dura mai mult din cauza instalării și a descărcării modelului de transcriere.

### Pornire manuală și media pentru test


1. Dacă ai folosit un script de pornire, treci direct la pasul 3. Altfel, instalează **FFmpeg** și **FFprobe** în PATH. Buildul FFmpeg trebuie să includă filtrul `subtitles` (libass) și codare H.264 și AAC.
2. Instalează `requirements.txt` în același mediu virtual. Prima transcriere poate descărca modelul Whisper. Configurația implicită folosește modelul `medium` pe CPU și `large-v3` când este disponibil CUDA.
3. Pornește aplicația folosind aceeași comandă Uvicorn și deschide [HookLab](http://127.0.0.1:8000/). Încarcă un MP3 de până la 50 MiB sau un MP4 cu pistă audio de până la 500 MiB. Durata maximă este de 10 minute. Alege o piesă de cel puțin 30 de secunde.
4. Pentru un MP3, adaugă un fundal în `assets/backgrounds/<temă>/` sau configurează Pexels. Poți genera fișiere de probă cu `python scripts/create-demo-media.py`, folosind Python din mediul virtual. Încarcă `assets/songs/hooklab-demo.mp3` și alege **Noapte** și biblioteca locală. Mostra este instrumentală. Pentru proba de transcriere și Karaoke, folosește o piesă cu voce clară pe care ai permisiunea să o utilizezi.

Pentru MP4 poți selecta sursa originală și verifica întregul flux cu un singur fișier. Biblioteca locală și Pexels pot produce variante suplimentare, în funcție de sursele selectate și de rezultatul analizei.

Pe Windows cu NVIDIA, `scripts/setup-gaming.ps1` pregătește și verifică instalarea din `.gaming-venv`. Dacă actualizezi un checkout care avea vechiul mediu înregistrat în Git, recreează-l după pull.

### Configurare opțională

Copiază [exemplul de configurare](.env.example) în `.env` și repornește serverul după modificări.

| Variabilă | Rol |
| --- | --- |
| `PEXELS_API_KEY` | Activează căutarea contextuală de fundaluri video online. |
| `ANTHROPIC_API_KEY` | Activează textele de postare asistate și chatul din istoric. Fără cheie, textele de postare folosesc variante locale. |
| `HOOKLAB_WHISPER_DEVICE` | Setează `cpu` pentru a rula transcrierea pe procesor. |
| `HOOKLAB_WHISPER_MODEL` | Alege un model Whisper sau calea unui model local. |

Fișierele încărcate, clipurile exportate și istoricul SQLite rămân în directoarele locale `outputs/` și `.hooklab-state/`. Acuratețea versurilor și a selecției de momente depinde de piesă. Verifică versurile marcate și previzualizează clipurile înainte de publicare. Pentru media externă respectă licențele surselor și consultă fișierele de credit din export.

## Structura proiectului

| Cale | Conținut |
| --- | --- |
| `app/` | API FastAPI, analiză audio cu librosa, transcriere cu faster-whisper, randare FFmpeg și istoric SQLite. |
| `web-app/` | Interfața React, Vite, Tailwind CSS, shadcn/ui și Motion. FastAPI servește `web-app/dist/`. |
| `assets/` | Identitate vizuală, texte de rezervă, exemplu pentru verificare manuală și credite. |
| `scripts/` | Instalarea pe Windows cu NVIDIA și generatorul de media pentru probă. |
| `tests/` | Testele fluxurilor backend. |
| `docs/screenshots/` | Capturile pentru documentație. |

După pornire poți consulta [documentația API](http://127.0.0.1:8000/docs). Rulează testele din rădăcina proiectului cu `python -m unittest discover -s tests`. Pentru modificări la interfață, folosește Node.js 22.12+ și versiunea pnpm declarată în `web-app/package.json`. Rulează `pnpm --dir web-app install --frozen-lockfile`, apoi `pnpm --dir web-app build`.

**Echipa neXtPlease!** · Eduard, Claudiu, Nicola, Sorin și Andrei
