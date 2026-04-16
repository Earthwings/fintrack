import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import lxml.html as html
import requests
from fpdf import FPDF
from lidlplus import LidlPlusApi

logger = logging.getLogger(__name__)

AUTH_FILE = Path(".auth/lidl_auth.json")
OUTPUT_DIR = Path("data/receipts/lidl")

class LidlReceiptPDF(FPDF):
    def header(self):
        self.set_font("helvetica", "B", 16)
        self.cell(0, 10, "LIDL PLUS RECEIPT", ln=True, align="C")
        self.ln(5)

    def chapter_title(self, label):
        self.set_font("helvetica", "B", 12)
        self.cell(0, 10, label, ln=True, align="L")
        self.ln(2)

    def chapter_body(self, body):
        self.set_font("helvetica", "", 10)
        self.multi_cell(0, 5, body)
        self.ln()

def generate_lidl_pdf(ticket, output_path):
    """Generate a simple PDF from Lidl ticket JSON."""
    pdf = LidlReceiptPDF()
    pdf.add_page()
    
    date_str = ticket.get("date", "Unknown Date")
    store = ticket.get("store", {}).get("name", "Unknown Store")
    total = str(ticket.get("totalAmount", "0.00")).replace("€", "EUR")
    currency = str(ticket.get("currency", {}).get("symbol", "EUR")).replace("€", "EUR")

    pdf.chapter_title(f"Store: {store}")
    pdf.chapter_body(f"Date: {date_str}\nTotal: {total} {currency}")

    pdf.chapter_title("Items")
    items_text = ""
    for item in ticket.get("itemsLine", []):
        name = str(item.get("name", "Unknown Item")).replace("’", "'").replace("“", "\"").replace("”", "\"")
        qty = item.get("quantity", "1")
        price = item.get("currentUnitPrice", "0.00")
        amount = item.get("originalAmount", "0.00")
        items_text += f"{qty:<3} {name:<30} {price:>6} {amount:>8}\n"
        
        for discount in item.get("discounts", []):
            desc = discount.get("description", "Discount")
            disc_amt = discount.get("amount", "0.00")
            items_text += f"    {desc:<30} -{disc_amt:>7}\n"

    pdf.chapter_body(items_text)
    
    # Summary
    tax_info = ""
    for tax in ticket.get("taxes", []):
        name = tax.get("name", "Tax")
        amt = tax.get("amount", "0.00")
        base = tax.get("taxableAmount", "0.00")
        tax_info += f"{name}: {amt} (Base: {base})\n"
    
    if tax_info:
        pdf.chapter_title("Taxes")
        pdf.chapter_body(tax_info)

    pdf.output(str(output_path))

