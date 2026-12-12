# HookLab – descrierea pentru juriu (ciornă: Andrei, aprobare: Eduard)

> Se completează pe 12 decembrie, între 16:30 și 18:00. Eduard o copiază la 21:00 în secțiunea 13 din README.

## Ce face
HookLab descoperă momentele dintr-o piesă care merită promovate (Refren, Creștere, Moment distinct), explică de ce le-a ales prin Hook Score și le transformă în 9 clipuri verticale gata de postat pe TikTok și Instagram, cu caption-uri și hashtag-uri în limba piesei.

## Provocarea
Content & Production.

## Cum se pornește
1. Python 3.11, `pip install -r requirements.txt` (vezi README, secțiunea 11).
2. `.env` cu `ANTHROPIC_API_KEY` (opțional: fără el se folosesc textele de rezervă).
3. `uvicorn app.server:app --port 8000`, apoi `http://localhost:8000`.

## Biblioteci și componente open-source
- librosa (analiza audio: beat-uri, energie, similaritate)
- faster-whisper (transcrierea versurilor cu timpi pe cuvinte)
- PyTorch (rulează Whisper pe placa video)
- FFmpeg + libass (randarea clipurilor și a textului)
- FastAPI + Uvicorn (serverul)
- Demucs (opțional, separarea vocii)
- Fontul Montserrat (SIL Open Font License)
- [completați aici orice altă bibliotecă adăugată pe 12 decembrie]

## Materiale folosite
- Piesa de demo: [titlu, artist], primită de la organizatorii HACKSTAGE.
- Fundaluri video: Pexels (licența Pexels), lista completă cu autori în `assets/credits.csv`.

## Unelte AI folosite
- **Claude Code** (Anthropic): a scris codul aplicației, după prompturile echipei. Tot codul din `app/` și `web/` a fost scris cu ajutorul AI, în timpul hackathonului, și verificat de echipă.
- **Claude API** (modelul claude-sonnet-5-5): propune caption-urile, hashtag-urile și textele POV. Pe pagină apare „Text propus de AI”.
- **Whisper** (prin faster-whisper): transcrie versurile.
- Analiza hook-urilor (librosa) nu folosește AI generativ: e analiză matematică a sunetului.

## Echipa neXtPlease!
Eduard, Claudiu, Nicola, Sorin, Andrei.
