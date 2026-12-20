# Collaudo di IFSee Sync 0.6.1-preview.1

Prove eseguite con dati sintetici su Linux x64. Il server e il database usati sono reali. Le DLL per Revit richiedono ancora un collaudo sul posto con Windows e un modello RVT.

## Verifiche per la versione sperimentale

- Esegui `python -B -m unittest discover -s tests` e `python -B -m unittest discover -s packaging/update`. Per il test nativo della GPU segui [CUDA.md](CUDA.md). I test che richiedono le DLL o una GPU possono essere saltati in assenza dei componenti.
- Con il modulo That Open compilato e `python -m ifsee --demo` attivo, esegui `python tests/thatopen_browser.py`. Verifica il cambio del visualizzatore, la selezione, il filtro di livello e proprietà, il cambio di versione, il tema e l’assenza di richieste esterne. Prova anche `python tests/progress_browser.py` per i conteggi CUDA e il ripiego sulla CPU.
- In Revit esegui Sync su un modello di prova, modifica una forma complessa e scegli Sync CUDA. Controlla in Dettagli quante mesh hanno usato la GPU. Ripeti senza modifiche e poi dopo una modifica ai soli dati. Una geometria riutilizzata non dimostra un guadagno CUDA.
- Il collaudo automatico usa una simulazione del driver CUDA. La prova su GPU NVIDIA, l’interfaccia di Revit e l’installazione Windows restano da verificare sul posto.

## Risultati

| Prova | Esito |
| --- | --- |
| Build .NET 8.0.428 del comando | DLL Revit 2025.0.2 e 2026.0.4, zero errori e zero avvisi |
| Simulazione C# del comando | Identità condivisa per due copie dello stesso centrale, sessione staccata, due inserimenti di un link con trasformazioni diverse, due associazioni annidate e avvisi per workset chiusi e link assenti |
| Archivio e pubblicazione | Creazione diretta di un .rdb IFC4, riapertura, modifica di proprietà e geometria, riuso invariato, ricostruzione, cancellazione, isolamento degli errori e recupero di un IFC corrotto |
| Controllo proprietà | Falso e zero, campo mancante, nuovo profilo senza alterare il report storico, gestione CSV |
| Servizio | Accesso su loopback, protezione Host e Origin, richieste simultanee dello stesso IFC, nessun IFC prima del download |
| Browser Chromium | Tre revisioni, download dei tre IFC e CSV, focus di un'anomalia, sezione invertita, cronologia mobile. Verificati sia il server sia la pagina dimostrativa senza rete |
| Installazione | Verifica PowerShell simulata su Linux, aggiornamento con cartelle utente esistenti, impronte non valide respinte. La verifica nativa viene ripetuta sul computer Windows durante l'installazione |

Le tre consegne di esempio sono state riaperte con IfcOpenShell, controllate con le regole EXPRESS di IFC4 e rigenerate geometricamente per ogni elemento. Il test aggiuntivo per le 23 classi usate nel comando esegue la verifica di schema di base e di lettura.

| Modello dimostrativo | Elementi | Verifiche soddisfatte | Campi mancanti | Elementi da completare |
| --- | ---: | ---: | ---: | ---: |
| V01 | 192 | 785 / 799 | 14 | 13 |
| V02 | 196 | 807 / 815 | 8 | 7 |
| V03 | 199 | 821 / 827 | 6 | 5 |

Il controllo delle proprietà verifica la presenza delle informazioni in base al profilo. La verifica di schema non costituisce certificazione IFC o garanzia di equivalenza all'export nativo Autodesk. I tempi della demo non costituiscono un benchmark di Revit.

## Controlli della versione 0.6

La simulazione .NET conta le chiamate a `get_Geometry` con acquisizioni confermate, annullate e fallite. Copre modifica tra salvataggi, cambio di tipo, parete con porta inserita o rimossa, cambio di host, link spostato e workset chiuso. Con `IFSEE_TEST_SPOOL` impostata a una cartella temporanea vuota, il test conserva i primi due pacchetti per provare il ricevitore in un ambiente isolato.

Il ricevitore rifiuta acquisizioni tronche, riferimenti tra progetti, origini sovrascritte e mesh mancanti. La prova controlla anche il recupero dopo un indice danneggiato. I test della dashboard verificano che una versione invariata conservi la vista e che una rimozione ricarichi il modello.

