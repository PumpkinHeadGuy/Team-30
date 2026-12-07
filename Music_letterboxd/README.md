# Music Letterboxd

Music Letterboxd is a small Python web app with account login and Spotify album search.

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
Also add the session url for the database to allow for proper storage:

```env
DATABASE_URL=supabase-postgres-url  
```

The `.env` file is local and ignored by Git. Never commit it or put the Client Secret in HTML or browser JavaScript.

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
4. Log out and confirm the next login starts with an empty search page.

## Automated tests

From `Music_letterboxd`, run the isolated Spotify tests with:

```powershell
py -m unittest -v test_spotify.py
```

The browser tests cover account, profile, review, and page flows:

```powershell
py test_selenium.py
```

Selenium tests require Chrome or Edge and a test database configured in `.env`.

## Project behavior

- The original login and account creation page is preserved.
- Successful login or registration opens the album search page.
- Signed-in users can open their profile from the Home profile card, edit their bio and four favorite albums on a separate page, browse their logged albums and liked albums, and view/edit their saved reviews.
- Logout returns to the login page.
- Searches return up to nine Spotify albums.
- Reviews support half-star ratings; album pages show the average and a compact half-star distribution.
- Album pages show Spotify format, total runtime, track count, and the full track list instead of genre tags.
- Search, album, and profile pages use the shared review editor in `assets/review-editor.js` and `assets/review-editor.css`.
- Spotify credentials stay on the server.
- Local `.env`, database, and Python cache files are excluded from Git.
- The server creates the `profiles` and `favorite_albums` tables in Supabase at startup if they do not already exist. Existing accounts and reviews are stored in the shared Supabase database.

## Troubleshooting

If Spotify search reports that it is unavailable, check that `Music_letterboxd/.env` exists and contains valid credentials. Restart the server after changing `.env`.

Do not run the database file directly. Start the application with `py .\server.py`.