def sync_lidl_receipts(country="DE", language="de"):
    """Sync receipts from Lidl Plus."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    Path(".auth").mkdir(exist_ok=True)

    refresh_token = None
    if AUTH_FILE.exists():
        with open(AUTH_FILE, "r") as f:
            auth_data = json.load(f)
            refresh_token = auth_data.get("refresh_token")

    if not refresh_token:
        logger.info("Lidl Plus: No refresh token found. Starting authentication...")
        
        # PKCE generation
        import base64
        import hashlib
        import secrets
        
        code_verifier = secrets.token_urlsafe(64)
        code_challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).decode().rstrip("=")
        
        # Consistent URL for Lidl Plus Browser-based Auth (LidlPlusNativeClient)
        # Using exact parameters from modern ilidl implementation
        auth_url = (
            "https://accounts.lidl.com/connect/authorize?"
            "client_id=LidlPlusNativeClient&"
            "redirect_uri=com.lidlplus.app%3A%2F%2Fcallback&"
            "response_type=code&"
            "scope=openid%20profile%20offline_access%20lpprofile%20lpapis&"
            "language=de-DE&"
            "Country=DE&"
            f"code_challenge={code_challenge}&"
            "code_challenge_method=S256"
        )
        
        print("\n--- Lidl Plus Authentication (PKCE) ---")
        print("Please follow these steps to authenticate Lidl Plus:")
        print(f"1. Open this URL in your browser:\n\n{auth_url}\n")
        print("2. Log in with your Lidl account.")
        print("3. After login, you will be redirected to an error page (com.lidlplus.app://callback...).")
        print("4. Copy the ENTIRE URL from the browser address bar.")
        print("5. Paste it here:\n")
        
        full_url = input("Enter Redirect URL: ").strip()
        
        if not full_url:
            logger.error("No URL provided. Aborting Lidl sync.")
            return

        # Extract code from URL
        import urllib.parse
        parsed = urllib.parse.urlparse(full_url.replace("com.lidlplus.app://", "http://localhost/").replace("com.lidlplus.app ://", "http://localhost/"))
        params = urllib.parse.parse_qs(parsed.query)
        auth_code = params.get("code", [None])[0]
            
        if not auth_code:
            logger.error("Could not extract auth code from URL.")
            return

        # Manual Token Exchange since lidl-plus 0.3.5 doesn't handle PKCE well
        logger.info("Exchanging code for tokens...")
        token_url = "https://accounts.lidl.com/connect/token"
        token_data = {
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": "com.lidlplus.app://callback",
            "client_id": "LidlPlusNativeClient",
            "client_secret": "secret",  # Required 'secret' for native client
            "code_verifier": code_verifier
        }
        token_headers = {
            "User-Agent": "LidlPlus/4.22.1 (iPhone; iOS 15.0.0; Scale/3.00)",
            "Accept": "application/json"
        }
        
        try:
            resp = requests.post(token_url, data=token_data, headers=token_headers)
            resp.raise_for_status()
            tokens = resp.json()
            refresh_token = tokens.get("refresh_token")
        except Exception as e:
            logger.error(f"Token exchange failed: {e}")
            if 'resp' in locals():
                logger.error(f"Response: {resp.text}")
            return

        if not refresh_token:
            logger.error("No refresh token received in exchange.")
            return

        with open(AUTH_FILE, "w") as f:
            json.dump({"refresh_token": refresh_token}, f)
        logger.info("Authentication successful. Token saved.")

    # Monkey-patch or configuration for LidlPlusApi to use modern v23 Gateway
    class RobustLidlPlusApi(LidlPlusApi):
        _TIMEOUT = 60
        _BASE_API = "https://appgateway.lidlplus.com/app/v23"
        _TICKET_API = "https://tickets.lidlplus.com/api/v2"

        def _default_headers(self):
            headers = super()._default_headers()
            headers.update({
                "App-Version": "16.43.4",
                "App": "com.lidl.eci.lidlplus",
                "Operating-System": "Android",
                "OS-Version": "16",
                "Model": "sdk_gphone64_x86_64",
                "Brand": "Google",
                "deviceid": "f7a31c44276c0651",
                "Accept-Language": "de",
                "Accept": "application/json",
                "X-Country": "DE",
                "X-App-Region": "DE",
                "X-Accept-Language": "de",
                "Accept-Encoding": "identity",
                "Date": datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT"),
                "User-Agent": "okhttp/5.3.2"
            })
            return headers

        def tickets(self, page=1):
            url = f"{self._TICKET_API}/{self._country.upper()}/tickets"
            params = {"pageNumber": page, "onlyFavorite": "false"}
            headers = self._default_headers()
            headers["Authorization"] = f"Bearer {self.token}"
            logger.info(f"Fetching tickets page {page} from: {url}")
            
            resp = requests.get(url, params=params, headers=headers, timeout=self._TIMEOUT)
            if not resp.ok:
                logger.error(f"Tickets Request failed: {resp.status_code} - {resp.text[:500]}")
                return {"tickets": []}
            
            try:
                data = resp.json()
                # Return full dict to allow access to totalCount/pageNumber
                return data if isinstance(data, dict) else {"tickets": data}
            except Exception as e:
                logger.error(f"JSON Decode Error for Tickets: {e}")
                return {"tickets": []}

        def ticket(self, ticket_id):
            # Detail MUST be v3 for newer accounts
            url = f"https://tickets.lidlplus.com/api/v3/{self._country.upper()}/tickets/{ticket_id}"
            headers = self._default_headers()
            headers["Authorization"] = f"Bearer {self.token}"
            logger.info(f"Fetching ticket details from: {url}")
            
            resp = requests.get(url, headers=headers, timeout=self._TIMEOUT)
            print(f"DEBUG: Detail URL: {url} | Status: {resp.status_code}")
            if not resp.ok:
                logger.error(f"Ticket detail request failed for {ticket_id}: {resp.status_code} - {resp.text[:500]}")
                return {}
            
            data = resp.json()
            if not data:
                print(f"DEBUG: Empty response body for {ticket_id}")
                return {}
            
            # If itemsLine is missing in root (v3), parse htmlPrintedReceipt
            if "itemsLine" not in data and "htmlPrintedReceipt" in data:
                print(f"DEBUG: Parsing HTML receipt for {ticket_id}")
                try:
                    parsed = parse_html_receipt(data.get("date", ""), data["htmlPrintedReceipt"])
                    if "itemsLine" in parsed:
                        data["itemsLine"] = parsed["itemsLine"]
                        print(f"DEBUG: Extracted {len(data['itemsLine'])} items from HTML for {ticket_id}")
                except Exception as e:
                    logger.error(f"Error parsing HTML receipt: {e}")
            
            return data

    def parse_html_receipt(date_str: str, html_content: str) -> dict[str, Any]:
        """Extracted from Andre0512/lidl-plus PR #22"""
        if not html_content:
            return {"date": date_str, "itemsLine": []}
            
        try:
            dom = html.document_fromstring(html_content)
        except Exception:
            return {"date": date_str, "itemsLine": []}

        receipt = {
            "date": date_str,
            "itemsLine": [],
        }
        
        # Pattern for VAT line: " A", " B" at end of line
        VAT_PATTERN = re.compile(r" [A-Z]$")

        # Find spans with ID starting with purchase_list_line_
        for node in dom.xpath(r".//span[starts-with(@id, 'purchase_list_line_')]"):
            text = (node.text or "").strip()
            if not text:
                continue
                
            clazz = node.attrib.get("class", "")
            classes = clazz.split()
            
            if not clazz:
                # Might be a weighted item if it has no class but matches VAT pattern
                if VAT_PATTERN.search(text):
                    parts = text[:-2].split()
                    if len(parts) >= 2:
                        price = parts[-1]
                        name = " ".join(parts[:-1])
                        receipt["itemsLine"].append({
                            "name": name,
                            "originalAmount": price,
                            "isWeight": True,
                            "discounts": []
                        })
            elif "article" in classes:
                quantity_text = node.get("data-art-quantity")
                description = node.get("data-art-description")
                unit_price = node.get("data-unit-price")
                
                if description:
                    # Check if we already have this item (id is same for duplicates)
                    # Often Lidl has multiple spans for the same line.
                    if any(i["name"] == description for i in receipt["itemsLine"]):
                        continue
                        
                    is_weight = False
                    quantity = "1"
                    if quantity_text:
                        quantity = quantity_text
                        if "," in quantity_text:
                            is_weight = True
                            
                    receipt["itemsLine"].append({
                        "name": description,
                        "currentUnitPrice": unit_price,
                        "isWeight": is_weight,
                        "quantity": quantity,
                        "discounts": []
                    })
            elif "discount" in classes:
                # Matches last item
                if receipt["itemsLine"]:
                    # text often is like "-0,50 EUR"
                    parts = text.split()
                    if parts:
                        amount = parts[-1].replace("EUR", "").strip()
                        receipt["itemsLine"][-1]["discounts"].append({"amount": amount})

        return receipt

    lidl = RobustLidlPlusApi(language=language, country=country, refresh_token=refresh_token)
    
    logger.info("Fetching Lidl tickets...")
    all_tickets = []
    page = 1
    while True:
        data = lidl.tickets(page)
        page_tickets = data.get("tickets", [])
        if not page_tickets:
            break
        
        all_tickets.extend(page_tickets)
        total = data.get("totalCount", 0)
        
        logger.info(f"Fetched page {page} ({len(page_tickets)} tickets). Total so far: {len(all_tickets)}/{total}")
        
        if len(all_tickets) >= total or len(page_tickets) < 10: # Safety break
            break
        page += 1
        
    logger.info(f"Found {len(all_tickets)} tickets in total.")

    for ticket_meta in all_tickets:
        ticket_id = ticket_meta["id"]
        # Format date for filename
        dt = datetime.fromisoformat(ticket_meta["date"].replace("Z", "+00:00"))
        date_str = dt.strftime("%Y-%m-%d")
        
        base_name = f"{date_str}_{ticket_id}"
        json_path = OUTPUT_DIR / f"{base_name}.json"
        pdf_path = OUTPUT_DIR / f"{base_name}.pdf"

        if json_path.exists() and pdf_path.exists():
            logger.debug(f"Skipping {base_name} (already exists)")
            continue

        logger.info(f"Downloading Lidl ticket {ticket_id}...")
        ticket_details = lidl.ticket(ticket_id)
        
        # Save JSON
        with open(json_path, "w") as f:
            json.dump(ticket_details, f, indent=2)
        
        # Save PDF
        try:
            generate_lidl_pdf(ticket_details, pdf_path)
            logger.info(f"Saved JSON and PDF for {base_name}")
        except Exception as e:
            logger.error(f"Failed to generate PDF for {ticket_id}: {e}")

    logger.info("Lidl sync complete.")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sync_lidl_receipts()
