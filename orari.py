#!/usr/bin/env python3
"""Trasforma gli orari ufficiali NeTEx (portale CCISS) nel file usato dall'app.

Uso: python3 -I orari.py <cartella con trenitalia/italo/trenord.xml.gz> <cartella di uscita> [stato.json precedente]
Scrive orari.json.gz e stato.json solo se i dati superano i controlli e sono cambiati.
FORZA=1 accetta anche un forte calo dei treni.
"""
import collections, datetime, gzip, hashlib, json, math, os, re, sys
import xml.etree.ElementTree as E
from concurrent.futures import ProcessPoolExecutor

N = '{http://www.netex.org.uk/netex}'
GIORNO = datetime.timedelta(days=1)


def minuti(t):
    h, m = t.split(':')[:2]
    return int(h) * 60 + int(m)


def leggi(percorso):
    """Fermate, linee e corse (fermate con orari in minuti, giorni di servizio)."""
    fermate, punti, linee, giorni, periodi, assegna, percorsi, corse = {}, {}, {}, {}, {}, {}, {}, []
    data = None
    testo = lambda e, p: (e.findtext(p) or '').strip()
    rif = lambda e, p: (e.find(p).get('ref') if e.find(p) is not None else None)
    for _, e in E.iterparse(gzip.open(percorso)):
        t = e.tag[len(N):] if e.tag.startswith(N) else ''
        if t == 'PublicationTimestamp':
            data = e.text[:10]
        elif t == 'ScheduledStopPoint':
            punti[e.get('id')] = (testo(e, N + 'PublicCode'), testo(e, N + 'Name'),
                                  float(testo(e, f'{N}Location/{N}Latitude')), float(testo(e, f'{N}Location/{N}Longitude')))
        elif t == 'Line':
            linee[e.get('id')] = (testo(e, N + 'ShortName'), testo(e, N + 'TransportMode'), testo(e, N + 'PublicCode'))
        elif t == 'UicOperatingPeriod':
            periodi[e.get('id')] = (testo(e, N + 'FromDate')[:10], testo(e, N + 'ValidDayBits'))
        elif t == 'DayTypeAssignment':
            assegna.setdefault(rif(e, N + 'DayTypeRef'), []).append(rif(e, N + 'OperatingPeriodRef'))
        elif t == 'ServiceJourneyPattern':
            percorsi[e.get('id')] = (rif(e, f'{N}RouteView/{N}LineRef'), {
                p.get('id'): (rif(p, N + 'ScheduledStopPointRef'), testo(p, N + 'ForBoarding') != 'false',
                              testo(p, N + 'ForAlighting') != 'false', int(p.get('order') or 0))
                for p in e.iter(N + 'StopPointInJourneyPattern')})
        elif t == 'ServiceJourney':
            corse.append((testo(e, N + 'Name'), rif(e, N + 'ServiceJourneyPatternRef'),
                          [d.get('ref') for d in e.iter(N + 'DayTypeRef')],
                          [(rif(p, N + 'StopPointInJourneyPatternRef'), testo(p, N + 'ArrivalTime'), testo(p, N + 'DepartureTime'))
                           for p in e.iter(N + 'TimetabledPassingTime')]))
        else:
            continue
        e.clear()
    esito = []
    for nome, perc, tipi, passaggi in corse:
        linea, pp = percorsi[perc]
        date = set()
        for d in tipi:
            for o in assegna.get(d, []):
                inizio, bit = periodi[o]
                g0 = datetime.date.fromisoformat(inizio)
                date.update((g0 + GIORNO * i).toordinal() for i, b in enumerate(bit) if b == '1')
        # In alcuni file le fermate sono in ordine alfabetico, non di percorso.
        if all(x[0] in pp for x in passaggi):
            passaggi.sort(key=lambda x: pp[x[0]][3])
        giri, prima = [], -1
        for pid, arr, par in passaggi:
            if pid in pp:
                punto, sale, scende, _ = pp[pid]
            else:  # Trenord cita punti assenti dal percorso: il codice della fermata è nel nome
                radice, resto = pid.rsplit(':', 1)
                punto = radice.replace('StopPointInJourneyPattern', 'ScheduledStopPoint') + ':' + resto.split('_')[1]
                sale = scende = True
            a, p = minuti(arr or par), minuti(par or arr)
            while a < prima:
                a += 1440
            while p < a:
                p += 1440
            prima = p
            giri.append((punto, a, p, sale, scende))
        if len(giri) > 1 and date:
            esito.append((nome, linea, giri, date))
    return data, punti, linee, esito


def metri(a, b):
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


def parole(s):
    return set(re.sub(r'[^a-z]+', ' ', s.lower().replace('c.le', 'centrale')).split())


