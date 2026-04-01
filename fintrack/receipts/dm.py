import logging
import os
import re
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError

logger = logging.getLogger(__name__)

DM_PURCHASES_URL = "https://account.dm.de/purchases"
AUTH_DIR = Path(".auth/dm_session")
OUTPUT_DIR = Path("data/receipts/dm")

def sync_dm_receipts(headless=False):
    """Sync receipts from dm-drogerie markt."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    AUTH_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        # Use a persistent context to save login state
        context = p.chromium.launch_persistent_context(
            str(AUTH_DIR.absolute()),
            headless=headless,
            viewport={"width": 1280, "height": 800}
        )
        page = context.new_page()
        
        logger.info("Navigating to dm purchases...")
        page.goto(DM_PURCHASES_URL)

        # Check if we need to log in
        try:
            # Wait for either the purchase list or the login button
            page.wait_for_selector("a[href^='/ebons/'], button#login-button", timeout=10000)
        except TimeoutError:
            pass

        if page.query_selector("button#login-button"):
            if headless:
                logger.error("Login required but running in headless mode. Run without --headless to log in manually.")
                context.close()
                return
            
            logger.info("Please log in to your dm account in the browser window...")
            # Wait for the purchase list to appear after login
            page.wait_for_selector("a[href^='/ebons/']", timeout=0) # Wait indefinitely for user action
            logger.info("Login detected. Starting sync...")

        # Load all history by clicking "Mehr laden" until it disappears
        logger.info("Loading full purchase history...")
        while True:
            # Scroll to bottom first to make sure button is in view or triggered
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1000) # Wait for potential UI updates
            
            # Look for the "Mehr laden" button
            load_more_btn = page.query_selector("button:has-text('Mehr laden')")
            if not load_more_btn or not load_more_btn.is_visible():
                break
            
            logger.info("Found 'Mehr laden' button, clicking...")
            load_more_btn.click()
            # Wait for content to expand or at least a short delay
            page.wait_for_timeout(2000)

        # Re-fetch all purchase links after loading all
        links = page.query_selector_all("a[href^='/ebons/']")
        logger.info(f"Loaded all. Found {len(links)} total purchases.")

        # Collect all purchase info into a list to avoid DOM issues
        purchases_to_sync = []
        for link in links:
            href = link.get_attribute("href")
            ebon_id = href.split("/")[-1]
            row_text = link.inner_text()
            date_match = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", row_text)
            
            if date_match:
                day, month, year = date_match.groups()
                purchase_date = f"{year}-{month}-{day}"
            else:
                purchase_date = "0000-00-00"

            filename = f"{purchase_date}_{ebon_id}.pdf"
            purchases_to_sync.append({
                "href": f"https://account.dm.de{href}",
                "filename": filename
            })

        # Process the collected purchases
        for item in purchases_to_sync:
            file_path = OUTPUT_DIR / item["filename"]

            if file_path.exists():
                logger.debug(f"Skipping {item['filename']} (already exists)")
                continue

            logger.info(f"Downloading {item['filename']}...")
            
            # Navigate directly to detail page
            page.goto(item["href"])
            try:
                page.wait_for_selector("button#ebons-item-download-button", timeout=10000)
            except TimeoutError:
                logger.error(f"Timeout waiting for download button on {item['href']}")
                continue

            # Start waiting for download before clicking the button
            with page.expect_download() as download_info:
                page.click("button#ebons-item-download-button")
            
            download = download_info.value
            download.save_as(str(file_path))
            logger.info(f"Saved to {file_path}")

        context.close()
        logger.info("dm sync complete.")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sync_dm_receipts(headless=False)
