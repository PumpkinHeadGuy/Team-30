# Music Letterboxd

Music Letterboxd (albumly) is a small Python web app where people create accounts, search Spotify for albums, and write reviews. It has profiles, a Discover page, and a shared Supabase (Postgres) database.

## Setup

From the `Team-30` directory, install the project dependencies:

```powershell
py -m pip install -r .\requirements.txt
```

Create a local credentials file:

```powershell
Copy-Item .\Music_letterboxd\.env.example .\Music_letterboxd\.env
```

Open `Music_letterboxd/.env` and add the Spotify app credentials:

```env
SPOTIFY_CLIENT_ID=your-spotify-client-id
SPOTIFY_CLIENT_SECRET=your-spotify-client-secret
```

Also add the database connection string, so accounts and reviews are stored in Supabase:

```env
DATABASE_URL=postgres://postgres.your-project-ref:your-password@aws-0-your-region.pooler.supabase.com:5432/postgres
```

To get this value, open your project in the Supabase dashboard, click **Connect**, choose **Session pooler**, and copy the string. Replace the password placeholder with your database password. If the password contains special characters, URL-encode them (for example, `@` becomes `%40`). The direct connection string often fails on home and campus networks, so use the Session pooler.

The `.env` file is local and ignored by Git. Never commit it or put the Client Secret or database password in HTML or browser JavaScript. Share `DATABASE_URL` with teammates privately.

### Database tables

The server creates every table it needs (`users`, `sessions`, `reviews`, `profiles`, and `favorite_albums`) at startup if they do not exist, so no manual SQL is required to get started. After the first run, open the Supabase **SQL Editor** once and enable Row Level Security so Supabase's public API cannot read the tables. The server connects directly to the database and is not affected:

```sql
alter table users enable row level security;
alter table sessions enable row level security;
alter table reviews enable row level security;
alter table profiles enable row level security;
alter table favorite_albums enable row level security;
```

## Run the app

```powershell
cd .\Music_letterboxd
py .\server.py
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080) in a browser. Keep the server terminal open while using the app. Press `Ctrl+C` to stop it.

## Test the app

1. Create an account or log in.
2. Enter an album or artist, such as `Radiohead`, and press **Enter** to search.
3. Confirm that album covers, titles, artists, release years, and Spotify links appear.
4. Open an album, write a review with a half-star rating, and confirm it appears on the album page and on your profile.
5. Open **Discover** and confirm that reviewed albums are listed.
6. Log out and confirm the next login starts with an empty search page.

## Automated tests

From `Music_letterboxd`, run the isolated Spotify tests with:

```powershell
py -m unittest -v test_spotify.py
```

The browser tests cover account, profile, review, and page flows:

```powershell
py test_selenium.py
```

Useful options:

```powershell
py test_selenium.py --headed          # show the browser window
py test_selenium.py --browser edge    # use Microsoft Edge instead of Chrome
py test_selenium.py -k discover       # only run tests with "discover" in the name
```

Selenium tests require Chrome or Edge, and they install the `selenium` package the first time they run. They start `server.py` themselves, create temporary accounts, and delete them afterwards. Those accounts are created in whatever database `DATABASE_URL` points to, so use a separate test database rather than the shared team database. The server log for a test run is written to `Music_letterboxd/server_test.log`.

## Continuous integration

GitHub Actions runs the checks in `.github/workflows/ci.yml` on every push to `main` and on every pull request. The workflow starts a temporary Postgres database, installs the dependencies, checks that the Python files compile, runs the Spotify unit tests, and then runs the Selenium browser tests in headless Chrome. It never touches the Supabase database, and it uses placeholder Spotify credentials because the tests do not call Spotify.

Only merge a pull request into `main` when the `test` check is green. If a run fails, open the failed step in the **Actions** tab to read the test output, and download the `server-log` artifact to see what the server logged. To reproduce a failure locally, run `py test_selenium.py` with a test database.

## Project layout

- `Music_letterboxd/server.py` serves the pages and the JSON API, talks to Spotify and the database, and handles accounts and sessions.
- `Music_letterboxd/*.html` are the pages: login (`index.html`), home, search, album, profile, edit profile, Discover, and settings.
- `Music_letterboxd/assets/` holds the shared CSS and JavaScript for the account menu, review editor, and search dropdown.
- `Music_letterboxd/Images/` holds static images.
- `Music_letterboxd/test_spotify.py` and `Music_letterboxd/test_selenium.py` are the automated tests.
- `.github/workflows/ci.yml` is the continuous integration workflow.

## Project behavior

- The original login and account creation page is preserved.
- Successful login or registration opens the Home page. Visiting any page while signed out redirects to the login page.
- Passwords must be 8-128 characters and are stored as salted hashes. Sessions expire after 7 days.
- Signed-in users can open their profile from the Home profile card, edit their bio and four favorite albums on a separate page, browse their logged albums and liked albums, and view/edit their saved reviews.
- Logout returns to the login page.
- Searches return up to nine Spotify albums.
- Reviews support half-star ratings; album pages show the average and a compact half-star distribution.
- Album pages show Spotify format, total runtime, track count, and the full track list instead of genre tags.
- The Discover page ranks albums by rating, giving albums with more ratings more weight, and shows their reviews underneath.
- Search, album, and profile pages use the shared review editor in `assets/review-editor.js` and `assets/review-editor.css`.
- Spotify credentials stay on the server.
- Local `.env`, database, test log, and Python cache files are excluded from Git.
- Accounts, reviews, likes, and profiles are stored in the shared Supabase database. The server creates any missing tables at startup.

## Troubleshooting

If Spotify search reports that it is unavailable, check that `Music_letterboxd/.env` exists and contains valid credentials. Restart the server after changing `.env`.

If the server stops with "DATABASE_URL is not set", add the connection string to `Music_letterboxd/.env` and restart. If it reports `password authentication failed`, the password in `DATABASE_URL` is wrong; reset it in the Supabase database settings. If the connection times out, make sure you copied the **Session pooler** string, not the direct connection. Free Supabase projects pause after a period of inactivity, so restore the project from the dashboard if it stops responding.

If a page shows "index.html not found" or another "not found" error, make sure you are running `py .\server.py` from inside the `Music_letterboxd` folder and that all of the `.html` files and the `assets` and `Images` folders are next to `server.py`.

If the Selenium tests cannot start the browser, install Google Chrome or Microsoft Edge (and use `--browser edge` for Edge).

Start the application with `py .\server.py`.
