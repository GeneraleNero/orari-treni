#!/usr/bin/env python3
"""Scarica gli orari ufficiali dal Punto di accesso nazionale. Uso: scarica.py <cartella>"""
import gzip, os, re, shutil, sys, time, urllib.request

BASE = 'https://www.cciss.it/nap/mmtis/public'
# Nome, scheda del catalogo (se nota) e numero del file al 24 dicembre 2026.
FONTI = [('trenitalia', 1077621, 1080596), ('italo', 1813935, 1814124), ('trenord', None, 131494)]


def apri(url):
    for prova in range(4):
        try:
            r = urllib.request.Request(url, headers={'User-Agent': 'orari-treni/1.0'})
            return urllib.request.urlopen(r, timeout=90)
        except OSError as e:
            if prova == 3:
                raise
            print('riprovo', url, e, flush=True)
            time.sleep(20 * (prova + 1))


def main(cartella):
    os.makedirs(cartella, exist_ok=True)
    for nome, scheda, numero in FONTI:
        if scheda:  # il numero del file potrebbe cambiare: vale quello della scheda
            try:
                trovati = set(re.findall(r'Asset/(\d+)/checkedResource', apri(f'{BASE}/catalog/Dataset/{scheda}').read().decode()))
                if len(trovati) == 1:
                    numero = trovati.pop()
            except OSError as e:
                print('scheda non letta', nome, e)
        destino = f'{cartella}/{nome}.xml.gz'
        with apri(f'{BASE}/api/v1/download/blob/Asset/{numero}/checkedResource') as r, open(destino, 'wb') as f:
            shutil.copyfileobj(r, f)
        with gzip.open(destino) as f:  # un file interrotto o non valido si scopre qui
            while f.read(1 << 20):
                pass
        print(nome, numero, os.path.getsize(destino), 'byte')


if __name__ == '__main__':
    main(sys.argv[1])
