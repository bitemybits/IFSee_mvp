# IFSee Sync 0.4.1 · anteprima locale

Crea una cronologia IFC4 su una postazione Windows x64 a partire da Revit 2025 o 2026. Il comando **IFSee Sync** funziona in parallelo al vecchio **Export & Verify**. Non modifica l'installazione precedente, i suoi database o la sua configurazione IDS. La versione del servizio è 0.4.1-preview.1. Il comando Revit include Capture Fix2 (0.4.0.2).

[Demo HTML senza installazione](../demo/IFSee-Demo.html) · [Diagnostica Fix2](FIX2.md) · [Prove](TEST.md)

## Installazione dai sorgenti GitHub

Per la demo autonoma scarica il file HTML e aprilo nel browser. Per provare il servizio senza Revit usa Python 3.12 con un ambiente virtuale separato. Apri il terminale nella cartella `sync` ed esegui questi comandi.

```sh
python -m pip install -r requirements.txt
python -m ifsee --demo
```

Per installare anche il comando Revit dal repository servono Windows x64, .NET SDK 8 e la versione corrispondente di Revit. Il repository contiene il codice sorgente. Compila la DLL per ogni versione installata prima di avviare `Install.cmd` o `Ripara.cmd`. Da PowerShell nella cartella `sync`, esegui la riga corrispondente al tuo anno.

```powershell
dotnet build .\bridge\IFSee.Sync.csproj -c Release -p:RevitYear=2025 -o .\bridge\release\2025
dotnet build .\bridge\IFSee.Sync.csproj -c Release -p:RevitYear=2026 -o .\bridge\release\2026
```

Se Revit si trova in un percorso personalizzato, aggiungi ad esempio `"-p:RevitDir=D:\Autodesk\Revit 2025"`. Senza la cartella `offline`, l'installazione scarica il runtime privato e le librerie elencati in `win-runtime-lock.json` e verifica le impronte SHA-256. Per installare soltanto il servizio usa `.\Install.ps1 -NoBridge`.

## Aggiornamento di un'installazione esistente

Per aggiornare solo il servizio 0.4.0-preview.1 e la dashboard, usa lo ZIP **IFSee-Sync-0.4.1-preview.1-Windows-Update**. Per generarlo dai sorgenti, esegui `python packaging/build_update.py` da `sync` con Python 3.12. Lo ZIP si trova in `artifacts`. L'aggiornamento usa il runtime già installato e lascia invariati il comando Revit, la coda, il profilo e lo storico.

1. Attendi che la versione appaia in Cronologia e che tutti i download IFC siano terminati. Evita nuove acquisizioni durante l'aggiornamento.
2. Premi **Ctrl+C** nelle console di Sync e della demo. Attendi la chiusura del servizio. Chiudere la pagina del browser lascia il servizio in esecuzione.
3. Estrai tutto lo ZIP in una cartella separata e avvia **Update.cmd**. Lo script controlla i processi e la coda e conserva la versione precedente dell'applicazione.
4. Avvia `%LOCALAPPDATA%\IFSee\Sync\start.cmd`. Controlla la dicitura **Sync 0.4.1** nella cronologia. La barra si attiva alla sincronizzazione successiva. Per ripristinare il software precedente, ripeti i primi due passi e avvia **Rollback.cmd**. Vedi le [istruzioni](packaging/update/README.txt).

Per aggiornare solo il comando Revit, chiudi Revit e avvia **Ripara.cmd** dopo aver compilato la DLL. Il servizio e la cronologia restano invariati. **Check.cmd** verifica le registrazioni e individua il log più recente. Se il comando rileva errori che richiedono di escludere elementi o collegamenti, puoi annullare prima di inviare una versione incompleta. Verifica separatamente gli avvisi per workset chiusi e collegamenti non caricati.

## Primo avvio

