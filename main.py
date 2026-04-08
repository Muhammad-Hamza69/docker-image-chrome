import os
import time
import json
import boto3
import pandas as pd
from io import StringIO
from datetime import datetime, timezone
from tempfile import mkdtemp
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options as ChromeOptions

# ------------------ CONFIG ------------------
BUCKET = "number-one-mhs"
CHECKPOINT_KEY = "coinmarketcap/checkpoint.json"

COINS_PER_RUN  = 5    # Coins scraped per Lambda execution
COINS_PER_PAGE = 100  # CoinMarketCap rows per page
TOTAL_PAGES    = 100  # Total pages to scrape
MAX_TIME       = 50   # Safe Lambda time limit in seconds

s3 = boto3.client("s3")


# ------------------ SELENIUM SETUP ------------------
def get_driver():
    chrome_options = ChromeOptions()
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--disable-dev-tools")
    chrome_options.add_argument("--disable-extensions")
    chrome_options.add_argument("--no-zygote")            # ← missing
    chrome_options.add_argument("--single-process")       # ← missing
    chrome_options.add_argument("--remote-debugging-pipe") # ← missing
    chrome_options.add_argument("--verbose")              # ← missing
    chrome_options.add_argument("--log-path=/tmp")        # ← missing
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument(f"--user-data-dir={mkdtemp()}")
    chrome_options.add_argument(f"--data-path={mkdtemp()}")
    chrome_options.add_argument(f"--disk-cache-dir={mkdtemp()}")
    chrome_options.binary_location = "/opt/chrome/chrome-linux64/chrome"

    service = Service(
        executable_path="/opt/chrome-driver/chromedriver-linux64/chromedriver",
        service_log_path="/tmp/chromedriver.log",
    )
    return webdriver.Chrome(service=service, options=chrome_options)


# ------------------ SCROLL PAGE ------------------
def scroll_page(driver):
    scroll_pause_time = 0.5
    scroll_step = 300
    last_height = driver.execute_script("return document.body.scrollHeight")

    while True:
        for i in range(0, last_height, scroll_step):
            driver.execute_script(f"window.scrollTo(0, {i});")
            time.sleep(scroll_pause_time)
        new_height = driver.execute_script("return document.body.scrollHeight")
        if new_height == last_height:
            break
        last_height = new_height


# ------------------ SCRAPE ALL ROWS FROM A PAGE ------------------
def scrape_all_rows(driver, page_number):
    driver.get(f"https://coinmarketcap.com/?page={page_number}")
    time.sleep(3)
    scroll_page(driver)

    rows = []
    table_body = driver.find_element(By.XPATH, "//tbody")
    all_tr = table_body.find_elements(By.TAG_NAME, "tr")

    for tr in all_tr:
        all_td = tr.find_elements(By.TAG_NAME, "td")

        def safe_find(fn, default="none"):
            try:
                return fn()
            except:
                return default

        data = {
            "id":                 safe_find(lambda: all_td[1].find_element(By.CSS_SELECTOR, ".sc-71024e3e-0.jBOvmG").text),
            "icon":               safe_find(lambda: all_td[2].find_element(By.CLASS_NAME, "coin-logo").get_attribute("src")),
            "name":               safe_find(lambda: all_td[2].find_element(By.CSS_SELECTOR, ".sc-c1554bc0-0.eWrlhi.coin-item-name").text),
            "abbreviated_name":   safe_find(lambda: all_td[2].find_element(By.CSS_SELECTOR, ".sc-c1554bc0-0.gOVMPU.coin-item-symbol").text),
            "price":              safe_find(lambda: all_td[3].find_element(By.TAG_NAME, "span").text),
            "per_hour_price":     safe_find(lambda: all_td[4].find_element(By.CSS_SELECTOR, ".sc-d5c03ba0-0.ivIsIp, .sc-d5c03ba0-0.dJLZma").text),
            "per_day_price":      safe_find(lambda: all_td[5].find_element(By.CSS_SELECTOR, ".sc-d5c03ba0-0.dJLZma, .sc-d5c03ba0-0.ivIsIp").text),
            "per_week_price":     safe_find(lambda: all_td[6].find_element(By.CSS_SELECTOR, ".sc-d5c03ba0-0.ivIsIp, .sc-d5c03ba0-0.dJLZma").text),
            "market_cap":         safe_find(lambda: all_td[7].find_element(By.CSS_SELECTOR, ".sc-11478e5d-1.jfwGHx").text),
            "volume":             safe_find(lambda: all_td[8].find_element(By.CSS_SELECTOR, ".sc-71024e3e-0.bbHOdE.font_weight_500").text),
            "circulating_supply": safe_find(lambda: all_td[9].find_element(By.CSS_SELECTOR, ".circulating-supply-value").text),
        }
        rows.append(data)

    print(f"Page {page_number} — scraped {len(rows)} total rows")
    return rows


