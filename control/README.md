# Kontrolpanel til From Here to Stars

Start **From-Here-to-Stars.cmd** i projektmappen. Panelet indeholder native
Windows-kontroller og en lokal API, så både brugeren og en assistent kan styre
samme optagekø. Der kræves ingen browser eller cloudtjeneste.

Installer først projektets `AstroCam-Stack/requirements.txt`. Python skal have
Tkinter (medfølger normalt Windows-installationen). Lokale pakker kan ligge i
`AstroCam-Stack/lib`, som ikke publiceres med kildekoden.

Programdata, hentede billeder og resultater ligger i projektets `runtime`-mappe.
Midlertidige filer ligger i `runtime/tmp`, også for RAW-underprocesser.
Flyt projektmappen til det ønskede arbejdsdrev og start panelet derfra;
Windows' almindelige Temp-mappe bruges ikke til billedbehandlingen.

## Tidligere Telefonlink-arbejdsgang

Til den direkte Samsung Pro/Wi-Fi-forbindelse: se afsnittet nederst eller
[Android-vejledningen](../android/README.md). Resten af dette afsnit beskriver
kun den ældre Telefonlink-forbindelse.

1. Forbind S10e med Telefonlink og åbn **Apps → Kamera → Pro**.
2. Indstil lukkertid, ISO, fokus og RAW på telefonen. Panelets lukkertidsfelt
   beskriver den indstilling; det ændrer ikke kameraværdierne.
3. Kontrollér kameramappen. Standardforslaget findes automatisk under
   brugerens `CrossDevice`-mappe, hvis én S10e-mappe findes.
4. Tryk **Optag + hent + hurtig visning**.

Kameraet findes ud fra proces og vinduestitel. Udløser og den markerede Pro-mode
genkendes i det synlige vindue; der er intet fast vindueshåndtag eller faste
skærmkoordinater. Hvis Telefonlink viser sin "appen Camera var lukket"-dialog,
forsøger panelet at bruge dialogens egen Åbn-knap.

Under optagelsen skal Kamera-vinduet være tilgængeligt på Windows-skrivebordet.
Panelet bringer det frem ved udløsning. Undgå at ændre mode eller vindueslayout
midt i en eksponering. Det aktuelle genkendelsesprofil er afprøvet med S10e's
stående Telefonlink-vindue; andre sprog/layout kan kræve tilpasning.

Panelet venter på at kameraet er klar igen i stedet for altid at vente 26 sekunder.
Kameraets eksponering og egen billedbehandling tager stadig den nødvendige tid.
En stopkommando afbryder fremtidige udløsninger; en påbegyndt eksponering får
lov til at afslutte. Usikre udløsninger gentages aldrig automatisk.

JPEG hentes først og føjes til en registreret forhåndsvisning med højst 1280 pixels
på længste led. DNG kopieres derefter, samtidig med at næste eksponering kan køre.
Hver fil kopieres til en ny session og kontrolleres med SHA-256. Telefonens
originaler slettes eller redigeres ikke. Filoverførsel kan vente på Windows'
filudbyder; Stop kan ikke afbryde en allerede blokeret Windows-fillæsning.

**Hurtig visning er baseret på JPEG og er ikke en fuld RAW-master.**
Fuld RAW-stack er en separat knap, som bruger den eksisterende v0.4-pipeline.
Knappen bruger seneste lokale optageserie. En anden lokal serie kan vælges
med CLI/API. Direkte RAW-behandling af hele CrossDevice-kameramappen afvises, så
gamle optagedage ikke ved et uheld blandes, og hver RAW ikke skal læses flere
gange over telefonforbindelsen.
Den hurtige stak giver ikke i sig selv motorstyring eller tracking.

Hvis Windows melder "Cloudfiludbyderen kører ikke", kan **Reparer Windows-filadgang**
genstarte CrossDeviceService. Funktionen kan kun køres, når ingen opgave er aktiv.
Den ændrer ikke enhedsparringer eller filer; Windows kan være lidt tid om at
genoprette filforbindelsen.

## Assistentens kommandogrænseflade

Når panelet kører, kan en opgave startes med én kommando:

