"""genera_dati.py — genera i CSV del tema demo "fantacalcio-demo".

Scrive in tabelle/ un dataset con la stessa struttura dell'export reale di
fanta-backend (le stesse tabelle, le stesse colonne,
gli stessi valori ammessi per i campi a enum, le stesse fonti esterne) ma con
valori interamente inventati: nessun dato reale, nessuno scraping. Seed fisso,
quindi rilanciarlo riproduce sempre lo stesso dataset.

Non è una raccolta di numeri a caso ma una piccola storia simulata:

- 24 squadre, 20 in Serie A per stagione, con tre retrocessioni e tre
  promozioni ogni anno (chi non è in Serie A ha la riga a zero in
  squadre_stagioni, come nell'export reale);
- 4 stagioni da 38 giornate, con soste per le nazionali, turni
  infrasettimanali e partite tra sabato e lunedì; la stagione attiva si
  ferma a RIFERIMENTO, il "giorno dell'export": a metà della 14ª giornata
  (le due partite del lunedì sera non si sono ancora giocate), con il resto
  del calendario da giocare;
- un Elo per squadra (elo_squadre) che si aggiorna partita per partita: da
  lì vengono i gol attesi, quindi i risultati, e le quote dei bookmaker
  (quote_partite), così favoriti e risultati vanno d'accordo;
- giocatori con una qualità, un posto nella gerarchia della rosa (titolare,
  rotazione, riserva) e una propensione agli infortuni: undici titolari per
  modulo e fino a cinque cambi, gol e assist soprattutto di attaccanti e
  centrocampisti, il malus dei gol subiti per i portieri, voti a mezzo punto
  e senza voto (voto e fantavoto NULL) per chi entra a pochi minuti dalla fine;
- infortuni con un inizio e una fine, squalifiche per un rosso o per somma
  di ammonizioni: chi è infortunato o squalificato non gioca, e lo si
  ritrova in infortuni_storici (Transfermarkt e API-Football) e, se lo è
  ancora a RIFERIMENTO, in indisponibilita, con i diffidati;
- quotazioni giornata per giornata che seguono il rendimento; statistiche
  di stagione e classifiche sommate dalle partite;
- statistiche avanzate (Lega Serie A, ESPN, football-data, API-Football)
  coerenti con i numeri delle partite, con una copertura parziale come
  nell'export reale (le ultime due stagioni; API-Football solo la stagione
  attiva, e senza gli zeri); alla fine, come fa fanta-backend, per ogni
  statistica il valore della fonte migliore (strato_definitivo), in
  statistiche_squadre_partita e statistiche_giocatori_partita;
- anagrafica e trasferimenti dei giocatori, come da Transfermarkt;
- trasferimenti d'estate e a gennaio, prestiti, riscatti e rientri, ritiri
  e giovani nuovi: i giocatori nel database crescono di stagione in stagione;
- nomi come nell'export reale: per lo più il solo cognome, cognome e
  iniziale per gli omonimi, nome e cognome per pochi.

Uso (dalla cartella della repo):  python genera_dati.py
"""
import csv
import json
import math
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

SEED = 2026
random.seed(SEED)
# I dati della Lega Serie A hanno un generatore a parte: aggiunti dopo, non cambiano tutti gli altri valori
LEGA = random.Random(SEED + 1)

OUT = Path(__file__).parent / "tabelle"

ANNI = [2023, 2024, 2025, 2026]                 # l'ultima è la stagione attiva
RIFERIMENTO = datetime(2026, 12, 7, 12, 0)      # il "giorno dell'export"
N_SQUADRE = 24
N_SERIE_A = 20
GIORNATE = 38
SOSTE = {2, 7, 12, 30}                          # i fine settimana (contati dal primo) senza campionato: le nazionali
INFRASETTIMANALI_DOPO = {9, 20}                 # dopo questi fine settimana c'è un turno infrasettimanale
GIORNATA_MERCATO_INVERNALE = 20                 # chi cambia squadra a gennaio gioca con la nuova dalla 21ª
STAGIONI_AVANZATE = {3, 4}                      # le stagioni con ESPN, football-data e quote: non tutte, come nell'export
STAGIONE_API_FOOTBALL = 4
GIORNATA_PROBABILI_VECCHIE = 9                  # nell'export restano anche le probabili formazioni di una giornata passata

COMPOSIZIONE_ROSA = {
    "portiere": {"titolare": 1, "rotazione": 1, "riserva": 1},
    "difesa": {"titolare": 4, "rotazione": 3, "riserva": 3},
    "centrocampo": {"titolare": 4, "rotazione": 3, "riserva": 3},
    "attacco": {"titolare": 2, "rotazione": 2, "riserva": 3},
}
PESO_IMPORTANZA = {"titolare": 12.0, "rotazione": 2.5, "riserva": 0.15}
BONUS_QUALITA = {"titolare": 0.25, "rotazione": 0.0, "riserva": -0.2}
MODULI = {(4, 3, 3): 4, (4, 4, 2): 2, (3, 5, 2): 2, (4, 2, 3): 2, (3, 4, 3): 1}   # (difesa, centrocampo, attacco): peso
ROSA_MASSIMA = 32

# I ruoli Mantra e il loro reparto, con le categorie di CATEGORIE_RUOLO in fanta/tools/formazione.py
# (E è un esterno di difesa, T un trequartista) e frequenze vicine a quelle dell'export reale.
RUOLI_PER_REPARTO = {
    "portiere": {"P": 1},
    "difesa": {"Dc": 45, "Dd": 20, "Ds": 20, "E": 28, "B": 1},
    "centrocampo": {"C": 45, "M": 25, "T": 20},
    "attacco": {"A": 35, "Pc": 30, "W": 22},
}
RUOLI_SECONDARI = {
    "P": [], "Dc": ["Dd", "Ds", "B"], "Dd": ["Dc", "E"], "Ds": ["Dc", "E"], "B": ["Dc"],
    "E": ["Dd", "Ds", "M", "W"], "M": ["C"], "C": ["M", "T"], "T": ["C", "W", "A"],
    "W": ["T", "A", "E"], "A": ["Pc", "T", "W"], "Pc": ["A"],
}
RUOLO_CLASSIC_DI = {"P": "p", "Dc": "d", "Dd": "d", "Ds": "d", "B": "d", "E": "d",
                    "M": "c", "C": "c", "T": "c", "W": "a", "A": "a", "Pc": "a"}
REPARTO_CLASSICO = {"portiere": "P", "difesa": "D", "centrocampo": "C", "attacco": "A"}
PESO_GOL = {"portiere": 0.0, "difesa": 0.8, "centrocampo": 2.2, "attacco": 6.0}
PESO_ASSIST = {"portiere": 0.05, "difesa": 1.2, "centrocampo": 3.0, "attacco": 2.5}
PESO_TIRI = {"portiere": 0.0, "difesa": 0.6, "centrocampo": 1.4, "attacco": 3.0}
FANTAVOTO_NELLA_MEDIA = {"portiere": 5.0, "difesa": 6.0, "centrocampo": 6.2, "attacco": 6.6}   # né sale né scende

# (tipo Transfermarkt, tipo API-Football, giorni minimi, giorni massimi, peso)
INFORTUNI = [
    ("Affaticamento muscolare", "Muscle Injury", 4, 12, 14),
    ("Problema muscolare", "Muscle Injury", 7, 25, 16),
    ("Problema fisico", "Injury", 3, 14, 14),
    ("Contusione", "Injury", 4, 15, 9),
    ("Influenza", "Illness", 3, 8, 6),
    ("Infortunio alla coscia", "Thigh Injury", 10, 35, 8),
    ("Infortunio al bicipite femorale", "Hamstring Injury", 15, 50, 7),
    ("Infortunio al polpaccio", "Calf Injury", 10, 30, 6),
    ("Distorsione alla caviglia", "Ankle Injury", 8, 40, 6),
    ("Infortunio al ginocchio", "Knee Injury", 15, 70, 6),
    ("Lesione all'adduttore", "Groin Injury", 15, 40, 4),
    ("Problema alla schiena", "Back Injury", 5, 25, 3),
    ("Infortunio al piede", "Foot Injury", 10, 45, 3),
    ("Lussazione della spalla", "Shoulder Injury", 20, 60, 2),
    ("Frattura del perone", "Broken leg", 60, 120, 1),
    ("Rottura del legamento crociato", "Knee Injury", 170, 260, 1),
]
TEMPI_DI_RECUPERO = ["{tipo}: rientro previsto tra circa {giorni} giorni",
                     "{tipo}, tornerà a disposizione tra {settimane} settimane",
                     "{tipo}, terapie in corso: out per altre {settimane} settimane",
                     "{tipo}, lavora a parte e si rivede tra una decina di giorni",
                     "{tipo}, da valutare giorno per giorno"]

SQUADRE = [   # nome, sigla, città, stadio
    ("Calcio Demo", "DEM", "Cittafinta", "Stadio dell'Esempio"),
    ("US Campione", "CAM", "Provaville", "Arena Fittizia"),
    ("Atletico Prova", "APR", "Testopoli", "Campo Modello"),
    ("Reale Fittizio", "RFI", "Esempiana", "Stadio Placeholder"),
    ("Virtus Segnaposto", "VSE", "Fittizia Marina", "Arena Dimostrativa"),
    ("Dimostrativa", "DIM", "Dimostropoli", "Stadio Segnaposto"),
    ("Sporting Esempio", "SPE", "Campionese", "Campo Prova"),
    ("Prova City", "PCI", "Segnaposto Alta", "Arena Campione"),
    ("Audace Fittizia", "AUD", "Modellandia", "Stadio Simulato"),
    ("Nuova Modellandia", "NMO", "Simulate Terme", "Campo Demo"),
    ("Olimpia Mockup", "OLM", "Mockup Lido", "Stadio delle Bozze"),
    ("Pro Abbozzo", "ABB", "Abbozzo Scalo", "Comunale Abbozzo"),
    ("Libertas Campione", "LIB", "Borgo Campione", "Stadio dei Prototipi"),
    ("Fortitudo Fittile", "FOR", "Fittile Ponte", "Arena del Collaudo"),
    ("Real Collaudo", "RCO", "Collaudo", "Stadio Beta"),
    ("Juniores Esemplare", "JES", "Esemplare", "Campo dei Test"),
    ("Robur Prototipo", "ROB", "Prototipo Mare", "Stadio Sperimentale"),
    ("Polisportiva Bozza", "BOZ", "Bozza Vecchia", "Arena Bozzetto"),
    ("Aurora Simulata", "AUR", "Simulata", "Stadio dell'Aurora"),
    ("Pro Verifica", "VER", "Verifica Bassa", "Comunale Verifica"),
    ("Stella Campionaria", "STE", "Campionaria", "Stadio Stellare"),
    ("Ardita Ipotesi", "IPO", "Ipotesi Terme", "Campo Ipotesi"),
    ("Vis Modello", "VIS", "Modello Alto", "Arena del Modello"),
    ("Unione Fac-simile", "FAC", "Facsimile", "Stadio Fac-simile"),
]

# I cognomi sono inventati componendo una radice (colori, pietre, piante, rocce) e un suffisso
RADICI = ["Verd", "Azzurr", "Viol", "Aranc", "Grig", "Celest", "Marron", "Argent", "Dor", "Porpor",
          "Turches", "Ambr", "Corall", "Perl", "Smerald", "Rubin", "Zaffir", "Opal", "Ametist", "Granat",
          "Quarz", "Bronz", "Ciliegi", "Lavand", "Glicin", "Ortens", "Ment", "Salv", "Mirtill", "Lampon",
          "Cobalt", "Indac", "Ocr", "Sepp", "Carmin", "Malv", "Cedr", "Mandorl", "Gelsom", "Ginepr",
          "Rabarb", "Zenzer", "Cannell", "Muschi", "Ardesi", "Basalt", "Granit", "Pomic", "Ossid", "Nichel"]
SUFFISSI = ["ini", "etti", "oni", "elli", "ucci", "otti", "ato", "esi", "aro", "ale", "ovic", "sson", "ez",
            "inho", "ski", "mann", "ou", "eau", "ic", "ens"]
NOMI = ["Marco", "Luca", "Davide", "Simone", "Andrea", "Paolo", "Fabio", "Giorgio", "Matteo", "Riccardo",
        "Stefano", "Alessandro", "Filippo", "Nicola", "Tommaso", "Gabriele", "Lorenzo", "Federico", "Michele",
        "Antonio", "Kofi", "Jonas", "Mateo", "Lukas", "Yanis", "Thiago", "Emil", "Nikola", "Rafael", "Oscar"]

CAMPI_AVANZATI_GIOCATORE = [
    "minuti", "rating", "xg", "xa", "npxg", "xg_chain", "xg_buildup", "tiri", "tiri_in_porta", "occasioni_create",
    "grandi_occasioni_create", "passaggi", "passaggi_riusciti", "cross", "dribbling_tentati", "dribbling_riusciti",
    "tocchi", "duelli", "duelli_vinti", "duelli_aerei_vinti", "contrasti", "anticipi", "respinte", "tiri_bloccati",
    "palloni_persi", "falli_fatti", "falli_subiti", "parate", "parate_in_area", "gol_subiti", "rigori_parati",
    "xgot_subiti",
]
RUOLI_ARBITRI = ["arbitro", "assistente_1", "assistente_2", "quarto_uomo", "var", "avar"]
N_ARBITRI = 30
METEO = {"sky is clear": 5, "few clouds": 2, "scattered clouds": 2, "broken clouds": 2, "overcast clouds": 2, "light rain": 3,
         "moderate rain": 1}                          # le descrizioni di OpenWeather, come le dà la Lega
STAGIONE_METEO = len(ANNI) - 1                        # come nell'export: il meteo c'è solo nella stagione scorsa
INDICATORI_LEGA = ["pericolosita", "pericolosita_manovra", "pericolosita_transizione", "efficacia_difensiva",
                   "velocita_palla", "baricentro", "lunghezza", "larghezza"]
