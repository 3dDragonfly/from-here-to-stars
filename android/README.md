# Direkte S10e-kamera til From Here to Stars

Denne Android-app giver pc-panelet direkte adgang til Camera2, JPEG + DNG,
kamerametadata, manuel fokus og en lille livevisning. Telefonlink, scrcpy-
skærmklik og Windows CrossDevice-mapper indgår ikke i den direkte optagevej.

## Forbind via USB

Tilslut et USB-datakabel, lås S10e op, slå USB-fejlfinding til og godkend computeren.
Åbn **Forbindelse …** i pc-panelet, vælg kamera **Samsung Pro** og tryk **Find og brug USB**.
Vælg Pro i Samsung Kamera, aktivér RAW, og indstil ISO og lukkertid som i pc-panelet.
USB kræver ingen trådløs fejlfinding eller parringskode. Tilstanden **Automatisk
(USB først)** prioriterer USB ved næste opgave. Et igangværende job skifter ikke
forbindelse ved brud. Camera2 kan også bruge USB med den valgfri kamera-app;
kameragrænserne er de samme uanset transport.

## Forbind via Wi-Fi

1. S10e og pc skal være på samme lokale Wi-Fi. Trådløs ADB-parring kræver
   Android 11 eller nyere og punktet **Trådløs fejlfinding** i Udviklerindstillinger.
2. Åbn **Forbindelse …** i pc-panelet. Vælg kamera **Samsung Pro** og transport **Wi-Fi** til
   astrofoto med lange eksponeringer. **Camera2** er et separat kameravalg
   til kameraets metadata og korte eksponeringer.
3. Slå Trådløs fejlfinding til på S10e. Pc-vinduet finder normalt IP og
   forbindelsesport automatisk.
4. Tryk **Par enhed med parringskode** på S10e, og lad dialogen stå åben.
   Pc-appen finder parringsporten. Indtast de seks cifre og tryk **Par og forbind**.
   Hvis mDNS ikke virker på netværket, kan IP og begge porte indtastes manuelt.
5. Ved Samsung Pro: tryk **Åbn på telefonen**, vælg Pro og slå RAW til.
   Indstil ISO, blænde og lukkertid i Samsung Pro, og match pc-felterne.
   Denne forbindelse kræver ikke en ekstra kamera-app.
6. Ved Camera2: vælg kamera **Camera2** og tryk **Installer Camera2-app**.
   Tillad kamera på S10e, og lad From Here to Stars-appen være i forgrunden.
   Tryk **Kontrollér forbindelse** for de faktiske Camera2-grænser.
7. Brug den normale optageknap. JPEG og RAW hentes direkte til projektets
   `runtime/sessions`. Der tages ingen billeder alene ved parring eller installation.

Ved senere brug er ny parring normalt ikke nødvendig. Wi-Fi-porten kan ændre sig;
brug **Find telefon** og **Forbind igen**. Mistet parring kræver en ny kode.

## Verificeret på SM-G970F med Android 12

Samsung Pro er fysisk afprøvet over Wi-Fi med ISO 800, 10 sekunder og f/1,5.
JPEG og 4032×3024 DNG er hentet med identiske SHA-256-kontrolsummer;
RAW-filen er åbnet med LibRaw/rawpy. En enkelt optagelse inklusive overførsel
tog cirka 16,5 sekunder ved denne afprøvning; netværk og motiv kan ændre tiden.

Det samme eksemplars Camera2-interface rapporterede 85 µs–100 ms, ISO 50–3200,
f/1,5 og f/2,4 samt kalibreret fokus på 0–10 dioptrier. Korte JPEG+RAW-optagelser
og fokusændring med faktisk readback er også afprøvet. Disse målinger gælder den
konkrete firmware og telefon; appen læser altid de aktuelle grænser igen.

Samsung Pro-forbindelsen sender berøringer gennem ADB og henter filer direkte
med ADB. Den kontrollerer kameratilstand og ISO/lukkertid før udløsning samt
JPEG-EXIF efter overførsel. Fokus aflæses fra telefonens `focus_slider`-kontrol,
ikke med OCR. Fokusværdien er stadig Samsungs afrundede 0–1-skala, ikke Camera2-
afstanden. Ingen af disse funktioner kræver Telefonlink på Windows.

## Fokus og eksponering

**Fokus …** bruger Camera2-resultatmetadata i Camera2-tilstand og Samsung Pro-
kontrolværdien i Samsung Pro-tilstand. Camera2-fokus og Samsung Pro-
linjens 0–1-værdi er forskellige skalaer; gamle Pro-resultater anvendes ikke
på Camera2. Værdien 0 betyder uendeligt. Andre værdier er dioptrier, hvis
kameraets rapporterede kalibrering understøtter det, ellers kameraenheder.

I Camera2-tilstand accepteres manuel fokus først, når kameraet har rapporteret den nye revision,
fokusafstanden og en stillestående linse. Fokus kan testes i mindre trin end
Telefonlinks afrundede tekst tillader. Testen gendanner den oprindelige værdi;
**Brug bedste fokus** anvender den målte vinder.

Camera2 kan have andre eksponeringsgrænser end Samsungs egen Pro-app. Pc'en
kontrollerer grænserne og afviser en umulig lukkertid; den sænker ikke lydløst
lukkertiden. Efter optagelse kontrolleres rapporteret ISO og eksponeringstid.
RAW kræver, at kameraet tilbyder RAW_SENSOR. Ingen manglende funktion simuleres.

