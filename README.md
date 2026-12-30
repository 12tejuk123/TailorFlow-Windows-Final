# TailorFlow — Local Tailor Inventory & Shop Management Software

A **100% local-first** tailor shop management application built with **Python 3 + SQLite (WAL mode)** and a zero-build modern web UI. No internet, cloud database, `npm install`, or `pip install` is required to run it on your shop computer.

## Quick Start

1. **Unzip** this folder anywhere on your PC (e.g. `Documents/TailorFlow`).
2. **Start the app:**
   - **Windows:** Double-click `start.bat` (requires Python 3.8+).
   - **macOS / Linux:** Run `chmod +x start.sh && ./start.sh` (or `python3 server.py`).
3. Open **http://127.0.0.1:8765** in Chrome, Edge, or Firefox.
4. *(Optional)* Go to **Settings** → click **Load Demo Data** to preview with sample customers, orders, measurements, barcodes, and feedback.

## Included Modules

- **Summary Dashboard:** Live counts of today's deliveries, overdue orders, pending trials, garments per stage (`Received → Cut → Stitch → Iron → Ready → Delivered`), today's cash/UPI collection, pending balance, queued notifications, and average feedback rating.
- **Unique Customer IDs & Body Measurements:** Every customer automatically gets a permanent unique ID (`CUST-0001`, `CUST-0002`, ...) shown across profiles, measurements, orders, barcode tags, invoices, and CSV exports. Includes a searchable customer directory with garment-specific templates (`Shirt`, `Trouser`, `Kurta`, `Blouse`, `Suit / Blazer`, `Salwar / Churidar`, `Custom`), inch/cm auto-conversion, and full measurement history.
- **Orders, Fabric Details & Feedback:** Multi-garment orders with trial/due dates, fabric and alteration notes, post-delivery star ratings (1–5), and fitting remarks.
- **Tags / Labels / Barcodes:** Real **Code 128B** scannable barcode SVGs generated offline for every garment piece. Print thermal labels (`50×25 mm` or `40×30 mm`) directly from the browser. Use any USB keyboard-wedge barcode scanner in the **Quick Scan** bar to move a garment to its next stage immediately.
- **Invoices & Payments:** Printable GST (CGST/SGST) or Non-GST receipts with itemized charges, discount, advance paid, balance due, and Cash/UPI/Card payment logging.
- **WhatsApp Agent:** Local `notification_queue` plus Meta WhatsApp Business Cloud API dispatcher and webhook auto-reply endpoint (`/api/webhooks/whatsapp`). Includes a **one-click `wa.me` button** so you can send status messages right away even without API keys.
- **Human-Voice Calling Agent:** Marathi (`mr-IN`), Hindi (`hi-IN`), and English (`en-IN`) natural pickup/trial call scripts queued locally. Works with an Exotel/Twilio + Sarvam AI/ElevenLabs/Bolna webhook URL in Settings, and includes a built-in **Play Voice Preview** button using your browser's speech engine for offline testing.
- **100% Offline Mode & Local Backups:** **Offline Mode** is turned **ON by default** in Settings so the software makes zero outbound internet calls and keeps all data in `data/tailorflow.db` (SQLite WAL mode). **Local Backups & CSV Export:** Data lives in `data/tailorflow.db` (SQLite WAL mode). Automatic daily backups run into `data/backups/`, plus one-click `.db` download and CSV export for Customers and Orders.

## Connecting Live WhatsApp & Voice Calling

Open **Settings** inside TailorFlow:
1. **WhatsApp Business Cloud API (Official Meta API):** Paste your `Phone Number ID` and `Access Token`, enable the toggle, and click **Process Queue** in the Agents tab whenever internet is available.
2. **Human-Voice Calling Agent:** Deploy a tiny relay webhook (for example using Exotel/Plivo + Sarvam AI TTS or Bolna/Vapi) and paste its URL into `Voice Webhook URL`. Each `POST` sends `{ to, script, language, tts_provider, tts_voice }`.

## Thermal Printer & Barcode Scanner Tips

- **USB Barcode Scanner:** Plug it in like a keyboard. Click the **Quick Scan** box at the top of the Barcodes tab and pull the trigger—it automatically finds the garment piece and advances its stage.
- **Thermal Label Printer:** In **Barcodes → Print Labels**, choose **Print** (`Ctrl+P`), set paper size to `50×25 mm` (or `40×30 mm`), and set margins to `None`.
