# COTS Avionics Compatibility Assessment Tool

Pre-purchase compatibility assessment of commercial off-the-shelf (COTS) avionics for small uncrewed aircraft: an AI-assisted, rule-based prototype.

Student project for **AERO 794 Digital Avionics and Space Systems** (Khalifa University, Fall 2026), Stage 3 final report.
Author: Lalu Muhamad Alhadad.

The tool checks whether a planned set of COTS parts (flight controller, GNSS, telemetry radio, RC receiver, power module or BEC) will work together *before* anything is bought. It reports conflicts, required changes and missing evidence, and gives a datasheet page or firmware source line for every finding.

---

## How it works

| Phase | What happens | LLM? |
|---|---|---|
| **A: Catalog** | A large language model (Gemini 3.8 Flash, prompt v1.2, frozen) extracts 20 fields from each manufacturer datasheet, with page number and supporting quote. A reviewer checks every field and enters 5 further fields by hand (`load_current_a`, `logic_5v_tolerant`, `hardware_revision`, `firmware_version`, `link_authentication`). Approved records are sealed with SHA-256 and the catalog is locked. | Yes (extraction only) |
| **B: Assessment** | A deterministic engine applies 12 compatibility rules (R1–R12) and 6 assurance-evidence items (A1–A6) to a configuration, using the locked catalog and a firmware table compiled from ArduPilot Plane 4.7.2 source. | **No** |

Each rule returns **Pass**, **Change Required**, **Conflict**, **Unknown** or **N/A**. The configuration takes the worst status: Conflict > Change Required > Unknown > Pass. Missing evidence is reported as **Unknown**, never as Pass, so the tool does not produce false-safe results by design.

| Rule | Check | Rule | Check |
|---|---|---|---|
| R1 | Connector match | R7 | Board target in firmware release |
| R2 | Interface type | R8 | Driver / service in release and board build |
| R3 | Supply voltage range | R9 | Enough UART / I2C / CAN ports |
| R4 | Rail current with 20% margin | R10 | One service per UART |
| R5 | Logic level | R11 | Required functions present |
| R6 | Protocol and baud rate | R12 | Mass allocation |

The full rule specification, design decisions and evaluation results are in the Stage 3 report.

---

## Requirements

- Python **3.15** (developed and tested with 3.15.2 on Windows 11)
- Exact package versions are pinned in `requirements.lock.txt`; `requirements.txt` gives the minimum versions.
- A Gemini API key is needed **only** for real extraction on the Extract page. Assessment runs without it.

## Installation

```bash
git clone https://github.com/lalumuhamadalhadad/COTS-Assessment-Tool-for-Avionics-Hardware.git
cd COTS-Assessment-Tool-for-Avionics-Hardware
```

Windows (PowerShell):

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
```

macOS / Linux:

```bash
python3.15 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
```

### API key (optional, Phase A only)

Set an environment variable; never write the key into a tracked file.

```powershell
$env:GEMINI_API_KEY = "your-key"          # PowerShell, current session
```

```bash
export GEMINI_API_KEY="your-key"          # bash / zsh
```

Alternatively put it in `.streamlit/secrets.toml` (git-ignored). See `.env.example` for all variables the tool reads.

## Usage

### Run the app

```bash
.\.venv\Scripts\python.exe -m streamlit run app/streamlit_app.py
```

Open http://localhost:8501 (the server listens on localhost only, see `.streamlit/config.toml`).

| Sidebar group | Page | Purpose |
|---|---|---|
| Phase A | Extract, Review, Catalog | Upload a datasheet, extract with Gemini, review field by field, browse approved records |
| Phase B | Configuration builder (guided), Assessment | Build a configuration card by card and run the deterministic assessment; export the report as JSON |

The Assessment page and the builder template list include `scenarios/REF.json`, a sample configuration built from the locked catalog.

---

## Repository layout

```
app/                Streamlit UI (thin; all logic lives in core/)
core/
  extraction/       Phase A: prompt, schema, Gemini and mock adapters, normalization
  catalog/          Catalog record model, review operations, catalog lock
  config_model/     Configuration models and builders
  firmware/         Firmware reference table loader
  rules/            R1-R12 rule engine
  assurance/        A1-A6 assurance-evidence items
  report/           Diagnostic report (JSON) and views
data/
  catalog/          16 locked, human-reviewed component records (*@vN.json)
  datasheets/       Place manufacturer PDFs here for the Review page (not redistributed)
firmware_ref/       ArduPilot Plane-4.7.2 services table and its lock
catalog_lock/       LOCK.json: SHA-256 of every locked catalog record
scenarios/          REF.json: sample reference configuration
config.json         Model settings and rule parameters (single source of truth)
```

## Datasheets

Manufacturer datasheets and web-page prints are copyrighted and are not included. To use the Review page with the real catalog, place the documents in `data/datasheets/` as `<component_id>.pdf`. Each catalog record stores the SHA-256 of its source document, so a fresh download or print may not match. The assessment engine (Phase B) reads only the catalog records and does not need the PDFs.

## Limitations

- Prototype for a course project, not a certified or airworthiness tool. Always confirm against the manufacturer documentation before purchase or flight.
- The catalog has 16 components and the firmware table covers one ArduPilot release (Plane-4.7.2) and four flight-controller boards.
- R5 (logic level) is Unknown for most parts because datasheets rarely state 5 V tolerance.

## License

The source code is released under the [MIT License](LICENSE).
Third-party material (ArduPilot source excerpts under GPLv3, manufacturer data and trademarks) is covered in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Citation

If you refer to this work, please cite it using [`CITATION.cff`](CITATION.cff) (GitHub shows a "Cite this repository" button).
