# Collaudo di IFSee Sync 0.4.1-preview.1

Prove eseguite con dati sintetici su Linux x64. Il server e il database usati sono reali. Le DLL per Revit richiedono ancora un collaudo sul posto con Windows e un modello RVT.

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

La suite del servizio contiene 13 test, inclusi i sette test di integrazione precedenti. Altri sette test riguardano il pacchetto di aggiornamento. Le tre consegne di esempio sono state riaperte con IfcOpenShell, controllate con le regole EXPRESS di IFC4 e rigenerate geometricamente per ogni elemento. Il test aggiuntivo per le 23 classi usate nel comando esegue la verifica di schema di base e di lettura.

| Modello dimostrativo | Elementi | Verifiche soddisfatte | Campi mancanti | Elementi da completare |
| --- | ---: | ---: | ---: | ---: |
| V01 | 192 | 785 / 799 | 14 | 13 |
| V02 | 196 | 807 / 815 | 8 | 7 |
| V03 | 199 | 821 / 827 | 6 | 5 |

Il controllo delle proprietà verifica la presenza delle informazioni in base al profilo. La verifica di schema non costituisce certificazione IFC o garanzia di equivalenza all'export nativo Autodesk. I tempi della demo non costituiscono un benchmark di Revit.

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

In un secondo terminale con lo stesso ambiente, lanciare `python tests/browser.py` e `python tests/progress_browser.py`. Per la pagina autonoma impostare la radice del progetto in PYTHONPATH, eseguire `python packaging/standalone.py IFSee-Demo.html` e poi `python tests/browser.py --html IFSee-Demo.html`.

Il progetto di simulazione in tests/bridge usa .NET 8 e oggetti di prova locali. Dalla sua cartella eseguire `dotnet run --project Harness.csproj`. I due file che produce sono un esempio del contratto. Una copia è inclusa in tests/fixtures. Non includono documenti del cliente.

Per provare direttamente la demo inclusa nel repository eseguire `python tests/browser.py --html ../demo/IFSee-Demo.html` dalla cartella `sync`. Per verificare la registrazione su Windows, chiudere Revit e compilare entrambe le DLL nelle cartelle `bridge/release/2025` e `bridge/release/2026`, quindi eseguire `.\tests\registration.ps1` in PowerShell. Il test usa una cartella temporanea.

## Prima prova su Revit

Seguire la matrice in [bridge/README.md](bridge/README.md) con una copia di prova, un gruppo di link noto e un export di riferimento. Confrontare numero di occorrenze, posizioni, unità, dimensioni, ritagli e proprietà di elementi campione. Ripetere dopo riavvio del servizio e confrontare i due IFC scaricati con un secondo lettore. Per misurare il vantaggio temporale, rilevare separatamente la lettura nel programma, il tempo del database e quello della prima pubblicazione. Provare almeno un caso invariato, una modifica di proprietà, un cambio di geometria e un cambio di workset.