Per provare la stessa suite Linux con il validatore C++ esegui `g++ -shared -fPIC -O3 -fvisibility=hidden -fno-exceptions -fno-rtti -nostdlib native/mesh.cpp -o ifsee/ifsee_mesh.so` in una copia di lavoro, poi ripeti la suite. Le prove di aggiornamento simulano il controllo dei processi Windows e verificano il ripristino se la seconda DLL è bloccata. La prova sul PC con Revit deve includere il [confronto con una lettura completa](bridge/README.md#acquisizione-incrementale).

## Controlli della versione 0.5

- Con il processo di conversione in pausa, il test legge anteprima binaria e controlli, rifiuta il download e accetta una seconda acquisizione. Verifica il recupero dopo il riavvio, il nuovo tentativo dopo un errore e il blocco del ripristino quando la coda è incompleta.
- Confronta righe identiche e riordinate, un parametro modificato, un elemento traslato e una geometria modificata. Verifica anche l’esclusione dei link scaricati. In una modifica di soli dati compatibile il convertitore riceve zero mesh.
- Verifica le classi di destinazione, i tipi e i gruppi di proprietà rispetto ai modelli IFC4 forniti da IfcOpenShell. Riapre i file STEP e controlla valori e classi, incluse istanze che condividono la stessa forma e una singola istanza modificata.
- Nel browser controlla la stima complessiva, la barra per fase, il riepilogo delle categorie, i parametri, i due temi e la compatibilità delle anteprime precedenti. Prova la lettura del flusso binario frammentato e la selezione con rendering WebGL e software.

Le prove di aggiornamento simulano il controllo dei processi Windows. In Revit verificare manualmente le categorie generiche e confrontare con i dati sorgente almeno una porta, un muro portante, una trave o un controvento e un elemento MEP, se presenti.

## Controlli della versione 0.4.1

Le prove includono il conteggio per fase, la gestione dei messaggi del processo IFC, i limiti dei gruppi di scrittura, il rilevamento delle modifiche incompatibili, la verifica completa dopo una modifica di sola proprietà e il rifiuto di un audit troncato. L’aggiornamento e il ripristino sono stati provati su cartelle temporanee in Linux, con il controllo dei processi Windows simulato. I comandi Windows e il blocco dei file richiedono ancora una prova su Windows.

La prova della dashboard con risposte simulate verifica anche il passaggio tra fasi, la compatibilità con operazioni senza un totale e la conservazione dell’anteprima. Per verificare un lavoro effettivo, apri una revisione, avvia una nuova sincronizzazione e confronta il totale della verifica con il numero di elementi della nuova versione. Controlla i tempi in **Dettagli**.

## Ripetere i test

Usare Python 3.12 in un ambiente separato nella cartella del progetto. Il test delle regole EXPRESS di IfcOpenShell usa pytest. Il server non dipende da Playwright. Installarlo solo per le prove via browser.

```sh
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
python -m unittest discover -s packaging/update -v
python -m pip install playwright
python -m playwright install chromium
python -m ifsee --demo
```

In un secondo terminale con lo stesso ambiente e la cartella `sync` in PYTHONPATH, lanciare `python tests/browser.py`, `python tests/progress_browser.py` e `python tests/test_mesh.py --chromium /percorso/chromium`. Per la pagina autonoma impostare la radice del progetto in PYTHONPATH, eseguire `python packaging/standalone.py IFSee-Demo.html` e poi `python tests/browser.py --html IFSee-Demo.html`.

Il progetto di simulazione in tests/bridge usa .NET 8 e oggetti di prova locali. Dalla sua cartella eseguire `dotnet run --project Harness.csproj`. I due file che produce sono un esempio del contratto. Una copia è inclusa in tests/fixtures. Non includono documenti del cliente.

Per provare direttamente la demo inclusa nel repository eseguire `python tests/browser.py --html ../demo/IFSee-Demo.html` dalla cartella `sync`. Per verificare la registrazione su Windows, chiudere Revit e compilare entrambe le DLL nelle cartelle `bridge/release/2025` e `bridge/release/2026`, quindi eseguire `.\tests\registration.ps1` in PowerShell. Il test usa una cartella temporanea.

## Prima prova su Revit

Seguire la matrice in [bridge/README.md](bridge/README.md) con una copia di prova, un gruppo di link noto e un export di riferimento. Confrontare numero di occorrenze, posizioni, unità, dimensioni, ritagli e proprietà di elementi campione. Ripetere dopo riavvio del servizio e confrontare i due IFC scaricati con un secondo lettore. Per misurare il vantaggio temporale, rilevare separatamente la lettura nel programma, il tempo del database e quello della prima pubblicazione. Provare almeno un caso invariato, una modifica di proprietà, un cambio di geometria e un cambio di workset.
