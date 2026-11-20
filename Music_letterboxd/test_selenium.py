"""Self-contained Selenium tests for the Albumly app.

SETUP: put this file next to server.py, then run just this one command:

    py selenium_tests.py

It will:
  1. install selenium if it is missing (one time),
  2. start server.py for you if it is not already running (and stop it afterwards),
  3. open Chrome (headless) and run all the tests,
  4. delete every temporary account the tests created.

Options:
    py selenium_tests.py --headed          show the browser window
    py selenium_tests.py --browser edge    use Microsoft Edge instead of Chrome
    py selenium_tests.py -k discover       only run tests with "discover" in the name

Needs Google Chrome or Microsoft Edge installed (Edge comes with Windows).
Use a TEST database (DATABASE_URL in .env) if you can.
"""
import argparse
import http.cookiejar
import json
import pathlib
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid

try:
    from selenium import webdriver
except ImportError:
    print("Installing selenium (one time only)...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "selenium"])
    from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

HERE = pathlib.Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:8080"
PASSWORD = "Passw0rd!Test123"
COVER = "https://i.scdn.co/image/ab67616d0000b273abcdef0123456789"
TIMEOUT = 10

PAGES = [
    "/home", "/profile", "/edit-profile", "/Search_page.html",
    "/Album_page.html", "/Settings_page.html", "/discover",
]

# Runs before every page's own scripts so uncaught JavaScript errors can be collected.
CAPTURE_ERRORS_JS = """
window.__errors = [];
window.addEventListener('error', e => window.__errors.push(e.message));
window.addEventListener('unhandledrejection', e => window.__errors.push(String(e.reason)));
"""

# The Album page reads this from sessionStorage (set when you click an album).
SELECTED_ALBUM_JS = """
sessionStorage.setItem('selectedAlbum', JSON.stringify({
  id: '4aawyAB9vmqN3uQ7FjRGTy', title: 'Test Album', artist: 'Test Artist',
  release_year: '2020', album_cover_url: null
}));
"""

SETTINGS = {"browser": "chrome", "headed": False}
DRIVER = None
SERVER_PROCESS = None


# --------------------------------------------------- tiny API client (stdlib only)

class Api:
    """Talks to the server directly (used to create/delete test accounts and data)."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method, path, form=None, data=None):
        headers, body = {}, None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        elif form is not None:
            body = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif method == "POST":
            body = b""
        req = urllib.request.Request(BASE_URL + path, data=body, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=20) as response:
                return response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace")

    @property
    def token(self):
        return next((c.value for c in self.jar if c.name == "session"), None)


class Account:
    def __init__(self, api, name):
        self.api, self.name, self.password = api, name, PASSWORD

    def delete(self):
        fresh = Api()
        status, _ = fresh.request("POST", "/login", form={"username": self.name, "password": self.password})
        if status == 200:
            fresh.request("POST", "/api/account/delete")


def review(**overrides):
    payload = {
        "spotify_album_id": uuid.uuid4().hex[:22],
        "album_name": "Test Album", "artist_name": "Test Artist", "release_year": "2020",
        "cover_url": COVER, "rating": 4.5, "body": "Great record.",
        "liked": True, "listened_on": "2024-05-01",
    }
    payload.update(overrides)
    return payload


# ------------------------------------------------- server + browser start / stop

def server_is_up():
    try:
        urllib.request.urlopen(BASE_URL + "/login-page", timeout=3)
        return True
    except Exception:  # noqa: BLE001 - any failure means "not up"
        return False


def start_server_if_needed():
    global SERVER_PROCESS
    if server_is_up():
        print(f"Using the server already running at {BASE_URL}")
        return
    server_py = HERE / "server.py"
    if not server_py.exists():
        sys.exit("server.py not found. Put selenium_tests.py in the same folder as server.py.")
    log_path = HERE / "server_test.log"
    print(f"Starting server.py (log: {log_path.name}) ...")
    log = open(log_path, "w", encoding="utf-8")
    SERVER_PROCESS = subprocess.Popen(
        [sys.executable, str(server_py)], cwd=HERE, stdout=log, stderr=subprocess.STDOUT
    )
    for _ in range(60):
        if SERVER_PROCESS.poll() is not None:
            log.flush()
            sys.exit("server.py stopped immediately:\n" + log_path.read_text(encoding="utf-8")[-1500:])
        if server_is_up():
            return
        time.sleep(0.5)
    SERVER_PROCESS.terminate()
    sys.exit("Server did not start in 30 seconds. See server_test.log.")


def start_browser():
    use_edge = SETTINGS["browser"] == "edge"
    options = webdriver.EdgeOptions() if use_edge else webdriver.ChromeOptions()
    if not SETTINGS["headed"]:
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1280,900")
    try:
        driver = webdriver.Edge(options=options) if use_edge else webdriver.Chrome(options=options)
    except Exception as error:  # noqa: BLE001
        sys.exit(f"Could not start the browser: {error}\n"
                 "Install Google Chrome or Microsoft Edge (and run once with internet access "
                 "so Selenium can download its driver). Use --browser edge to switch.")
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": CAPTURE_ERRORS_JS})
    return driver


def setUpModule():
    global DRIVER
    print("\nTemporary test accounts are created and deleted in the database named by DATABASE_URL.")
    start_server_if_needed()
    DRIVER = start_browser()


def tearDownModule():
    if DRIVER:
        DRIVER.quit()
    if SERVER_PROCESS:
        SERVER_PROCESS.terminate()
        SERVER_PROCESS.wait(timeout=10)


# ------------------------------------------------------------------------- tests

class AlbumlyUITests(unittest.TestCase):

    # ---- setup / helpers

    def setUp(self):
        d = self.d = DRIVER
        d.execute_cdp_cmd("Emulation.clearDeviceMetricsOverride", {})
        d.get(BASE_URL + "/login-page")
        d.delete_all_cookies()
        d.execute_script("sessionStorage.clear(); localStorage.clear();")
        d.get(BASE_URL + "/login-page")

    def make_account(self):
        name = "sel_" + uuid.uuid4().hex[:10]
        api = Api()
        status, text = api.request("POST", "/register", form={"username": name, "password": PASSWORD})
        self.assertEqual(status, 200, f"could not create test account: {text}")
        account = Account(api, name)
        self.addCleanup(account.delete)
        return account

    def sign_in(self, account):
        self.d.add_cookie({"name": "session", "value": account.api.token, "path": "/"})

    def css(self, selector):
        return self.d.find_element(By.CSS_SELECTOR, selector)

    def visible(self, selector):
        found = self.d.find_elements(By.CSS_SELECTOR, selector)
        return bool(found) and found[0].is_displayed()

    def fill(self, selector, value):
        field = self.css(selector)
        field.clear()
        field.send_keys(value)

    def wait(self, condition):
        return WebDriverWait(self.d, TIMEOUT).until(condition)

    def wait_ready(self):
        self.wait(lambda d: d.execute_script("return document.readyState") == "complete")

    def open(self, path):
        self.d.get(BASE_URL + path)
        self.wait_ready()

    def wait_url_ends(self, suffix):
        self.wait(lambda d: d.current_url.rstrip("/").endswith(suffix))

    def wait_visible(self, selector):
        self.wait(EC.visibility_of_element_located((By.CSS_SELECTOR, selector)))

    def wait_text(self, selector, text):
        self.wait(EC.text_to_be_present_in_element((By.CSS_SELECTOR, selector), text))

    def wait_discover_loaded(self):
        self.wait_ready()
        self.wait(lambda d: "Loading albums" not in d.find_element(By.CSS_SELECTOR, "#discoverList").text)

    def js_errors(self):
        return self.d.execute_script("return window.__errors || []")

    def delete_browser_user(self):
        """Delete whichever account the browser is signed in as (after UI registration)."""
        try:
            self.d.execute_async_script(
                "const done = arguments[arguments.length - 1];"
                "fetch('/api/account/delete', {method: 'POST'}).then(r => done(r.status)).catch(() => done(0));"
            )
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass

    def in_discover(self, account, album_id):
        _, text = account.api.request("GET", "/api/discover")
        return album_id in {a["id"] for a in json.loads(text)["albums"]}

    def post_review(self, account, **overrides):
        payload = review(**overrides)
        status, text = account.api.request("POST", "/api/reviews", data=payload)
        self.assertEqual(status, 200, text)
        return payload

    # ---- login page

    def test_login_page_loads(self):
        self.open("/login-page")
        self.assertTrue(self.visible("#loginForm"))
        self.assertFalse(self.visible("#registerForm"))
        self.assertEqual(self.js_errors(), [])

    def test_toggle_between_login_and_create_account(self):
        self.open("/login-page")
        self.css("#loginCard .create-account button").click()
        self.wait_visible("#registerForm")
        self.assertFalse(self.visible("#loginForm"))
        self.css("#createAccountCard .create-account button").click()
        self.wait_visible("#loginForm")

    def test_wrong_password_shows_error(self):
        account = self.make_account()
        self.open("/login-page")
        self.fill("#username", account.name)
        self.fill("#password", "definitely-wrong-1")
        self.css("#loginForm button[type=submit]").click()
        self.wait_text("#errorMessage", "Invalid username or password!")
        self.assertTrue(self.d.current_url.endswith("/login-page"))

    def test_login_through_the_ui(self):
        account = self.make_account()
        self.open("/login-page")
        self.fill("#username", account.name)
        self.fill("#password", account.password)
        self.css("#loginForm button[type=submit]").click()
        self.wait_url_ends("/home")
        self.wait_ready()
        self.assertEqual(self.js_errors(), [])

    def test_register_through_the_ui(self):
        self.addCleanup(self.delete_browser_user)
        self.open("/login-page")
        self.css("#loginCard .create-account button").click()
        self.wait_visible("#registerForm")
        self.fill("#registerUsername", "sel_" + uuid.uuid4().hex[:8])
        self.fill("#registerPassword", PASSWORD)
        self.css("#registerForm button[type=submit]").click()
        self.wait_url_ends("/home")
        self.wait_ready()
        self.assertEqual(self.js_errors(), [])

    def test_register_shows_server_validation_message(self):
        self.open("/login-page")
        self.css("#loginCard .create-account button").click()
        self.wait_visible("#registerForm")
        self.fill("#registerUsername", "sel_" + uuid.uuid4().hex[:8])
        self.fill("#registerPassword", "short")
        self.css("#registerForm button[type=submit]").click()
        self.wait_text("#registerError", "Password must be 8-128 characters")

    def test_register_duplicate_username_shows_error(self):
        account = self.make_account()
        self.open("/login-page")
        self.css("#loginCard .create-account button").click()
        self.wait_visible("#registerForm")
        self.fill("#registerUsername", account.name)
        self.fill("#registerPassword", PASSWORD)
        self.css("#registerForm button[type=submit]").click()
        self.wait_text("#registerError", "Username already exists.")

    # ---- access / routing

    def test_protected_pages_redirect_when_signed_out(self):
        for path in PAGES:
            with self.subTest(page=path):
                self.open(path)
                self.wait_url_ends("/login-page")

    def test_every_page_loads_without_js_errors(self):
        self.sign_in(self.make_account())
        self.d.execute_script(SELECTED_ALBUM_JS)
        for path in PAGES:
            with self.subTest(page=path):
                self.open(path)
                time.sleep(1)  # let the page's own fetch() calls finish and render
                self.assertTrue(self.d.current_url.endswith(path), f"redirected to {self.d.current_url}")
                self.assertEqual(self.js_errors(), [], f"JavaScript errors on {path}")

    # ---- discover page

    def test_discover_navigation_and_layout(self):
        account = self.make_account()
        self.sign_in(account)
        self.open("/discover")
        self.assertEqual(self.css("h1").text, "Discover")
        self.assertEqual(self.css(".header-username").text, account.name)
        self.d.find_element(By.XPATH, "//nav[contains(@class,'sidebar')]//a[contains(., 'Home')]").click()
        self.wait_url_ends("/home")

    def test_discover_shows_a_new_review(self):
        account = self.make_account()
        self.sign_in(account)
        text = "selenium-review-" + uuid.uuid4().hex[:8]
        payload = self.post_review(account, rating=5, body=text)
        if not self.in_discover(account, payload["spotify_album_id"]):
            self.skipTest("Album did not reach the top 10; use a test database.")
        self.open("/discover")
        self.wait_discover_loaded()
        self.assertIn(text, self.css("#discoverList").text)

    def test_review_text_is_not_executed_as_html(self):
        """Stored-XSS check: HTML in a review body must be shown as text, never run."""
        account = self.make_account()
        self.sign_in(account)
        body = '<img src=x onerror="window.__xss=1"><script>window.__xss=1</script>'
        payload = self.post_review(account, rating=5, body=body)
        if not self.in_discover(account, payload["spotify_album_id"]):
            self.skipTest("Album did not reach the top 10; use a test database.")
        self.open("/discover")
        self.wait_discover_loaded()
        time.sleep(0.5)
        self.assertIsNone(self.d.execute_script("return window.__xss"))
        self.assertIn("<script>window.__xss=1</script>", self.css("#discoverList").text)

    def test_discover_has_no_horizontal_scroll_on_mobile(self):
        self.sign_in(self.make_account())
        self.d.execute_cdp_cmd(
            "Emulation.setDeviceMetricsOverride",
            {"width": 375, "height": 812, "deviceScaleFactor": 2, "mobile": True},
        )
        self.open("/discover")
        self.wait_discover_loaded()
        overflow = self.d.execute_script("return document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 1)

    # ---- logout

    def test_logout_button_ends_the_session(self):
        self.sign_in(self.make_account())
        self.open("/discover")
        self.css("#logoutButton").click()
        self.wait_url_ends("/login-page")
        self.open("/home")
        self.wait_url_ends("/login-page")

    def test_back_button_does_not_show_private_page_after_logout(self):
        self.sign_in(self.make_account())
        self.open("/discover")
        self.css("#logoutButton").click()
        self.wait_url_ends("/login-page")
        self.d.back()
        self.wait_ready()
        time.sleep(0.5)
        self.assertTrue(self.d.current_url.rstrip("/").endswith("/login-page"),
                        f"private page still reachable at {self.d.current_url}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Selenium tests for Albumly", add_help=False)
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    parser.add_argument("--browser", choices=["chrome", "edge"], default="chrome")
    args, remaining = parser.parse_known_args()
    SETTINGS.update(browser=args.browser, headed=args.headed)
    unittest.main(argv=[sys.argv[0]] + remaining, verbosity=2)