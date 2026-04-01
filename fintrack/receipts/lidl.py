import json
import logging
import requests
from pathlib import Path
from datetime import datetime
from lidlplus import LidlPlusApi
from fpdf import FPDF

logger = logging.getLogger(__name__)

AUTH_FILE = Path(".auth/lidl_auth.json")
OUTPUT_DIR = Path("data/receipts/lidl")

class LidlReceiptPDF(FPDF):
    def header(self):
        self.set_font("Courier", "B", 16)
        self.cell(0, 10, "LIDL PLUS RECEIPT", ln=True, align="C")
        self.ln(5)

    def chapter_title(self, label):
        self.set_font("Courier", "B", 12)
        self.cell(0, 10, label, ln=True, align="L")
        self.ln(2)

    def chapter_body(self, body):
        self.set_font("Courier", "", 10)
        self.multi_cell(0, 5, body)
        self.ln()

def generate_lidl_pdf(ticket, output_path):
    """Generate a simple PDF from Lidl ticket JSON."""
    pdf = LidlReceiptPDF()
    pdf.add_page()
    
    date_str = ticket.get("date", "Unknown Date")
    store = ticket.get("store", {}).get("name", "Unknown Store")
    total = ticket.get("totalAmount", "0.00")
    currency = ticket.get("currency", {}).get("symbol", "€")

    pdf.chapter_title(f"Store: {store}")
    pdf.chapter_body(f"Date: {date_str}\nTotal: {total} {currency}")

    pdf.chapter_title("Items")
    items_text = ""
    for item in ticket.get("itemsLine", []):
        name = item.get("name", "Unknown Item")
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
        import secrets
        import hashlib
        import base64
        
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
        # Version 23 on 'app' path is current for March 2026. 
        # Note: No '/api/' segment, and it shouldn't contain the country
        _TICKET_API = "https://appgateway.lidlplus.com/app/v23"

        def _default_headers(self):
            headers = super()._default_headers()
            headers.update({
                "App-Version": "16.43.4",
                "App": "com.lidl.eci.lidlplus",
                "Operating-System": "Android",
                "Accept-Language": "de-DE",
                "User-Agent": "okhttp/5.3.2"
            })
            return headers

        def tickets(self):
            # The library appends "/{country}/tickets" -- but let's be explicit and robust
            url = f"{self._TICKET_API}/{self._country.upper()}/tickets"
            headers = self._default_headers()
            headers["Authorization"] = f"Bearer {self.token}"
            logger.info(f"Fetching tickets from: {url}")
            
            resp = requests.get(url, headers=headers, timeout=self._TIMEOUT)
            if not resp.ok:
                logger.error(f"Tickets Request failed: {resp.status_code} - {resp.text[:500]}")
                return []
            
            try:
                # v23 might return a different structure or just the list
                data = resp.json()
                return data.get("records", data) if isinstance(data, dict) else data
            except Exception as e:
                logger.error(f"JSON Decode Error for Tickets: {e}")
                logger.error(f"Raw Response: {resp.text[:500]}")
                return []

        def ticket(self, ticket_id):
            detail_url = f"{self._TICKET_API}/{self._country.upper()}/tickets/{ticket_id}"
            headers = self._default_headers()
            headers["Authorization"] = f"Bearer {self.token}"
            
            resp = requests.get(detail_url, headers=headers, timeout=self._TIMEOUT)
            if not resp.ok:
                logger.error(f"Ticket detail request failed for {ticket_id}: {resp.status_code}")
                return {}
            
            return resp.json()

    lidl = RobustLidlPlusApi(language=language, country=country, refresh_token=refresh_token)
    
    logger.info("Fetching Lidl tickets...")
    tickets = lidl.tickets()
    logger.info(f"Found {len(tickets)} tickets.")

    for ticket_meta in tickets:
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