# Le statistiche "lunghe" della Lega nella demo: un sottoinsieme di quelle vere (id della Lega, etichetta, sezioni del sito),
# e solo per le ultime GIORNATE_STATISTICHE_LEGA giornate giocate, per non gonfiare il repository
GIORNATE_STATISTICHE_LEGA = 2
STATISTICHE_LEGA_SQUADRA = {
    "possession-perc": ("Possesso Palla (%)", "general,passes"), "shots": ("Tiri", "general,attack"),
    "shots-on-goal": ("Tiri in porta", "general,attack"), "blocked-shots": ("Tiri respinti", None),
    "expected-goals": ("xG", "general,attack"), "big-chances": ("Grandi occasioni", "general"), "corners": ("Calci d'angolo", "general"),
    "fouls": ("Falli commessi", "general,defense"), "offsides": ("Fuorigioco", None), "saves": ("Parate", "general,defense"),
    "totalPass": ("Passaggi tentati", "passes"), "accuratePass": ("Passaggi riusciti", None),
    "passing-accuracy-perc": ("Precisione passaggi (%)", "general,passes"), "key-passes": ("Occasioni create", "passes"),
    "crosses": ("Cross tentati", "passes"), "crosses-successful": ("Cross riusciti", "passes"), "totalLongBalls": ("Lanci lunghi", None),
    "accurateLongBalls": ("Lanci lunghi riusciti", None), "tackles-total": ("Contrasti totali", "defense"),
    "tackles-successful": ("Contrasti riusciti", "defense"), "ballRecovery": ("Recuperi", None), "possLostAll": ("Palle perse", "defense"),
    "wonContest": ("Dribbling riusciti", "attack"), "touchesInOppBox": ("Tocchi in area avversaria", None),
    "distance-covered": ("Distanza percorsa", "general"), "effectiveTime": ("Tempo effettivo (minuti)", None),
    "team_attack_absolute_dangerousity__avg_minute": ("Pericolosità", "attack"),
    "team_attack_absolute_center_of_gravity__avg_minute": ("Baricentro (m)", "defense"),
    "possesso_0-15": ("Possesso 0-15' (%)", "passes"), "possesso_16-30": ("Possesso 16-30' (%)", "passes"),
    "possesso_31-45": ("Possesso 31-45' (%)", "passes"), "possesso_46-60": ("Possesso 46-60' (%)", "passes"),
    "possesso_61-75": ("Possesso 61-75' (%)", "passes"), "possesso_76-90": ("Possesso 76-90' (%)", "passes"),
    "possesso_1t": ("Possesso primo tempo (%)", "passes"), "possesso_2t": ("Possesso secondo tempo (%)", "passes"),
    "area_sinistra_perc": ("Azioni sulla fascia sinistra (%)", "attack"), "area_centro_perc": ("Azioni al centro (%)", "attack"),
    "area_destra_perc": ("Azioni sulla fascia destra (%)", "attack"),
}
STATISTICHE_LEGA_GIOCATORE = {
    "minsPlayed": ("Minuti giocati", None), "shots": ("Tiri", "player"), "shots-on-goal": ("Tiri in porta", "player"),
    "expected-goals": ("xG", None), "goals": ("Gol fatti", None), "goalAssist": ("Assist", None),
    "totalAttAssist": ("Passaggi chiave", None), "touches": ("Palle giocate", None), "totalPass": ("Passaggi tentati", None),
    "accuratePass": ("Passaggi riusciti", None), "passing-accuracy-perc": ("Precisione passaggi (%)", "player"),
    "totalCross": ("Cross tentati", None), "accurateCross": ("Cross riusciti", None), "totalLongBalls": ("Lanci lunghi", None),
    "accurateLongBalls": ("Lanci lunghi riusciti", None), "wonContest": ("Dribbling riusciti", None),
    "totalTackle": ("Contrasti", None), "wonTackle": ("Contrasti vinti", None), "aerialWon": ("Duelli aerei vinti", None),
    "totalClearance": ("Respinte", None), "possLostAll": ("Palle perse", None), "ballRecovery": ("Recuperi", "player"),
    "touchesInOppBox": ("Tocchi in area avversaria", None), "fouls": ("Falli commessi", None), "wasFouled": ("Falli subiti", None),
    "saves": ("Parate", None), "yellowCard": ("Ammonizioni", None), "distance-covered": ("Distanza percorsa", "player"),
    "maximum-speed": ("Velocità massima (km/h)", None), "sprints": ("Sprint", "player"),
}
REPARTO_RUOLO = {"portiere": "portiere", "difesa": "difensore", "centrocampo": "centrocampista", "attacco": "attaccante"}
# Le colonne che ha solo la Lega Serie A, in fondo alla tabella e alla vista (m261210_100000_lega_serie_a)
CAMPI_LEGA_GIOCATORE = ["cross_riusciti", "contrasti_riusciti", "lanci_lunghi", "lanci_lunghi_riusciti", "palle_recuperate",
                        "tocchi_area_avversaria", "sprint", "distanza_km", "velocita_max"]
COLONNE_PARTITA_LATO = [
    "tocchi", "possessi_persi", "palle_perse_su_tocchi", "tiri_in_porta", "tiri_fuori", "tiri_respinti",
    "pali_traverse", "calci_angolo", "cross", "dribbling_totali", "dribbling_riusciti",
    "percentuale_dribbling_riusciti", "duelli_vinti", "percentuale_duelli_vinti", "falli_fatti", "fuorigioco",
    "ammonizioni", "espulsioni",
]
# Lo strato definitivo come lo scrive fanta-backend (components/StratoDefinitivo, config/fonti.php): per ogni
# colonna il valore della prima fonte, in quest'ordine, che ce l'ha
COLONNE_SQUADRA = [
    "possesso", "tiri", "tiri_in_porta", "tiri_fuori", "tiri_respinti", "tiri_in_area", "tiri_fuori_area", "pali", "xg", "xgot",
    "grandi_occasioni", "occasioni_create", "passaggi", "passaggi_riusciti", "cross", "cross_riusciti", "lanci_lunghi",
    "lanci_lunghi_riusciti", "dribbling_tentati", "dribbling_riusciti", "duelli_vinti", "contrasti", "contrasti_riusciti",
    "anticipi", "respinte", "palle_recuperate", "palle_perse", "possessi_persi", "tocchi", "tocchi_area_avversaria", "falli",
    "angoli", "fuorigioco", "ammonizioni", "espulsioni", "parate", "ppda", "distanza_km"] + INDICATORI_LEGA
COLONNE_GIOCATORE = [
    "rating", "xg", "xa", "npxg", "xg_chain", "xg_buildup", "tiri", "tiri_in_porta", "occasioni_create",
    "grandi_occasioni_create", "passaggi", "passaggi_riusciti", "cross", "cross_riusciti", "lanci_lunghi",
    "lanci_lunghi_riusciti", "dribbling_tentati", "dribbling_riusciti", "tocchi", "tocchi_area_avversaria", "duelli",
    "duelli_vinti", "duelli_aerei_vinti", "contrasti", "contrasti_riusciti", "anticipi", "respinte", "tiri_bloccati",
    "palloni_persi", "palle_recuperate", "falli_fatti", "falli_subiti", "parate", "parate_in_area", "gol_subiti",
    "xgot_subiti", "sprint", "distanza_km", "velocita_max"]
FONTI_SQUADRA = ["lega-serie-a", "fantacalcio", "espn", "api-football", "football-data", "understat", "statsbomb"]
FONTI_SQUADRA_COLONNA = {"duelli_vinti": ["fantacalcio"], "dribbling_tentati": ["fantacalcio", "lega-serie-a"],
                         "possessi_persi": ["fantacalcio"], "xg": ["lega-serie-a", "understat", "api-football", "statsbomb"]}
FONTI_GIOCATORE = ["lega-serie-a", "api-football", "understat", "espn", "statsbomb"]
FONTI_GIOCATORE_COLONNA = {"xg": ["lega-serie-a", "understat", "statsbomb", "api-football"], "xa": ["understat", "statsbomb"],
                           "rating": ["api-football"]}
FONTI_MINUTI = ["lega-serie-a", "fantacalcio", "api-football", "understat"]
# Le statistiche di squadra di fantacalcio.it nelle vecchie colonne di partite_reali: colonna senza lato => colonna del definitivo
FANTACALCIO_SQUADRA = {"possesso": "possesso", "tiri": "tiri", "tocchi": "tocchi", "possessi_persi": "possessi_persi",
                       "tiri_in_porta": "tiri_in_porta", "tiri_fuori": "tiri_fuori", "tiri_respinti": "tiri_respinti",
                       "pali_traverse": "pali", "calci_angolo": "angoli", "cross": "cross", "dribbling_totali": "dribbling_tentati",
                       "dribbling_riusciti": "dribbling_riusciti", "duelli_vinti": "duelli_vinti", "falli_fatti": "falli",
                       "fuorigioco": "fuorigioco", "ammonizioni": "ammonizioni", "espulsioni": "espulsioni"}
NAZIONALITA = [("Italia", 62), ("Francia", 4), ("Argentina", 4), ("Brasile", 4), ("Spagna", 3), ("Serbia", 3), ("Croazia", 3),
               ("Belgio", 2), ("Paesi Bassi", 2), ("Portogallo", 2), ("Danimarca", 2), ("Polonia", 2), ("Nigeria", 2),
               ("Senegal", 2), ("Svezia", 1), ("Uruguay", 1), ("Ghana", 1)]

INTESTAZIONI = {
    "stagioni": ["id", "uuid", "label", "anno_inizio", "anno_fine", "data_inizio", "data_fine", "attiva", "completata",
                 "numero_giornate", "descrizione", "created_at", "updated_at"],
    "squadre_reali": ["id", "uuid", "nome", "nome_breve", "citta", "nome_stadio", "capienza_stadio",
                      "anno_fondazione", "created_at", "updated_at"],
    "squadre_stagioni": ["id", "squadra_reale_id", "stagione_id", "punti", "gol_fatti", "gol_subiti", "partite_giocate",
                         "vittorie", "pareggi", "sconfitte", "posizione_finale", "penalizzazione"],
    "giocatori": ["id", "uuid", "nome", "ruolo", "data_nascita", "nazionalita", "piede", "altezza_cm", "valore_mercato",
                  "created_at", "updated_at"],
    "giocatori_ruoli": ["id", "stagione_id", "giocatore_id", "ruolo", "principale"],
    "giocatori_squadre_storiche": ["id", "giocatore_id", "squadra_reale_id", "stagione_id", "giornata_inizio",
                                   "giornata_fine", "tipo_acquisizione", "fonte_tipo", "created_at", "updated_at"],
    "giocatori_stagioni": ["id", "giocatore_id", "squadra_reale_id", "stagione_id", "quotazione_iniziale",
                           "quotazione_attuale", "gol", "assist", "cartellini_gialli", "cartellini_rossi", "presenze",
                           "fantavoto_medio", "attivo"],
    "quotazioni_storiche": ["id", "stagione_id", "giocatore_id", "quotazione", "giornata", "data_aggiornamento"],
    "partite_reali": ["id", "uuid", "stagione_id", "squadra_casa_id", "squadra_trasferta_id", "gol_casa",
                      "gol_trasferta", "giornata", "data_partita", "completata"],
    "statistiche_giocatori_partita": ["id", "stagione_id", "giocatore_id", "partita_id", "squadra_id", "voto", "fantavoto",
                                      "gol", "assist", "cartellino_giallo", "cartellino_rosso", "rigore_parato",
                                      "rigore_sbagliato", "autogol", "minuti_giocati"] + COLONNE_GIOCATORE,
    "statistiche_squadre_partita": ["id", "partita_id", "squadra_id"] + COLONNE_SQUADRA + ["fonti"],
    "partite_dettagli": ["id", "partita_id", "stadio", "citta", "meteo", "temperatura", "spettatori", "tempo_effettivo",
                         "created_at", "updated_at", "modulo_casa", "modulo_trasferta", "allenatore_casa", "allenatore_trasferta",
                         "tempo_effettivo_1t", "tempo_effettivo_2t", "durata_1t", "durata_2t", "emittente", "regia", "report_url",
                         "distinte_url", "match_program_url", "versione_lega"],
    "statistiche_lega": ["id", "statistica", "ambito", "etichetta", "sezioni"],
    "statistiche_lega_squadre": ["id", "partita_id", "squadra_id", "statistica", "valore"],
    "statistiche_lega_giocatori_stagione": ["stagione_id", "giocatore_id", "statistica", "totale", "partite"],
    "formazioni_lega": ["id", "partita_id", "squadra_id", "giocatore_id", "nome_esterno", "titolare", "numero", "ruolo", "capitano"],
    "eventi_partita": ["id", "partita_id", "squadra_id", "minuto", "recupero", "tempo", "tipo", "giocatore_id", "nome_esterno",
                       "giocatore2_id", "nome2_esterno"],
    "tiri_partita": ["id", "partita_id", "squadra_id", "giocatore_id", "minuto", "x", "y", "x_fine", "y_fine", "porta_x", "porta_y",
                     "esito", "xg", "rigore", "punizione"],
    "momentum_partita": ["id", "partita_id", "tempo", "minuto", "casa", "trasferta"],
    "arbitri": ["id", "id_esterno", "nome", "sezione", "created_at", "updated_at"],
    "partite_arbitri": ["id", "partita_id", "arbitro_id", "ruolo"],
    "quote_partite": ["id", "partita_id", "fonte", "quota_1", "quota_x", "quota_2", "quota_1_max", "quota_x_max",
                      "quota_2_max", "quota_over25", "quota_under25", "handicap_asiatico", "quota_ah_casa",
                      "quota_ah_trasferta", "prob_1", "prob_x", "prob_2", "prob_over25", "created_at", "updated_at"],
    "elo_squadre": ["id", "squadra_reale_id", "fonte", "dal", "al", "elo"],
    "infortuni_storici": ["id", "giocatore_id", "fonte", "stagione_label", "tipo", "dal", "al", "giorni",
                          "partite_saltate", "created_at", "updated_at"],
    "indisponibilita": ["id", "giocatore_id", "squadra_reale_id", "stagione_id", "tipo", "descrizione",
                        "data_aggiornamento", "created_at", "updated_at"],
    "probabili_formazioni": ["id", "giocatore_id", "squadra_reale_id", "stagione_id", "giornata", "ruolo_classic", "lista",
                             "stato", "percentuale", "data_aggiornamento", "created_at", "updated_at"],
    "giocatori_nomi": ["giocatore_id", "nome"],
    "trasferimenti": ["id", "giocatore_id", "data", "stagione_label", "da_squadra", "a_squadra", "da_squadra_id",
                      "a_squadra_id", "costo", "valore_mercato", "fonte", "created_at"],
    "leghe": ["id", "uuid", "nome", "descrizione", "creatore_id", "numero_squadre", "budget_iniziale", "attiva", "pubblica",
              "codice_invito", "stagione_id", "created_at", "updated_at"],
    "squadre_fantacalcio": ["id", "uuid", "nome", "utente_id", "lega_id", "budget_residuo", "created_at", "updated_at"],
    "rose": ["id", "squadra_fantacalcio_id", "giocatore_id", "costo_acquisto", "data_acquisto", "attivo", "created_at"],
}


