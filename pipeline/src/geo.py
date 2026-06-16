"""P2 (geo) - ground-truth geography from the India Post pincode directory.

Builds, once:
  * canonical state set + ``norm_state`` (variant -> canonical)
  * ``pin2state`` / ``pin2pt``  (pincode -> modal state / centroid)
  * a KD-tree over all geocoded India-Post points -> ``coord2state``
  * ``state_bbox``  (per-state lat/lon bounding box, with margin)
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from . import config as C
from .utils import haversine_km

_BBOX_MARGIN = 0.6  # degrees of slack on each side of a state's bbox


class GeoIndex:
    def __init__(self, india_post_csv=C.INDIA_POST_CSV):
        ip = pd.read_csv(
            india_post_csv,
            dtype=str,
            usecols=["pincode", "statename", "district", "latitude", "longitude"],
        )
        ip["statename"] = ip["statename"].str.strip().str.upper()
        ip["lat"] = pd.to_numeric(ip["latitude"], errors="coerce")
        ip["lon"] = pd.to_numeric(ip["longitude"], errors="coerce")
        ip = ip.dropna(subset=["lat", "lon", "statename"])
        ip = ip[ip["lat"].between(6, 38) & ip["lon"].between(67, 99)]
        self._ip = ip

        self.canonical_states = set(ip["statename"].unique())

        # pincode -> modal state, centroid
        grp = ip.groupby("pincode")
        self.pin2state = grp["statename"].agg(lambda s: s.mode().iat[0]).to_dict()
        self.pin2pt = {
            p: (la, lo)
            for p, la, lo in zip(
                grp["lat"].mean().index, grp["lat"].mean().values, grp["lon"].mean().values
            )
        }

        # per-state bounding boxes
        bb = ip.groupby("statename").agg(
            lat_min=("lat", "min"), lat_max=("lat", "max"),
            lon_min=("lon", "min"), lon_max=("lon", "max"),
        )
        self.state_bbox = {
            st: (r.lat_min - _BBOX_MARGIN, r.lat_max + _BBOX_MARGIN,
                 r.lon_min - _BBOX_MARGIN, r.lon_max + _BBOX_MARGIN)
            for st, r in bb.iterrows()
        }

        # KD-tree for reverse geocoding (degrees; nearest-neighbour then haversine check)
        self._pts = ip[["lat", "lon"]].to_numpy()
        self._pt_states = ip["statename"].to_numpy()
        self._tree = cKDTree(self._pts)

    # ------------------------------------------------------------------ #
    def norm_state(self, s) -> str | None:
        if s is None or (isinstance(s, float) and pd.isna(s)):
            return None
        k = str(s).strip().upper()
        if not k:
            return None
        k = C.STATE_ALIASES.get(k, k)
        return k if k in self.canonical_states else (k or None)

    def coord2state(self, lat, lon, k: int = 7) -> str | None:
        """Reverse-geocode a point to a state via k-NN majority vote.

        India-Post coordinates contain mislabelled outliers, so a single nearest
        neighbour is unreliable; we take the modal state of the k nearest points
        and require the closest of them to be within COORD_MAX_NEAREST_KM.
        """
        if lat is None or lon is None or pd.isna(lat) or pd.isna(lon):
            return None
        dist, idx = self._tree.query([lat, lon], k=k)
        idx = np.atleast_1d(idx)
        nla, nlo = self._pts[idx[0]]
        if haversine_km(lat, lon, nla, nlo) > C.COORD_MAX_NEAREST_KM:
            return None
        states = self._pt_states[idx]
        vals, counts = np.unique(states, return_counts=True)
        return str(vals[counts.argmax()])

    def pin_state(self, pincode) -> str | None:
        if not pincode:
            return None
        return self.pin2state.get(pincode)

    def pin_point(self, pincode):
        if not pincode:
            return None
        return self.pin2pt.get(pincode)

    def coord_in_state(self, lat, lon, state) -> bool | None:
        """Does (lat, lon) reverse-geocode to ``state``?  None if undecidable."""
        if state is None:
            return None
        cs = self.coord2state(lat, lon)
        if cs is None:
            return None
        return bool(cs == state)


@lru_cache(maxsize=1)
def get_geo_index() -> GeoIndex:
    return GeoIndex()


if __name__ == "__main__":
    g = get_geo_index()
    print("canonical states:", len(g.canonical_states))
    print("110002 ->", g.pin_state("110002"))
    print("coord (11.94, 79.49) ->", g.coord2state(11.938, 79.485))
    print("norm 'Pondicherry' ->", g.norm_state("Pondicherry"))
    print("coord_in_state(Telangana)?", g.coord_in_state(11.938, 79.485, "TELANGANA"))