1. Apri la cartella locale `sync` dopo la compilazione oppure estrai l'intero pacchetto Windows precompilato. Chiudi Revit ed eventuali finestre di IFSee Sync già in esecuzione.
2. Fai doppio clic su **Install.cmd**. Il programma installa Python 3.12 x64, RocksDB e IfcOpenShell. L'installazione confronta le impronte dei file, verifica la creazione di un database temporaneo e la rilettura di un punto tramite IFC, registra le versioni di Revit rilevate e avvia la [dashboard](http://127.0.0.1:8741/). Le DLL di anteprima sono senza firma digitale. Per problemi di avvio controlla anche il runtime Microsoft Visual C++ 2015–2022 x64.
3. Per esplorare le funzioni senza un progetto reale, esegui **Start Demo.cmd** dopo l'installazione. La [demo](http://127.0.0.1:8742/) crea tre versioni sintetiche del Padiglione Léman in un archivio isolato. I tempi della demo misurano il servizio sul computer e non comprendono l'estrazione Revit.
4. Per un progetto reale, apri il modello e verifica workset, collegamenti e stato della copia locale. In Revit seleziona **Moduli aggiuntivi → Strumenti esterni → IFSee Sync**. Tieni premuto Esc per interrompere la lettura. Il servizio parte anche dal comando e apre il browser.
5. Nella cronologia scegli il modello e la versione. **Dettagli** mostra i tempi, la revisione di origine, gli avvisi e i collegamenti. **Scarica IFC** genera il file della versione selezionata e lo verifica. La consegna resta disponibile a Revit chiuso. Il comando **Screener** mostra il report e permette di localizzare l'elemento nel modello.

Il server rimane in esecuzione nella finestra del terminale. Ctrl+C lo arresta al termine del lavoro in corso. Per riaprirlo usa `%LOCALAPPDATA%\IFSee\Sync\start.cmd`. La cronologia vuota al primo avvio normale è prevista. Le tre versioni di esempio sono solo nella demo.

Se il percorso di Revit è personalizzato usa `.\Install.ps1 -Years 2025,2026` nella cartella estratta. Per installare solo il servizio usa `.\Install.ps1 -NoBridge`. I requisiti, i collegamenti e le prove reali da eseguire sono nella [guida al comando](bridge/README.md).

## Avanzamento in tempo reale

La scheda in Cronologia mostra la fase, la classe e il nome dell’ultimo elemento segnalato, la percentuale, gli elementi elaborati e quelli rimanenti **per la fase in corso**. In un aggiornamento di una sola porta, la fase di modifica conta una porta. La verifica successiva controlla di nuovo tutti gli elementi salvati. La barra riparte da zero al cambio di fase. Gli elementi hanno complessità diverse e il conteggio non stima il tempo residuo.

Finché Revit acquisisce il modello, il totale è sconosciuto. Lo stesso vale per operazioni come la copia del database e la validazione dello schema. In questi casi la barra scorre senza percentuale. Dopo l’acquisizione il servizio legge il conteggio dal log Fix2 della stessa operazione oppure conta le righe del file acquisito. Durante un lavoro la dashboard controlla lo stato ogni 1,2 secondi circa. Dopo 30 secondi senza nuovi dati indica da quanto tempo manca un aggiornamento. **Dettagli** conserva i tempi per fase per le nuove versioni.

Il catalogo riutilizza i byte JSON della geometria per il calcolo dell’impronta e la compressione. Le scritture di contenuti immutabili sono raggruppate. Il servizio verifica la compatibilità prima di copiare il database e omette le mesh invariate dalle modifiche. Ogni copia nuova o aggiornata viene riaperta e verificata integralmente prima di diventare visibile.

## Cosa misurano i contatori

- **Revit → DB** somma la durata di acquisizione nel comando e il tempo di elaborazione del servizio fino alla preparazione del record finale. Comprende geometria, lettura dati, scrittura e verifica della copia IFC. Esclude attesa in coda, download e pubblicazione. Durante la lettura il contatore in corso usa l'orologio della postazione.
- **Pubblicazione IFC** misura la prima generazione del file STEP, la sua riapertura, la verifica e il calcolo dell'impronta. I download successivi usano il file se l'impronta coincide. Un file danneggiato viene rigenerato.
- **Nuovi, modificati, esclusi, invariati** confrontano l'inventario disponibile con quello precedente dello stesso modello. Un elemento escluso potrebbe appartenere a un link scaricato o a un workset chiuso. Ogni acquisizione riuscita rimane consultabile anche se non cambia nulla.

