"""Self-contained Selenium tests for the Albumly app.

SETUP: put this file next to server.py, then run just this one command:

    py test_selenium.py

It will:
  1. install selenium if it is missing (one time),
  2. start server.py for you if it is not already running (and stop it afterwards),
  3. open Chrome (headless) and run all the tests,
  4. delete every temporary account the tests created.

Options:
    py test_selenium.py --headed          show the browser window
    py test_selenium.py --browser edge    use Microsoft Edge instead of Chrome
    py test_selenium.py -k discover       only run tests with "discover" in the name

Needs Google Chrome or Microsoft Edge installed (Edge comes with Windows).
Use a TEST database (DATABASE_URL in .env).
"""
import argparse
import http.cookiejar
import json
import pathlib
from profiling.tracing import label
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
from selenium.common.exceptions import StaleElementReferenceException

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
const originalFetch = window.fetch.bind(window);
window.fetch = (input, init) => {
  const url = typeof input === 'string' ? input : input.url;
  if (url.startsWith('/api/albums/summary?')) {
    return Promise.resolve(new Response(JSON.stringify({
      album_type: 'album',
      release_date: '2020-05-01',
      release_date_precision: 'day',
      total_tracks: 2,
      total_runtime_ms: 428000,
      tracks: [
        { track_number: 1, disc_number: 1, name: 'Test Track One', duration_ms: 187000 },
        { track_number: 2, disc_number: 1, name: 'Test Track Two', duration_ms: 241000 }
      ]
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
  }
  return originalFetch(input, init);
};
"""

# The Album page reads this from sessionStorage (set when you click an album).
SELECTED_ALBUM_JS = """
sessionStorage.setItem('selectedAlbum', JSON.stringify({
  id: '4aawyAB9vmqN3uQ7FjRGTy', title: 'Test Album', artist: 'Test Artist',
  release_year: '2020', release_date: '2020-05-01',
  release_date_precision: 'day', album_cover_url: null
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
        sys.exit("server.py not found. Put test_selenium.py in the same folder as server.py.")
    log_path = HERE / "server_test.log"
    print(f"Starting server.py (log: {log_path.name}) ...")
    with open(log_path, "w", encoding="utf-8") as log:
        SERVER_PROCESS = subprocess.Popen(
            [sys.executable, str(server_py)], cwd=HERE, stdout=log, stderr=subprocess.STDOUT
        )
    for _ in range(60):
        if SERVER_PROCESS.poll() is not None:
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

    def retry_stale(self, action, attempts=5):
        """Run action(); if the page re-drew under it, look the elements up again and retry."""
        for _ in range(attempts - 1):
            try:
                return action()
            except StaleElementReferenceException:
                time.sleep(0.3)
        return action()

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

    # ---- home page

    def test_home_recent_reviews_use_community_review_style(self):
        account = self.make_account()
        saved = self.post_review(
            account,
            album_name="Homepage Review Style",
            rating=4.5,
            body="A review styled like the album community list.",
            listened_on="2001-02-03",
        )
        self.sign_in(account)
        self.open("/home")
        self.wait_visible("#recentReviews .review-entry")

        entry = self.css("#recentReviews .review-entry")
        self.assertIn(account.name, entry.text)
        self.assertIn(saved["album_name"], entry.text)
        self.assertTrue(self.visible("#recentReviews .review-entry-cover"))
        self.assertTrue(self.visible("#recentReviews .review-entry-avatar"))
        self.assertTrue(self.visible("#recentReviews .review-entry-artist"))
        self.assertTrue(self.visible("#recentReviews .review-entry > .review-entry-text"))
        self.assertEqual(
            self.css("#recentReviews .review-entry-rating").text,
            "★★★★½",
        )
        self.assertTrue(self.visible("#recentReviews .review-entry-like"))
        self.assertIn(
            saved["body"],
            self.css("#recentReviews .review-entry-text").text,
        )
        reviewer = self.css("#recentReviews .review-entry-reviewer").text
        listened_date = self.d.execute_script(
            """
            return new Date(arguments[0] + "T00:00:00").toLocaleDateString(undefined, {
                day: "numeric", month: "short", year: "numeric"
            });
            """,
            saved["listened_on"],
        )
        self.assertFalse(self.visible("#recentReviews .review-entry-date"))
        self.assertNotIn(listened_date, reviewer)

    # ---- login page

    def test_login_page_loads(self):
        self.open("/login-page")
        self.assertTrue(self.visible("#loginForm"))
        self.assertFalse(self.visible("#registerForm"))
        self.assertEqual(self.js_errors(), [])

    def test_profile_album_and_like_views(self):
        account = self.make_account()
        liked = self.post_review(account, album_name="Liked profile album", liked=True)
        unliked = self.post_review(account, album_name="Unliked profile album", liked=False)
        self.sign_in(account)
        self.open("/profile")

        # Each tab click re-fetches and re-draws its lists, so elements are
        # looked up again whenever the page re-draws under us.
        self.css('button[data-view="reviews"]').click()
        self.wait(lambda d: len(d.find_elements(
            By.CSS_SELECTOR, "#reviewList .review-entry-actions button")) == 2)
        self.retry_stale(lambda: self.css("#reviewList .review-entry-actions button").click())
        self.wait_visible("#reviewBackdrop")
        self.assertEqual(self.css("#reviewModalTitle").text, "Edit review")
        self.css("#cancelReviewButton").click()

        self.css('button[data-view="albums"]').click()
        self.wait(lambda d: len(d.find_elements(
            By.CSS_SELECTOR, "#albumsGrid .catalog-card")) == 2)
        names = self.retry_stale(lambda: {
            card.find_element(By.TAG_NAME, "h3").text
            for card in self.d.find_elements(By.CSS_SELECTOR, "#albumsGrid .catalog-card")
        })
        self.assertEqual(names, {liked["album_name"], unliked["album_name"]})

        self.css('button[data-view="likes"]').click()
        self.wait(lambda d: len(d.find_elements(
            By.CSS_SELECTOR, "#likesGrid .catalog-card")) == 1)

        def open_liked_card():
            card = self.css("#likesGrid .catalog-card")
            label = card.get_attribute("aria-label")
            card.click()
        return label

        label = self.retry_stale(open_liked_card)
        self.assertIn(liked["album_name"], label)
        self.wait_url_ends("/Album_page.html")
        self.assertEqual(
            json.loads(self.d.execute_script(
                "return sessionStorage.getItem('selectedAlbum')"))["id"],
            liked["spotify_album_id"],
        )

    def test_profile_overview_shows_recent_activity_and_reviews(self):
        account = self.make_account()
        for index in range(5):
            self.post_review(
                account,
                album_name=f"Recent album {index}",
                body=f"Recent review {index}.",
                liked=False,
            )
        self.sign_in(account)
        self.open("/profile")

        self.wait(lambda d: len(d.find_elements(
            By.CSS_SELECTOR, "#activityGrid .activity-card"
        )) == 4)
        self.wait(lambda d: len(d.find_elements(
            By.CSS_SELECTOR, "#recentReviewsList .review-entry"
        )) == 2)
        self.assertEqual(
            len(self.d.find_elements(By.CSS_SELECTOR, "#activityGrid .activity-like")),
            0,
        )

        self.d.execute_script("window.scrollTo(0, document.body.scrollHeight)")
        all_button = self.css('#profileView button[data-view="albums"]')
        self.d.execute_script(
            "arguments[0].scrollIntoView({ block: 'center' })",
            all_button,
        )
        all_button.click()
        self.wait_visible("#albumsView")
        self.wait(lambda d: d.execute_script("return window.scrollY") < 5)
        self.assertEqual(
            self.css('.section-tabs button[data-view="albums"]').get_attribute(
                "aria-pressed"
            ),
            "true",
        )
        self.css('.section-tabs button[data-view="profile"]').click()
        self.wait_visible("#profileView")
        self.d.execute_script("window.scrollTo(0, document.body.scrollHeight)")
        more_button = self.css('#profileView button[data-view="reviews"]')
        self.d.execute_script(
            "arguments[0].scrollIntoView({ block: 'center' })",
            more_button,
        )
        more_button.click()
        self.wait_visible("#reviewsView")
        self.wait(lambda d: d.execute_script("return window.scrollY") < 5)
        self.assertEqual(
            self.css('.section-tabs button[data-view="reviews"]').get_attribute(
                "aria-pressed"
            ),
            "true",
        )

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
                if path == "/Album_page.html":
                    self.assertEqual(self.css("#albumReleaseDate").text, "May 1, 2020")
                if path in {"/profile", "/Search_page.html", "/Album_page.html"}:
                    self.assertEqual(
                        self.d.execute_script("return typeof window.createReviewEditor"),
                        "function",
                    )
                    self.assertEqual(
                        len(self.d.find_elements(By.ID, "review-editor-root")),
                        1,
                    )

    def test_album_page_supports_half_star_reviews_and_distribution(self):
        account = self.make_account()
        saved = self.post_review(
            account, rating=4.5, body="A half-star review",
            liked=True, listened_on="2024-05-01",
        )
        self.sign_in(account)
        album = {
            "id": saved["spotify_album_id"],
            "title": saved["album_name"],
            "artist": saved["artist_name"],
            "release_year": saved["release_year"],
            "album_cover_url": saved["cover_url"],
        }
        self.d.execute_script(
            "sessionStorage.setItem('selectedAlbum', arguments[0])",
            json.dumps(album),
        )
        self.open("/Album_page.html")
        self.wait_text("#averageRating", "4.5")
        self.wait(lambda d: len(d.find_elements(
            By.CSS_SELECTOR, "#ratingHistogram .rating-bin"
        )) == 10)
        entry = self.css("#reviewList .review-entry")
        self.wait_text("#albumFacts", "Album")
        self.assertIn("runtime", self.css("#albumFacts").text.lower())
        self.assertIn("7:08", self.css("#albumFacts").text)
        self.assertIn("2 songs", self.css("#albumFacts").text)
        self.assertIn("Test Track One", self.css("#albumTracklist").text)
        self.assertIn("Test Track Two", self.css("#albumTracklist").text)
        self.assertFalse(self.d.find_elements(By.ID, "albumGenre"))
        self.assertFalse(entry.find_elements(
            By.CSS_SELECTOR, ".review-entry-cover"
        ))
        self.assertFalse(entry.find_elements(
            By.CSS_SELECTOR,
            ".review-entry-title, .review-entry-artist, .review-entry-meta time",
        ))
        self.assertIn(account.name, entry.text)
        self.assertNotIn("Test Album", entry.text)
        self.assertNotIn("Test Artist", entry.text)
        self.assertIn("A half-star review", entry.text)
        self.assertEqual(
            self.d.execute_script("return ratingStars(4)"),
            "★★★★",
        )
        self.assertEqual(
            self.d.execute_script("return averageRatingStars(4)"),
            "★★★★☆",
        )
        self.assertTrue(entry.find_elements(
            By.CSS_SELECTOR, ".review-entry-like"
        ))
        self.assertIn("★★★★½", entry.text)
        self.assertEqual(
            self.css("#ratingHistogram .rating-bin:nth-child(9)")
                .get_attribute("title"),
            "4.5 stars: 1 review",
        )

        self.css("#openReviewButton").click()
        third_star = self.css('.review-editor-stars button[data-star="3"]')
        third_star.click()
        third_star.click()
        self.fill("#listenedAt", "2024-06-02")
        self.css("#reviewHeart").click()
        selected_third_star = self.css(
            '.review-editor-stars button[data-star="3"]'
        )
        self.assertEqual(selected_third_star.get_attribute("aria-pressed"), "true")
        self.assertIn("50%", selected_third_star.get_attribute("style"))
        self.fill("#reviewText", "Updated to two and a half stars")
        self.css("#saveReviewButton").click()
        self.wait_text("#averageRating", "2.5")
        self.wait(lambda d: not d.find_element(
            By.ID, "reviewBackdrop"
        ).is_displayed())
        self.wait(lambda d: "Updated to two and a half stars" in
                  d.find_element(By.CSS_SELECTOR, "#reviewList").text)
        updated_entry = self.css("#reviewList .review-entry")
        self.assertFalse(updated_entry.find_elements(
            By.CSS_SELECTOR, ".review-entry-like"
        ))
        self.assertFalse(updated_entry.find_elements(
            By.CSS_SELECTOR, ".review-entry-meta time"
        ))
        self.assertEqual(
            self.css("#ratingHistogram .rating-bin:nth-child(5)")
                .get_attribute("title"),
            "2.5 stars: 1 review",
        )

    def test_album_like_button_creates_a_liked_album(self):
        account = self.make_account()
        self.sign_in(account)
        album = {
            "id": uuid.uuid4().hex[:22],
            "title": "Like-only Album",
            "artist": "Test Artist",
            "release_year": "2020",
            "album_cover_url": None,
        }
        self.d.execute_script(
            "sessionStorage.setItem('selectedAlbum', arguments[0])",
            json.dumps(album),
        )
        self.open("/Album_page.html")

        self.wait(lambda d: d.find_element(
            By.ID, "favouriteButton"
        ).get_attribute("disabled") is None)
        self.css("#favouriteButton").click()
        self.wait(lambda d: self.css("#favouriteButton").get_attribute(
            "aria-pressed"
        ) == "true")

        status, text = account.api.request("GET", "/api/reviews?mine=1")
        self.assertEqual(status, 200, text)
        saved_review = next(
            item for item in json.loads(text)["reviews"]
            if item["spotify_id"] == album["id"]
        )
        self.assertTrue(saved_review["liked"])
        self.assertEqual(saved_review["rating"], 0)
        self.assertEqual(saved_review["review"], "")

        self.wait(lambda d: d.execute_script(
            "return performance.getEntriesByType('resource').some(entry => "
            "entry.name.includes('/api/reviews?album_id=') && entry.responseEnd > 0)"
        ))
        self.assertEqual(
            self.d.find_elements(By.CSS_SELECTOR, "#reviewList .review-entry"),
            [],
        )
        self.assertEqual(self.css("#reviewCount").text, "0 reviews")

        self.open("/profile?view=likes")
        self.wait_visible("#likesGrid .catalog-card")
        self.assertIn("Like-only Album", self.css("#likesGrid").text)

    def test_album_like_button_updates_existing_likes(self):
        account = self.make_account()
        saved = self.post_review(account, liked=False)
        self.sign_in(account)
        album = {
            "id": saved["spotify_album_id"],
            "title": saved["album_name"],
            "artist": saved["artist_name"],
            "release_year": saved["release_year"],
            "album_cover_url": saved["cover_url"],
        }
        self.d.execute_script(
            "sessionStorage.setItem('selectedAlbum', arguments[0])",
            json.dumps(album),
        )
        self.open("/Album_page.html")

        self.wait(lambda d: d.find_element(
            By.ID, "favouriteButton"
        ).get_attribute("disabled") is None)
        self.assertEqual(
            self.css("#favouriteButton").get_attribute("aria-pressed"),
            "false",
        )
        self.css("#favouriteButton").click()
        self.wait(lambda d: self.css("#favouriteButton").get_attribute(
            "aria-pressed"
        ) == "true")

        status, text = account.api.request("GET", "/api/reviews?mine=1")
        self.assertEqual(status, 200, text)
        saved_review = next(
            item for item in json.loads(text)["reviews"]
            if item["spotify_id"] == saved["spotify_album_id"]
        )
        self.assertTrue(saved_review["liked"])
        self.assertEqual(saved_review["rating"], saved["rating"])
        self.assertEqual(saved_review["review"], saved["body"])

        self.open("/profile?view=likes")
        self.wait_visible("#likesGrid .catalog-card")
        self.assertIn("Test Album", self.css("#likesGrid").text)

        self.open("/Album_page.html")
        self.wait(lambda d: d.find_element(
            By.ID, "favouriteButton"
        ).get_attribute("disabled") is None)
        self.assertEqual(
            self.css("#favouriteButton").get_attribute("aria-pressed"),
            "true",
        )
        self.css("#favouriteButton").click()
        self.wait(lambda d: self.css("#favouriteButton").get_attribute(
            "aria-pressed"
        ) == "false")

        status, text = account.api.request("GET", "/api/reviews?mine=1")
        self.assertEqual(status, 200, text)
        saved_review = next(
            item for item in json.loads(text)["reviews"]
            if item["spotify_id"] == saved["spotify_album_id"]
        )
        self.assertFalse(saved_review["liked"])
        self.assertEqual(saved_review["rating"], saved["rating"])
        self.assertEqual(saved_review["review"], saved["body"])

    # ---- discover page

    def test_header_search_dropdown_on_discover_and_profile(self):
        account = self.make_account()
        self.sign_in(account)
        album = {
            "id": "4aawyAB9vmqN3uQ7FjRGTy",
            "title": "Suggestion Album",
            "artist": "Test Artist",
            "release_year": "2024",
            "album_cover_url": None,
        }

        for path, input_selector in (
            ("/discover", "#discoverSearchInput"),
            ("/profile", "#profileSearchInput"),
        ):
            self.open(path)
            self.d.execute_script(
                """
                const mockAlbum = JSON.parse(arguments[0]);
                const originalFetch = window.fetch.bind(window);
                window.fetch = (input, init) => {
                    if (String(input).startsWith("/api/albums?q=")) {
                        return Promise.resolve(new Response(
                            JSON.stringify({ albums: [mockAlbum] }),
                            { status: 200, headers: { "Content-Type": "application/json" } }
                        ));
                    }
                    return originalFetch(input, init);
                };
                """,
                json.dumps(album),
            )
            self.fill(input_selector, "Su")
            self.wait_visible(".search-results-dropdown .search-result-item")
            self.assertIn("Suggestion Album", self.css(".search-results-dropdown").text)
            self.css(".search-results-dropdown .search-result-item").click()
            self.wait_url_ends("/Album_page.html")
            selected_album = json.loads(self.d.execute_script(
                "return sessionStorage.getItem('selectedAlbum')"
            ))
            self.assertEqual(selected_album["id"], album["id"])

    def test_edit_profile_album_picker_searches_as_you_type(self):
        account = self.make_account()
        self.sign_in(account)
        album = {
            "id": "4aawyAB9vmqN3uQ7FjRGTy",
            "title": "Suggestion Album",
            "artist": "Test Artist",
            "release_year": "2024",
            "album_cover_url": None,
        }
        self.open("/edit-profile")
        self.wait_visible("#favoriteGrid .favorite-slot button")
        self.d.execute_script(
            """
            const mockAlbum = JSON.parse(arguments[0]);
            const originalFetch = window.fetch.bind(window);
            window.__albumSearchQueries = [];
            window.fetch = (input, init) => {
                const url = String(input);
                if (url.startsWith("/api/albums?q=")) {
                    window.__albumSearchQueries.push(url);
                    return Promise.resolve(new Response(
                        JSON.stringify({ albums: [mockAlbum] }),
                        { status: 200, headers: { "Content-Type": "application/json" } }
                    ));
                }
                return originalFetch(input, init);
            };
            """,
            json.dumps(album),
        )
        self.css("#favoriteGrid .favorite-slot button").click()
        self.fill("#albumSearchInput", "S")
        self.assertIn("at least 2 characters", self.css("#searchStatus").text)
        self.assertEqual(
            self.d.execute_script("return window.__albumSearchQueries"),
            [],
        )

        self.fill("#albumSearchInput", "Su")
        self.wait_visible("#pickerResults .search-result")
        self.assertIn("Suggestion Album", self.css("#pickerResults").text)
        self.assertEqual(
            self.d.execute_script("return window.__albumSearchQueries.length"),
            1,
        )

    def test_discover_navigation_and_layout(self):
        account = self.make_account()
        self.sign_in(account)
        self.open("/discover")
        self.assertEqual(self.css("h1").text, "Discover")
        self.assertEqual(self.css(".account-name").text, account.name)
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