"""Conector con Muse (cerebro de la programación).

Desk no conoce todavía la API de Muse. Este adaptador queda listo para cuando se configuren en Railway:
  MUSE_API_URL  — dirección base de la API de Muse
  MUSE_API_KEY  — clave (solo en Railway; nunca se muestra ni se registra)
Formato esperado de GET {MUSE_API_URL}/best-slots?brand=<medio>:
  {"overall": {"HH:MM": puntuación}, "by_section": {"SECCIÓN": {"HH:MM": puntuación}}, "samples": n}
(1 = rendimiento normal; 2 = el doble). Si Muse no está configurado o falla, Desk usa sus propias cifras de Meta.
Después de publicar, results() envía a POST {MUSE_API_URL}/results el rendimiento de cada pieza.
"""
import os
import time

import requests

_cache = {}


def configured():
    return bool(os.getenv('MUSE_API_URL', '').strip())


def _headers():
    key = os.getenv('MUSE_API_KEY', '').strip()
    return {'Authorization': 'Bearer ' + key} if key else {}


def best_slots(brand=''):
    if not configured():
        return None
    hit = _cache.get(brand)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:
        r = requests.get(os.getenv('MUSE_API_URL').rstrip('/') + '/best-slots', params={'brand': brand or 'infolinense'},
                         headers=_headers(), timeout=10)
        data = r.json() if r.ok else None
    except (requests.RequestException, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get('overall'), dict):
        return None
    data.setdefault('by_section', {})
    data.setdefault('samples', 1)
    _cache[brand] = (time.time(), data)
    return data


def results(rows):
    """Comparte con Muse el rendimiento de lo publicado (hora, sección, formato, titular y cifras)."""
    if not configured() or not rows:
        return False
    try:
        r = requests.post(os.getenv('MUSE_API_URL').rstrip('/') + '/results', json={'items': rows}, headers=_headers(), timeout=15)
        return r.ok
    except requests.RequestException:
        return False


def status():
    return {'configured': configured()}
