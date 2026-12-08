(() => {
    const searchInput = document.querySelector("[data-album-search-input]");
    const searchDropdown = document.querySelector("[data-album-search-dropdown]");
    const searchContainer = searchInput?.closest(".search-container");
    if (!searchInput || !searchDropdown || !searchContainer) {
        return;
    }

    let searchTimeout = null;
    let searchController = null;

    searchInput.addEventListener("input", () => {
        const query = searchInput.value.trim();
        clearTimeout(searchTimeout);
        searchController?.abort();

        if (query.length < 2) {
            searchDropdown.hidden = true;
            searchDropdown.replaceChildren();
            return;
        }

        searchTimeout = setTimeout(() => fetchAlbums(query), 300);
    });

    async function fetchAlbums(query) {
        searchController?.abort();
        searchController = new AbortController();

        try {
            const response = await fetch(
                "/api/albums?q=" + encodeURIComponent(query),
                { signal: searchController.signal }
            );
            if (!response.ok) {
                throw new Error(`Album search failed (${response.status}).`);
            }

            const data = await response.json();
            if (searchInput.value.trim() === query) {
                renderSearchDropdown(data.albums || []);
            }
        } catch (error) {
            if (error.name !== "AbortError") {
                console.error("Album search error:", error);
            }
        }
    }

    function renderSearchDropdown(albums) {
        searchDropdown.replaceChildren();
        if (!Array.isArray(albums) || albums.length === 0) {
            searchDropdown.hidden = true;
            return;
        }

        albums.forEach(album => {
            const item = document.createElement("div");
            item.className = "search-result-item";

            const cover = album.album_cover_url
                ? document.createElement("img")
                : document.createElement("div");
            if (album.album_cover_url) {
                cover.src = album.album_cover_url;
                cover.alt = album.title || "Album cover";
            } else {
                cover.className = "search-result-placeholder";
            }

            const info = document.createElement("div");
            info.className = "search-result-info";
            const title = document.createElement("h4");
            title.textContent = album.title || "Unknown album";
            const artist = document.createElement("p");
            artist.textContent =
                `${album.artist || "Unknown artist"} · ${album.release_year || "Unknown"}`;

            info.append(title, artist);
            item.append(cover, info);
            item.addEventListener("click", () => {
                sessionStorage.setItem("selectedAlbum", JSON.stringify(album));
                window.location.href = "/Album_page.html";
            });
            searchDropdown.appendChild(item);
        });

        searchDropdown.hidden = false;
    }

    document.addEventListener("click", event => {
        if (!searchContainer.contains(event.target)) {
            searchDropdown.hidden = true;
        }
    });
})();
