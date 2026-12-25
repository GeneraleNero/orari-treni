# Orari dei treni

Ogni notte questo progetto scarica gli orari ferroviari pubblicati sul Punto di accesso nazionale italiano, li converte in un file leggero e lo pubblica tra le [versioni](../../releases/tag/orari).

- `scarica.py`: scarica i file NeTEx di Trenitalia, Italo e Trenord.
- `orari.py`: li converte in `orari.json.gz` e ferma tutto se i dati sembrano incompleti.
- `stato.json`: data, impronta e numero di treni dell'ultima pubblicazione.

Solo orari programmati: niente ritardi né cancellazioni. Verifica sempre sui canali ufficiali prima di partire.

Fonte: [Punto di accesso nazionale (CCISS)](https://www.cciss.it/nap/mmtis/public/), Ministero delle Infrastrutture e dei Trasporti. I dati appartengono a chi li pubblica. Progetto indipendente, non collegato alle compagnie ferroviarie.
