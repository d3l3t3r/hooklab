# Modificări HookLab 0.7

Versiunea pentru juriu integrează aplicația din pachetul de lucru din 13 decembrie 2026.

- **Scoruri.** Barele afișează proporția corectă pentru scara 0–10. Fiecare criteriu și scorul total au o zecimală. Interfața explică ponderile și penalizarea de la capetele piesei.
- **Versuri și export.** Integrarea include forma de undă, îmbunătățiri de aliniere a versurilor, subtitrări și regenerarea selectivă a clipurilor la editarea textului. Fluxul folosește transcriere locală și, opțional, un TXT furnizat de utilizator.
- **Pornire.** Scripturile Windows și macOS pregătesc aplicația cu dependențele complete și verifică FFmpeg cu suport pentru subtitrări. Configurația opțională se bazează pe `.env.example`.
- **Media de probă.** Scriptul `scripts/create-demo-media.py` generează un MP3 instrumental și un fundal sintetic pe calculatorul utilizatorului. Pentru Karaoke folosește o piesă cu voce și cu drept de utilizare.
