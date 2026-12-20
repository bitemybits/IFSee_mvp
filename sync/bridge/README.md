# IFSee Sync per Revit 2025 e 2026

## Uso

1. Chiudi Revit ed esegui `Install.cmd` nella cartella principale del pacchetto. Se usi i [sorgenti GitHub](../README.md), compila prima la DLL per ogni anno installato. Il pacchetto Windows precompilato include già le DLL.
2. Apri il progetto in Revit. Verifica che i workset e i collegamenti necessari siano caricati. Se vuoi pubblicare lo stato del centrale, aggiorna la copia locale con il flusso concordato nel progetto.
3. Nel pannello **Moduli aggiuntivi → IFSee** scegli **Sync** oppure **Sync CUDA**. Il comando esistente **Strumenti esterni → IFSee Sync** resta disponibile ed equivale a **Sync**. Entrambi i percorsi operano in sola lettura. Non salvano il documento, non prendono in prestito elementi, non caricano workset e non sincronizzano il centrale.
4. Attendi la fine della lettura. Per interromperla tieni premuto **Esc** fino al controllo successivo tra elementi. La lettura e la triangolazione impegnano il thread principale di Revit. L'indicizzazione in RocksDB e la pubblicazione proseguono nel processo separato.
5. Controlla lo stato dell'importazione e gli avvisi nella [dashboard locale](http://127.0.0.1:8741/). Se il browser non si apre, avvia `%LOCALAPPDATA%\IFSee\Sync\start.cmd` e apri l'indirizzo. La presenza di un pacchetto in coda non certifica il completamento dell'importazione.

La DLL di anteprima non ha una firma digitale. Verifica la provenienza del pacchetto e segui le procedure previste dal tuo amministratore per i componenti aggiuntivi Revit.

## Quale pulsante usare

**Sync** usa il percorso predefinito. **Sync CUDA**, riconoscibile dal fulmine, richiede al servizio sperimentale di preparare le mesh idonee con la GPU NVIDIA solo per questa acquisizione. L'estrazione in Revit è identica e il riuso delle geometrie funziona anche passando da un pulsante all'altro. Una versione invariata o una modifica di soli dati può non richiedere alcun calcolo GPU.

Solo **Sync CUDA** aggiunge `"ifcBackend": "cuda"` in `header.json` e `meta.json`. La voce `Requested IFC backend: cuda` nel registro di acquisizione conferma la richiesta. L'uso effettivo della GPU dipende dalle mesh e dal driver. Il servizio può ripiegare sulla CPU. Per il confronto dei tempi vedi la [guida CUDA](../CUDA.md).

## Acquisizione incrementale

1. Esegui IFSee Sync e attendi che la versione compaia in Cronologia. Puoi ripetere il comando anche durante la conversione IFC.
2. Ripeti sullo stesso documento aperto, senza modifiche. In **Dettagli** verifica quante geometrie sono state riutilizzate. Nel file `diagnostics/capture-*.log` i contatori sono `reused` ed `extracted`.
3. Modifica un elemento, poi annulla la modifica e ripeti il comando dopo ogni operazione. Confronta proprietà, posizioni ed eventuali fori nel modello principale e nei link. La modifica di una porta può richiedere di rileggere anche la parete che la ospita.

Il comando rilegge inventario e parametri. Conserva in memoria identificativi, versioni e dipendenze dell’ultimo documento acquisito. Segue l’evento Revit `DocumentChanged` per le modifiche tra salvataggi, inclusi annullamento e ripetizione. La conferma del servizio in `data/capture-base` indica che la versione utilizzata per il riuso è presente nel catalogo.

Una nuova sessione, un altro documento, la mancanza della conferma o modifiche di famiglia, gruppo o assieme possono comportare una lettura completa. Le versioni di elemento non disponibili richiedono una lettura della geometria. Posizionamento, revisione del link e workset chiusi devono corrispondere. I link con modifiche non salvate vengono riletti. Un elemento assente dall’inventario corrente resta escluso.

Per una prova di confronto crea un file vuoto `%LOCALAPPDATA%\IFSee\Sync\force-full.flag` ed esegui il comando. Finché il file esiste il comando rilegge tutte le geometrie. Eliminalo per riattivare il riuso. Il confronto e la verifica IFC restano attivi in entrambi i casi.

## Versioni condivise

Ogni acquisizione rappresenta il **documento aperto in quel momento**, comprese le modifiche locali non salvate. Una revisione riporta il GUID della versione, il numero di salvataggi e il suffisso `+local` per modifiche in memoria. Più acquisizioni nello stesso intervallo di salvataggio possono riportare la stessa revisione Revit. Il processo locale mantiene la propria cronologia.

| Origine | Come viene identificata |
| --- | --- |
| Autodesk Docs | GUID di progetto e modello sul cloud |
| Revit Server | GUID centrale se disponibile, altrimenti percorso centrale e UID del progetto |
| Centrale basato su file | Percorso del centrale e UID del progetto. Utilizza lo stesso percorso UNC su tutte le postazioni |
| File locale salvato | Percorso completo e UID del progetto |
| File staccato o senza percorso | Identificatore temporaneo della sessione, con avviso |

Il campo `modelId` contiene un'impronta dei valori della tabella. La cronologia può separarsi se rinomini un file o alterni una lettera di unità mappata e il percorso UNC. I nomi del documento, degli elementi e dei workset possono contenere informazioni riservate. I percorsi dei file non sono inclusi nei metadati.

