# 555-demo-data

Il dataset demo di [5-5-5](https://555.futbol), l'assistente AI per il
fantacalcio: un campionato di fantasia con squadre, giocatori, partite, voti,
quotazioni, quote e leghe **totalmente inventati**, prodotti da una
simulazione senza nessun dato reale al suo interno.

Ha la stessa struttura dei dati veri dell'assistente: le stesse 31 tabelle,
le stesse colonne, gli stessi valori ammessi e le stesse fonti. 5-5-5 lo usa
per sviluppare, per i test automatici, per la griglia di valutazione e per
tutti gli screenshot pubblici, dove i dati veri non vanno mai.

Può servire anche a te: per provare query e modelli su dati di fantacalcio
realistici, per un tuo progetto con una struttura simile, o per segnalare un
problema di 5-5-5 con un esempio riproducibile.

## Contenuto

| Cartella o file | Cosa c'è |
|---|---|
| [`tabelle/`](tabelle/) | 31 CSV, circa 250.000 righe |
| [`documenti/Regolamento Lega Demo.md`](documenti/Regolamento%20Lega%20Demo.md) | il regolamento della lega di fantasia |
| [`genera_dati.py`](genera_dati.py) | il generatore, con la sola libreria standard di Python |

- **24 squadre**, 20 in Serie A per stagione: ogni anno le ultime tre
  retrocedono e tre salgono, e chi non è in Serie A ha la riga a zero in
  `squadre_stagioni`;
- **4 stagioni** da 38 giornate (2023-24 … 2026-27), con soste per le
  nazionali, turni infrasettimanali e partite tra sabato e lunedì;
- la **stagione attiva è ferma al 7 dicembre 2026 a mezzogiorno**, il
  "giorno dell'export": la 14ª giornata è a metà e il resto del calendario
  c'è già, da giocare;
- circa **900 giocatori**, 600 per stagione, con il ruolo Mantra principale
  e spesso un secondo ruolo; i nomi sono per lo più il solo cognome, cognome
  e iniziale per gli omonimi ("Cannellelli F.", "Cannellelli L.");
- le statistiche di ogni giocatore in ogni partita (quasi 39.000 righe), le
  quotazioni giornata per giornata, le probabili formazioni della prossima
  giornata, gli indisponibili;
- le **fonti esterne** con una copertura parziale, come nei dati veri:
  statistiche avanzate di squadra e di giocatore (Lega Serie A, ESPN,
  football-data, API-Football), unite prendendo per ogni statistica la fonte
  migliore che ce l'ha (la colonna `fonti` di `statistiche_squadre_partita`);
  le quote dei bookmaker (`quote_partite`), l'Elo delle squadre nel tempo
  (`elo_squadre`), lo storico degli infortuni (`infortuni_storici`),
  anagrafica, valore di mercato e `trasferimenti`;
- la **scheda partita** delle ultime due stagioni: squadra arbitrale, stadio
  e meteo, formazioni con moduli e allenatori, la cronaca con gol, cartellini
  e cambi, ogni tiro con posizione, esito e xG, il momentum minuto per minuto;
- due **leghe** da 10 squadre fantacalcio, una sulla stagione attiva e una su
  quella prima, con rose da 25-28 giocatori comprate all'asta con 500
  crediti, come chiede il regolamento demo.

## Una simulazione, non numeri a caso

Il dataset è coerente, così chi lo analizza trova le stesse relazioni che ci
sono nei dati veri:

- **Elo, risultati e quote**: ogni squadra ha un Elo che si aggiorna dopo
  ogni partita; dall'Elo vengono i gol attesi, quindi i risultati, e le quote
  del bookmaker con il suo margine: chi è favorito vince più spesso;
- **rose con una gerarchia**: titolari, rotazione e riserve, undici titolari
  per un modulo e fino a cinque cambi con i loro minuti;
- **voti come quelli veri**: a mezzo punto, più alti per chi vince e segna,
  il malus dei gol subiti per i portieri; chi entra negli ultimi minuti senza
  fare niente resta **senza voto** (voto e fantavoto vuoti), che non è una
  prestazione da 0 e va escluso dalle medie;
- **gol, assist e cartellini** soprattutto di chi deve farli, con rigori
  parati e sbagliati e autogol rari ma presenti;
- **infortuni e squalifiche che pesano**: chi è infortunato non gioca, un
  rosso o la quinta ammonizione costano una giornata, e le probabili
  formazioni non li schierano mai;
- **quotazioni che seguono il rendimento**, giornata dopo giornata e da una
  stagione all'altra;
- **mercato**: scambi d'estate, prestiti, riscatti, trasferimenti a gennaio,
  ritiri e giovani nuovi;
- i **numeri di stagione sono somme** di quelli di partita: gol, assist,
  presenze, fantavoto medio e classifiche tornano.

Ci sono apposta anche le stranezze dei dati veri, perché il codice le deve
reggere: colonne di dettaglio a zero nella stagione più vecchia, righe a zero
per le squadre non in Serie A, probabili formazioni di una giornata passata,
una fonte che omette gli zeri, gli omonimi.

## Uso

I CSV sono pronti: non serve rigenerarli. Per interrogarli in SQLite:

```bash
for f in tabelle/*.csv; do
  sqlite3 demo.db ".import --csv '$f' $(basename "$f" .csv)"
done
sqlite3 demo.db "SELECT nome, ruolo FROM giocatori LIMIT 5"
```

In Python, con pandas:

```python
import pandas as pd

giocatori = pd.read_csv("tabelle/giocatori.csv")
```

Per rigenerarli, per esempio dopo aver cambiato la simulazione:

```bash
python genera_dati.py
```

Il seed è fisso (`SEED = 2026`): rilanciarlo produce sempre gli stessi file,
byte per byte.

## Nomi e dati

Ogni nome (squadre, giocatori, città, stadi) è inventato: i cognomi sono
composti da una radice (colori, pietre, piante) e un suffisso, e qualunque
somiglianza con squadre, giocatori o persone reali è casuale. Gli id esterni
(Transfermarkt, Lega Serie A, API-Football, ESPN) sono numeri a caso e non
corrispondono a niente.

I nomi delle fonti compaiono solo perché la struttura è quella dei dati veri:
questa repo non contiene nulla preso da quelle fonti, e nemmeno i regolamenti
ufficiali del fantacalcio, che restano dei rispettivi autori.

## Aggiornamenti

La copia di riferimento vive nel codice di 5-5-5: questa repo viene
aggiornata quando cambia la struttura dei dati. Ogni versione ha un tag.

## Licenza

- I dati (`tabelle/`) e il regolamento demo (`documenti/`):
  [Creative Commons Attribuzione 4.0](LICENSE-DATI). Puoi usarli, anche per
  scopi commerciali, citando "5-5-5 demo data" e il link a questa repo.
- Il generatore (`genera_dati.py`): [MIT](LICENSE-CODICE).

Il nome e il logo 5-5-5 non sono coperti da queste licenze.