Livevisningen er et komprimeret skærmbillede af kamera-appens forhåndsvisning,
med højst 250 ms eksponering. Den kan fryse under en lang RAW-optagelse og
kan være for mørk til svage stjerner. RAW-fokusmålingen bruger de rigtige
sensorbilleder. Livevisning er ikke et lineært RAW-produkt.

## Data og forbindelse

Telefonen lytter kun på `127.0.0.1:8787`; pc'en bruger en ADB-portviderestilling.
Wi-Fi-transporten bruger Androids parrede ADB/TLS-forbindelse. Telefonens tjeneste
er ikke direkte eksponeret på netværket. Et separat tilfældigt token beskytter
kamera-API'en. Tokenet læses af den godkendte ADB-forbindelse og gemmes kun i
ignorerede runtime-filer. En engangsparringskode gemmes ikke i jobhistorikken.

JPEG og DNG knyttes til samme sensor-tidsstempel. Filer offentliggøres først,
når de er færdigskrevet. SHA-256 og størrelse kontrolleres under overførslen
og ved genlæsning af pc-kopien. Originalerne bliver i kamera-appens private
lager på telefonen. **Hent de seneste 10 billeder** kan hente tidligere færdige
optagelser uden at udløse kameraet igen. Fokustestens billeder holdes adskilt
og medtages ikke i denne import. API-historikken omfatter de seneste
128 opgaver; ældre filer slettes ikke automatisk.

Et optage-id gemmes på telefonen før udløseren. Gentages samme id, returneres
den oprindelige opgave. Ved afbrudt/ukendt optagelse trykkes ikke automatisk igen.
Stop lader den aktuelle eksponering og overførsel afslutte. Hvis appen lukkes
eller mister kameraforbindelsen, markeres opgaven som fejl/afbrudt.

## Byg APK på Windows

Der bruges kun Java og Android SDK; ingen Gradle- eller tredjepartsbiblioteker.

```powershell
.\android\Build.ps1 -JavaHome 'F:\Tools\jdk17' -SdkRoot 'F:\Tools\AndroidSdk'
```

Installer JDK 17, SDK-platform android-35 og build-tools 35.0.0. Byggescriptet
bruger som standard `android/build` til klasser, DEX, signering, midlertidige
filer og Java-hjemmemappe. Den personlige debug-nøgle skal bevares, hvis senere
versioner skal opdatere samme installation. APK og SHA-256 ligger i build-mappen.
Signaturen verificeres efter hver bygning. Mappen og signeringsnøgler publiceres
ikke med kildekoden. Den personlige APK er debuggable, så en allerede godkendt
ADB-forbindelse kan hente appens lokale forbindelsestoken via `run-as`.

Android-dokumentation: [Camera2](https://developer.android.com/media/camera/camera2),
[trådløs ADB](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi),
[DNG](https://developer.android.com/reference/android/hardware/camera2/DngCreator).

## Verifikation

`tests/test_direct.py` afprøver HTTP-protokol, metadata, filkontrol, præcis fokus,
idempotens, fejl uden ekstra udløsning, import uden ny optagelse og isolation
fra CrossDevice. `tests/test_control.py` dækker den fælles kø og eksisterende
funktioner. En bygget og signaturverificeret APK er ikke i sig selv bevis for
kameraets fysiske funktioner; de skal kontrolleres på den konkrete S10e.


## Separat pejling uden kamera

Version 0.2 tilføjer `PointingActivity`, som pc'ens **Find mål …** åbner på en
udtrykkeligt valgt Android-telefon. Den registrerer `TYPE_ROTATION_VECTOR` i
forgrunden, sender fuldpræcisionsvektoren, pitch/roll, sensorens tidsstempel,
målingens alder og kompasstatus. Bagkameraets nominelle -Z-akse omsættes til
magnetisk azimut og højde. Dette er uafhængigt af Camera2 RAW/manual support og
er fysisk afprøvet på A26 SM-A266B / Android 17; A26-kameraoptagelse understøttes
fortsat ikke af pc'ens eksisterende kameraadaptere.

Pejleskærmen åbner intet kamera, anmoder ikke om kamera-/lokationstilladelse og
tager ingen billeder. APK'ens kameratilladelse tilhører den separate Camera2-skærm.
Manuelt indtastet observationssted bruges af `GeomagneticField` sammen med
telefonens ur til at rette magnetisk retning til sand nord. Ingen GPS-aflæsning
eller internetopslag udføres. Skærmen holdes vågen under pejling.

Sensorlytning stoppes i `onPause`; svar mærkes som forældede i baggrunden eller
ved alder over 1,5 s. Pc'en tilføjer forespørgselstid og lokal ventetid og skjuler
pile ved gamle målinger, upålideligt kompas eller mål under horisonten. Akserne er
endnu ikke kalibreret mod optik/teleskop, og kompasstatus er ingen garanti mod
magnetiske fejl. Der sendes ingen motorinstruktioner.

Pejleserveren lytter kun på `127.0.0.1:8788` bag en separat ADB-portviderestilling
og et separat tilfældigt token i appens private `pointing-connection.json`.
Den tilbyder `GET /v1/info`, `GET /v1/pointing` og `POST /v1/location`; kameraruter
findes ikke på denne server. Pc-tokenet gemmes kun i ignoreret `runtime`.
Camera2-serveren beholder sin eksisterende port 8787 og protokol.

Referencer: [Android position sensors](https://developer.android.com/develop/sensors-and-location/sensors/sensors_position),
[SensorManager coordinate system](https://developer.android.com/reference/android/hardware/SensorManager),
[GeomagneticField](https://developer.android.com/reference/android/hardware/GeomagneticField),
[Astropy AltAz](https://docs.astropy.org/en/stable/api/astropy.coordinates.AltAz.html).
