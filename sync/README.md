# IFSee Sync 0.6.1-preview.1 · Sync CUDA e That Open

Crea una cronologia locale da Revit 2025 o 2026 su Windows x64. Appena il servizio salva una versione nel catalogo, puoi esplorare il modello e avviare **Screener**. IFSee prepara l’IFC4 in background e riutilizza la geometria invariata quando possibile.

Il comando Revit 0.6.1.1 riutilizza le geometrie idonee nella stessa sessione. **IFSee Sync** funziona in parallelo a **Export & Verify** e lascia invariati i suoi database e la configurazione IDS.

[Demo HTML senza installazione](../demo/IFSee-Demo.html) · [Acquisizione incrementale](bridge/README.md#acquisizione-incrementale) · [Prove](TEST.md)

## Sync o Sync CUDA

In **Moduli aggiuntivi → IFSee**, scegli **Sync** per la CPU o **Sync CUDA** per richiedere la GPU NVIDIA per la singola versione. Il comando storico resta in **Strumenti esterni**. Revit esegue la stessa acquisizione incrementale in entrambi i casi. Solo il controllo delle coordinate e la preparazione degli indici dei triangoli per IFC4 sono candidati alla GPU. Il limite iniziale è 256 KiB per mesh.

La scheda della versione distingue richiesta, esecuzione, riuso e ripiego sulla CPU. **Dettagli** mostra le mesh elaborate con CUDA, C++ e percorso standard. Per una modifica dei soli dati questi conteggi possono essere tutti a zero. Verifica i tempi sul tuo computer con il [confronto locale](CUDA.md). Una GPU compatibile non garantisce una conversione più veloce.

## Visualizzatore e tema

Nel menu sotto il modello scegli **IFSee** oppure **That Open**. La WebUI ricorda il visualizzatore e il tema. La luna e il sole in alto cambiano il tema anche nel modello, nello Screener e nei dettagli. That Open carica i dati locali dell’anteprima senza attendere il file IFC. Il servizio usa il pacchetto installato sul PC. Se manca il modulo o WebGL 2, ritorna all’anteprima IFSee.

In **That Open** apri il filtro a imbuto. Scegli un livello e una proprietà, poi scrivi parte del valore. L’elenco suggerisce fino a 200 valori e il filtro considera tutti gli elementi. Per tornare al modello completo usa **Azzera**. Fai clic sull’elemento per leggere i valori o isolarlo. Premi la rotella per spostare la vista, usa Maiusc con la rotella premuta per orbitare e il doppio clic della rotella per centrare.

## Installazione dai sorgenti GitHub

Per la demo autonoma scarica il file HTML e aprilo nel browser. Per provare il servizio senza Revit usa Python 3.12 con un ambiente virtuale separato. Apri il terminale nella cartella `sync` ed esegui questi comandi.

```sh
python -m pip install -r requirements.txt
python -m ifsee --demo
```

Il pacchetto Windows include già il modulo That Open. Per compilarlo dai sorgenti, usa Node.js 22 o successivo ed esegui nella cartella `sync` prima dell'avvio.

```sh
cd thatopen
npm ci --ignore-scripts
npm run build -- ../web/thatopen
cd ..
```

Per installare anche il comando Revit dal repository servono Windows x64, .NET SDK 8 e la versione corrispondente di Revit. Il repository contiene il codice sorgente. Compila la DLL per ogni versione installata prima di avviare `Install.cmd` o `Ripara.cmd`. Da PowerShell nella cartella `sync`, esegui la riga corrispondente al tuo anno.

```powershell
dotnet build .\bridge\IFSee.Sync.csproj -c Release -p:RevitYear=2025 -o .\bridge\release\2025
dotnet build .\bridge\IFSee.Sync.csproj -c Release -p:RevitYear=2026 -o .\bridge\release\2026
```

Se Revit si trova in un percorso personalizzato, aggiungi ad esempio `"-p:RevitDir=D:\Autodesk\Revit 2025"`. Senza la cartella `offline`, l'installazione scarica il runtime privato e le librerie elencati in `win-runtime-lock.json` e verifica le impronte SHA-256. Per installare soltanto il servizio usa `.\Install.ps1 -NoBridge`.

## Aggiornamento di un'installazione esistente

Usa `IFSee-Sync-0.6.1-preview.1-Windows-Update.zip` per passare dalle anteprime 0.4.0, 0.4.1, 0.5.0 o 0.6.0 (preview.1). Aggiorna il servizio e i comandi IFSee Sync già registrati per l’utente. Conserva il runtime, il profilo e la cronologia.

1. Attendi la fine di acquisizioni, conversioni e download sia in Sync sia nella demo. Riprova eventuali conversioni fallite.
2. Chiudi Revit. Premi **Ctrl+C** nelle console di Sync e della demo e attendi la chiusura.
3. Estrai tutto lo ZIP fuori dalla cartella di installazione e avvia **Update.cmd** con l’account abituale. Controlla gli anni Revit aggiornati. Se non trova registrazioni, aggiorna solo il servizio.
4. Avvia `%LOCALAPPDATA%\IFSee\Sync\start.cmd` e riapri Revit. Esegui una prima acquisizione completa. Quando la versione appare in Cronologia, ripeti il comando nello stesso documento e controlla **Dettagli**.

Per ripristinare l’applicazione e le DLL precedenti, ripeti i passi 1 e 2 e avvia **Rollback.cmd**. Mantieni la cartella di backup `before-0.6.1-preview.1`. I dati restano sul disco. Vedi le [istruzioni di ripristino](packaging/update/README.txt).

Alla prima sincronizzazione da una versione 0.4 il nuovo schema delle proprietà può richiedere una ricostruzione completa e far risultare modificati elementi invariati in Revit. Dalla seconda acquisizione IFSee può riutilizzare anche le righe identiche della stessa sorgente.

Per aggiornare solo il comando Revit, chiudi Revit e avvia **Ripara.cmd** dopo aver compilato la DLL. Il servizio e la cronologia restano invariati. **Check.cmd** verifica le registrazioni e individua il log più recente. Se il comando rileva errori che richiedono di escludere elementi o collegamenti, puoi annullare prima di inviare una versione incompleta. Verifica separatamente gli avvisi per workset chiusi e collegamenti non caricati.

## Primo avvio

1. Apri la cartella locale `sync` dopo la compilazione oppure estrai l'intero pacchetto Windows precompilato. Chiudi Revit ed eventuali finestre di IFSee Sync già in esecuzione.
2. Fai doppio clic su **Install.cmd**. Il programma installa Python 3.12 x64, RocksDB e IfcOpenShell. L'installazione confronta le impronte dei file, verifica la creazione di un database temporaneo e la rilettura di un punto tramite IFC, registra le versioni di Revit rilevate e avvia la [dashboard](http://127.0.0.1:8741/). Le DLL di anteprima sono senza firma digitale. Per problemi di avvio controlla anche il runtime Microsoft Visual C++ 2015–2022 x64.
3. Per esplorare le funzioni senza un progetto reale, esegui **Start Demo.cmd** dopo l'installazione. La [demo](http://127.0.0.1:8742/) crea tre versioni sintetiche del Padiglione Léman in un archivio isolato. I tempi della demo misurano il servizio sul computer e non comprendono l'estrazione Revit.
4. Per un progetto reale, apri il modello e verifica workset, collegamenti e stato della copia locale. In Revit seleziona **Moduli aggiuntivi → IFSee → Sync** o **Sync CUDA**. Tieni premuto Esc per interrompere la lettura. Il servizio parte anche dal comando e apre il browser.
5. Scegli la versione in Cronologia. **Dettagli** mostra classificazione, tempi, variazioni, avvisi e collegamenti. **Screener** permette di localizzare gli elementi con dati mancanti. Quando compare **IFC pronto**, usa **Scarica IFC** per generare e verificare il file della versione selezionata, anche a Revit chiuso.

Il server rimane in esecuzione nella finestra del terminale. Con **Ctrl+C** attende la fine del lavoro in corso prima di arrestarsi. Per riaprirlo usa `%LOCALAPPDATA%\IFSee\Sync\start.cmd`. La cronologia vuota al primo avvio normale è prevista. Le tre versioni di esempio sono solo nella demo.

Se il percorso di Revit è personalizzato usa `.\Install.ps1 -Years 2025,2026` nella cartella estratta. Per installare solo il servizio usa `.\Install.ps1 -NoBridge`. I requisiti, i collegamenti e le prove reali da eseguire sono nella [guida al comando](bridge/README.md).

## Avanzamento in tempo reale

1. **Revit → Anteprima** comprende acquisizione, controlli e salvataggio nel catalogo. Esclude l’attesa in coda e il rendering nel browser. La versione è già consultabile mentre l’IFC è in coda o in preparazione.
2. **Preparazione IFC** misura la conversione in background, esclusa l’attesa in coda. Puoi avviare una nuova sincronizzazione mentre IFSee prepara la precedente. Il servizio converte una versione alla volta e abilita il download solo per la versione verificata.

In Cronologia la **barra** indica la fase in corso, l’ultimo elemento segnalato quando disponibile e il numero di elementi elaborati e rimanenti. I contatori ripartono a ogni fase. La modifica di una sola porta può quindi essere seguita dalla verifica dell’intero modello. Durante l’acquisizione Revit, la copia del database e altre fasi senza totale noto, la barra scorre senza percentuale.

Il **cerchio** stima l’avanzamento complessivo della conversione IFC in base alla fase e ai conteggi. Può ripartire se serve una ricostruzione completa. Il tempo residuo dipende anche dalla complessità delle mesh. La dashboard interroga il servizio ogni 1,2 secondi circa durante il lavoro. Dopo 30 secondi senza nuovi dati indica l’età dell’ultimo aggiornamento.

## Cosa misurano i contatori

- **Pubblicazione STEP** in **Dettagli** misura la prima generazione del file IFC4, la rilettura, la verifica e il calcolo dell’impronta. I download successivi riutilizzano il file se l’impronta coincide. Un file danneggiato viene rigenerato.
- **Revit → DB** nelle versioni 0.4 includeva anche la preparazione del modello IFC. Per confrontare le durate considera entrambe le fasi dalla 0.5 in poi.
- **Geometrie riutilizzate in Revit** e **Geometrie estratte in Revit** contano le occorrenze con mesh e si riferiscono alla lettura in Revit. Una modifica a un parametro può richiedere una nuova triangolazione in Revit anche se il convertitore IFC conferma che la forma è uguale.
- **Nuovi, modificati, esclusi, invariati** confrontano l’inventario disponibile con quello precedente dello stesso modello. Un elemento escluso potrebbe appartenere a un link scaricato o a un workset chiuso. Ogni acquisizione riuscita rimane consultabile anche se non cambia nulla.
- In **Dettagli** uno stesso elemento può comparire in più righe tra **Geometria**, **Dati** e **Posizione**. **Mesh scritte in IFC** conta le geometrie distinte inviate al convertitore per la versione, anche quando più elementi condividono la stessa forma.

## Worksharing, collegamenti e coordinate

Il comando opera in sola lettura sulla sessione corrente, comprese eventuali modifiche non salvate. Non salva, non esegue sincronizzazioni e non prende elementi in prestito. Per acquisire gli ultimi aggiornamenti dei colleghi ricaricali in Revit prima di procedere. Centrale su file, Revit Server e modelli cloud usano criteri distinti di identificazione. I modelli staccati o privi di percorso hanno una cronologia per sessione. Usa percorsi UNC coerenti.

La singola consegna contiene il modello host e le occorrenze RVT caricate. La chiave comprende il percorso delle istanze, il documento di origine e l'UniqueId. Il comando applica le trasformazioni concatenate e corregge l'orientamento dei triangoli specchiati. Include i link diretti e le associazioni annidate accessibili. Esclude le sovrapposizioni annidate. Verifica ogni avviso prima di usare un file per la consegna.

La geometria è quella valutata da Revit, in metri nel riferimento interno dell'host. Le superfici vengono triangolate con un colore indicativo per elemento quando disponibile. I nomi di livello uguali sono raggruppati. Non si applicano georeferenziazione, separazione automatica per fasi o filtri della vista corrente. I fori sono incorporati nella geometria disponibile. L'anteprima non ricostruisce integralmente aperture semantiche, sistemi, tipi, materiali multistrato o spazi. Sono esclusi gli elementi senza una mesh visibile nel profilo di estrazione.

## Categorie e parametri IFC

Per le nuove versioni apri **Dettagli → Categorie Revit → IFC**. Il riepilogo mostra classe e conteggio per categoria e segnala proxy, categorie generiche e conflitti. IFSee conserva le classi specifiche assegnate dal comando Revit. Per un `IfcBuildingElementProxy` cerca una corrispondenza esatta tra le [categorie supportate](ifsee/mapping.py). In mancanza di una corrispondenza mantiene il proxy. Il comando attuale assegna `IfcBeam` all’intera categoria delle travi strutturali, inclusi eventuali controventi. Il riepilogo richiede una verifica quando la categoria è generica.

**Parametri principali** indica quanti elementi hanno un valore e in quali gruppi di proprietà viene scritto. I campi compatibili con la classe e il tipo di dato usano `Pset_*Common`. Le altre proprietà acquisite restano in `IFSee_Revit` e i dati identificativi in `IFSee_Identity`. Alcuni campi si applicano solo a determinate categorie. Il punteggio dello Screener segue il profilo del progetto.

## Screener

Il profilo di partenza in [profile.json](profile.json) controlla nome, tipo, livello e riferimento. La resistenza al fuoco si applica a porte e muri, la funzione portante ai muri. È una selezione di esempio. Prima di applicarla a un incarico adattala ai requisiti informativi del progetto. Il riferimento proviene dalla marca di tipo, con il nome del tipo come alternativa.

Il punteggio è il numero di controlli superati diviso per il totale dei controlli applicabili agli elementi acquisiti. Un valore numerico zero e un booleano falso sono dati presenti. Un campo assente o di soli spazi fallisce. Se non si applica alcuna regola il risultato è indefinito. La percentuale non certifica la correttezza dei valori, la completezza della federazione, una Model View Definition o una specifica IDS.

Per modificare le regole copia profile.json in `%LOCALAPPDATA%\IFSee\Sync\profile.json`. Il servizio lo rilegge alla prossima acquisizione. Ogni regola ha un id univoco, una descrizione label, un campo field e una lista classes, vuota per tutte le classi. Usa name, uid, guid, type, level, ifcClass oppure properties seguito da un punto e dal nome di una proprietà acquisita. Le proprietà disponibili dipendono dalla categoria e includono Family, Category, Mark, Workset, Reference, FireRating, LoadBearing e IsExternal. Un campo assente dal comando rimarrà mancante. Il CSV contiene una riga per requisito mancante. Le verifiche storiche rimangono associate al profilo usato all'acquisizione.

## Viewer

La dashboard segue inizialmente il tema del sistema. Usa il pulsante con il sole o la luna per passare al tema chiaro o scuro. Il browser ricorda la scelta se consente il salvataggio locale.

Trascina per orbitare, usa Maiusc e trascinamento per spostarti, la rotella per lo zoom. Seleziona un elemento per vedere i dati o isolarlo. Usa le icone per inquadrare, passare alla pianta, mostrare gli spigoli e attivare una sezione X, Y o Z. La sezione è visiva e non modifica il file. Il renderer WebGL 2 è incluso senza CDN. WebGL 2 riutilizza i vertici e gli indici delle forme ripetute. Senza WebGL 2 il percorso software accetta fino a 300.000 triangoli nelle mesh distinte. L'anteprima carica in memoria una versione per volta. Per file grandi tieni conto anche della memoria del browser per il download.

## Conservazione e ripristino

I dati risiedono in `%LOCALAPPDATA%\IFSee\Sync`. Il servizio è vincolato a 127.0.0.1 ed è destinato a una singola postazione. Non esporlo direttamente alla rete. I dati del progetto, inclusi i file IFC pubblicati, restano sul disco senza cifratura applicativa.

| Percorso | Contenuto |
| --- | --- |
| inbox | Scambio privato di metadati e triangoli. Il servizio consuma solo cartelle .ready complete |
| data/catalog.rocks | Registro RocksDB, oggetti e mesh deduplicati, manifesti e controlli |
| data/models | Database nativi IfcOpenShell model.rdb e indici delle copie IFC verificate |
| data/files | IFC pubblicati, rigenerabili dagli archivi della relativa versione |
| data/staging | Copie di lavoro isolate della conversione IFC |
| data/capture-base | Identificativo dell’ultima acquisizione confermata per modello. La geometria rimane nel catalogo |
| data/ifc-pending | Segnale di conversioni in attesa, in corso o in errore. La demo usa demo/data/ifc-pending |
| demo | Database indipendente del modello di prova |
| ifsee.log | Registro operativo con rotazione |

Al riavvio il servizio rimette in coda le conversioni interrotte e riprende quelle in attesa. Se compare **Errore IFC**, l’anteprima e i controlli restano disponibili. Verifica il messaggio e il registro, correggi la causa e scegli **Riprova IFC** sulla stessa versione, senza ripetere l’acquisizione. Se l’acquisizione è invece fallita prima di comparire in Cronologia, controlla il registro e la cartella `.failed` prima di ripeterla. Il servizio ignora le cartelle `.partial`.

Per un backup arresta servizio, demo e acquisizioni, poi copia l’intera cartella Sync. Le versioni e le mesh si accumulano senza eliminazione automatica. Mantieni spazio anche per la copia di lavoro. Non condividere il database aperto su un NAS. Per disinstallare rimuovi la registrazione come indicato in bridge/README.md. Conserva il backup dei dati prima di rimuovere il resto dell'applicazione.

## Architettura e limiti

Il comando elenca tutto l’inventario disponibile e scrive le righe in `elements.ndjson`. Per le geometrie riutilizzate trasmette solo i dati correnti e un riferimento alla versione confermata. Vedi le [condizioni di riuso](bridge/README.md#acquisizione-incrementale). Il catalogo RocksDB può riutilizzare le righe identiche della precedente acquisizione dello stesso modello con una classificazione compatibile. Le verifiche del profilo si ripetono a ogni acquisizione. La prima sincronizzazione dopo l’aggiornamento può richiedere una nuova elaborazione completa.

Per le nuove anteprime il servizio trasmette al browser ogni mesh distinta una volta per versione caricata, in formato binario con vertici locali a 64 bit e indici a 32 bit. Ogni occorrenza conserva posizione, identità e proprietà. Anche il convertitore riceve le mesh in binario. L’ottimizzazione conserva i triangoli originali. Forme ruotate possono risultare diverse e i modelli complessi continuano a richiedere memoria nel browser.

IfcOpenShell prepara un database IFC4 nativo `.rdb` in una cartella isolata. Le versioni precedenti restano leggibili e intatte. A parità di nome del modello, il servizio confronta la versione con l’ultima copia verificata disponibile dello stesso modello.

- Se i contenuti coincidono, riutilizza la copia verificata.
- Se gli elementi restano gli stessi, aggiorna una copia di lavoro. Modifiche compatibili ai valori delle proprietà o semplici traslazioni possono richiedere zero nuove mesh. Se cambia la forma invia solo le mesh modificate. La copia e la verifica completa richiedono comunque tempo.
- Aggiunte, esclusioni, modifiche incompatibili a classe, livello, colore o proprietà e aggiornamenti incrementali falliti richiedono una ricostruzione dal catalogo. Nella ricostruzione elementi con geometria locale e colore identici possono condividere una rappresentazione IFC.

Il servizio riapre e verifica ogni copia nuova o modificata prima di renderla scaricabile. Solo il download produce il file STEP. Il controllo finale verifica schema, contenimento, GlobalId e impronta dei valori dei gruppi di proprietà. La validazione EXPRESS completa fa parte dei test dei tre esempi.

L'adattatore usa una funzione nativa SWIG interna della build IfcOpenShell 0.9.0.post1. Durante i test sono stati osservati problemi con la rimozione di entità, la creazione di valori tipizzati dopo la riapertura e la ricerca nativa per GlobalId. IFSee mantiene una propria corrispondenza GlobalId e ID per versione, verifica i valori riletti, evita le operazioni strutturali rischiose e ricontrolla i GUID dopo la serializzazione. Non usare il lookup nativo per GUID sui .rdb di questa build o aprirli con altri programmi in scrittura. Conserva la versione del runtime insieme ai backup.

Una futura distribuzione Docker o LXC può ospitare il servizio e i volumi su disco locale al container. Il comando Revit resta su Windows. Serviranno un canale di ingestione autenticato e un servizio dedicato per l'accesso sulla rete. Il pacchetto attuale non apre porte di rete esterne.

## Sviluppo

Il validatore C++ in [native/mesh.cpp](native/mesh.cpp) controlla coordinate e indici prima della conversione IFC. Il processo separato usa il controllo Python quando la libreria nativa è assente. La DLL Windows x64 del pacchetto si compila con Zig 0.13.0. Compila prima le due DLL Revit, il modulo That Open e [il backend di conversione](CUDA.md#build-and-test). Con `ifsee_convert.dll` in `artifacts`, esegui dalla cartella `sync` i comandi seguenti per generare lo ZIP.

```powershell
New-Item -ItemType Directory -Force artifacts
zig c++ -target x86_64-windows-gnu -O3 -g0 -fno-exceptions -fno-rtti -c native/mesh.cpp -o artifacts/mesh.o
zig lld-link /dll /noentry /nodefaultlib /machine:x64 /timestamp:0 /out:artifacts/ifsee_mesh.dll artifacts/mesh.o
python packaging/build_update.py --bridge-dir bridge/release --mesh-dll artifacts/ifsee_mesh.dll --convert-dll artifacts/ifsee_convert.dll --viewer-dir web/thatopen
```

Per un’installazione dai sorgenti con il controllo nativo, copia entrambe le DLL native in `ifsee` prima di eseguire `Install.cmd`. Per creare un HTML dimostrativo con entrambi i visualizzatori, imposta `PYTHONPATH` sulla cartella `sync` ed esegui `python packaging/standalone.py demo.html --viewer-dir web/thatopen`.

Con Python 3.12, nella cartella `sync`, esegui `python -m pip install -r requirements-test.txt` e poi `python -m unittest discover -s tests -v`. La verifica EXPRESS usa pytest solo nei test. Vedi [note di collaudo](TEST.md) per le prove di integrazione. I componenti di terze parti sono descritti negli [avvisi del runtime](packaging/NOTICE.md).
