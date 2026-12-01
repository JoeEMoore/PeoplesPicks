# Peoples Picks — GitHub Pages site

Static dashboard generated from laptop backtest artifacts.

```bash
python scripts/build_pages_data.py
python -m http.server 8080 --directory docs
# open http://127.0.0.1:8080/
```

Do not commit Reddit RAW caches. Re-run the builder after new season JSONs.