## Worksharing, collegamenti e coordinate

Il comando opera in sola lettura sulla sessione corrente, comprese eventuali modifiche non salvate. Non salva, non esegue sincronizzazioni e non prende elementi in prestito. Per acquisire gli ultimi aggiornamenti dei colleghi ricaricali in Revit prima di procedere. Centrale su file, Revit Server e modelli cloud usano criteri distinti di identificazione. I modelli staccati o privi di percorso hanno una cronologia per sessione. Usa percorsi UNC coerenti.

La singola consegna contiene il modello host e le occorrenze RVT caricate. La chiave comprende il percorso delle istanze, il documento di origine e l'UniqueId. Il comando applica le trasformazioni concatenate e corregge l'orientamento dei triangoli specchiati. Include i link diretti e le associazioni annidate accessibili. Esclude le sovrapposizioni annidate. Verifica ogni avviso prima di usare un file per la consegna.

La geometria è quella valutata da Revit, in metri nel riferimento interno dell'host. Le superfici vengono triangolate con un colore indicativo per elemento quando disponibile. I nomi di livello uguali sono raggruppati. Non si applicano georeferenziazione, separazione automatica per fasi o filtri della vista corrente. I fori sono incorporati nella geometria disponibile. L'anteprima non ricostruisce integralmente aperture semantiche, sistemi, tipi, materiali multistrato o spazi. Sono esclusi gli elementi senza una mesh visibile nel profilo di estrazione. Le categorie prive di corrispondenza usano IfcBuildingElementProxy.

## Screener

Il profilo di partenza in [profile.json](profile.json) controlla nome, tipo, livello e riferimento. La resistenza al fuoco si applica a porte e muri, la funzione portante ai muri. È una selezione di esempio. Prima di applicarla a un incarico adattala ai requisiti informativi del progetto. Il riferimento proviene dalla marca di tipo, con il nome del tipo come alternativa.

Il punteggio è il numero di controlli superati diviso per il totale dei controlli applicabili agli elementi acquisiti. Un valore numerico zero e un booleano falso sono dati presenti. Un campo assente o di soli spazi fallisce. Se non si applica alcuna regola il risultato è indefinito. La percentuale non certifica la correttezza dei valori, la completezza della federazione, una Model View Definition o una specifica IDS.

Per modificare le regole copia profile.json in `%LOCALAPPDATA%\IFSee\Sync\profile.json`. Il servizio lo rilegge alla prossima acquisizione. Ogni regola ha un id univoco, una descrizione label, un campo field e una lista classes, vuota per tutte le classi. Usa name, uid, guid, type, level, ifcClass oppure properties seguito da un punto e dal nome di una proprietà acquisita. Le proprietà disponibili dipendono dalla categoria e includono Family, Category, Mark, Workset, Reference, FireRating, LoadBearing e IsExternal. Un campo assente dal comando rimarrà mancante. Il CSV contiene una riga per requisito mancante. Le verifiche storiche rimangono associate al profilo usato all'acquisizione.

## Viewer

Trascina per orbitare, usa Maiusc e trascinamento per spostarti, la rotella per lo zoom. Seleziona un elemento per vedere i dati o isolarlo. Usa le icone per inquadrare, passare alla pianta, mostrare gli spigoli e attivare una sezione X, Y o Z. La sezione è visiva e non modifica il file. Il renderer WebGL 2 è incluso senza CDN. Con WebGL disattivato il percorso software è limitato a 300.000 triangoli. L'anteprima carica in memoria una versione per volta. Per file grandi tieni conto anche della memoria del browser per il download.