```powershell
python .\control\astrocam_ctl.py connect --wait
python .\control\astrocam_ctl.py capture --count 10 --exposure 10 --pause 0.5
python .\control\astrocam_ctl.py status --brief
python .\control\astrocam_ctl.py stop
```

`--wait` på optagelse venter på afslutning. Ellers returneres job-id med det samme.
Hent status løbende for optaget/hentet/visning, fejl og resultatmappe.

```powershell
python .\control\astrocam_ctl.py preview --input "D:\AstroCam\serie" --wait
python .\control\astrocam_ctl.py raw --input "D:\AstroCam\serie" --wait
python .\control\astrocam_ctl.py import --count 10 --wait
python .\control\astrocam_ctl.py config --camera-dir "C:\Users\NAME\CrossDevice\PHONE\storage\DCIM\Camera"
```

`import` henter seneste JPEG-stammer og tilhørende DNG fra kameramappen.
API-klienter kan alternativt give en eksplicit `stems`-liste uden filendelser.
`preview` behandler en eksisterende lokal JPEG-serie og udløser ikke kameraet.

API: `GET /api/status`, `GET /api/preview`, og JSON `POST /api/connect`,
`/api/capture`, `/api/stop`, `/api/import`, `/api/preview`, `/api/raw`,
`/api/config`, `/api/repair`. Alle kræver Bearer-token fra `runtime/connection.json`.
API lytter kun på `127.0.0.1`, afviser browser-origin-kald og publicerer ikke
token i URL'er. `runtime` indeholder privat lokal konfiguration og billeder og
er udelukket fra Git.

Et `request_id` gør startkald idempotente: samme id og samme parametre udløser
ikke en ny opgave. De seneste 256 id'er gemmes også over genstart. Afbrudte
optagelser genoptages ikke automatisk efter programnedbrud.

## Validering

```powershell
python .\tests\test_control.py
```

Testene bruger simuleret kamera og syntetiske stjernefelter. De dækker optagelse,
stop, overførsel, checksum, fejlstatus, billedjustering, kontrolgenkendelse og
API-autentificering/idempotens. Ingen test udløser telefonkameraet.

Ved lokal afprøvning på den eksisterende 10-billeders S10e-serie blev alle 10 JPEG
justeret og vist i cirka 6,4 sekunder på udviklingscomputeren. Det er ikke et
løfte om hastigheden på andre maskiner eller den fulde RAW-pipeline.

En ny fysisk serie blev også gennemført i panelet: 10 udløsninger, 10 hentede
DNG, 10 hentede JPEG og en forhåndsvisning med alle 10 billeder, uden registrerede
fejl. Stop-/fejlscenarierne er afprøvet med det simulerede kamera.

## Fokus i appen

Knappen **Fokus …** øverst åbner fokusvinduet. **Læs fra telefon** aflæser den
aktuelle manuelle fokusværdi; **Indstil fokus** flytter fokus og kontrollerer
telefonens viste tal. Samsung Pro via Wi-Fi læser Android-kontrolværdien direkte;
kun den tidligere Telefonlink-forbindelse bruger Windows OCR og kræver en
installeret OCR-sprogpakke. Fokus styres i trin på 0,1; telefonens viste værdi er afrundet.

**Test fokus** tager separate JPEG+RAW-billeder ved værdierne fra Fra til Til.
Standard er 0,7 / 0,8 / 0,9 og ét billede ved hver værdi. ISO og lukkertid skal
holdes ens på telefonen; lukkertiden i hovedpanelet skal stemme med Pro.
HFR er stjernernes halvlysradius i fuldopløsningspixels; mindre er skarpere.
Kun indstillinger med tilstrækkelige fælles stjerner kan sammenlignes. Skyer,
bevægelse og for få stjerner kan derfor give en test uden en anbefaling.

Testen gendanner fokus fra før testen, også ved Stop eller fejl, hvis forbindelsen
stadig tillader det. **Brug bedste fokus** indstiller og bekræfter den valgte
vinder. Stop tillader det aktuelle billede og overførsel at afslutte. Usikre
udløsninger gentages aldrig automatisk. Ved mistet forbindelse kan gendannelse
fejle; dette vises som en fejl, så fokus kan kontrolleres på telefonen.

