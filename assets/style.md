# Ghidul de stil HookLab (Andrei)

Valori de pornire, testate cu ffmpeg + libass. Andrei le ajustează după 10 clipuri de referință de pe TikTok.
Coordonatele sunt pe un ecran de 1080×1920. Culorile în fișierele .ass se scriu `&H00BBGGRR` (invers față de HTML).

## Pentru toate stilurile
- font implicit: **Montserrat** (Bold sau Black), din `assets/fonts/`. Are ș, ț, ă, î, â.
- font la alegere: **Anton** (vezi la final). Tot în `assets/fonts/`.
- zona sigură: textul stă doar în x 60–918, y 220–1500.
- centrul zonei sigure pe orizontală: x = 489.
- fără emoji, fără „Artist – Titlu”, fără etichete pe clip.
- fundal: întunecat ușor (`eq=brightness=-0.08`) ca textul să se citească.

## karaoke
- mărime: 84 px, bold
- culoare text încă necântat: #FFFFFF (ASS `&H00FFFFFF`, SecondaryColour)
- culoare cuvânt cântat: #FFE14D (ASS `&H004DE1FF`, PrimaryColour), efect `\kf` (se umple)
- contur: #000000, 6 px
- poziție: `\pos(489,1180)`, aliniere 5 (centru)
- maximum 5 cuvinte pe rând; rândul nou începe după o pauză mai mare de 0,6 s
- rândul apare cu 0,2 s înaintea primului cuvânt și dispare la 0,3 s după ultimul, dar cel târziu când apare rândul următor (un singur rând pe ecran)

## pov
- mărime: 92 px, black (cel mai gros)
- culoare: #FFFFFF, contur #000000 5 px
- poziție: `\pos(489,420)`, aliniere 5 (centrul blocului de text la y = 420)
- textul are maximum 60 de caractere, deci încape pe cel mult 3 rânduri (rupe singur, `WrapStyle: 0`) și rămâne în zona sigură (testat)
- textul stă pe tot clipul, apare cu fade de 0,3 s (`\fad(300,0)`)

## beatcut
- mărime: 76 px, bold
- culoare: #FFFFFF, contur #000000 5 px
- text: primul rând de vers al hook-ului, `\pos(489,360)`
- fundalul se schimbă la fiecare al doilea beat, tăietură directă, 4–6 fundaluri diferite
- dacă hook-ul nu are voce: fără text

## Fontul Anton (la alegere, ultima prioritate)
Anton e înalt, îngust și deja gros, foarte folosit pe TikTok. Testat cu diacriticele românești.
- în fișierul .ass: `Fontname` = `Anton`, `Bold` = 0 (fontul e gros de la sine)
- karaoke: 96 px · pov: 104 px · beatcut: 88 px
- culorile, conturul, pozițiile și zona sigură rămân aceleași ca la Montserrat