# ------------------ CHECKPOINT ------------------
def load_checkpoint():
    """
    Returns checkpoint dict:
      {
        "page":           1–100  (current CoinMarketCap page),
        "row_on_page":    0–99   (0-based row index within that page)
      }
    """
    try:
        res  = s3.get_object(Bucket=BUCKET, Key=CHECKPOINT_KEY)
        data = json.loads(res["Body"].read())
        return {
            "page":        data.get("page", 1),
            "row_on_page": data.get("row_on_page", 0),
        }
    except:
        # First ever run — start at page 1, row 0
        return {"page": 1, "row_on_page": 0}


def save_checkpoint(page, row_on_page):
    s3.put_object(
        Bucket=BUCKET,
        Key=CHECKPOINT_KEY,
        Body=json.dumps({"page": page, "row_on_page": row_on_page})
    )
    print(f"Checkpoint saved → page: {page}, row_on_page: {row_on_page}")


# ------------------ UPLOAD ------------------
def upload_to_s3(df, page_number, coin_start, coin_end):
    now    = datetime.now(timezone.utc)
    ts     = now.strftime("%Y%m%d-%H%M%S")
    s3_key = (
        f"raw/coinmarketcap/{now.strftime('%Y/%m/%d')}/"
        f"page-{page_number}-coins-{coin_start + 1}-to-{coin_end}-{ts}.csv"
    )

    csv_buffer = StringIO()
    df.to_csv(csv_buffer, index=False)

    s3.put_object(Bucket=BUCKET, Key=s3_key, Body=csv_buffer.getvalue())
    print(f"Uploaded → {s3_key}")


# ------------------ LAMBDA HANDLER ------------------
def lambda_handler(event=None, context=None):

    if not BUCKET:
        raise Exception("Environment variable 's3_bucket_name' not set")

    # ── Load checkpoint ──────────────────────────────────────────────────────
    checkpoint   = load_checkpoint()
    page         = checkpoint["page"]         # which CoinMarketCap page (1-100)
    row_on_page  = checkpoint["row_on_page"]  # which row within that page (0-99)

    # ── All done? ────────────────────────────────────────────────────────────
    if page > TOTAL_PAGES:
        print("All 100 pages fully scraped — resetting checkpoint")
        save_checkpoint(page=1, row_on_page=0)
        return {"statusCode": 200, "message": "All done. Checkpoint reset to page 1, row 0."}

    print(f"Resuming → Page {page}, starting from row {row_on_page} (coin #{row_on_page + 1} on this page)")

    # ── Scrape the current page ──────────────────────────────────────────────
    driver = get_driver()
    try:
        all_rows = scrape_all_rows(driver, page)
    finally:
        driver.quit()

    # ── Slice 5 coins from where we left off ─────────────────────────────────
    slice_end  = min(row_on_page + COINS_PER_RUN, len(all_rows))
    batch      = all_rows[row_on_page:slice_end]
    coins_got  = len(batch)

    print(f"Sliced rows {row_on_page}–{slice_end - 1} → {coins_got} coins")

    if batch:
        df = pd.DataFrame(batch)
        upload_to_s3(df, page, row_on_page, row_on_page + coins_got)

    # ── Advance checkpoint ────────────────────────────────────────────────────
    next_row = row_on_page + coins_got

    if next_row >= COINS_PER_PAGE:
        # Finished this page → move to next page, reset row to 0
        next_page = page + 1
        next_row  = 0
        print(f"Page {page} complete → moving to page {next_page}")
    else:
        # Still more rows left on the same page
        next_page = page
        print(f"Page {page} still in progress → next row will be {next_row}")

    if next_page > TOTAL_PAGES:
        print("All 100 pages fully scraped — resetting checkpoint")
        save_checkpoint(page=1, row_on_page=0)
    else:
        save_checkpoint(page=next_page, row_on_page=next_row)

    return {
        "statusCode":  200,
        "page_done":   page,
        "coins_saved": coins_got,
        "next_page":   next_page,
        "next_row":    next_row,
    }