Testbilleder og `focus-results.json` gemmes under projektets `runtime/focus-tests`.
De blandes ikke i en almindelig optageserie. Resultaterne kan genåbnes i fokusvinduet.
API/CLI bruger samme kø som panelet, også for `focus_read`, `focus_set` og `focus_test`:

```powershell
python .\control\astrocam_ctl.py focus_read --wait --brief
python .\control\astrocam_ctl.py focus_set --focus 0.8 --wait --brief
python .\control\astrocam_ctl.py focus_test --values 0.7 0.8 0.9 --frames 1 --wait --brief
```

## Direkte Camera2-forbindelse

**Forbindelse …** åbner Wi-Fi-parring og installation af den lille Android-app.
Efter parring og kameratilladelse kan hovedpanelet optage og hente uden
Telefonlink og Windows-filadgang. **Fokus …** bruger da faktiske Camera2-
metadata i stedet for skærmaflæsning; skalaen er forskellig fra Samsung Pro.
Tidligere fokusresultater anvendes ikke på en anden forbindelsestype.
**Livevisning** ligger i forbindelsesvinduet. Detaljer og begrænsninger findes
i [Android-vejledningen](../android/README.md).

## Samsung Pro via Wi-Fi til lange eksponeringer

Dette er den foretrukne S10e-forbindelse, når der skal bruges 10-sekunders billeder.
Den bruger samme parrede ADB/Wi-Fi-forbindelse, men styrer Samsung Kamera direkte
og henter JPEG+DNG med ADB, uden Telefonlink eller CrossDevice. Vælg **Samsung Pro
via Wi-Fi** under **Forbindelse …**, gem, og brug **Åbn på telefonen** / **Kontrollér
forbindelse**. Indstil ISO og lukkertid i Samsung Pro, og match pc-felterne.
Fokus kan læses og ændres fra **Fokus …**; værdien aflæses fra Android-kontrollen.

På den afprøvede SM-G970F tilbyder Camera2 kun 0,1 sekund, mens Samsung Pro er
verificeret ved 10 sekunder. Camera2-tilstanden bevares til præcise sensormetadata
og korte optagelser. Skift forbindelse eksplicit; appen falder ikke automatisk
fra den ene type til en anden. Genåbn fokusvinduet efter et forbindelsesskift,
så de forskellige fokusskalaer ikke blandes.

Fysisk kontrol den 28. november 2026: hovedpanelet indstillede og bekræftede
fokus 0,8 over Wi-Fi og gennemførte én 10-sekunders JPEG+DNG-optagelse ved
ISO 800 og f/1,5 inklusive overførsel og forhåndsvisning på 25 sekunder.
Dette bekræfter styring og overførsel; bedste stjernefokus skal måles på himlen.


## Zoom og detaljer i billederne

- Brug musehjulet over billedet til at zoome omkring markøren.
- Hold venstre museknap nede og træk, eller brug rullebjælkerne til at flytte visningen.
- **100 %** viser én billedpixel pr. skærmpixel. **Tilpas** eller dobbeltklik viser hele billedet.
- **Åbn …** vælger en lokal JPEG, PNG eller TIFF i fuld opløsning. Dialogen starter i
  seriens Originals-mappe, når den findes. **Seneste** vender tilbage til optagelserne.

Ved nye versioner af samme forhåndsvisning bevares zoom og placering. En ny serie
starter tilpasset vinduet. Færdige RAW-stacks vises fra den tilhørende fulde PNG,
når den findes. En hurtig JPEG-stack er fortsat begrænset til 1280 pixels på
længste led; åbn originalen eller beregn en fuld RAW-stack for flere detaljer.
Zoom over 100 % forstørrer de eksisterende pixels. Visningen tegner kun det
synlige udsnit, så 1600 % zoom ikke skaber en enorm bitmap.


## USB og automatisk valg

I **Forbindelse …** vælges kamera og transport separat:

- **Samsung Pro** eller **Camera2** vælger kameraets styring.
- **USB** kræver godkendt USB-fejlfinding. Tryk **Find og brug USB**.
- **Automatisk (USB først)** vælger en godkendt S10e via USB ved opgavens start;
  uden USB bruges den valgte eller en entydigt identificeret Wi-Fi-forbindelse.
- **Wi-Fi** bruger kun Wi-Fi, også hvis et USB-kabel er tilsluttet.

