"""The FREE LIBRARY (Joe 10-20: "we also need to see if there is a free repository out there that can add to our clipart and reliefs").

Joe SELLS what he carves, so only art whose licence lets a carving made from it be sold comes in: CC0 / public domain first, CC-BY
only with its credit stored and printed on the job's READ FIRST, never non-commercial (NC) or no-derivatives (ND), never "free
ArtCAM / Vectric relief packs" (pirated). Each source's terms were read on its own site before it was built on (licences.py: what,
where, when).

  Vectors   Openclipart (CC0), Wikimedia Commons (public domain / CC0 SVG only), Public Domain Vectors; FreeSVG is browse-only
            (its robots.txt forbids automated downloads) -> SVG -> Bois D'Arc Design vectors (V-carve / engrave / inlay)
  Reliefs   Smithsonian Open Access 3D (CC0), Poly Haven models (CC0); Sketchfab / Thingiverse search here, download once Joe
            pastes his own token (shopdata/freelib_tokens.json) -> mesh -> relief heightmap (front view, real size, scaled depth)
  Textures  ambientCG + Poly Haven displacement maps (CC0) -> texture heightmaps (relief backgrounds, the Texture op)
  Terrain   USGS 3DEP elevation (public domain) for a lat / long box -> a carved topo relief sized to a board

Everything downloaded lands in OPEN formats beside Joe's converted clipart (the relief library reads it in place):
  /path/to/shop-drive\\1 Joes Folder\\Cozy Clipart\\Free Library\\<Vectors|Reliefs|Textures|Terrain>\\<Source>\\<name>\\
with <name>_item.json (source, URL, licence, author, attribution, OK to sell) beside the files."""
import os

from ..libs.shop import SHOPDATA

JOES = r"/path/to/shop-drive\1 Joes Folder\Cozy Clipart\Free Library"
# a sandboxed engine (the smoke test, the window's walks: their own COZY_SHOPDATA) keeps its own library - tests never write Joe's
ROOT = os.environ.get("COZY_FREELIB") or (os.path.join(SHOPDATA, "freelib") if os.environ.get("COZY_SHOPDATA") else JOES)
CACHE = os.path.join(SHOPDATA, "freelib_cache")
TOKENS = os.path.join(SHOPDATA, "freelib_tokens.json")          # Joe's own tokens (Sketchfab, Thingiverse), pasted by Joe - never made by us
KINDS = ("vector", "relief", "texture", "terrain", "picture")      # picture: a public-domain engraving / plate, for the picture-trace
FOLDER = dict(vector="Vectors", relief="Reliefs", texture="Textures", terrain="Terrain", picture="Pictures")