def ts(quando, h=9, m=0):
    if isinstance(quando, datetime):
        return quando.strftime("%Y-%m-%d %H:%M:%S")
    return datetime(quando.year, quando.month, quando.day, h, m).strftime("%Y-%m-%d %H:%M:%S")


def scrivi(nome, righe, con_id=True):
    """Una tabella come nell'export reale: virgole, virgolette solo se servono, cella vuota per NULL.

    Le righe sono dizionari; l'id, se la tabella ce l'ha e la riga no, è il numero di riga."""
    intestazione = INTESTAZIONI[nome]
    with open(OUT / f"{nome}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(intestazione)
        for i, riga in enumerate(righe, start=1):
            if con_id and "id" in intestazione and "id" not in riga:
                riga = {"id": i, **riga}
            w.writerow(["" if riga.get(c) is None else riga[c] for c in intestazione])
    print(f"  {nome}.csv: {len(righe)} righe")


def campione_pesato(pool, peso, k):
    """k elementi senza ripetizione, con probabilità proporzionale al peso (Efraimidis-Spirakis)."""
    k = min(k, len(pool))
    return sorted(pool, key=lambda x: -math.log(random.random()) / max(peso(x), 1e-6))[:k]


def scelta_pesata(pesi):
    return random.choices(list(pesi), weights=list(pesi.values()))[0]


def poisson(lam, rng=random):
    soglia, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= soglia:
            return k
        k += 1


def label(anno, breve=False):
    return f"{anno % 100:02d}/{(anno + 1) % 100:02d}" if breve else f"{anno}-{(anno + 1) % 100:02d}"


# ---------------------------------------------------------------- calendario

ORARI_WEEKEND = [(0, 15, 0), (0, 18, 0), (0, 20, 45), (1, 12, 30), (1, 15, 0), (1, 15, 0), (1, 18, 0), (1, 20, 45),
                 (2, 18, 30), (2, 20, 45)]                      # (giorni dal sabato, ora, minuti)
ORARI_INFRASETTIMANALI = [(0, 18, 30), (0, 20, 45), (1, 18, 30), (1, 18, 30), (1, 20, 45), (1, 20, 45), (1, 20, 45),
                          (2, 18, 30), (2, 20, 45), (2, 20, 45)]  # (giorni dal martedì, ora, minuti)


def date_giornate(anno):
    """Per ogni giornata gli orari delle sue dieci partite: sabato-lunedì, o martedì-giovedì nei turni infrasettimanali."""
    primo = date(anno, 8, 19)
    primo += timedelta(days=(5 - primo.weekday()) % 7)
    giornate, k = [], 0
    while len(giornate) < GIORNATE:
        sabato = primo + timedelta(weeks=k)
        turni = ([] if k in SOSTE else [(sabato, ORARI_WEEKEND)]) + \
                ([(sabato + timedelta(days=3), ORARI_INFRASETTIMANALI)] if k in INFRASETTIMANALI_DOPO else [])
        for giorno, orari in turni:
            if len(giornate) < GIORNATE:
                giornate.append([datetime(giorno.year, giorno.month, giorno.day, h, m) + timedelta(days=d)
                                 for d, h, m in orari])
        k += 1
    return giornate


def round_robin(squadre):
    """Andata col metodo del cerchio, ritorno con casa e trasferta invertite."""
    fissa, ruotanti = squadre[0], list(squadre[1:])
    andata = []
    for g in range(len(squadre) - 1):
        coppie = [(fissa, ruotanti[0]) if g % 2 else (ruotanti[0], fissa)]
        resto = ruotanti[1:]
        for i in range(len(resto) // 2):
            a, b = resto[i], resto[-(i + 1)]
            coppie.append((a, b) if g % 2 else (b, a))
        andata.append(coppie)
        ruotanti = [ruotanti[-1]] + ruotanti[:-1]
    return andata + [[(t, c) for c, t in giornata] for giornata in andata]


# ---------------------------------------------------------------- Elo e quote

def gol_attesi(elo_casa, elo_trasferta):
    d = (elo_casa + 55 - elo_trasferta) / 200
    return 1.32 * math.exp(0.42 * d), 1.32 * math.exp(-0.42 * d)


def probabilita(lc, lt):
    """Le probabilità di 1, X, 2 e over 2.5 con i gol delle due squadre di Poisson."""
    pc = [math.exp(-lc) * lc ** k / math.factorial(k) for k in range(11)]
    pt = [math.exp(-lt) * lt ** k / math.factorial(k) for k in range(11)]
    p1 = sum(pc[i] * pt[j] for i in range(11) for j in range(i))
    px = sum(pc[i] * pt[i] for i in range(11))
    under = sum(pc[i] * pt[j] for i in range(3) for j in range(3 - i))
    return p1, px, 1 - p1 - px, 1 - under


def quote_bookmaker(lc, lt):
    """Quote medie e massime col margine del bookmaker (che non conosce i gol attesi alla perfezione)."""
    lc, lt = lc * random.uniform(0.92, 1.08), lt * random.uniform(0.92, 1.08)
    p1, px, p2, over = probabilita(lc, lt)
    margine = random.uniform(1.045, 1.065)
    quote = [round(1 / (p * margine), 2) for p in (p1, px, p2)]
    massime = [round(q * random.uniform(1.02, 1.07), 2) for q in quote]
    q_over, q_under = round(1 / (over * 1.05), 2), round(1 / ((1 - over) * 1.05), 2)
    implicite = [1 / q for q in quote]
    return {
        "fonte": "football-data", "quota_1": quote[0], "quota_x": quote[1], "quota_2": quote[2],
        "quota_1_max": massime[0], "quota_x_max": massime[1], "quota_2_max": massime[2],
        "quota_over25": q_over, "quota_under25": q_under,
        "handicap_asiatico": -round((lc - lt) * 4 / 1.2) / 4 or 0.0,
        "quota_ah_casa": round(random.uniform(1.86, 2.0), 2), "quota_ah_trasferta": round(random.uniform(1.86, 2.0), 2),
        "prob_1": round(implicite[0] / sum(implicite), 4), "prob_x": round(implicite[1] / sum(implicite), 4),
        "prob_2": round(implicite[2] / sum(implicite), 4),
        "prob_over25": round((1 / q_over) / (1 / q_over + 1 / q_under), 4),
    }


# ---------------------------------------------------------------- la simulazione

class Simulazione:
    def __init__(self):
        ordine = random.sample(range(1, N_SQUADRE + 1), N_SQUADRE)
        self.elo = {s: 1820 - i * 15 + random.uniform(-20, 20) for i, s in enumerate(ordine)}
        self.storia_elo = defaultdict(list)          # squadra -> [(dal, elo)]
        self.serie_a = {}                            # stagione -> [squadre]
        self.giocatori = {}                          # id -> dict
        self.cognomi = defaultdict(list)             # cognome -> [id]
        self.t = defaultdict(list)                   # tabella -> righe (dizionari)
        self.accumulo = defaultdict(lambda: {"gol": 0, "assist": 0, "gialli": 0, "rossi": 0, "presenze": 0, "fv": []})
        self.infortuni = []
        self.classifica = None
        self.allenatori = {}

    # -- giocatori e mercato

    def cognome_nuovo(self):
        if self.cognomi and random.random() < 0.05:        # un omonimo, come capita nei dati veri
            return random.choice(list(self.cognomi))
        for _ in range(200):
            cognome = random.choice(RADICI) + random.choice(SUFFISSI)
            if cognome not in self.cognomi:
                return cognome
        return cognome

    def nuovo_giocatore(self, squadra, reparto, livello, anno):
        gid = len(self.giocatori) + 1
        ruolo = scelta_pesata(RUOLI_PER_REPARTO[reparto])
        secondari = RUOLI_SECONDARI[ruolo]
        g = {"id": gid, "cognome": self.cognome_nuovo(), "nome": random.choice(NOMI), "ruolo": ruolo,
             "secondario": random.choice(secondari) if secondari and random.random() < 0.48 else None,
             "reparto": reparto, "livello": livello, "squadra": squadra, "prestito_da": None,
             "qualita": BONUS_QUALITA[livello] + random.gauss(0, 0.22), "fragilita": random.lognormvariate(0, 0.5),
             "creato": date(anno, 7, 1), "quotazione": None,
             "transfermarkt_id": random.randint(100000, 999999) if random.random() < 0.45 else None}
        self.giocatori[gid] = g
        self.cognomi[g["cognome"]].append(gid)
        return g

    def rosa(self, squadra):
        return [g for g in self.giocatori.values() if g["squadra"] == squadra]

    def mercato_estivo(self, anno):
        """Fine dei prestiti o riscatti, ritiri e giovani nuovi, scambi tra squadre; ritorna i tipi di acquisizione."""
        tipi = {}
        for g in list(self.giocatori.values()):
            if g["squadra"] is None:
                continue
            if g["prestito_da"]:
                if random.random() < 0.45:
                    tipi[g["id"]] = "PRESTITO_RISCATTO"
                else:
                    g["squadra"] = g["prestito_da"]
                    tipi[g["id"]] = "PRESTITO_FINE"
                g["prestito_da"] = None
            elif random.random() < 0.09:                   # si ritira o va all'estero: al suo posto un giovane
                self.nuovo_giocatore(g["squadra"], g["reparto"], random.choice(["rotazione", "riserva", "riserva"]), anno)
                g["squadra"] = None
        attivi = [g for g in self.giocatori.values() if g["squadra"] is not None]
        for g in random.sample(attivi, int(len(attivi) * 0.08)):
            if g["id"] in tipi:
                continue
            altri = [h for h in attivi if h["reparto"] == g["reparto"] and h["squadra"] != g["squadra"] and h["id"] not in tipi]
            if not altri:
                continue
            h = random.choice(altri)
            for x, verso in ((g, h["squadra"]), (h, g["squadra"])):
                tipo = random.choices(["ACQUISTO", "PRESTITO", "PARAMETRO_ZERO"], weights=[70, 22, 8])[0]
                x["prestito_da"] = x["squadra"] if tipo == "PRESTITO" else None
                x["squadra"] = verso
                tipi[x["id"]] = tipo
                if x["livello"] == "riserva" and random.random() < 0.4:   # chi cambia squadra spesso trova più spazio
                    x["livello"] = "rotazione"
        return tipi

    def sistema_rose(self, squadre, anno, tipi):
        """Nessuna rosa senza abbastanza giocatori per reparto, nessuna oltre ROSA_MASSIMA."""
        for s in squadre:
            for reparto, livelli in COMPOSIZIONE_ROSA.items():
                presenti = [g for g in self.rosa(s) if g["reparto"] == reparto]
                for _ in range(sum(livelli.values()) - 1 - len(presenti)):
                    tipi[self.nuovo_giocatore(s, reparto, "rotazione", anno)["id"]] = "ACQUISTO"
            rosa = self.rosa(s)
            for g in sorted(rosa, key=lambda g: (g["livello"] != "riserva", g["qualita"]))[:max(0, len(rosa) - ROSA_MASSIMA)]:
                if g["reparto"] != "portiere":
                    g["squadra"] = None

    # -- una stagione

    def stagione(self, sid, anno):
        attiva = sid == len(ANNI)
        calendario_date = date_giornate(anno)
        inizio = calendario_date[0][0].date()
        if sid == 1:
            for s in range(1, N_SQUADRE + 1):
                for reparto, livelli in COMPOSIZIONE_ROSA.items():
                    for livello, quanti in livelli.items():
                        for _ in range(quanti):
                            self.nuovo_giocatore(s, reparto, livello, anno)
            self.serie_a[1] = sorted(sorted(self.elo, key=lambda s: -self.elo[s])[:N_SERIE_A])
            tipi = {}
        else:
            tipi = self.mercato_estivo(anno)
            retrocesse = self.classifica[-3:]
            fuori = [s for s in self.elo if s not in self.serie_a[sid - 1]]
            promosse = campione_pesato(fuori, lambda s: math.exp((self.elo[s] - 1500) / 60), 3)
            self.serie_a[sid] = sorted([s for s in self.serie_a[sid - 1] if s not in retrocesse] + promosse)
        serie_a = self.serie_a[sid]
        self.sistema_rose(serie_a, anno, tipi)
        for s in self.elo:                                 # l'estate: un po' verso la media, un po' di mercato
            self.elo[s] += (1600 - self.elo[s]) * 0.15 + random.uniform(-35, 35) - (0 if s in serie_a else 20)
            self.storia_elo[s].append((inizio - timedelta(days=10), self.elo[s]))

        rose = {s: [g["id"] for g in self.rosa(s)] for s in serie_a}
        contratti = {gid: [[s, 1, None, tipi.get(gid, "ACQUISTO")]] for s, ids in rose.items() for gid in ids}
        quotazione = {gid: self.quotazione_iniziale(gid) for gid in contratti}
        q_iniziale = dict(quotazione)
        self.gialli, self.squalifiche, self.espulsi = defaultdict(int), {}, set()
        self.programma_infortuni(sid, anno, contratti, inizio)
        prossima = next((n for n, orari in enumerate(calendario_date, 1) if orari[0] > RIFERIMENTO), None) if attiva else None

        calendario = round_robin(random.sample(serie_a, len(serie_a)))
        fantavoti = defaultdict(dict)                      # giocatore -> {giornata: fantavoto}
        cumulo = {s: {"punti": 0, "gf": 0, "gs": 0, "pg": 0, "v": 0, "n": 0, "p": 0} for s in serie_a}
        for giornata, orari in enumerate(calendario_date, start=1):
            if giornata == GIORNATA_MERCATO_INVERNALE + 1:
                self.mercato_invernale(rose, contratti)
            if giornata == GIORNATA_PROBABILI_VECCHIE and attiva:
                self.probabili_formazioni(sid, giornata, rose, orari[0])
            if giornata == prossima:
                self.probabili_formazioni(sid, giornata, rose, RIFERIMENTO)
            for (casa, trasferta), quando in zip(calendario[giornata - 1], random.sample(orari, len(orari))):
                pid = len(self.t["partite_reali"]) + 1
                giocata = quando < RIFERIMENTO
                lc, lt = gol_attesi(self.elo[casa], self.elo[trasferta])
                if sid in STAGIONI_AVANZATE:
                    self.t["partite_fonti"].append({"partita_id": pid, "fonte": "api-football", "id_esterno": 880000 + pid,
                                                    "created_at": ts(RIFERIMENTO.date(), 3), "updated_at": ts(RIFERIMENTO.date(), 3)})
                    if giocata or giornata == prossima:
                        momento = ts(min(quando.date(), RIFERIMENTO.date()), 6, 30)
                        self.t["quote_partite"].append({"partita_id": pid, **quote_bookmaker(lc, lt),
                                                        "created_at": momento, "updated_at": momento})
                if not giocata:
                    self.t["partite_reali"].append({"id": pid, "uuid": f"ptr-demo-{pid:05d}", "stagione_id": sid,
                                                    "squadra_casa_id": casa, "squadra_trasferta_id": trasferta,
                                                    "giornata": giornata, "data_partita": ts(quando), "completata": 0})
                    continue
                gc, gt = self.gioca(pid, sid, giornata, quando, casa, trasferta, lc, lt, rose, fantavoti)
                self.aggiorna_elo(casa, trasferta, gc, gt, quando.date() + timedelta(days=1))
                for s, f, c in ((casa, gc, gt), (trasferta, gt, gc)):
                    esito = "v" if f > c else "n" if f == c else "p"
                    acc = cumulo[s]
                    acc["gf"] += f
                    acc["gs"] += c
                    acc["pg"] += 1
                    acc[esito] += 1
                    acc["punti"] += {"v": 3, "n": 1, "p": 0}[esito]
            if max(orari) < RIFERIMENTO:                   # la quotazione si aggiorna a giornata finita
                for gid in quotazione:
                    quotazione[gid] = self.rilevazione(gid, sid, giornata, quotazione[gid], fantavoti[gid], max(orari))

        fine = calendario_date[-1][-1].date()
        self.t["stagioni"].append({
            "id": sid, "uuid": f"stg-demo-{anno}", "label": label(anno), "anno_inizio": anno, "anno_fine": anno + 1,
            "data_inizio": (inizio - timedelta(days=5)).isoformat(), "data_fine": (fine + timedelta(days=1)).isoformat(),
            "attiva": int(attiva), "completata": int(not attiva), "numero_giornate": GIORNATE,
            "descrizione": f"Serie A demo {label(anno)}, dati interamente fittizi",
            "created_at": ts(date(anno, 7, 1)), "updated_at": ts(RIFERIMENTO.date() if attiva else fine, 3)})
        self.chiudi_stagione(sid, anno, contratti, q_iniziale, quotazione, cumulo, serie_a, attiva)
        if attiva:
            self.indisponibilita(sid, rose)

    def quotazione_iniziale(self, gid):
        g = self.giocatori[gid]
        if g["quotazione"] is not None:
            return max(1, round(g["quotazione"] + random.uniform(-1.5, 1.5)))
        return max(1, min(45, round(self.valore(gid) + random.uniform(-2, 2))))

    def valore(self, gid):
        """Quanto vale davvero un giocatore: la quotazione verso cui tende, giornata dopo giornata."""
        g = self.giocatori[gid]
        return {"portiere": 5, "difesa": 5, "centrocampo": 6, "attacco": 9}[g["reparto"]] * math.exp(2.2 * g["qualita"])

    def rilevazione(self, gid, sid, giornata, q, fantavoti, quando):
        """La quotazione dopo la giornata: sale con un fantavoto sopra la media del reparto, scende con uno
        sotto o, ogni tanto, se non gioca; e intanto tende al valore del giocatore."""
        verso_il_valore = 0.08 * (self.valore(gid) - q)
        if giornata in fantavoti:
            scarto = fantavoti[giornata] - FANTAVOTO_NELLA_MEDIA[self.giocatori[gid]["reparto"]]
            q += max(-1, min(2, round(0.3 * scarto + verso_il_valore + random.uniform(-0.3, 0.3))))
        elif random.random() < 0.05:
            q -= 1
        q = max(1, min(50, q))
        self.t["quotazioni_storiche"].append({"stagione_id": sid, "giocatore_id": gid, "quotazione": float(q),
                                              "giornata": giornata,
                                              "data_aggiornamento": (quando.date() + timedelta(days=2)).isoformat()})
        return q

    def aggiorna_elo(self, casa, trasferta, gc, gt, dal):
        atteso = 1 / (1 + 10 ** (-(self.elo[casa] + 55 - self.elo[trasferta]) / 400))
        reale = 1.0 if gc > gt else 0.5 if gc == gt else 0.0
        scarto = abs(gc - gt)
        k = 20 * (1 if scarto <= 1 else 1.5 if scarto == 2 else (11 + scarto) / 8)
        self.elo[casa] += k * (reale - atteso)
        self.elo[trasferta] -= k * (reale - atteso)
        for s in (casa, trasferta):
            storia = self.storia_elo[s]
            if storia and storia[-1][0] == dal:
                storia[-1] = (dal, self.elo[s])
            else:
                storia.append((dal, self.elo[s]))

    # -- infortuni e squalifiche

    def programma_infortuni(self, sid, anno, contratti, inizio):
        for gid in contratti:
            for _ in range(poisson(1.6 * self.giocatori[gid]["fragilita"])):
                tm, api, minimo, massimo, _ = random.choices(INFORTUNI, weights=[i[4] for i in INFORTUNI])[0]
                dal = inizio + timedelta(days=random.randint(-20, 275))
                if dal > RIFERIMENTO.date():
                    continue                                # non ancora successo
                giorni = random.randint(minimo, massimo)
                self.infortuni.append({"gid": gid, "tipo": tm, "tipo_api": api, "dal": dal, "giorni": giorni,
                                       "al": dal + timedelta(days=giorni - 1), "anno": anno, "partite_saltate": 0})
        self.infortuni_di = defaultdict(list)
        for inf in self.infortuni:
            if inf["al"] >= inizio:
                self.infortuni_di[inf["gid"]].append(inf)

    def infortunio_in_corso(self, gid, giorno):
        return next((inf for inf in self.infortuni_di.get(gid, ()) if inf["dal"] <= giorno <= inf["al"]), None)

    def cartellini(self, gid, giallo, rosso):
        if rosso:
            self.espulsi.add(gid)
            self.squalifiche[gid] = self.squalifiche.get(gid, 0) + (1 if random.random() < 0.75 else 2)
        elif giallo:
            self.gialli[gid] += 1
            if self.gialli[gid] in (5, 10, 14):
                self.espulsi.discard(gid)
                self.squalifiche[gid] = 1

    # -- una partita

    def peso(self, gid):
        g = self.giocatori[gid]
        return PESO_IMPORTANZA[g["livello"]] * math.exp(2 * g["qualita"])

    def titolari(self, disponibili):
        """Undici titolari per un modulo, pesati sulla gerarchia della rosa."""
        d, c, a = scelta_pesata(MODULI)
        scelti = []
        for reparto, quanti in (("portiere", 1), ("difesa", d), ("centrocampo", c), ("attacco", a)):
            scelti += campione_pesato([x for x in disponibili if self.giocatori[x]["reparto"] == reparto], self.peso, quanti)
        if len(scelti) < 11:
            scelti += campione_pesato([x for x in disponibili if x not in scelti and self.giocatori[x]["reparto"] != "portiere"],
                                      self.peso, 11 - len(scelti))
        return scelti

    def formazione(self, rosa, giorno, assenti):
        """I minuti di chi gioca: undici titolari e fino a cinque cambi. Infortunati e squalificati restano fuori."""
        disponibili = []
        for gid in rosa:
            inf = self.infortunio_in_corso(gid, giorno)
            if inf:
                inf["partite_saltate"] += 1
                assenti.append((gid, f"Missing Fixture: {inf['tipo_api']}"))
            elif self.squalifiche.get(gid):
                self.squalifiche[gid] -= 1
                assenti.append((gid, "Missing Fixture: " + ("Red Card" if gid in self.espulsi else "Yellow Cards")))
            else:
                disponibili.append(gid)
        titolari = self.titolari(disponibili)
        g = self.giocatori
        panchina = [x for x in disponibili if x not in titolari and g[x]["reparto"] != "portiere"]
        cambi = min(len(panchina), random.choices([2, 3, 4, 5], weights=[5, 20, 30, 45])[0])
        usciti = campione_pesato([x for x in titolari if g[x]["reparto"] != "portiere"],
                                 lambda x: {"difesa": 1, "centrocampo": 2, "attacco": 3}[g[x]["reparto"]], cambi)
        entrati = campione_pesato(panchina, self.peso, cambi)
        minuti = {x: 90 for x in titolari}
        for fuori, dentro in zip(usciti, entrati):
            minuto = random.randint(46, 70) if random.random() < 0.55 else random.randint(71, 89)
            minuti[fuori], minuti[dentro] = minuto, 90 - minuto
        return minuti

    def gioca(self, pid, sid, giornata, quando, casa, trasferta, lc, lt, rose, fantavoti):
        g = self.giocatori
        avversario = {casa: trasferta, trasferta: casa}
        assenti = {casa: [], trasferta: []}
        minuti = {s: self.formazione(rose[s], quando.date(), assenti[s]) for s in (casa, trasferta)}
        gol = {casa: poisson(lc), trasferta: poisson(lt)}
        eventi = {s: {x: defaultdict(int) for x in minuti[s]} for s in (casa, trasferta)}
        for s in (casa, trasferta):
            m = minuti[s]
            campo = list(m)
            for _ in range(gol[s]):
                if random.random() < 0.03:                 # autogol: lo segna un avversario
                    eventi[avversario[s]][random.choice(list(minuti[avversario[s]]))]["autogol"] += 1
                    continue
                marcatore = random.choices(campo, weights=[PESO_GOL[g[x]["reparto"]] * m[x] * math.exp(1.5 * g[x]["qualita"])
                                                           + 0.01 for x in campo])[0]
                eventi[s][marcatore]["gol"] += 1
                if random.random() < 0.72:
                    altri = [x for x in campo if x != marcatore]
                    eventi[s][random.choices(altri, weights=[PESO_ASSIST[g[x]["reparto"]] * m[x] for x in altri])[0]]["assist"] += 1
            for x in campo:
                e = eventi[s][x]
                if g[x]["reparto"] != "portiere" and random.random() < 0.0045 * m[x] / 90:
                    e["rigore_sbagliato"] += 1
                if random.random() < 0.0022 * m[x]:
                    e["giallo"] = 1
                    e["rosso"] = int(random.random() < 0.03)
                elif random.random() < 0.00008 * m[x]:
                    e["rosso"] = 1
            portiere = next((x for x in campo if g[x]["reparto"] == "portiere"), None)
            if portiere and random.random() < 0.03:
                eventi[s][portiere]["rigore_parato"] += 1

        for s in (casa, trasferta):
            subiti = gol[avversario[s]]
            esito = 0.25 if gol[s] > subiti else -0.2 if gol[s] < subiti else 0
            for x, m in minuti[s].items():
                e = eventi[s][x]
                bonus = e["gol"] + e["assist"] + e["rigore_parato"] + e["rigore_sbagliato"] + e["autogol"]
                if (m < 20 and not bonus and not e["rosso"] and random.random() < 0.6) or random.random() < 0.004:
                    voto, fantavoto = None, None                        # senza voto
                else:
                    base = 5.8 + 0.9 * g[x]["qualita"] + esito + 0.6 * e["gol"] + 0.3 * e["assist"] - 0.2 * e["giallo"] \
                        - 1.2 * e["rosso"] - 0.4 * e["autogol"]
                    if g[x]["reparto"] == "portiere":
                        base += 0.5 if subiti == 0 else 0.25 - 0.1 * subiti
                    elif g[x]["reparto"] == "difesa":
                        base += 0.3 if subiti == 0 else -0.2 * subiti
                    voto = max(3.5, min(9.0, round((base + random.gauss(0, 0.45)) * 2) / 2))
                    fantavoto = voto + 3 * e["gol"] + e["assist"] - 0.5 * e["giallo"] - e["rosso"] - 2 * e["autogol"] \
                        + 3 * e["rigore_parato"] - 3 * e["rigore_sbagliato"] - (subiti if g[x]["reparto"] == "portiere" else 0)
                    fantavoti[x][giornata] = fantavoto
                    self.accumulo[(x, sid)]["presenze"] += 1
                    self.accumulo[(x, sid)]["fv"].append(fantavoto)
                e["voto"], e["fantavoto"] = voto, fantavoto
                self.t["statistiche_partite"].append({
                    "stagione_id": sid, "giocatore_id": x, "partita_id": pid, "squadra_id": s, "voto": "" if voto is None else f"{voto:.2f}",
                    "fantavoto": "" if fantavoto is None else f"{fantavoto:.2f}", "gol": e["gol"], "assist": e["assist"], "cartellino_giallo": e["giallo"],
                    "cartellino_rosso": e["rosso"], "rigore_parato": e["rigore_parato"],
                    "rigore_sbagliato": e["rigore_sbagliato"], "autogol": e["autogol"], "minuti_giocati": m})
                acc = self.accumulo[(x, sid)]
                for chiave, evento in (("gol", "gol"), ("assist", "assist"), ("gialli", "giallo"), ("rossi", "rosso")):
                    acc[chiave] += e[evento]
                self.cartellini(x, e["giallo"], e["rosso"])

        possesso = max(30, min(70, round(50 + (lc - lt) * 6 + random.gauss(0, 5))))
        numeri = {casa: self.numeri_squadra(gol[casa], lc, eventi[casa], possesso),
                  trasferta: self.numeri_squadra(gol[trasferta], lt, eventi[trasferta], 100 - possesso)}
        dettaglio = sid != 1 and not (sid == len(ANNI) and giornata >= 13)   # come nell'export: tocchi e duelli non sempre
        riga = {"id": pid, "uuid": f"ptr-demo-{pid:05d}", "stagione_id": sid, "squadra_casa_id": casa,
                "squadra_trasferta_id": trasferta, "gol_casa": gol[casa], "gol_trasferta": gol[trasferta],
                "giornata": giornata, "data_partita": ts(quando), "completata": 1}
        duelli = [round(random.gauss(52, 6)), round(random.gauss(52, 6))]
        for (s, lato), vinti, altri in zip(((casa, "casa"), (trasferta, "trasferta")), duelli, reversed(duelli)):
            n = numeri[s]
            tocchi = round(560 + (n["possesso"] - 50) * 9 + random.gauss(0, 25))
            persi = round(tocchi * random.uniform(0.17, 0.24))
            dribbling_riusciti = round(n["dribbling"] * random.uniform(0.4, 0.7))
            valori = {"possesso": n["possesso"], "tiri": n["tiri"], "tiri_in_porta": n["tiri_in_porta"],
                      "tiri_fuori": n["tiri_fuori"], "tiri_respinti": n["tiri_respinti"], "pali_traverse": n["pali"],
                      "calci_angolo": n["angoli"], "cross": n["cross"], "falli_fatti": n["falli"],
                      "fuorigioco": n["fuorigioco"], "ammonizioni": n["ammonizioni"], "espulsioni": n["espulsioni"],
                      "tocchi": 0, "possessi_persi": 0, "palle_perse_su_tocchi": 0, "dribbling_totali": 0,
                      "dribbling_riusciti": 0, "percentuale_dribbling_riusciti": 0, "duelli_vinti": 0,
                      "percentuale_duelli_vinti": 0}
            if dettaglio:
                valori.update({"tocchi": tocchi, "possessi_persi": persi, "palle_perse_su_tocchi": round(persi / tocchi * 100, 1),
                               "dribbling_totali": n["dribbling"], "dribbling_riusciti": dribbling_riusciti,
                               "percentuale_dribbling_riusciti": round(dribbling_riusciti / max(1, n["dribbling"]) * 100, 1),
                               "duelli_vinti": vinti, "percentuale_duelli_vinti": round(vinti / (vinti + altri) * 100, 1)})
            riga.update({f"{c}_{lato}": v for c, v in valori.items()})
        self.t["partite_reali"].append(riga)
        if sid in STAGIONI_AVANZATE:
            self.fonti_esterne(pid, sid, quando, casa, trasferta, minuti, eventi, numeri, gol, assenti, rose, giornata)
        return gol[casa], gol[trasferta]

    def numeri_squadra(self, fatti, attesi, eventi, possesso):
        tiri = max(fatti + 2, poisson(attesi * 7.5 + 3))
        in_porta = min(tiri, fatti + sum(random.random() < 0.27 for _ in range(tiri - fatti)))
        respinti = sum(random.random() < 0.3 for _ in range(tiri - in_porta))
        return {"possesso": possesso, "tiri": tiri, "tiri_in_porta": in_porta, "tiri_respinti": respinti,
                "tiri_fuori": tiri - in_porta - respinti, "pali": poisson(0.25), "angoli": poisson(3.2 + attesi * 1.4),
                "cross": poisson(17), "falli": poisson(12.5), "fuorigioco": poisson(1.8), "dribbling": poisson(15),
                "ammonizioni": sum(e["giallo"] for e in eventi.values()),
                "espulsioni": sum(e["rosso"] for e in eventi.values())}

    # -- le fonti esterne: Lega Serie A, ESPN, football-data, API-Football

    def fonti_esterne(self, pid, sid, quando, casa, trasferta, minuti, eventi, numeri, gol, assenti, rose, giornata):
        g = self.giocatori
        colpi = {}                                         # squadra -> (tiri, tiri in porta) per giocatore, per tiri_partita
        lunghe = sid == len(ANNI)                          # le statistiche lunghe: solo la stagione attiva (poi le ultime giornate)
        momento = ts(quando.date() + timedelta(days=1), 3, 15)
        api = sid == STAGIONE_API_FOOTBALL
        avversario = {casa: trasferta, trasferta: casa}
        self.dettagli_lega(pid, sid, casa, momento)
        for s in (casa, trasferta):
            n, o = numeri[s], numeri[avversario[s]]
            parate = max(0, o["tiri_in_porta"] - gol[avversario[s]])
            passaggi = round(430 + (n["possesso"] - 50) * 11 + random.gauss(0, 30))
            riusciti = round(passaggi * random.uniform(0.78, 0.88))
            contrasti, lanci = poisson(15), poisson(48)
            in_area = round(n["tiri"] * random.uniform(0.55, 0.75))
            comune = {"partita_id": pid, "squadra_id": s, "created_at": momento, "updated_at": momento}
            self.t["statistiche_avanzate_squadre"].append({
                **comune, "fonte": "espn", "passaggi": passaggi, "passaggi_riusciti": riusciti, "parate": parate,
                "tiri": n["tiri"], "tiri_in_porta": n["tiri_in_porta"], "contrasti": contrasti,
                "contrasti_riusciti": round(contrasti * random.uniform(0.45, 0.7)), "anticipi": poisson(8),
                "respinte": poisson(15), "cross": n["cross"], "cross_riusciti": round(n["cross"] * random.uniform(0.15, 0.32)),
                "lanci_lunghi": lanci, "lanci_lunghi_riusciti": round(lanci * random.uniform(0.4, 0.6)), "falli": n["falli"],
                "angoli": n["angoli"], "fuorigioco": n["fuorigioco"], "possesso": float(n["possesso"])})
            self.t["statistiche_avanzate_squadre"].append({
                **comune, "fonte": "football-data", "tiri": n["tiri"], "tiri_in_porta": n["tiri_in_porta"],
                "falli": n["falli"], "angoli": n["angoli"]})
            if api:
                self.t["statistiche_avanzate_squadre"].append({
                    **comune, "fonte": "api-football", "tiri_in_area": in_area, "tiri_fuori_area": n["tiri"] - in_area,
                    "passaggi": passaggi, "passaggi_riusciti": riusciti, "parate": parate})
            # La Lega Serie A (dati Opta): in fondo alla tabella, come nell'export, dove è arrivata dopo le altre fonti
            xg = round(max(0.05, n["tiri_in_porta"] * 0.17 + (n["tiri"] - n["tiri_in_porta"]) * 0.06 + LEGA.gauss(0, 0.2)), 3)
            self.t["lega_squadre"].append({
                **comune, "fonte": "lega-serie-a", "possesso": float(n["possesso"]), "xg": xg,
                "grandi_occasioni": poisson(xg * 1.2, LEGA), "tiri": n["tiri"], "tiri_in_porta": n["tiri_in_porta"],
                "tiri_respinti": n["tiri_respinti"], "pali": n["pali"], "tiri_in_area": in_area,
                "tiri_fuori_area": n["tiri"] - in_area, "parate": parate, "passaggi": passaggi, "passaggi_riusciti": riusciti,
                "occasioni_create": poisson(n["tiri"] * 0.6, LEGA), "cross": n["cross"],
                "cross_riusciti": round(n["cross"] * LEGA.uniform(0.15, 0.32)), "lanci_lunghi": lanci,
                "lanci_lunghi_riusciti": round(lanci * LEGA.uniform(0.4, 0.6)), "contrasti": contrasti,
                "contrasti_riusciti": round(contrasti * LEGA.uniform(0.45, 0.7)), "respinte": poisson(15, LEGA),
                "dribbling_riusciti": round(n["dribbling"] * LEGA.uniform(0.4, 0.7)), "palle_recuperate": poisson(45, LEGA),
                "palle_perse": poisson(65, LEGA), "tocchi_area_avversaria": poisson(8 + n["tiri"], LEGA),
                "falli": n["falli"], "angoli": n["angoli"], "fuorigioco": n["fuorigioco"],
                "distanza_km": round(LEGA.uniform(104, 121), 2), **self.indicatori_lega(xg, n["possesso"]),
                "tocchi": round(passaggi * 1.45)})
            if lunghe:
                self.statistiche_lunghe_squadra(pid, giornata, s, n, self.t["lega_squadre"][-1])

            # i tiri e i falli della squadra divisi tra chi era in campo, i gol compresi
            campo = list(minuti[s])
            tiri = {x: eventi[s][x]["gol"] for x in campo}
            in_porta = dict(tiri)
            da_tirare = max(0, n["tiri"] - sum(tiri.values()))
            in_porta_restanti = max(0, n["tiri_in_porta"] - sum(in_porta.values()))
            for i in range(da_tirare):
                x = random.choices(campo, weights=[PESO_TIRI[g[y]["reparto"]] * minuti[s][y] + 0.001 for y in campo])[0]
                tiri[x] += 1
                in_porta[x] += i < in_porta_restanti
            colpi[s] = (tiri, in_porta)
            falli, subiti = defaultdict(int), defaultdict(int)
            for _ in range(n["falli"]):
                falli[random.choices(campo, weights=[minuti[s][x] for x in campo])[0]] += 1
            for _ in range(o["falli"]):
                subiti[random.choices(campo, weights=[minuti[s][x] for x in campo])[0]] += 1
            for x in campo:
                portiere = g[x]["reparto"] == "portiere"
                reparto, m, e = g[x]["reparto"], minuti[s][x], eventi[s][x]
                righe_fonti = {"espn": {"tiri": tiri[x], "tiri_in_porta": in_porta[x], "falli_fatti": falli[x],
                                        "falli_subiti": subiti[x], "parate": parate if portiere else None,
                                        "gol_subiti": gol[avversario[s]] if portiere else None}}
                if api:
                    nz = lambda v: v or None                # API-Football omette gli zeri
                    per90 = lambda medie: m / 90 * medie[reparto]
                    passaggi_g = round(per90({"portiere": 28, "difesa": 45, "centrocampo": 50, "attacco": 22}) * random.uniform(0.7, 1.3))
                    duelli = round(per90({"portiere": 1, "difesa": 9, "centrocampo": 9, "attacco": 11}) * random.uniform(0.5, 1.5))
                    dribbling = poisson(per90({"portiere": 0.01, "difesa": 0.6, "centrocampo": 1.2, "attacco": 2.4}))
                    voto = e["voto"] or 6.0
                    righe_fonti["api-football"] = {
                        "minuti": m, "rating": round(max(5.5, min(9.6, 6.85 + (voto - 6) * 0.75 + random.gauss(0, 0.25))), 1),
                        "tiri": nz(tiri[x]), "tiri_in_porta": nz(in_porta[x]),
                        "occasioni_create": nz(poisson(per90({"portiere": 0.02, "difesa": 0.5, "centrocampo": 1.2, "attacco": 1.1})) + e["assist"]),
                        "passaggi": passaggi_g, "passaggi_riusciti": round(passaggi_g * random.uniform(0.7, 0.92)),
                        "dribbling_tentati": nz(dribbling), "dribbling_riusciti": nz(round(dribbling * random.uniform(0.3, 0.8))),
                        "duelli": nz(duelli), "duelli_vinti": nz(round(duelli * random.uniform(0.35, 0.65))),
                        "contrasti": nz(poisson(per90({"portiere": 0.1, "difesa": 2.2, "centrocampo": 2, "attacco": 0.7}))),
                        "anticipi": nz(poisson(per90({"portiere": 0.1, "difesa": 1.6, "centrocampo": 0.9, "attacco": 0.3}))),
                        "tiri_bloccati": nz(poisson(per90({"portiere": 0, "difesa": 0.4, "centrocampo": 0.1, "attacco": 0}))),
                        "falli_fatti": nz(falli[x]), "falli_subiti": nz(subiti[x]),
                        "parate": parate if portiere else None, "gol_subiti": gol[avversario[s]] if portiere else 0,
                        "rigori_parati": e["rigore_parato"] if portiere else None}
                f = m / 90                                  # la Lega dà anche gli zeri
                lega90 = lambda medie: f * medie[reparto] * LEGA.uniform(0.6, 1.4)
                passaggi_l = round(lega90({"portiere": 28, "difesa": 45, "centrocampo": 50, "attacco": 22}))
                cross_l = round(lega90({"portiere": 0, "difesa": 1.5, "centrocampo": 1.2, "attacco": 0.8}))
                lanci_l = round(lega90({"portiere": 9, "difesa": 4, "centrocampo": 2.5, "attacco": 0.6}))
                contrasti_l = round(lega90({"portiere": 0.1, "difesa": 2.2, "centrocampo": 2, "attacco": 0.7}))
                righe_fonti["lega-serie-a"] = {
                    "minuti": m, "xg": round(tiri[x] * 0.07 + in_porta[x] * 0.09 + e["gol"] * 0.15, 3),
                    "tiri": tiri[x], "tiri_in_porta": in_porta[x],
                    "occasioni_create": round(lega90({"portiere": 0.02, "difesa": 0.5, "centrocampo": 1.2, "attacco": 1.1})) + e["assist"],
                    "passaggi": passaggi_l, "passaggi_riusciti": round(passaggi_l * LEGA.uniform(0.7, 0.92)),
                    "cross": cross_l, "cross_riusciti": round(cross_l * LEGA.uniform(0.1, 0.35)),
                    "lanci_lunghi": lanci_l, "lanci_lunghi_riusciti": round(lanci_l * LEGA.uniform(0.4, 0.7)),
                    "dribbling_riusciti": round(lega90({"portiere": 0, "difesa": 0.4, "centrocampo": 0.8, "attacco": 1.5})),
                    "contrasti": contrasti_l, "contrasti_riusciti": round(contrasti_l * LEGA.uniform(0.4, 0.8)),
                    "duelli_aerei_vinti": round(lega90({"portiere": 0.2, "difesa": 2.2, "centrocampo": 0.9, "attacco": 1.4})),
                    "respinte": round(lega90({"portiere": 1, "difesa": 3, "centrocampo": 0.8, "attacco": 0.3})),
                    "palloni_persi": round(lega90({"portiere": 3, "difesa": 7, "centrocampo": 9, "attacco": 11})),
                    "palle_recuperate": round(lega90({"portiere": 3, "difesa": 5, "centrocampo": 5, "attacco": 2})),
                    "tocchi_area_avversaria": round(lega90({"portiere": 0, "difesa": 0.6, "centrocampo": 1.5, "attacco": 5})),
                    "falli_fatti": falli[x], "falli_subiti": subiti[x], "parate": parate if portiere else 0,
                    "distanza_km": round(f * LEGA.uniform(4.5, 5.5) if portiere else f * LEGA.uniform(9.5, 11.8), 2),
                    "velocita_max": round(LEGA.uniform(24, 29) if portiere else LEGA.uniform(28, 35), 1),
                    "sprint": 0 if portiere else poisson(f * 12, LEGA)}
                unione = {}
                # la vista: per ogni campo il primo valore tra le fonti, con la Lega per prima
                for fonte in sorted(righe_fonti, key=lambda fonte: (fonte != "lega-serie-a", fonte)):
                    valori = righe_fonti[fonte]
                    self.t["lega_giocatori" if fonte == "lega-serie-a" else "statistiche_avanzate_giocatori"].append({
                        "partita_id": pid, "giocatore_id": x, "squadra_id": s, "stagione_id": sid, "fonte": fonte,
                        **valori, "created_at": momento, "updated_at": momento})
                    for k, v in valori.items():
                        if unione.get(k) is None:
                            unione[k] = v
                self.t["v_statistiche_giocatore_partita"].append({
                    "partita_id": pid, "giocatore_id": x, "squadra_id": s, "stagione_id": sid,
                    "fonti": ",".join(sorted(righe_fonti)), **unione})
                if lunghe:
                    self.statistiche_lunghe_giocatore(pid, giornata, sid, s, x, righe_fonti["lega-serie-a"], e)
            if api:
                for gid, tipo in assenti[s]:
                    self.t["infortuni_storici"].append({"giocatore_id": gid, "fonte": "api-football",
                                                        "stagione_label": label(ANNI[sid - 1]), "tipo": tipo,
                                                        "dal": quando.date().isoformat(), "partite_saltate": 1,
                                                        "created_at": momento, "updated_at": momento})
                for x in campo:                            # qualcuno era in dubbio e poi ha giocato
                    if random.random() < 0.015:
                        self.t["infortuni_storici"].append({
                            "giocatore_id": x, "fonte": "api-football", "stagione_label": label(ANNI[sid - 1]),
                            "tipo": f"Questionable: {random.choice(['Injury', 'Muscle Injury', 'Knee Injury'])}",
                            "dal": quando.date().isoformat(), "partite_saltate": 1, "created_at": momento,
                            "updated_at": momento})
        self.cronaca_lega(pid, casa, trasferta, minuti, eventi, colpi, rose, assenti, xg_tiri=True)

    def statistiche_lunghe_squadra(self, pid, giornata, s, n, lega):
        """Le statistiche di squadra della Lega in forma lunga, dai numeri della partita e dalla riga lega-serie-a."""
        quarti = [max(20, min(80, n["possesso"] + LEGA.gauss(0, 7))) for _ in range(6)]
        valori = {
            "possession-perc": n["possesso"], "shots": n["tiri"], "shots-on-goal": n["tiri_in_porta"], "blocked-shots": n["tiri_respinti"],
            "expected-goals": lega["xg"], "big-chances": lega["grandi_occasioni"], "corners": n["angoli"], "fouls": n["falli"],
            "offsides": n["fuorigioco"], "saves": lega["parate"], "totalPass": lega["passaggi"], "accuratePass": lega["passaggi_riusciti"],
            "passing-accuracy-perc": round(100 * lega["passaggi_riusciti"] / max(1, lega["passaggi"])),
            "key-passes": lega["occasioni_create"], "crosses": n["cross"], "crosses-successful": lega["cross_riusciti"],
            "totalLongBalls": lega["lanci_lunghi"], "accurateLongBalls": lega["lanci_lunghi_riusciti"], "tackles-total": lega["contrasti"],
            "tackles-successful": lega["contrasti_riusciti"], "ballRecovery": lega["palle_recuperate"], "possLostAll": lega["palle_perse"],
            "wonContest": lega["dribbling_riusciti"], "touchesInOppBox": lega["tocchi_area_avversaria"],
            "distance-covered": lega["distanza_km"], "effectiveTime": LEGA.randint(52, 65),
            "team_attack_absolute_dangerousity__avg_minute": lega["pericolosita"],
            "team_attack_absolute_center_of_gravity__avg_minute": lega["baricentro"],
            **{f"possesso_{p}": round(v, 2) for p, v in zip(["0-15", "16-30", "31-45", "46-60", "61-75", "76-90"], quarti)},
            "possesso_1t": round(sum(quarti[:3]) / 3, 2), "possesso_2t": round(sum(quarti[3:]) / 3, 2),
        }
        aree = [LEGA.uniform(20, 45) for _ in range(3)]
        for nome, v in zip(["area_sinistra_perc", "area_centro_perc", "area_destra_perc"], aree):
            valori[nome] = round(100 * v / sum(aree))
        for statistica, valore in valori.items():
            self.t["statistiche_lega_squadre"].append({"partita_id": pid, "squadra_id": s, "statistica": statistica,
                                                       "valore": valore, "giornata": giornata})

    def statistiche_lunghe_giocatore(self, pid, giornata, sid, s, x, lega, e):
        """Le statistiche di un giocatore della Lega in forma lunga, dalla sua riga lega-serie-a."""
        valori = {
            "minsPlayed": lega["minuti"], "shots": lega["tiri"], "shots-on-goal": lega["tiri_in_porta"], "expected-goals": lega["xg"],
            "goals": e["gol"], "goalAssist": e["assist"], "totalAttAssist": lega["occasioni_create"],
            "touches": round(lega["passaggi"] * LEGA.uniform(1.15, 1.4)) + lega["minuti"] // 30, "totalPass": lega["passaggi"],
            "accuratePass": lega["passaggi_riusciti"],
            "passing-accuracy-perc": round(100 * lega["passaggi_riusciti"] / lega["passaggi"]) if lega["passaggi"] else 0,
            "totalCross": lega["cross"], "accurateCross": lega["cross_riusciti"], "totalLongBalls": lega["lanci_lunghi"],
            "accurateLongBalls": lega["lanci_lunghi_riusciti"], "wonContest": lega["dribbling_riusciti"], "totalTackle": lega["contrasti"],
            "wonTackle": lega["contrasti_riusciti"], "aerialWon": lega["duelli_aerei_vinti"], "totalClearance": lega["respinte"],
            "possLostAll": lega["palloni_persi"], "ballRecovery": lega["palle_recuperate"], "touchesInOppBox": lega["tocchi_area_avversaria"],
            "fouls": lega["falli_fatti"], "wasFouled": lega["falli_subiti"], "saves": lega["parate"], "yellowCard": e["giallo"],
            "distance-covered": lega["distanza_km"], "maximum-speed": lega["velocita_max"], "sprints": lega["sprint"],
        }
        for statistica, valore in valori.items():
            self.t["statistiche_lega_giocatori"].append({"partita_id": pid, "giocatore_id": x, "squadra_id": s, "stagione_id": sid,
                                                         "statistica": statistica, "valore": valore, "giornata": giornata})

    def cronaca_lega(self, pid, casa, trasferta, minuti, eventi, colpi, rose, assenti, xg_tiri):
        """Formazioni, cronaca, tiri, momentum, moduli e allenatori della partita (Lega Serie A)."""
        g = self.giocatori
        if not self.allenatori:
            self.allenatori = {sq["id"]: f"{LEGA.choice(NOMI)} {LEGA.choice(RADICI)}{LEGA.choice(SUFFISSI)}"
                               for sq in self.t["squadre_reali"]} or {i: f"{LEGA.choice(NOMI)} {LEGA.choice(RADICI)}{LEGA.choice(SUFFISSI)}"
                                                                     for i in range(1, N_SQUADRE + 1)}
        nome = lambda x: f"{g[x]['nome']} {g[x]['cognome']}"
        moduli = {}
        for s in (casa, trasferta):
            m = minuti[s]
            titolari = [x for x in m if m[x] >= 45]
            entrati = [x for x in m if m[x] < 45]
            fuori = {x for x, _ in assenti[s]}
            panchina = LEGA.sample([x for x in rose[s] if x not in m and x not in fuori], min(12, len([x for x in rose[s] if x not in m and x not in fuori])))
            reparti = [g[x]["reparto"] for x in titolari]
            moduli[s] = "-".join(str(reparti.count(r)) for r in ("difesa", "centrocampo", "attacco"))
            numeri = LEGA.sample(range(1, 100), len(titolari) + len(entrati) + len(panchina))
            capitano = max(titolari, key=lambda x: self.peso(x))
            for (x, titolare), numero in zip([(x, True) for x in titolari] + [(x, False) for x in entrati + panchina], numeri):
                self.t["formazioni_lega"].append({"partita_id": pid, "squadra_id": s, "giocatore_id": x, "nome_esterno": nome(x),
                                                  "titolare": int(titolare), "numero": numero,
                                                  "ruolo": REPARTO_RUOLO[g[x]["reparto"]], "capitano": int(x == capitano)})
            # La cronaca: ogni evento in un minuto in cui il giocatore era in campo
            in_campo = {x: (0, m[x]) if x in titolari else (90 - m[x], 90) for x in m}
            minuto = lambda x: LEGA.randint(max(1, in_campo[x][0]), max(1, in_campo[x][1]))
            for x in entrati:                              # chi entra prende il posto di chi esce in quel minuto
                esce = next((y for y in titolari if m[y] == 90 - m[x]), None)
                self.evento(pid, s, 90 - m[x], "cambio", x, esce)
            assistman = [x for x in m for _ in range(eventi[s][x]["assist"])]
            for x in m:
                e = eventi[s][x]
                for _ in range(e["gol"]):
                    self.evento(pid, s, minuto(x), "gol", x, assistman.pop() if assistman else None)
                for _ in range(e["autogol"]):
                    self.evento(pid, s, minuto(x), "autogol", x)
                if e["giallo"]:
                    self.evento(pid, s, minuto(x), "doppio_giallo" if e["rosso"] else "giallo", x)
                elif e["rosso"]:
                    self.evento(pid, s, minuto(x), "rosso", x)
            # I tiri, con l'esito coerente con gol e tiri in porta
            tiri, in_porta = colpi[s]
            for x in m:
                esiti = ["gol"] * eventi[s][x]["gol"] + ["parato"] * (in_porta[x] - eventi[s][x]["gol"])
                esiti += [LEGA.choice(["fuori", "fuori", "respinto"]) for _ in range(tiri[x] - in_porta[x])]
                for esito in esiti:
                    vicino = esito == "gol" or LEGA.random() < 0.6
                    self.t["tiri_partita"].append({
                        "partita_id": pid, "squadra_id": s, "giocatore_id": x, "minuto": minuto(x),
                        "x": round(LEGA.uniform(86, 97) if vicino else LEGA.uniform(68, 85), 2), "y": round(LEGA.uniform(25, 75), 2),
                        "x_fine": 100.0 if esito != "respinto" else round(LEGA.uniform(88, 98), 2), "y_fine": round(LEGA.uniform(35, 65), 2),
                        "porta_x": round(LEGA.uniform(42, 58), 2) if esito in ("gol", "parato") else None,
                        "porta_y": round(LEGA.uniform(1, 30), 2) if esito in ("gol", "parato") else None, "esito": esito,
                        "xg": round(LEGA.uniform(0.08, 0.5) if vicino else LEGA.uniform(0.01, 0.07), 3) if xg_tiri else None,
                        "rigore": 0, "punizione": int(not vicino and LEGA.random() < 0.1)})
        for tempo, minuti_tempo in ((1, range(1, 46)), (2, range(46, 91))):
            for minuto_ in minuti_tempo:
                self.t["momentum_partita"].append({"partita_id": pid, "tempo": tempo, "minuto": minuto_,
                                                   "casa": round(LEGA.uniform(0, 0.12), 4), "trasferta": round(LEGA.uniform(0, 0.1), 4)})
        effettivo = (LEGA.randint(1650, 2050), LEGA.randint(1600, 2050))
        self.t["partite_dettagli"][-1].update({
            "modulo_casa": moduli[casa], "modulo_trasferta": moduli[trasferta], "allenatore_casa": self.allenatori[casa],
            "allenatore_trasferta": self.allenatori[trasferta], "tempo_effettivo_1t": effettivo[0], "tempo_effettivo_2t": effettivo[1],
            "durata_1t": LEGA.randint(2760, 2940), "durata_2t": LEGA.randint(2880, 3150), "emittente": LEGA.choice(["DAZN", "DAZN/Sky"]),
            "regia": f"{LEGA.choice(NOMI)} {LEGA.choice(RADICI)}{LEGA.choice(SUFFISSI)}", "versione_lega": 2,
            **({"report_url": f"https://esempio.invalid/demo/{pid}_MatchReport_IT.pdf",
                "distinte_url": f"https://esempio.invalid/demo/{pid}_Lineups_IT.pdf",
                "match_program_url": f"https://esempio.invalid/demo/{pid}_MatchProgram_IT.pdf"} if xg_tiri else {})})

    def evento(self, pid, s, minuto, tipo, x, y=None):
        g = self.giocatori
        nome = lambda z: f"{g[z]['nome']} {g[z]['cognome']}" if z else None
        recupero = LEGA.randint(1, 4) if minuto in (45, 90) and LEGA.random() < 0.3 else 0
        self.t["eventi_partita"].append({"partita_id": pid, "squadra_id": s, "minuto": minuto, "recupero": recupero,
                                         "tempo": 1 if minuto <= 45 else 2, "tipo": tipo, "giocatore_id": x, "nome_esterno": nome(x),
                                         "giocatore2_id": y, "nome2_esterno": nome(y)})

    def dettagli_lega(self, pid, sid, casa, momento):
        """Squadra arbitrale, stadio e meteo della partita (Lega Serie A)."""
        if not self.t["arbitri"]:                       # gli arbitri, inventati come i giocatori
            self.t["arbitri"] = [{"id": i, "id_esterno": f"serie-a::Football_Referee::{LEGA.getrandbits(128):032x}",
                                  "nome": f"{LEGA.choice(NOMI)} {LEGA.choice(RADICI)}{LEGA.choice(SUFFISSI)}",
                                  "sezione": LEGA.choice(SQUADRE)[2], "created_at": momento, "updated_at": momento}
                                 for i in range(1, N_ARBITRI + 1)]
        for ruolo, arbitro in zip(RUOLI_ARBITRI, LEGA.sample(range(1, N_ARBITRI + 1), len(RUOLI_ARBITRI))):
            self.t["partite_arbitri"].append({"partita_id": pid, "arbitro_id": arbitro, "ruolo": ruolo})
        _, _, citta, stadio = SQUADRE[casa - 1]
        meteo = sid == STAGIONE_METEO
        self.t["partite_dettagli"].append({
            "partita_id": pid, "stadio": stadio, "citta": citta,
            "meteo": LEGA.choices(list(METEO), weights=list(METEO.values()))[0] if meteo else None,
            "temperatura": round(LEGA.uniform(3, 29), 1) if meteo else None,
            "tempo_effettivo": LEGA.randint(52, 65), "created_at": momento, "updated_at": momento})

    @staticmethod
    def indicatori_lega(xg, possesso):
        """Gli indicatori del match report: chi crea di più è più pericoloso, chi tiene palla gioca più alto."""
        pericolosita = max(30, min(75, 45 + xg * 6 + LEGA.gauss(0, 4)))
        return {"pericolosita": round(pericolosita, 2), "pericolosita_manovra": round(pericolosita + LEGA.gauss(0, 3), 2),
                "pericolosita_transizione": round(pericolosita + LEGA.gauss(-3, 6), 2),
                "efficacia_difensiva": round(LEGA.uniform(35, 60), 2), "velocita_palla": round(LEGA.uniform(30, 45), 2),
                "baricentro": round(45 + (possesso - 50) * 0.6 + LEGA.gauss(0, 3), 2),
                "lunghezza": round(LEGA.uniform(30, 38), 2), "larghezza": round(LEGA.uniform(40, 49), 2)}

    def statistiche_lunghe_finali(self):
        """Le statistiche lunghe solo delle ultime giornate giocate della stagione attiva, senza quelle tutte a 0
        in una partita (come nell'export: nessuna riga = dato non disponibile), e il dizionario."""
        giocate = sorted({p["giornata"] for p in self.t["partite_reali"] if p["stagione_id"] == len(ANNI) and p["completata"] == 1})
        ultime = set(giocate[-GIORNATE_STATISTICHE_LEGA:])
        for tabella, chiave in (("statistiche_lega_squadre", "squadra"), ("statistiche_lega_giocatori", "giocatore")):
            righe = [r for r in self.t[tabella] if r.pop("giornata") in ultime]
            non_zero = {(r["partita_id"], r["statistica"]) for r in righe if r["valore"]}
            self.t[tabella] = [r for r in righe if (r["partita_id"], r["statistica"]) in non_zero]
        self.t["statistiche_lega"] = [{"statistica": k, "ambito": ambito, "etichetta": etichetta, "sezioni": sezioni}
                                      for ambito, voci in (("squadra", STATISTICHE_LEGA_SQUADRA), ("giocatore", STATISTICHE_LEGA_GIOCATORE))
                                      for k, (etichetta, sezioni) in voci.items()]

    # -- mercato di gennaio, probabili formazioni, indisponibili, chiusura

    def mercato_invernale(self, rose, contratti):
        for gid in random.sample(sorted(contratti), int(len(contratti) * 0.04)):
            vecchia = contratti[gid][-1][0]
            if len([x for x in rose[vecchia] if self.giocatori[x]["reparto"] == self.giocatori[gid]["reparto"]]) <= 2:
                continue
            nuova = random.choice([s for s in rose if s != vecchia])
            tipo = random.choices(["PRESTITO", "ACQUISTO"], weights=[60, 40])[0]
            contratti[gid][-1][2] = GIORNATA_MERCATO_INVERNALE
            contratti[gid].append([nuova, GIORNATA_MERCATO_INVERNALE + 1, None, tipo])
            rose[vecchia].remove(gid)
            rose[nuova].append(gid)
            self.giocatori[gid]["prestito_da"] = vecchia if tipo == "PRESTITO" else None
            self.giocatori[gid]["squadra"] = nuova

    def probabili_formazioni(self, sid, giornata, rose, quando):
        """Titolari (con qualche ballottaggio) e riserve per giornata, senza infortunati e squalificati."""
        aggiornamento = (quando - timedelta(days=2)) if quando != RIFERIMENTO else quando
        for s, rosa in rose.items():
            fuori = {gid for gid in rosa if self.infortunio_in_corso(gid, aggiornamento.date()) or self.squalifiche.get(gid)}
            disponibili = [gid for gid in rosa if gid not in fuori]
            titolari = self.titolari(disponibili)
            riserve = campione_pesato([x for x in disponibili if x not in titolari], self.peso, 12)
            ballottaggio = set(random.sample(titolari[1:], random.choice([0, 0, 0, 1, 2])))
            for gid in titolari + riserve:
                titolare = gid in titolari
                self.t["probabili_formazioni"].append({
                    "giocatore_id": gid, "squadra_reale_id": s, "stagione_id": sid, "giornata": giornata,
                    "ruolo_classic": RUOLO_CLASSIC_DI[self.giocatori[gid]["ruolo"]],
                    "lista": "titolari" if titolare else "riserve",
                    "stato": "success" if titolare and gid not in ballottaggio else "warn",
                    "percentuale": (random.randint(55, 60) if gid in ballottaggio else random.choice(range(65, 101, 5)))
                    if titolare else random.randint(1, 60),
                    "data_aggiornamento": aggiornamento.date().isoformat(),
                    "created_at": ts(aggiornamento.date(), 10, 30), "updated_at": ts(aggiornamento.date(), 10, 30)})

    def indisponibilita(self, sid, rose):
        """Lo stato a RIFERIMENTO: infortunati con i tempi di recupero, squalificati e diffidati (senza descrizione)."""
        oggi = RIFERIMENTO.date()
        for s, rosa in rose.items():
            for gid in rosa:
                inf = self.infortunio_in_corso(gid, oggi)
                if inf:
                    mancano = (inf["al"] - oggi).days + 1
                    tipo, descrizione = "infortunio", random.choice(TEMPI_DI_RECUPERO).format(
                        tipo=inf["tipo"], giorni=mancano, settimane=max(1, round(mancano / 7)))
                elif self.squalifiche.get(gid):
                    tipo, descrizione = "squalifica", None
                elif self.gialli[gid] in (4, 9, 13):
                    tipo, descrizione = "diffida", None
                else:
                    continue
                self.t["indisponibilita"].append({"giocatore_id": gid, "squadra_reale_id": s, "stagione_id": sid,
                                                  "tipo": tipo, "descrizione": descrizione,
                                                  "data_aggiornamento": oggi.isoformat(), "created_at": ts(RIFERIMENTO),
                                                  "updated_at": ts(RIFERIMENTO)})

    def chiudi_stagione(self, sid, anno, contratti, q_iniziale, quotazione, cumulo, serie_a, attiva):
        g = self.giocatori
        for gid, righe in contratti.items():
            for squadra, inizio, fine, tipo in righe:
                self.t["giocatori_squadre_storiche"].append({
                    "giocatore_id": gid, "squadra_reale_id": squadra, "stagione_id": sid, "giornata_inizio": inizio,
                    "giornata_fine": fine, "tipo_acquisizione": tipo, "fonte_tipo": "STIMA",
                    "created_at": ts(date(anno, 8, 1), 4), "updated_at": ts(date(anno, 8, 1), 4)})
            acc = self.accumulo[(gid, sid)]
            self.t["giocatori_stagioni"].append({
                "giocatore_id": gid, "squadra_reale_id": righe[-1][0], "stagione_id": sid,
                "quotazione_iniziale": float(q_iniziale[gid]), "quotazione_attuale": float(quotazione[gid]),
                "gol": acc["gol"], "assist": acc["assist"], "cartellini_gialli": acc["gialli"],
                "cartellini_rossi": acc["rossi"], "presenze": acc["presenze"],
                "fantavoto_medio": f"{sum(acc['fv']) / len(acc['fv']):.2f}" if acc["fv"] else "0.00", "attivo": 1})
            g[gid]["quotazione"] = quotazione[gid]
            if random.random() < 0.04:                     # ogni tanto il ruolo secondario cambia
                g[gid]["secondario"] = random.choice(RUOLI_SECONDARI[g[gid]["ruolo"]] or [None])
            for i, ruolo in enumerate([g[gid]["ruolo"]] + ([g[gid]["secondario"]] if g[gid]["secondario"] else [])):
                self.t["giocatori_ruoli"].append({"stagione_id": sid, "giocatore_id": gid, "ruolo": ruolo, "principale": int(i == 0)})
        classifica = sorted(serie_a, key=lambda s: (-cumulo[s]["punti"], -(cumulo[s]["gf"] - cumulo[s]["gs"]), -cumulo[s]["gf"]))
        self.classifica = classifica
        for posizione, s in enumerate(classifica, start=1):
            a = cumulo[s]
            self.t["squadre_stagioni"].append({
                "squadra_reale_id": s, "stagione_id": sid, "punti": a["punti"], "gol_fatti": a["gf"], "gol_subiti": a["gs"],
                "partite_giocate": a["pg"], "vittorie": a["v"], "pareggi": a["n"], "sconfitte": a["p"],
                "posizione_finale": None if attiva else posizione})
        if not attiva:                                     # come nell'export: anche chi non era in Serie A, a zero
            for s in range(1, N_SQUADRE + 1):
                if s not in serie_a:
                    self.t["squadre_stagioni"].append({
                        "squadra_reale_id": s, "stagione_id": sid, "punti": 0, "gol_fatti": 0, "gol_subiti": 0,
                        "partite_giocate": 0, "vittorie": 0, "pareggi": 0, "sconfitte": 0})

    # -- le tabelle che si scrivono alla fine

    def nomi(self):
        """Il nome come nell'export: il cognome; cognome e iniziale tra omonimi; nome e cognome per pochi."""
        nomi = {}
        for cognome, ids in self.cognomi.items():
            for gid in ids:
                proprio = self.giocatori[gid]["nome"]
                nomi[gid] = f"{cognome} {proprio[0]}." if len(ids) > 1 else f"{proprio} {cognome}" if gid % 11 == 0 else cognome
        visti = set()
        for gid in sorted(nomi):                          # omonimi anche nell'iniziale: due lettere
            if nomi[gid] in visti:
                nomi[gid] = f"{self.giocatori[gid]['cognome']} {self.giocatori[gid]['nome'][:2]}."
            visti.add(nomi[gid])
        return nomi

    def anagrafiche(self):
        nomi = self.nomi()
        con_dati = {r["giocatore_id"] for r in self.t["giocatori_stagioni"]}
        self.t["giocatori"] = [{"id": gid, "uuid": f"gio-demo-{gid:05d}", "nome": nomi[gid], "ruolo": g["ruolo"],
                                "created_at": ts(g["creato"]), "updated_at": ts(RIFERIMENTO.date(), 3)}
                               for gid, g in self.giocatori.items() if gid in con_dati]
        self.t["squadre_reali"] = [{"id": i, "uuid": f"sqr-demo-{i:02d}", "nome": nome, "nome_breve": sigla,
                                    "transfermarkt_id": random.randint(100, 99999) if random.random() < 0.75 else None,
                                    "citta": citta, "nome_stadio": stadio, "capienza_stadio": random.randint(9000, 60000),
                                    "anno_fondazione": random.randint(1898, 1975), "created_at": ts(date(2023, 7, 1)),
                                    "updated_at": ts(date(2023, 7, 1))}
                                   for i, (nome, sigla, citta, stadio) in enumerate(SQUADRE, start=1)]
        self.t["elo_squadre"] = []
        for s in sorted(self.storia_elo):
            storia = self.storia_elo[s]
            for (dal, elo), successivo in zip(storia, storia[1:] + [(RIFERIMENTO.date() + timedelta(days=1), None)]):
                self.t["elo_squadre"].append({"squadra_reale_id": s, "fonte": "calcolato", "dal": dal.isoformat(),
                                              "al": (successivo[0] - timedelta(days=1)).isoformat(), "elo": round(elo, 2)})
        self.t["elo_squadre"].sort(key=lambda r: (r["dal"], r["squadra_reale_id"]))

        # Transfermarkt: gli infortuni di chi ha un transfermarkt_id, anche di prima del database
        storico = []
        for inf in self.infortuni:
            g = self.giocatori[inf["gid"]]
            if g["transfermarkt_id"]:
                storico.append((inf["gid"], inf["anno"], inf["tipo"], inf["dal"], inf["giorni"], inf["partite_saltate"]))
        for gid, g in self.giocatori.items():
            if g["transfermarkt_id"] and gid in con_dati:
                for anno in range(ANNI[0] - 3, ANNI[0]):
                    for _ in range(poisson(0.5 * g["fragilita"])):
                        tm, _, minimo, massimo, _ = random.choices(INFORTUNI, weights=[i[4] for i in INFORTUNI])[0]
                        giorni = random.randint(minimo, massimo)
                        storico.append((gid, anno, tm, date(anno, 8, 15) + timedelta(days=random.randint(0, 280)), giorni,
                                        None if random.random() < 0.05 else max(0, round(giorni / 6 + random.uniform(-1, 1)))))
        api = self.t["infortuni_storici"]
        self.t["infortuni_storici"] = [{"giocatore_id": gid, "fonte": "transfermarkt", "stagione_label": label(anno, breve=True),
                                        "tipo": tipo, "dal": dal.isoformat(), "al": (dal + timedelta(days=giorni - 1)).isoformat(),
                                        "giorni": giorni, "partite_saltate": saltate, "created_at": ts(RIFERIMENTO.date(), 0, 31),
                                        "updated_at": ts(RIFERIMENTO.date(), 0, 31)}
                                       for gid, anno, tipo, dal, giorni, saltate in sorted(storico, key=lambda r: (r[0], r[3]))]
        self.t["infortuni_storici"] = api + self.t["infortuni_storici"]

        # Le corrispondenze con le fonti esterne (l'agente non le vede: sono tabelle di servizio)
        avanzate = {(r["giocatore_id"], r["fonte"]) for r in self.t["statistiche_avanzate_giocatori"]}
        id_esterni = random.sample(range(10000, 400000), len(avanzate))
        for (gid, fonte), id_esterno in zip(sorted(avanzate), id_esterni):
            g = self.giocatori[gid]
            nome_esterno = f"{g['nome']} {g['cognome']}" if fonte == "espn" or random.random() < 0.5 else f"{g['nome'][0]}. {g['cognome']}"
            self.t["giocatori_fonti"].append({"giocatore_id": gid, "fonte": fonte, "id_esterno": id_esterno,
                                              "nome_esterno": nome_esterno, "affidabilita": 90 if random.random() < 0.7 else 75,
                                              "verificato": 0, "created_at": ts(RIFERIMENTO.date() - timedelta(days=1), 15),
                                              "updated_at": ts(RIFERIMENTO.date() - timedelta(days=1), 15)})
        for gid in sorted({r["giocatore_id"] for r in self.t["lega_giocatori"]}):
            g = self.giocatori[gid]
            self.t["giocatori_fonti"].append({"giocatore_id": gid, "fonte": "lega-serie-a",
                                              "id_esterno": f"serie-a::Football_Player::{LEGA.getrandbits(128):032x}",
                                              "nome_esterno": f"{g['nome']} {g['cognome']}",
                                              "affidabilita": 90 if LEGA.random() < 0.7 else 75, "verificato": 0,
                                              "created_at": ts(RIFERIMENTO.date(), 0, 20), "updated_at": ts(RIFERIMENTO.date(), 0, 20)})
        for squadra in self.t["squadre_reali"]:
            nomi_esterni = [squadra["nome"]] + ([squadra["nome"].split()[-1]] if random.random() < 0.6 else [])
            for nome in nomi_esterni:
                self.t["squadre_fonti"].append({"squadra_reale_id": squadra["id"], "fonte": "api-football",
                                                "id_esterno": 400 + squadra["id"], "nome_esterno": nome,
                                                "created_at": ts(RIFERIMENTO.date() - timedelta(days=1), 15),
                                                "updated_at": ts(RIFERIMENTO.date() - timedelta(days=1), 15)})
        self.t["richieste_api"] = [{"fonte": "api-football", "giorno": (RIFERIMENTO.date() - timedelta(days=1)).isoformat(),
                                    "conteggio": 95},
                                   {"fonte": "api-football", "giorno": RIFERIMENTO.date().isoformat(), "conteggio": 3}]

    def leghe(self):
        """Due leghe da 10 squadre (una sulla stagione attiva, una su quella prima) con rose da asta vere."""
        leghe = [(1, "Lega Demo", "La lega di esempio, sulla stagione in corso", len(ANNI), 1, "DEMO2026"),
                 (2, "Lega Demo Storica", "La stessa lega, la stagione scorsa", len(ANNI) - 1, 0, "DEMO2025")]
        nomi_squadre = ["I Fenomeni di Prova", "Demo United", "Segnaposto FC", "Real Esempio", "Prova Athletic",
                        "Dimostrazione Calcio", "Atletico Bozza", "Esempio Town", "Sporting Collaudo", "Ipotesi Calcio"]
        posti = {"P": 3, "D": 8, "C": 8, "A": 6}
        for lega_id, nome, descrizione, sid, attiva, codice in leghe:
            anno = ANNI[sid - 1]
            asta = date(anno, 8, 18)
            self.t["leghe"].append({"id": lega_id, "uuid": f"leg-demo-{lega_id:02d}", "nome": nome, "descrizione": descrizione,
                                    "creatore_id": 1, "numero_squadre": 10, "budget_iniziale": 500.0, "attiva": attiva,
                                    "pubblica": 0, "codice_invito": codice, "stagione_id": sid,
                                    "created_at": ts(date(anno, 7, 20)), "updated_at": ts(asta, 23)})
            stagione = {r["giocatore_id"]: r for r in self.t["giocatori_stagioni"] if r["stagione_id"] == sid}
            liberi = {c: [gid for gid in stagione if REPARTO_CLASSICO[self.giocatori[gid]["reparto"]] == c] for c in posti}
            for k, nome_squadra in enumerate(nomi_squadre, start=1):
                sfid = len(self.t["squadre_fantacalcio"]) + 1
                rosa = []
                for categoria, quanti in posti.items():
                    presi = campione_pesato(liberi[categoria], lambda x: stagione[x]["quotazione_iniziale"] ** 1.5,
                                            quanti + (random.random() < 0.3 if categoria != "P" else 0))
                    liberi[categoria] = [x for x in liberi[categoria] if x not in presi]
                    rosa += presi
                costi = {gid: max(1, round(stagione[gid]["quotazione_iniziale"] * random.uniform(0.8, 2.4))) for gid in rosa}
                spesa = sum(costi.values())
                if spesa > 495:                            # mai oltre il budget, con qualche credito da parte
                    costi = {gid: max(1, math.floor(c * 495 / spesa)) for gid, c in costi.items()}
                for gid in rosa:
                    self.t["rose"].append({"squadra_fantacalcio_id": sfid, "giocatore_id": gid, "costo_acquisto": float(costi[gid]),
                                           "data_acquisto": asta.isoformat(), "attivo": 1, "created_at": ts(asta, 22)})
                self.t["squadre_fantacalcio"].append({"id": sfid, "uuid": f"sqf-demo-{sfid:02d}", "nome": nome_squadra,
                                                      "utente_id": k, "lega_id": lega_id,
                                                      "budget_residuo": float(500 - sum(costi.values())),
                                                      "created_at": ts(date(anno, 7, 25)), "updated_at": ts(asta, 23)})


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for vecchio in OUT.glob("*.csv"):                      # anche le tabelle che l'export non ha più
        vecchio.unlink()
    sim = Simulazione()
    for sid, anno in enumerate(ANNI, start=1):
        sim.stagione(sid, anno)
    sim.anagrafiche()
    sim.leghe()
    sim.statistiche_lunghe_finali()
    strato_definitivo(sim)
    for nome in INTESTAZIONI:
        scrivi(nome, sim.t[nome], con_id=nome not in ("statistiche_lega_giocatori_stagione", "giocatori_nomi"))


def _prima(valori, ordine):
    """(valore, fonte) della prima fonte in ordine che ha il valore, (None, None) se nessuna."""
    for fonte in ordine:
        v = valori.get(fonte)
        if v is not None:
            return v, fonte
    return None, None


def strato_definitivo(sim):
    """Dalle tabelle per fonte della simulazione a quelle dell'export di fanta-backend: lo strato definitivo
    (statistiche_squadre_partita, le colonne delle statistiche in statistiche_giocatori_partita), partite_reali
    con calendario e risultato, la Lega sommata per stagione, l'anagrafica e i trasferimenti."""
    t = sim.t
    # squadre: fantacalcio.it (le vecchie colonne di partite_reali) più le altre fonti
    grezzo = defaultdict(dict)                       # (partita, squadra) -> fonte -> riga
    for p in t["partite_reali"]:
        for lato, squadra in (("casa", p["squadra_casa_id"]), ("trasferta", p["squadra_trasferta_id"])):
            if not p["completata"]:
                continue
            riga = {nuova: p.get(f"{vecchia}_{lato}") for vecchia, nuova in FANTACALCIO_SQUADRA.items()}
            if not riga.get("tocchi"):                 # il sito non ha tocchi, dribbling e duelli: NULL, non 0
                for c in ("tocchi", "possessi_persi", "dribbling_tentati", "dribbling_riusciti", "duelli_vinti"):
                    riga[c] = None
            grezzo[(p["id"], squadra)]["fantacalcio"] = riga
        for k in [k for k in p if k.endswith("_casa") or k.endswith("_trasferta") or k == "statistiche_da"]:
            if k not in ("gol_casa", "gol_trasferta"):
                del p[k]
    for r in t.pop("statistiche_avanzate_squadre") + t.pop("lega_squadre"):
        grezzo[(r["partita_id"], r["squadra_id"])][r["fonte"]] = r
    for (partita, squadra), perfonte in sorted(grezzo.items()):
        riga, fonti = {"partita_id": partita, "squadra_id": squadra}, {}
        for c in COLONNE_SQUADRA:
            riga[c], fonte = _prima({f: v.get(c) for f, v in perfonte.items()}, FONTI_SQUADRA_COLONNA.get(c, FONTI_SQUADRA))
            if fonte:
                fonti[c] = fonte
        riga["fonti"] = json.dumps(fonti, separators=(",", ":"))
        t["statistiche_squadre_partita"].append(riga)

    # giocatori: le statistiche delle fonti accanto ai voti, i minuti dalla Lega se li ha
    grezzo = defaultdict(dict)
    for r in t.pop("statistiche_avanzate_giocatori") + t.pop("lega_giocatori"):
        grezzo[(r["partita_id"], r["giocatore_id"])][r["fonte"]] = r
    t.pop("v_statistiche_giocatore_partita", None)
    for r in t.pop("statistiche_partite"):
        perfonte = grezzo.get((r["partita_id"], r["giocatore_id"]), {})
        for c in COLONNE_GIOCATORE:
            r[c], _ = _prima({f: v.get(c) for f, v in perfonte.items()}, FONTI_GIOCATORE_COLONNA.get(c, FONTI_GIOCATORE))
        minuti = {f: v.get("minuti") for f, v in perfonte.items()}
        minuti["fantacalcio"] = r["minuti_giocati"]
        r["minuti_giocati"], _ = _prima(minuti, FONTI_MINUTI)
        t["statistiche_giocatori_partita"].append(r)

    # la Lega per stagione, come la vista statistiche_lega_giocatori_stagione
    somme = defaultdict(lambda: [0.0, 0])
    for r in t.pop("statistiche_lega_giocatori"):
        chiave = (r["stagione_id"], r["giocatore_id"], r["statistica"])
        somme[chiave][0] += float(r["valore"])
        somme[chiave][1] += 1
    t["statistiche_lega_giocatori_stagione"] = [{"stagione_id": s, "giocatore_id": g, "statistica": st, "totale": round(v, 4),
                                                  "partite": n} for (s, g, st), (v, n) in sorted(somme.items())]
    # I nomi delle fonti, come la vista giocatori_nomi: quello di fantacalcio.it e quelli esterni
    nomi = {}
    for r in t["giocatori_fonti"]:
        nomi.setdefault(r["giocatore_id"], set()).add(r["nome_esterno"])
    t["giocatori_nomi"] = [{"giocatore_id": gid, "nome": nome} for gid in sorted(nomi) for nome in sorted(nomi[gid])]
    for tabella in ("giocatori_fonti", "squadre_fonti", "partite_fonti", "richieste_api"):
        t.pop(tabella, None)
    for squadra in t["squadre_reali"]:
        squadra.pop("transfermarkt_id", None)
    for r in t["squadre_stagioni"]:
        r.setdefault("penalizzazione", 0)
    anagrafica_e_trasferimenti(sim)


def anagrafica_e_trasferimenti(sim):
    """Transfermarkt nella demo: nascita, nazionalità, piede, altezza e valore di mercato dei giocatori, e un
    trasferimento a ogni cambio di squadra dello storico. Un generatore a parte: non cambia gli altri valori."""
    rng = random.Random(SEED + 2)
    quotazione = {}
    for r in sim.t["giocatori_stagioni"]:
        if r["stagione_id"] == len(ANNI) or r["giocatore_id"] not in quotazione:
            quotazione[r["giocatore_id"]] = r["quotazione_attuale"] or r["quotazione_iniziale"] or 1
    for g in sim.t["giocatori"]:
        reparto = sim.giocatori[g["id"]]["reparto"]
        eta = rng.randint(18, 35)
        nascita = date(RIFERIMENTO.year - eta, rng.randint(1, 12), rng.randint(1, 28))
        altezza = round(rng.gauss({"portiere": 190, "difesa": 185, "centrocampo": 178, "attacco": 180}[reparto], 5))
        valore = quotazione.get(g["id"], 1) * rng.uniform(0.6, 1.4) * 1_000_000 * (1.3 if eta < 25 else 0.8 if eta > 30 else 1)
        g.update({"data_nascita": nascita.isoformat(),
                  "nazionalita": rng.choices([n for n, _ in NAZIONALITA], weights=[w for _, w in NAZIONALITA])[0],
                  "piede": rng.choices(["destro", "sinistro", "entrambi"], weights=[70, 25, 5])[0],
                  "altezza_cm": altezza, "valore_mercato": int(round(valore, -5))})
    nomi_squadre = {s["id"]: s["nome"] for s in sim.t["squadre_reali"]}
    valori = {g["id"]: g["valore_mercato"] for g in sim.t["giocatori"]}
    periodi = defaultdict(list)
    for r in sim.t["giocatori_squadre_storiche"]:
        periodi[r["giocatore_id"]].append(r)
    for gid in sorted(periodi):
        storia = sorted(periodi[gid], key=lambda r: (r["stagione_id"], r["giornata_inizio"]))
        for prima, dopo in zip(storia, storia[1:]):
            if prima["squadra_reale_id"] == dopo["squadra_reale_id"]:
                continue
            anno = ANNI[dopo["stagione_id"] - 1]
            quando = date(anno + 1, 1, 20) if dopo["giornata_inizio"] > 1 else date(anno, 8, rng.randint(1, 28))
            tipo = dopo["tipo_acquisizione"]
            costo = ("prestito" if tipo == "PRESTITO" else "svincolato" if tipo == "PARAMETRO_ZERO"
                     else "fine prestito" if tipo == "PRESTITO_FINE" else f"{valori.get(gid, 1_000_000) * rng.uniform(0.6, 1.2) / 1e6:.1f} mln €".replace(".", ","))
            sim.t["trasferimenti"].append({
                "giocatore_id": gid, "data": quando.isoformat(), "stagione_label": label(anno, breve=True),
                "da_squadra": nomi_squadre.get(prima["squadra_reale_id"]), "a_squadra": nomi_squadre.get(dopo["squadra_reale_id"]),
                "da_squadra_id": prima["squadra_reale_id"], "a_squadra_id": dopo["squadra_reale_id"], "costo": costo,
                "valore_mercato": valori.get(gid), "fonte": "transfermarkt", "created_at": ts(RIFERIMENTO.date(), 1)})

if __name__ == "__main__":
    print("Genero il dataset demo in", OUT)
    main()