USB kræver ingen IP-adresse eller trådløs parring. Wi-Fi-felter deaktiveres ved
USB-valg. **Senest kontrolleret** beskriver den faktisk kontrollerede forbindelse,
ikke en konstant overvågning af kablet. Transporten fastlåses for den aktive
kameraopgave; et brud medfører fejl frem for en ny udløser over en anden forbindelse.
Der er endnu ikke automatisk skift midt i en optagelse eller overførsel.

```powershell
python .\control\astrocam_ctl.py direct_usb --wait --brief
python .\control\astrocam_ctl.py connect --wait --brief
```

Fysisk afprøvet 29. november 2026 med både USB og Wi-Fi tilgængelige: Samsung Pro
via USB, én udløser, én JPEG og én DNG, ISO 800, 10 s, f/1,5. Hele optagejobbet tog
24,9 s inklusive kontrol af kamera, eksponering og overførsel; lokale SHA-256-værdier
blev genkontrolleret. Den separate filoverførselstest målte cirka 32 MB/s.


## Find mål med telefonens sensorer

**Find mål …** åbner grov målsøgning uden at tage billeder. Det separate
sensorvalg tillader en anden Android-model end kameraets S10e. A26 er afprøvet
med sensorer; det giver endnu ikke adgang til dens kameraoptagelse.

1. Byg den opdaterede Android-app som beskrevet i [Android-vejledningen](../android/README.md).
2. Tilslut og godkend USB eller Wi-Fi/ADB. Tryk **Find enheder**, vælg telefonen
   og brug **Installer sensordel**, hvis companion-appen ikke allerede er opdateret.
3. Indtast stedets breddegrad, længdegrad og højde i meter. Placering og telefonvalg
   gemmes kun lokalt i `runtime/pointing.json`; appen henter ikke GPS automatisk.
4. Åbn **Find mål …** eller vælg **Brug til pejling**. Appen forbinder automatisk
   den valgte pejlemobil. **Forbind sensorer** kan bruges til manuel genforbindelse.
   Telefonen åbner en separat pejleskærm uden kamera.
   Hold skærmen åben; forbindelseshandlingen kræver, at kameraets opgavekø er ledig.
5. Vælg et hurtigt mål, **Katalog …** eller **Egne koordinater** (ICRS/J2000,
   RA og deklination i grader). I kataloget vælges resultatet med **Brug valgt mål**.
   Tryk **Brug sted og mål** i pejlevinduet efter ændringer.
6. Drej bagkameraet efter pilene. Retning måles fra sand nord med uret;
   højde måles over horisonten. Pitch og roll viser Androids telefonakser.

Astropy beregner geometrisk målretning offline med medfølgende jordrotationsdata;
luftens refraktion er ikke medregnet. Kontrollér pc'ens dato og ur. Androids
geomagnetiske model bruger det indtastede sted og telefonens ur til deklination.
Ingen internetforbindelse kræves efter installation og eventuel ADB-parring.

Målingens alder inkluderer den målte forespørgselstid og ventetid på pc'en.
Pile skjules efter 1,5 sekund, hvis telefonappen er i baggrunden, ved upålidelig
kompasstatus eller mål under den beregnede horisont. Nær lodret mærkes vandret
retning som usikker. Et kompas kan stadig være påvirket af metal uden at melde
fejl. Retningen er bagkameraets nominelle -Z-akse, ikke en kalibreret teleskopakse.
Stjernebaseret kalibrering, plate solving og motorstyring er kommende arbejde.

Fysisk kontrol 29. november 2026 på A26: levende målinger, kompasstatus 3/3,
sand-nord-korrektion og pause/genoptagelse. Ingen kameraudløsninger. Vinduet er
afprøvet gennem de faktiske knapper; geometrien og gamle målinger testes separat.


## Lokalt stjernekatalog

**Find mål … → Katalog …** søger i 119.625 stjerner fra HYG 4.1. Andromeda/M31
fra den tidligere målliste er også med. Katalogvinduet kan bruges uden en tilsluttet
telefon. Søg eksempelvis **Nordstjernen**, **Vega**, **HIP11767** eller **HD 48915**;
filtrér på stjernebilledets trebogstavkode, f.eks. **Dra**, og eventuelt maksimal
visuel størrelsesklasse. Lavere mag.-tal betyder lysere stjerner. M31 har ikke en
mag.-værdi i dette katalog og medtages derfor ikke ved et aktivt mag.-filter.