## Conservazione e ripristino

I dati risiedono in `%LOCALAPPDATA%\IFSee\Sync`. Il servizio è vincolato a 127.0.0.1 ed è destinato a una singola postazione. Non esporlo direttamente alla rete. I dati del progetto, inclusi i file IFC pubblicati, restano sul disco senza cifratura applicativa.

| Cartella | Contenuto |
| --- | --- |
| inbox | Scambio privato di metadati e triangoli. Il servizio consuma solo cartelle .ready complete |
| data/catalog.rocks | Registro RocksDB, oggetti e mesh deduplicati, manifesti e controlli |
| data/models | Database nativi IfcOpenShell model.rdb e indice locale di ogni versione geometrica distinta |
| data/files | IFC pubblicati, rigenerabili dagli archivi della relativa versione |
| data/staging | Copie di lavoro isolate. Nessuna copia incompleta appare nello storico |
| demo | Database indipendente del modello di prova |
| ifsee.log | Registro operativo con rotazione |

Per un backup arresta servizio, demo e acquisizioni, poi copia l'intera cartella Sync. Le versioni e le mesh si accumulano senza eliminazione automatica. Mantieni spazio anche per la copia di lavoro. Non condividere il database aperto su un NAS. Dopo un errore controlla il registro, la cartella .failed e la versione precedente, correggi la causa e ripeti l'acquisizione. Le cartelle .partial non sono importate. Per disinstallare rimuovi la registrazione come indicato in bridge/README.md. Conserva il backup dei dati prima di rimuovere il resto dell'applicazione.

## Architettura e limiti

Questa versione usa due archivi RocksDB con ruoli diversi. RocksDict mantiene una cronologia indicizzata per contenuto. Il processo IfcOpenShell crea direttamente il modello IFC4 in un vero .rdb senza esportare un IFC temporaneo da Revit. Solo il comando di download produce STEP. La scrittura del record di versione è atomica e viene eseguita dopo la rilettura dei dati. Il controllo finale su STEP verifica lo schema, il contenimento, i GlobalId e l'impronta dei valori dei gruppi di proprietà. La validazione EXPRESS completa fa parte dei test dei tre esempi.

Ogni esecuzione del comando visita l'intero inventario disponibile di Revit. Nel catalogo vengono aggiunti solo nuovi contenuti. Una versione identica riusa lo stesso database nativo. A parità di insieme di elementi, il servizio modifica le entità cambiate su una copia controllata. Nuovi elementi, esclusioni o modifiche incompatibili comportano una ricostruzione dai record. La verifica rilegge l'intera copia. Questa scelta mantiene le versioni precedenti anche quando una scrittura non va a buon fine. Il costo su progetti grandi deve essere misurato.

L'adattatore usa una funzione nativa SWIG interna della build IfcOpenShell 0.9.0.post1. Durante i test sono stati osservati problemi con la rimozione di entità, la creazione di valori tipizzati dopo la riapertura e la ricerca nativa per GlobalId. IFSee mantiene una propria corrispondenza GlobalId e ID per versione, verifica i valori riletti, evita le operazioni strutturali rischiose e ricontrolla i GUID dopo la serializzazione. Non usare il lookup nativo per GUID sui .rdb di questa build o aprirli con altri programmi in scrittura. Conserva la versione del runtime insieme ai backup.

Una futura distribuzione Docker o LXC può ospitare il servizio e i volumi su disco locale al container. Il comando Revit resta su Windows. Serviranno un canale di ingestione autenticato e un servizio dedicato per l'accesso sulla rete. Il pacchetto attuale non apre porte di rete esterne.

## Sviluppo

Con Python 3.12, nella cartella `sync`, esegui `python -m pip install -r requirements-test.txt` e poi `python -m unittest discover -s tests -v`. La verifica EXPRESS usa pytest solo nei test. Vedi [note di collaudo](TEST.md) per le prove di integrazione. I componenti di terze parti sono descritti negli [avvisi del runtime](packaging/NOTICE.md).