def unisci(gruppo):
    """Fonde i pezzi di una corsa; agli estremi di un pezzo la sosta non è attendibile."""
    f = {}
    for pezzo in gruppo:
        for i, (k, a, p, fl, cod) in enumerate(pezzo):
            v = f.setdefault(k, [None, None, cod])
            # I pezzi sono dal più corto al più lungo: vale l'ultimo.
            if i:
                v[0] = a
            if i < len(pezzo) - 1:
                v[1] = p
    r = []
    for k, (arr, par, cod) in f.items():
        a, p = (par if arr is None else arr), (arr if par is None else par)
        r.append((k, a, max(a, p), 0, cod))
    r.sort(key=lambda x: x[1])
    regolare = all(x[2] <= y[1] for x, y in zip(r, r[1:])) and r[-1][1] - r[0][2] < 900
    return tuple(r) if regolare else gruppo[-1]


# Treni al giorno sotto i quali una fonte è di sicuro incompleta.
MINIMI = {'trenitalia': 3000, 'italo': 50, 'trenord': 800}


def controlla(prima, adesso, base, oggi):
    """Perché non pubblicare: un testo, oppure None se va tutto bene."""
    if base >= oggi:
        # Un file appena uscito può partire da domani: i treni di oggi sparirebbero.
        eta = (oggi - datetime.date.fromisoformat(prima['creato'][:10])).days if prima else 0
        if eta > 10:
            raise SystemExit(f'ERRORE: orari fermi da {eta} giorni')
        return f'gli orari nuovi partono dal {base}: si aspetta il giorno dopo'
    for n, minimo in MINIMI.items():
        ora, era = adesso[n], (prima or {}).get('treni', {}).get(n, 0)
        if ora < minimo or (ora < era * .65 and os.environ.get('FORZA') != '1'):
            raise SystemExit(f'ERRORE: {n} ha {ora} treni al giorno, prima {era}: non pubblico')
    return None