Databasen følger med appen i `control/assets/star_catalog.sqlite3` og fylder
29,4 MB. Den åbnes kun til læsning. Søgning henter ingen data fra nettet og
falder ikke tilbage til en online tjeneste, hvis en fil mangler. Udvalgte
katalogmål og koordinater gemmes lokalt og genåbnes ved næste start.

Positionerne er J2000.0, med RA konverteret fra timer til grader. Egenbevægelse
er gemt men anvendes endnu ikke i den grove pejling. HYG-data og den afledte
database er CC BY-SA 4.0, krediteret David Nash / Astronexus; kildeversion,
kontrolsummer, ændringer og genbygning findes i `THIRD_PARTY_DATA.txt` og
`control/assets/star_catalog.json`. Det er ikke et komplet katalog over galakser,
kometer eller planeter, og det indeholder endnu ikke et plate-solving-indeks.

Databasen, navne/ID-søgning, time→grad-konvertering, læsebeskyttelse og GUI-valg
med genåbning testes i `tests/test_star_catalog.py`. Et særskilt forsøg blokerer
netværk og DNS under både søgning og beregning af målretning.


## Vælg mobil fra listen

Åbn **Forbindelse … → Vælg mobil …**. Listen viser godkendte mobiler med model,
USB/Wi-Fi-forbindelse og separate kolonner for **Pejling** og **Fotooptagelse**.
For den afprøvede A26 står pejling som **Ja (afprøvet)**; **Kommer senere**
i foto-kolonnen gælder kun fotooptagelse.

- **Brug som kameramobil** vælger den konkrete S10e til optagelse og gemmer dens
  enhedsadresse og transport. Handlingen åbner ikke kameraet og tager intet billede.
- **Brug til pejling** åbner **Find mål …** og forbinder den valgte mobil automatisk. Pejlemobilen kan være en A26, mens S10e er kameramobil.
- A26 og andre endnu ikke understøttede kameraer kan ikke vælges som kameramobil.
  Sensorstøtte kontrolleres ved forbindelse; listen er ikke bevis for RAW-støtte.

Ved et udtrykkeligt USB- eller Wi-Fi-kameravalg stopper forbindelsen med en fejl,
hvis den valgte adresse forsvinder. En anden mobil overtager ikke lydløst.
**Automatisk (USB først)** har fortsat sin separate søgepolitik ved opgavestart.
Vinduestitlerne er nu generelle; oplysninger om kamera og pejling er mærket efter
opgave, frem for at alle skærme kaldes S10e. Kameraadapterne er stadig begrænset
til S10e, indtil flere modeller er fysisk valideret.

API/CLI: `direct_select --device SERIAL --wait` vælger en allerede godkendt
kameramobil. Den bruger den fælles kø og kontrollerer model, før valget gemmes.


Pejling og sensorvisning er adskilt fra kameraets forbindelse: hovedknappen hedder
nu **Kontrollér kamera**. **Find mål …** forbinder den gemte pejlemobil automatisk,
og skift i pejlemobil-listen forbinder den nyvalgte mobil. Der skiftes ikke til en
anden telefon, hvis den gemte pejlemobil mangler. Ved en aktiv kameraopgave kræves
fortsat, at den afsluttes først, før sensorskærmen må åbnes.

**Sensorer: forbundet til …** viser telefonforbindelsen. Pitch/roll og retning
vises også uden gyldige retningspile, f.eks. ved ukalibreret kompas, et mål under
horisonten eller fejl i målberegningen. En fejl i målberegningen lukker ikke
sensorforbindelsen. Hold pejleskærmen åben på mobilen; baggrundstilstand og gamle
målinger vises tydeligt. Privat diagnosticeringsstatus gemmes løbende i
`runtime/pointing-status.json`, uden forbindelsestoken.


Ved opstart direkte til pejling kan `control/Start-Control.ps1 -Pointing` bruges
(eller `python -B control/app.py --pointing`). Det åbner det samme pejlevindue og
forbinder den gemte mobil; det udløser ingen billeder. Et allerede åbent panel
beholder sin egen kø; brug **Find mål …** i det vindue.