## Collegamenti e geometria

- Il comando legge le istanze RVT caricate, incluse le sovrapposizioni dirette. Scende nelle associazioni annidate accessibili all'API. Le sovrapposizioni annidate sono escluse secondo le regole di Revit.
- Per ogni occorrenza concatena i posizionamenti delle istanze e delle famiglie. Le coordinate sono in metri, rispetto all'origine interna del documento principale. Il verso dei triangoli viene invertito per le trasformazioni speculari. Il sistema di coordinate cartografiche e il nord reale non vengono esportati come georeferenziazione IFC.
- Il percorso delle istanze, l'identità dei documenti e l'UID dell'elemento distinguono più inserimenti dello stesso file. I nomi dei livelli sono quelli dei documenti di origine.
- Il comando analizza l'intero inventario accessibile a ogni acquisizione, indipendentemente dal ritaglio della vista. Il servizio controlla la versione di base e aggiorna separatamente il modello IFC. Gli elementi disponibili in opzioni progettuali o fasi diverse possono comparire insieme.
- Il profilo usa la geometria risultante dei solidi e delle mesh. I fori già presenti restano nella superficie triangolata. Il riferimento all'host viene conservato per le famiglie ospitate da pareti. La ricostruzione di tutte le relazioni IFC di apertura, dei tipi e delle stratigrafie richiede un profilo più esteso.
- Il profilo esclude le annotazioni, le entità spaziali e gli elementi privi di triangoli. Acquisisce i componenti dei gruppi e degli assiemi individualmente. Le categorie senza una corrispondenza specifica diventano `IfcBuildingElementProxy`.
- Un avviso per workset chiusi, collegamenti non disponibili o errori di acquisizione indica che l'inventario può essere incompleto. Non interpretare l'assenza di elementi come prova della loro eliminazione. Carica le dipendenze e ripeti l'acquisizione prima della consegna.

## Trasferimento e installazione del solo comando

Il comando deposita `header.json`, `elements.ndjson` e `meta.json` sotto `%LOCALAPPDATA%\IFSee\Sync\inbox`. Trasforma la cartella temporanea `.partial` in `.ready` solo dopo la chiusura dei file. In caso di annullamento o errore non consegna al servizio una versione tronca. Il contatore `captureSeconds` misura lettura, triangolazione e scrittura dell'inventario. Il servizio calcola separatamente il tempo della fase database.

Il formato 1 contiene mesh complete. Il formato 2 include `captureBase` e righe con `reuse=true` al posto dei vertici e degli indici. Il servizio controlla identità, numero di righe e byte prima di pubblicare la versione. Una versione rifiutata non sostituisce la precedente. Per riprovare esegui una nuova acquisizione.

Con il servizio sperimentale 0.6.1 già installato, puoi registrare i comandi da PowerShell nella cartella `bridge`. Usa la DLL corrispondente alla versione di Revit installata.

    .\Install.ps1 -Year 2025
    .\Install.ps1 -Year 2026

Per ricompilare una singola DLL usa `.\Install.ps1 -Year 2025 -Rebuild` con .NET SDK 8 e Revit installato. Per installazioni personalizzate aggiungi `-RevitDir` con il percorso della cartella che contiene RevitAPI.dll e RevitAPIUI.dll. Le librerie Autodesk sono fornite dall'installazione di Revit.

Per rimuovere i comandi installati da sorgente, chiudi Revit e rimuovi i due manifest `IFSee.Sync.addin` e `IFSee.Sync.Ribbon.addin` da `%APPDATA%\Autodesk\Revit\Addins\<anno>\`, poi la DLL condivisa `%LOCALAPPDATA%\IFSee\Sync\bridge\<anno>\IFSee.Sync.dll`. Il database delle versioni resta disponibile. Per tornare alla versione precedente dopo un aggiornamento usa il ripristino del pacchetto.

## Verifica di accettazione su Windows

| Prova | Risultato richiesto |
| --- | --- |
| Avvio di Revit e alternanza Sync → Sync CUDA → Sync | Due pulsanti affiancati nel pannello IFSee. La richiesta CUDA compare solo nel secondo registro di acquisizione |
| Due copie locali dello stesso centrale su una postazione | Stesso identificatore di modello, nessuna richiesta di prestito o di sincronizzazione |
| Copia staccata | Cronologia separata e avviso di sessione |
| Collegamento ripetuto, ruotato e specchiato | Posizioni corrette nelle sezioni, identificatori IFC distinti e stabili |
| Collegamento con associazione e sovrapposizione annidate | Solo l'associazione annidata è presente nel modello principale |
| Workset chiuso e RVT scaricato | Avvisi espliciti, versioni complete precedenti ancora disponibili |
| Modifica di un parametro, spostamento, rimozione e annullamento | Valori e posizioni corrispondenti per ogni versione riaperta |
| Interruzione con Esc e riavvio del servizio | Nessuna versione parziale pubblicata |

Le DLL sono state compilate con .NET SDK 8.0.428 e riferimenti Revit 2025.0.2 e 2026.0.4. Una simulazione del documento e dei collegamenti ha verificato identificatori, geometria speculare, coordinate e avvisi fino alla generazione e rilettura IFC. La matrice sopra richiede ancora una prova con Revit reale e file RVT del progetto.