def main(cartella, uscita, precedente=None):
    nomi = ['trenitalia', 'italo', 'trenord']
    with ProcessPoolExecutor(3) as p:
        letti = dict(zip(nomi, p.map(leggi, [f'{cartella}/{n}.xml.gz' for n in nomi])))
    base = max(datetime.date.fromisoformat(min(datetime.date.fromordinal(min(c[3])).isoformat() for c in letti[n][3])) for n in nomi)
    # Finora solo le date coperte da Trenitalia: le altre fonti da sole trarrebbero in inganno.
    fine = datetime.date.fromordinal(max(max(c[3]) for c in letti['trenitalia'][3]))
    b0, quanti = base.toordinal(), (fine - base).days + 1
    stazioni, codice = {}, {}
    for n in nomi:
        for pid, (cod, nome, la, lo) in letti[n][1].items():
            nome = re.sub(r'\s*\(.*?\)', '', nome)
            if n == 'trenitalia':
                k = cod[4:] if re.fullmatch(r'83\d{7}', cod) else cod
            elif n == 'trenord':
                k = cod.split('_S')[-1]
            else:
                vicine = sorted((metri((la, lo), s[1:3]), q) for q, s in stazioni.items() if abs(s[1] - la) < .02 and abs(s[2] - lo) < .02)
                scelte = [q for m, q in vicine if m < 1500 and len(parole(nome) & parole(stazioni[q][0])) >= min(2, len(parole(nome)))]
                scelte = scelte or [q for m, q in vicine if m < 400]
                if cod == 'TRX':  # la fonte dà a Treviso Centrale le coordinate della fermata degli autobus
                    scelte = [q for q, s in stazioni.items() if s[0].upper() == 'TREVISO CENTRALE'
                              or s[0].upper() == 'TREVISO C.LE']
                k = scelte[0] if scelte else 'NTV' + cod
            stazioni.setdefault(k, (nome, la, lo))
            codice[n, pid] = k
    viste, corse = {}, []
    for n in nomi:
        _, punti, linee, elenco = letti[n]
        for nome, linea, giri, date in elenco:
            breve, modo, pub = linee[linea]
            if modo != 'rail':
                continue
            f = []
            for punto, a, p, sale, scende in giri:
                k = codice[n, punto]
                if not f or f[-1][0] != k:
                    f.append((k, a, p, (0 if sale else 1) | (0 if scende else 2), punti[punto][0] if n == 'italo' else ''))
            pezzi = [(nome if n == 'trenitalia' else '', breve, f)]
            if n == 'italo':
                # «8988_9961» sono due treni uniti nella stazione dove la sosta è più lunga.
                numeri = [x for x in pub.split('_') if re.fullmatch(r'\d{4}', x)]
                pezzi = [(numeri[0], 'Italo', f)]
                if len(numeri) == 2 and len(f) > 2:
                    t = max(range(1, len(f) - 1), key=lambda i: f[i][2] - f[i][1])
                    pezzi = [(numeri[0], 'Italo', f[:t + 1]), (numeri[1], 'Italo', f[t:])]
                # 1xxx e fermate senza stazione: autobus, non treni
                pezzi = [x for x in pezzi if x[0][0] != '1' and not any(y[0].startswith('NTV') for y in x[2])]
            bit = 0
            for g in date:
                if 0 <= g - b0 < quanti:
                    bit |= 1 << (g - b0)
            for numero, sigla, f in pezzi:
                if bit and len(f) > 1:
                    ch = (n, numero, sigla, tuple(f))
                    viste[ch] = viste.get(ch, 0) | bit
    # La fonte di Italo ripete la stessa corsa anche a pezzi: per numero e giorno se ne fa una sola.
    pezzi = collections.defaultdict(list)
    for ch in [c for c in viste if c[0] == 'italo']:
        bit = viste.pop(ch)
        for g in range(quanti):
            if bit >> g & 1:
                pezzi[ch[1], g].append(ch[3])
    fatte = {}
    for (numero, g), gruppo in pezzi.items():
        gruppo = tuple(sorted(gruppo, key=len))
        if gruppo not in fatte:
            fatte[gruppo] = unisci(gruppo)
        ch = ('italo', numero, 'Italo', fatte[gruppo])
        viste[ch] = viste.get(ch, 0) | 1 << g
    # Trenord e Trenitalia pubblicano entrambe alcuni treni: si tiene quello con il numero.
    estremi = collections.defaultdict(int)
    for (n, _, _, f), bit in viste.items():
        if n == 'trenitalia':
            estremi[f[0][0], f[0][2], f[-1][0], f[-1][1]] |= bit
    idx, cal, peso = {}, {}, collections.Counter()
    doppie = 0
    for (n, numero, breve, f), bit in viste.items():
        if n == 'trenord':
            d = bit & estremi[f[0][0], f[0][2], f[-1][0], f[-1][1]]
            doppie += bin(d).count('1')
            bit &= ~d
            if not bit:
                continue
        r = [nomi.index(n), numero, breve, cal.setdefault(bit, len(cal)), [], [], [], [x[4] for x in f] if n == 'italo' else 0]
        prima = 0
        for k, a, p, fl, _ in f:
            r[4].append(idx.setdefault(k, len(idx)))
            r[5] += [a - prima, p - a]
            r[6].append(fl)
            prima = p
            # Per l'ordine nella ricerca contano di più i treni a lunga percorrenza.
            peso[k] += bin(bit).count('1') * (15 if breve in ('FR', 'FA', 'FB', 'IC', 'ICN', 'EC', 'EN', 'Italo') else 1)
        if not any(r[6]):
            r[6] = 0
        corse.append(r)
    adesso = datetime.datetime.now(datetime.timezone.utc)
    oggi = adesso.date()
    bit = list(cal)
    treni = {n: 0 for n in nomi}
    for c in corse:
        treni[nomi[c[0]]] += sum(bit[c[3]] >> g & 1 for g in range((oggi - base).days, (oggi - base).days + 14) if g >= 0)
    treni = {n: t // 14 for n, t in treni.items()}
    prima = json.load(open(precedente)) if precedente and os.path.exists(precedente) else None
    motivo = controlla(prima, treni, base, oggi)
    dati = {
        'versione': 1, 'base': base.isoformat(), 'giorni': quanti,
        'fonti': {n: letti[n][0] for n in nomi},
        'stazioni': [[k, stazioni[k][0], round(stazioni[k][1], 5), round(stazioni[k][2], 5), peso[k]] for k in idx],
        'calendari': [format(b, 'x') for b in cal], 'corse': corse,
    }
    j = json.dumps(dati, ensure_ascii=False, separators=(',', ':')).encode()
    print(base, fine, len(idx), 'stazioni', len(corse), 'corse', len(cal), 'calendari', len(j), 'byte')
    print('treni al giorno', treni, 'pubblicati', dati['fonti'])
    impronta = hashlib.sha256(j).hexdigest()
    if not motivo and prima and prima['impronta'] == impronta:
        motivo = 'nessuna novità'
    if motivo:
        print('Non pubblico:', motivo)
        return
    os.makedirs(uscita, exist_ok=True)
    with gzip.GzipFile(f'{uscita}/orari.json.gz', 'wb', 9, mtime=0) as f:
        f.write(j)
    with open(f'{uscita}/orari.json.gz', 'rb') as f:
        compresso = f.read()
    stato = {
        'versione': 1, 'creato': adesso.strftime('%Y-%m-%dT%H:%M:%SZ'), 'impronta': impronta,
        'sha256': hashlib.sha256(compresso).hexdigest(), 'byte': len(compresso),
        'fino': fine.isoformat(), 'fonti': dati['fonti'], 'treni': treni,
    }
    with open(f'{uscita}/stato.json', 'w') as f:
        json.dump(stato, f, indent=1)
        f.write('\n')


if __name__ == '__main__':
    main(*sys.argv[1:4])
