#!/usr/bin/env python3
"""
Bot data Pantau Genangan Pulau Jawa.

Mengambil scene Copernicus GFM (Sentinel-1) dari STAC EODC, lalu menghitung
ulang status per kecamatan dan klaster genangan memakai batas wilayah yang
sudah ada di image. Semua data ditulis ke folder assets di dalam container.

Prinsip:
- Satu kecamatan diproses dalam jendela kecil (bbox kecamatan), jadi memori
  tetap kecil walau VPS-nya pas-pasan.
- Scene terbaru yang punya amatan sah untuk kecamatan itu yang dipakai,
  sesuai klaim aplikasi "status mengikuti scene terakhir yang mengamati".
- Hasil ditulis atomik (file sementara + rename) supaya nginx tidak pernah
  menyajikan JSON setengah jadi.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests
import rasterio
from rasterio.features import shapes, rasterize
from rasterio.warp import transform_bounds, transform_geom
from rasterio.windows import from_bounds, Window
from scipy import ndimage
from shapely.geometry import shape, Point
from shapely.strtree import STRtree

STAC_SEARCH = os.environ.get("STAC_SEARCH", "https://stac.eodc.eu/api/v1/search")
DATA_DIR = Path(os.environ.get("DATA_DIR", "/srv/pantau/assets"))
WINDOW_DAYS = int(os.environ.get("WINDOW_DAYS", "14"))
MIN_COVERAGE = float(os.environ.get("MIN_COVERAGE", "0.30"))
MAX_COVERAGE_DAYS = 3.0
NOT_DETECTED_COVERAGE = float(os.environ.get("NOT_DETECTED_COVERAGE", "0.50"))
MIN_KANDIDAT_PX = int(os.environ.get("MIN_KANDIDAT_PX", "3"))
MIN_LIKELIHOOD = float(os.environ.get("MIN_LIKELIHOOD", "50"))
PIXEL_HA = float(os.environ.get("PIXEL_HA", "0.04"))
PROVINCES = [p for p in os.environ.get("REFRESH_PROVINCES", "").split(",") if p]
MAX_SECONDS = int(os.environ.get("REFRESH_MAX_SECONDS", "0"))
SCENE_LIMIT = int(os.environ.get("SCENE_LIMIT", "40"))

ENV = rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="2")


def log(msg: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
    print(f"[refresh {stamp}] {msg}", flush=True)


def read_json(path: Path):
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def write_json_atomic(path: Path, payload) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(path)


def bbox_of(geom) -> tuple[float, float, float, float]:
    return shape(geom).bounds


def stac_scenes(bbox, start: datetime, end: datetime):
    body = {
        "limit": SCENE_LIMIT,
        "collections": ["GFM"],
        "bbox": [round(v, 4) for v in bbox],
        "datetime": f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}",
    }
    resp = requests.post(STAC_SEARCH, json=body, timeout=90)
    resp.raise_for_status()
    items = resp.json().get("features", [])
    items.sort(key=lambda i: i["properties"]["datetime"], reverse=True)
    return items


class SceneCache:
    """Menyimpan dataset COG yang sudah dibuka selama satu siklus."""

    def __init__(self):
        self._open = {}

    def get(self, item, key):
        cache_key = (item["id"], key)
        if cache_key not in self._open:
            href = item["assets"][key]["href"]
            self._open[cache_key] = rasterio.open("/vsicurl/" + href)
        return self._open[cache_key]

    def close(self):
        for ds in self._open.values():
            try:
                ds.close()
            except Exception:
                pass
        self._open.clear()


def window_for(ds, bbox):
    native = transform_bounds("EPSG:4326", ds.crs, *bbox)
    win = from_bounds(*native, transform=ds.transform).round_offsets().round_lengths()
    try:
        win = win.intersection(Window(0, 0, ds.width, ds.height))
    except Exception:
        return None
    if win.width < 1 or win.height < 1:
        return None
    return win


def poly_mask(geom, win, transform, ds_crs):
    """Rasterisasi poligon kecamatan (derajat) ke grid jendela scene."""
    projected = transform_geom("EPSG:4326", ds_crs, geom)
    mask = rasterize(
        [(projected, 1)],
        out_shape=(int(win.height), int(win.width)),
        transform=transform,
        fill=0,
        all_touched=True,
    )
    return mask.astype(bool)


def choose_scene(kec_geom, scenes, cache):
    """Scene terbaru yang benar-benar mengamati kecamatan ini.

    Mengembalikan (hasil, galat). `galat` menghitung scene yang sebenarnya
    beririsan tetapi gagal dibaca, supaya kegagalan jaringan tidak disamarkan
    menjadi "wilayah ini tidak diamati satelit".
    """
    bbox = bbox_of(kec_geom)
    errors = 0
    for item in scenes:
        ib = item["bbox"]
        if ib[0] > bbox[2] or ib[2] < bbox[0] or ib[1] > bbox[3] or ib[3] < bbox[1]:
            continue
        try:
            ds = cache.get(item, "ensemble_flood_extent")
        except Exception:
            errors += 1
            continue
        win = window_for(ds, bbox)
        if win is None:
            continue
        try:
            arr = ds.read(1, window=win)
        except Exception:
            errors += 1
            continue
        mask = poly_mask(kec_geom, win, ds.window_transform(win), ds.crs)
        if mask.sum() == 0:
            continue
        valid = (arr != ds.nodata) & mask
        coverage = valid.sum() / mask.sum()
        if coverage >= MIN_COVERAGE:
            return (item, ds, win, arr, mask, coverage), errors
    return None, errors


def scene_age_days(iso_dt: str) -> float:
    teks = str(iso_dt).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(teks)
    except ValueError:
        dt = datetime.strptime(str(iso_dt)[:19], "%Y-%m-%dT%H:%M:%S")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - dt).total_seconds() / 86400, 1)


def flooded_clusters(item, ds, win, arr, cache, mask=None):
    # Batasi ke poligon kecamatan: tanpa mask, blob milik kecamatan tetangga
    # di sudut bbox ikut tercatat sebagai klaster kecamatan ini.
    flooded = (arr == 1) if mask is None else ((arr == 1) & mask)
    if not flooded.any():
        return [], np.array([]), None
    labels, _n = ndimage.label(flooded, structure=np.ones((3, 3)))
    try:
        lik_ds = cache.get(item, "ensemble_likelihood")
        lik = lik_ds.read(1, window=win)
    except Exception:
        lik = None
    out = []
    transform = ds.window_transform(win)
    for geom, val in shapes(labels.astype("int32"), mask=labels > 0, transform=transform, connectivity=8):
        lab = int(val)
        sel = labels == lab
        px = int(sel.sum())
        median = None
        if lik is not None:
            vals = lik[sel]
            vals = vals[vals != 255]
            if vals.size:
                median = float(np.median(vals))
        geo = transform_geom(ds.crs, "EPSG:4326", geom)
        out.append({"geometry": geo, "piksel": px, "likelihood_median": median})
    return out, labels, lik


def desa_lookup(kabupaten: str, province_slug: str):
    """Ambil batas desa untuk kabupaten tertentu, kalau file tersedia."""
    path = DATA_DIR / f"desa-{province_slug}-{kabupaten.lower().replace(' ', '-')}.json"
    if not path.exists():
        return None, None, None
    doc = read_json(path)
    geoms, names = [], []
    for f in doc["features"]:
        try:
            geoms.append(shape(f["geometry"]))
            names.append(f["properties"].get("desa"))
        except Exception:
            continue
    if not geoms:
        return None, None, None
    return geoms, names, STRtree(geoms)


def desa_for_point(tree, names, lon, lat):
    if tree is None:
        return None
    idx = tree.query(Point(lon, lat))
    if len(idx) == 0:
        return None
    return names[int(idx[0])]


def tambah_status(counts, status):
    """Hitung status apa pun tanpa KeyError bila nilainya tak dikenal."""
    kunci = status if status in counts else "Belum teramati"
    counts[kunci] += 1


def status_for(px, median, age_days, coverage):
    if px <= 0:
        return (
            "Tidak terdeteksi satelit"
            if coverage >= NOT_DETECTED_COVERAGE
            else "Belum teramati"
        )
    weak = (
        px < MIN_KANDIDAT_PX
        or median is None
        or median < MIN_LIKELIHOOD
        or age_days > MAX_COVERAGE_DAYS
    )
    return "Sinyal lemah satelit" if weak else "Kandidat genangan satelit"


def refresh_province(prov_feature, scenes, cache, deadline=None):
    prop = prov_feature["properties"]
    slug = prop["slug"]
    name = prop["provinsi"]
    kec_path = DATA_DIR / f"kec-{slug}.json"
    if not kec_path.exists():
        log(f"{name}: kecamatan tidak ada, lewati")
        return None
    kec_doc = read_json(kec_path)

    gen_features = []
    counts = {s: 0 for s in (
        "Kandidat genangan satelit",
        "Sinyal lemah satelit",
        "Tidak terdeteksi satelit",
        "Belum teramati",
    )}
    total_ha = 0.0
    total_px = 0
    cluster_total = 0
    cluster_kandidat = 0
    cluster_lemah = 0
    desa_cache = {}
    touched = 0
    gagal_baca = 0
    diproses = 0
    # kecamatan yang barisnya benar-benar ditulis ulang siklus ini; klaster
    # lama hanya dipertahankan untuk kecamatan yang TIDAK ada di sini
    ditulis_keys = set()
    parsial = False
    scenes_used = set()
    started = time.time()

    for feat in kec_doc["features"]:
        p = feat["properties"]
        if deadline and time.time() > deadline:
            # lewati sisa kecamatan tanpa mengubah nilainya; datanya tetap
            # baris lama supaya tabel provinsi tetap utuh dan konsisten.
            parsial = True
            tambah_status(counts, p.get("status_banjir"))
            total_ha += float(p.get("luas_tergenang_ha") or 0)
            total_px += int(p.get("piksel_banjir") or 0)
            if p.get("scene_banjir"):
                scenes_used.add(p["scene_banjir"])
            continue

        geom = feat["geometry"]
        picked, errors = choose_scene(geom, scenes, cache)
        touched += 1

        if not picked:
            if errors:
                # gagal membaca, bukan berarti tidak diamati: pertahankan hasil
                # terakhir (termasuk bila pikselnya 0) dan tandai basi.
                gagal_baca += 1
                p["basi"] = True
                p["catatan"] = "scene gagal dibaca pada run ini"
                tambah_status(counts, p.get("status_banjir"))
                total_ha += float(p.get("luas_tergenang_ha") or 0)
                total_px += int(p.get("piksel_banjir") or 0)
                if p.get("scene_banjir"):
                    scenes_used.add(p["scene_banjir"])
                continue
            p.update({
                "status_banjir": "Belum teramati",
                "luas_tergenang_ha": 0,
                "piksel_banjir": 0,
                "likelihood_median": None,
                "cakupan_pct": 0,
                "scene_banjir": None,
                "umur_scene_hari": None,
            })
            p.pop("basi", None)
            p.pop("catatan", None)
            # baris ini ditulis ulang jadi 0 ha, jadi klaster lamanya harus
            # dibuang; jangan sampai poligon lama tertinggal di peta.
            ditulis_keys.add((p.get("kecamatan"), p.get("kabupaten")))
            counts["Belum teramati"] += 1
        else:
            diproses += 1
            ditulis_keys.add((p.get("kecamatan"), p.get("kabupaten")))
            item, ds, win, arr, mask, coverage = picked
            iso = item["properties"]["datetime"]
            age = scene_age_days(iso)
            flooded = (arr == 1) & mask
            px = int(flooded.sum())
            median = None
            if px:
                try:
                    lik = cache.get(item, "ensemble_likelihood").read(1, window=win)
                    vals = lik[flooded]
                    vals = vals[vals != 255]
                    if vals.size:
                        median = float(np.median(vals))
                except Exception:
                    pass
            status = status_for(px, median, age, coverage)
            counts[status] += 1
            total_ha += px * PIXEL_HA
            total_px += px
            scenes_used.add(iso)
            p.update({
                "status_banjir": status,
                "luas_tergenang_ha": round(px * PIXEL_HA, 2),
                "piksel_banjir": px,
                "likelihood_median": None if median is None else int(round(median)),
                "cakupan_pct": round(coverage * 100, 1),
                "scene_banjir": iso,
                "umur_scene_hari": age,
            })
            p.pop("basi", None)
            p.pop("catatan", None)

            clusters, _, _ = flooded_clusters(item, ds, win, arr, cache, mask)
            kab = p.get("kabupaten")
            tree, names = None, None
            if kab:
                if kab not in desa_cache:
                    _g, dnames, dtree = desa_lookup(kab, slug)
                    desa_cache[kab] = (dtree, dnames)
                tree, names = desa_cache[kab]
            for cl in clusters:
                px_c = cl["piksel"]
                if px_c <= 0:
                    continue
                gshape = shape(cl["geometry"])
                centroid = gshape.centroid
                dname = desa_for_point(tree, names, centroid.x, centroid.y)
                weak = (
                    px_c < MIN_KANDIDAT_PX
                    or cl["likelihood_median"] is None
                    or cl["likelihood_median"] < MIN_LIKELIHOOD
                    or age > MAX_COVERAGE_DAYS
                )
                gen_features.append({
                    "type": "Feature",
                    "geometry": cl["geometry"],
                    "properties": {
                        "kecamatan": p.get("kecamatan"),
                        "kabupaten": kab,
                        "provinsi": name,
                        "desa": dname or "",
                        "luas_ha": round(px_c * PIXEL_HA, 3),
                        "piksel": px_c,
                        "likelihood_median": None if cl["likelihood_median"] is None else int(round(cl["likelihood_median"])),
                        "umur_scene_hari": age,
                        "tingkat_bukti": "Sinyal lemah" if weak else "Kandidat genangan",
                        "scene": iso,
                    },
                })

    # Baris indeks dibangun dari SELURUH kecamatan, termasuk yang dilewati
    # karena batas waktu, supaya tidak ada wilayah yang hilang dari daftar.
    # Jumlah klaster per kecamatan ikut disimpan supaya asisten bisa menjawab
    # tanpa membuka gen-*.json yang besar.
    klaster_per = Counter(
        (f["properties"].get("kecamatan"), f["properties"].get("kabupaten"))
        for f in gen_features
    )
    index_rows = []
    for feat in kec_doc["features"]:
        q = feat["properties"]
        index_rows.append({
            "kecamatan": q.get("kecamatan"),
            "kabupaten": q.get("kabupaten"),
            "provinsi": name,
            "status_banjir": q.get("status_banjir"),
            "luas_tergenang_ha": q.get("luas_tergenang_ha"),
            "likelihood_median": q.get("likelihood_median"),
            "piksel_banjir": q.get("piksel_banjir"),
            "scene_banjir": q.get("scene_banjir"),
            "umur_scene_hari": q.get("umur_scene_hari"),
            "cakupan_pct": q.get("cakupan_pct"),
            "klaster": klaster_per.get((q.get("kecamatan"), q.get("kabupaten")), 0),
        })

    # Klaster lama dipakai lagi untuk setiap kecamatan yang TIDAK diperbarui
    # siklus ini: yang dilewati batas waktu maupun yang gagal dibaca. Tanpa ini
    # tabel tetap menyebut luas lama sementara poligonnya hilang dari peta.
    if diproses and len(ditulis_keys) < len(kec_doc["features"]):
        gen_path = DATA_DIR / f"gen-{slug}.json"
        if gen_path.exists():
            try:
                for f in read_json(gen_path).get("features", []):
                    q = f.get("properties") or {}
                    if (q.get("kecamatan"), q.get("kabupaten")) not in ditulis_keys:
                        gen_features.append(f)
            except Exception:
                pass
    cluster_kandidat = sum(1 for f in gen_features if f["properties"].get("tingkat_bukti") == "Kandidat genangan")
    cluster_lemah = sum(1 for f in gen_features if f["properties"].get("tingkat_bukti") == "Sinyal lemah")
    cluster_total = len(gen_features)

    if diproses:
        write_json_atomic(kec_path, kec_doc)
        write_json_atomic(DATA_DIR / f"gen-{slug}.json", {"type": "FeatureCollection", "features": gen_features})

    if not diproses:
        # Tidak ada satu pun kecamatan yang bisa dinilai; biarkan agregat lama
        # di provinsi.json supaya tetap cocok dengan index dan gen yang lama.
        log(f"{name}: tidak ada kecamatan yang berhasil dinilai, agregat provinsi tidak diubah")
        return {"index": [], "province": prov_feature, "diproses": 0,
                "gagal_baca": gagal_baca, "scenes": scenes_used, "parsial": parsial}

    prop.update({
        "jumlah_kecamatan": len(kec_doc["features"]),
        "luas_kandidat_ha": round(total_ha, 2),
        "jumlah_klaster": cluster_total,
        "klaster_kandidat": cluster_kandidat,
        "klaster_lemah": cluster_lemah,
        "kecamatan_kandidat": counts["Kandidat genangan satelit"],
        "kecamatan_sinyal_lemah": counts["Sinyal lemah satelit"],
        "kecamatan_tidak_terdeteksi": counts["Tidak terdeteksi satelit"],
        "kecamatan_belum_teramati": counts["Belum teramati"],
    })
    if parsial:
        prop["parsial"] = True
    else:
        prop.pop("parsial", None)
    log(
        f"{name}: {touched} kecamatan diperiksa, {diproses} diperbarui, "
        f"{gagal_baca} gagal baca, {total_px} piksel, {round(total_ha, 1)} ha, "
        f"{cluster_total} klaster, {round(time.time() - started)} s"
        + (" (parsial: batas waktu)" if parsial else "")
    )
    return {
        "index": index_rows,
        "province": prov_feature,
        "diproses": diproses,
        "gagal_baca": gagal_baca,
        "scenes": scenes_used,
        "parsial": parsial,
    }


def main_cycle():
    started = time.time()
    not_before = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    now = datetime.now(timezone.utc)

    prov_path = DATA_DIR / "provinsi.json"
    if not prov_path.exists():
        pesan = f"{prov_path} tidak ada: DATA_DIR kosong atau salah mount"
        log(pesan + ", siklus dilewati")
        mark_failed(pesan)
        return
    prov_doc = read_json(prov_path)
    targets = [
        f for f in prov_doc["features"]
        if not PROVINCES or f["properties"]["provinsi"] in PROVINCES
    ]
    log(f"siklus mulai, {len(targets)} provinsi, jendela {WINDOW_DAYS} hari")

    cache = SceneCache()
    meta_parts = []
    # mulai dari index lama supaya provinsi yang belum diproses siklus ini
    # tetap tampil di UI, tidak hilang karena file ditimpa sebagian.
    rows_by_prov = {}
    old_index = DATA_DIR / "index-kec.json"
    if old_index.exists():
        try:
            for row in read_json(old_index):
                rows_by_prov.setdefault(row.get("provinsi"), []).append(row)
        except Exception:
            rows_by_prov = {}

    ok_provs = []
    failed_provs = []
    parsial_provs = []
    scene_ids = set()
    scenes_used = set()
    diproses_total = 0
    gagal_baca_total = 0

    try:
        for pf in targets:
            props = pf["properties"]
            name = props["provinsi"]
            try:
                scenes = stac_scenes(pf["geometry"].get("bbox") or bbox_of(pf["geometry"]), not_before, now)
            except Exception:
                err = traceback.format_exc(limit=2).replace("\n", " | ")
                log(f"{name}: pencarian STAC gagal: {err}")
                failed_provs.append({"provinsi": name, "sebab": sebab_manusiawi(err)})
                continue

            scene_ids.update(item["id"] for item in scenes)
            latest = scenes[0]["properties"]["datetime"] if scenes else None
            meta_parts.append({"provinsi": name, "scene": len(scenes), "terbaru": latest})

            deadline = started + MAX_SECONDS if MAX_SECONDS else None
            try:
                result = refresh_province(pf, scenes, cache, deadline)
            except Exception:
                err = traceback.format_exc(limit=2).replace("\n", " | ")
                log(f"{name}: gagal, lanjut provinsi lain: {err}")
                failed_provs.append({"provinsi": name, "sebab": sebab_manusiawi(err)})
                continue

            if not result:
                failed_provs.append({"provinsi": name, "sebab": "berkas kecamatan tidak ada di DATA_DIR"})
                continue
            if result["diproses"] == 0:
                sebab = ("kehabisan batas waktu sebelum ada kecamatan dinilai"
                         if result.get("parsial")
                         else "tidak ada kecamatan yang bisa dinilai (tidak ada scene dengan cakupan cukup)")
                failed_provs.append({"provinsi": name, "sebab": sebab})
                gagal_baca_total += int(result.get("gagal_baca") or 0)
                if result.get("parsial"):
                    parsial_provs.append(name)
                continue

            rows_by_prov[name] = result["index"]
            scenes_used |= result["scenes"]
            diproses_total += result["diproses"]
            gagal_baca_total += result["gagal_baca"]
            ok_provs.append(name)
            if result["parsial"]:
                parsial_provs.append(name)

            # simpan progres per provinsi supaya siklus panjang tidak hilang
            flat = []
            for pf2 in prov_doc["features"]:
                flat.extend(rows_by_prov.get(pf2["properties"]["provinsi"], []))
            write_json_atomic(DATA_DIR / "provinsi.json", prov_doc)
            write_json_atomic(DATA_DIR / "index-kec.json", flat)
    finally:
        cache.close()

    if not ok_provs:
        rincian = "; ".join(f"{f['provinsi']}: {f['sebab']}" for f in failed_provs) or "tidak ada provinsi target"
        pesan = "tidak ada provinsi yang berhasil diperbarui"
        if failed_provs:
            pesan += ": " + failed_provs[0]["sebab"]
        log(f"{pesan} ({rincian})")
        mark_failed(f"{pesan} | {rincian}", pesan=pesan)
        return

    meta_path = DATA_DIR / "meta.json"
    meta = {}
    if meta_path.exists():
        try:
            meta = read_json(meta_path)
        except Exception:
            meta = {}
    meta.pop("tanggal_run_wib", None)
    all_rows = [r for pf in prov_doc["features"] for r in rows_by_prov.get(pf["properties"]["provinsi"], [])]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta.update({
        "tanggal_run": now_iso,
        "run_terakhir_ok": now_iso,
        "error_terakhir": None,
        "error_pesan": None,
        "error_ringkas": None,
        "siklus_ke": int(meta.get("siklus_ke") or 0) + 1,
        "jendela_hari": WINDOW_DAYS,
        "engine": "gfm-bot",
        "interval_jam": int(os.environ.get("REFRESH_INTERVAL_HOURS", "6")),
        "pixel_ha": PIXEL_HA,
        "provinsi": meta_parts,
        "provinsi_ok": ok_provs,
        "provinsi_gagal": failed_provs,
        "provinsi_parsial": parsial_provs,
        "parsial": bool(failed_provs or parsial_provs),
        "gagal_baca": gagal_baca_total,
        "kecamatan_diproses": diproses_total,
        "total_kecamatan": len(all_rows),
        "kandidat": sum(1 for r in all_rows if r["status_banjir"] == "Kandidat genangan satelit"),
        "sinyal_lemah": sum(1 for r in all_rows if r["status_banjir"] == "Sinyal lemah satelit"),
        "tidak_terdeteksi": sum(1 for r in all_rows if r["status_banjir"] == "Tidak terdeteksi satelit"),
        "belum_teramati": sum(1 for r in all_rows if r["status_banjir"] == "Belum teramati"),
        "luas_ha": round(sum(r["luas_tergenang_ha"] or 0 for r in all_rows), 2),
        "scene_total": len(scene_ids),
        "scene_dipakai": len(scenes_used),
        "scene_terbaru": max([p["terbaru"] for p in meta_parts if p.get("terbaru")] or [None]),
        "klaster_total": sum(int(f["properties"].get("jumlah_klaster") or 0) for f in prov_doc["features"]),
        "klaster_kandidat": sum(int(f["properties"].get("klaster_kandidat") or 0) for f in prov_doc["features"]),
        "klaster_lemah": sum(int(f["properties"].get("klaster_lemah") or 0) for f in prov_doc["features"]),
        "durasi_detik": round(time.time() - started),
    })
    write_json_atomic(meta_path, meta)
    log(f"siklus selesai dalam {round(time.time() - started)} s")


def sebab_manusiawi(message: str) -> str:
    """Kalimat singkat untuk pembaca, bukan jejak teknis."""
    m = message.lower()
    if "connection refused" in m or "connectionerror" in m or "max retries" in m \
            or "timeout" in m or "name resolution" in m or "temporary failure" in m:
        return "tidak bisa menghubungi server STAC, periksa jaringan atau DNS container"
    if "filenotfounderror" in m or "no such file" in m:
        return "berkas data wilayah tidak ditemukan, DATA_DIR kosong atau salah mount"
    if "permissionerror" in m or "read-only file system" in m:
        return "tidak boleh menulis ke folder data, periksa izin mount"
    if "keyerror" in m or "indexerror" in m:
        return "scene dari STAC tidak sesuai bentuk yang diharapkan"
    if "memoryerror" in m:
        return "kehabisan memori saat membaca raster"
    return "kesalahan tak terduga, lihat log container"


def mark_failed(message: str, pesan: str | None = None) -> None:
    """Simpan status gagal ke meta.json tanpa menyentuh data hasil run terakhir."""
    try:
        meta_path = DATA_DIR / "meta.json"
        meta = read_json(meta_path) if meta_path.exists() else {}
        # ringkasan terakhir dari traceback biasanya baris yang paling berguna
        ringkas = [part.strip() for part in message.split(" | ") if part.strip()][-1]
        meta.update({
            "run_terakhir_gagal": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "error_terakhir": message[:400],
            "error_ringkas": ringkas[:240],
            "error_pesan": pesan or sebab_manusiawi(message),
            "interval_jam": int(os.environ.get("REFRESH_INTERVAL_HOURS", "6")),
        })
        write_json_atomic(meta_path, meta)
    except Exception:
        pass


def main():
    interval = int(os.environ.get("REFRESH_INTERVAL_HOURS", "6")) * 3600
    once = os.environ.get("REFRESH_ONCE", "0") == "1"
    delay = int(os.environ.get("REFRESH_START_DELAY", "5"))
    time.sleep(max(0, delay))
    while True:
        try:
            main_cycle()
        except Exception:
            err = traceback.format_exc(limit=3).replace("\n", " | ")
            log("siklus gagal: " + err)
            mark_failed(err)
        if once:
            return
        log(f"tidur {interval // 3600} jam sampai siklus berikutnya")
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main() or 0)